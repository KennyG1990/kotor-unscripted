"""Opt-in Public MMO Server Directory Client, Publisher, and HTTP Registry (`V080-2B`).

Privacy & security invariants:
  - Dedicated servers are PRIVATE (`public_listing=False`) by default and make ZERO
    outbound HTTP calls unless the host explicitly opts in (`--public` or checkbox).
  - Only `http://` and `https://` directory URLs with a non-empty host are accepted;
    `file://`, `ftp://`, `javascript:`, or empty hosts are rejected with `ValueError`.
  - Directory listings NEVER transmit raw server passwords, RCON ports, tokens, or local paths.
  - Failed/offline directory fetches degrade cleanly to `{ok: False, offline: True, servers: []}`.
"""
from datetime import datetime, timezone
import hashlib
import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import math
from pathlib import Path
import re
import secrets
import socket
import threading
import time
import urllib.error
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlparse
import urllib.request

from . import sandbox as sandbox_mod

DEFAULT_DIRECTORY_URL = 'https://directory.kotor-unscripted.net'
ALLOWED_DIRECTORY_SCHEMES = ('http', 'https')
DEFAULT_DIRECTORY_TTL_SEC = 90
MAX_DIRECTORY_BODY_BYTES = 16 * 1024
MAX_DIRECTORY_RESPONSE_BYTES = 512 * 1024
_DNS_HOST_RE = re.compile(r'^[A-Za-z0-9.-]{1,120}$')
_CGNAT_NET = ipaddress.IPv4Network('100.64.0.0/10')
_NONCANONICAL_IPV4_LABEL_RE = re.compile(r'^(?:0[xX][0-9a-fA-F]+|[0-9]+)$')


def _is_noncanonical_ipv4_literal(host: str) -> bool:
    """Detect decimal-int, hex, octal, shorthand (e.g. 127.1), or trailing-dot numeric IPv4 literals."""
    body = str(host or '').strip().rstrip('.')
    if not body:
        return False
    labels = body.split('.')
    return 1 <= len(labels) <= 4 and all(_NONCANONICAL_IPV4_LABEL_RE.fullmatch(lbl) is not None for lbl in labels)


def _is_loopback_host(host: str) -> bool:
    h = str(host or '').strip().lower()
    if h.startswith('[') and h.endswith(']'):
        h = h[1:-1]
    h = h.rstrip('.')
    if not h:
        return False
    if h == 'localhost' or h.endswith('.localhost'):
        return True
    try:
        ip_obj = ipaddress.ip_address(h)
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        return ip_obj.is_loopback
    except ValueError:
        return False


def _is_disallowed_ip_obj(ip_obj, *, allow_loopback: bool, allow_private: bool) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if ip_obj.is_link_local or ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_reserved:
        return True
    if ip_obj.is_loopback:
        return not allow_loopback
    if ip_obj.is_private or (ip_obj.version == 4 and ip_obj in _CGNAT_NET):
        return not allow_private
    return False


def _extract_host_from_address(address: str) -> str:
    raw = str(address or '').strip()
    if raw.startswith('[') and ']' in raw:
        return raw[1:raw.index(']')]
    if raw.count(':') == 1:
        return raw.split(':', 1)[0]
    return raw


def validate_directory_url(
    url: str,
    *,
    allow_loopback: bool = True,
    allow_private: bool = False,
) -> str:
    """Validate that `url` uses http/https with an explicit host, zero userinfo, valid port, and safe IP policy."""
    raw_in = str(url or '')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_in):
        raise ValueError(f'Directory URL contains control characters: {raw_in!r}')
    raw = raw_in.strip(' ')
    if not raw:
        raise ValueError('Directory URL cannot be empty.')
    if len(raw) > 260 or any(ch.isspace() for ch in raw):
        raise ValueError(f'Directory URL contains invalid whitespace or exceeds 260 chars: {raw!r}')
    parsed = urlparse(raw)
    if parsed.username is not None or parsed.password is not None or '@' in (parsed.netloc or ''):
        raise ValueError(f'Directory URL must not contain userinfo credentials: {raw!r}')
    scheme = (parsed.scheme or '').lower()
    if scheme not in ALLOWED_DIRECTORY_SCHEMES:
        raise ValueError(
            f'Invalid directory URL scheme {scheme!r}; only http:// and https:// URLs are allowed.'
        )
    host = (parsed.hostname or '').strip()
    if not parsed.netloc or not host:
        raise ValueError(f'Directory URL must include a valid hostname: {raw!r}')
    netloc_host = (parsed.netloc or '').rsplit('@', 1)[-1]
    if netloc_host.endswith(':'):
        raise ValueError(f'Directory URL contains empty port: {raw!r}')
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f'Invalid port in directory URL: {raw!r}') from exc
    if port is not None and (port < 1 or port > 65535):
        raise ValueError(f'Directory URL port out of valid range (1-65535): {port}')
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None:
        if _is_disallowed_ip_obj(ip_obj, allow_loopback=allow_loopback, allow_private=allow_private):
            raise ValueError(f'Blocked directory host IP address: {host!r}')
    else:
        if _is_noncanonical_ipv4_literal(host):
            raise ValueError(f'Blocked non-canonical IPv4 directory host: {host!r}')
        if _is_loopback_host(host) and not allow_loopback:
            raise ValueError(f'Blocked loopback directory host: {host!r}')
        if not _DNS_HOST_RE.fullmatch(host) or host.startswith(('-', '.')) or '..' in host:
            raise ValueError(f'Invalid directory hostname: {host!r}')
    return raw.rstrip('/')


def _validate_resolved_ips(
    url: str,
    *,
    allow_loopback: bool = True,
    allow_private: bool = False,
) -> str:
    """Resolve non-IP directory hostnames before connecting and reject forbidden target IPs."""
    clean = validate_directory_url(url, allow_loopback=allow_loopback, allow_private=allow_private)
    parsed = urlparse(clean)
    host = (parsed.hostname or '').strip()
    try:
        ipaddress.ip_address(host)
        return clean
    except ValueError:
        pass
    port = parsed.port or (443 if (parsed.scheme or '').lower() == 'https' else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return clean
    for info in infos:
        ip_str = str(info[4][0]).split('%', 1)[0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if _is_disallowed_ip_obj(ip_obj, allow_loopback=allow_loopback, allow_private=allow_private):
            raise ValueError(f'Blocked directory host {host!r} resolving to forbidden IP {ip_str!r}.')
    return clean


def _clean_single_line(text: object, limit: int, default: str = '') -> str:
    collapsed = ' '.join(str(text if text is not None else '').split())
    return collapsed[:limit] or default


def _format_host_port(host: str, port: int) -> str:
    clean_host = str(host or '').strip()
    if clean_host.startswith('[') and clean_host.endswith(']'):
        clean_host = clean_host[1:-1]
    if ':' in clean_host:
        return f'[{clean_host}]:{int(port)}'
    return f'{clean_host}:{int(port)}'


def _parse_address_and_port(address: str, default_port: int) -> tuple[str, int]:
    raw_in = str(address or '')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_in):
        raise ValueError(f'Invalid server address control characters: {address!r}')
    if isinstance(default_port, bool):
        raise ValueError(f'Invalid server default port: {default_port!r}')
    raw = raw_in.strip(' ')
    if not raw or len(raw) > 130 or any(ch.isspace() for ch in raw) or '@' in raw or '/' in raw or '\\' in raw:
        raise ValueError(f'Invalid server address: {address!r}')
    port = int(default_port)
    host = raw
    if raw.startswith('['):
        idx = raw.rfind(']')
        if idx <= 1:
            raise ValueError(f'Invalid bracketed host address: {address!r}')
        host = raw[1:idx]
        rest = raw[idx + 1 :]
        if rest.startswith(':'):
            port = int(rest[1:])
        elif rest:
            raise ValueError(f'Invalid bracketed host address suffix: {address!r}')
    elif raw.count(':') == 1:
        host, port_s = raw.split(':', 1)
        if not port_s:
            raise ValueError(f'Server address missing port after colon: {address!r}')
        port = int(port_s)
    if not host or port < 1024 or port > 65535:
        raise ValueError(f'Server address host/port out of valid range (1024-65535): {address!r}')
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        ip_obj = None
    if ip_obj is not None:
        if _is_disallowed_ip_obj(ip_obj, allow_loopback=True, allow_private=True):
            raise ValueError(f'Forbidden server address IP: {host!r}')
    else:
        if _is_noncanonical_ipv4_literal(host):
            raise ValueError(f'Blocked non-canonical IPv4 server host: {host!r}')
        if not _DNS_HOST_RE.fullmatch(host) or host.startswith(('-', '.')) or '..' in host:
            raise ValueError(f'Invalid server hostname: {host!r}')
    return _format_host_port(host, port), port


def _clean_entry_int(val, default: int, lo: int, hi: int, *, clamp: bool = True) -> int:
    if val is None or val == '':
        return int(default)
    if isinstance(val, bool):
        raise ValueError(f'Boolean value is invalid for integer directory field: {val!r}')
    if isinstance(val, float) and not math.isfinite(val):
        raise ValueError(f'Non-finite value is invalid for integer directory field: {val!r}')
    parsed = int(val)
    if not clamp and (parsed < lo or parsed > hi):
        raise ValueError(f'Directory field value {parsed} out of valid range ({lo}-{hi}).')
    return max(int(lo), min(int(hi), parsed))


def _clean_entry_bool(val, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        if isinstance(val, float) and not math.isfinite(val):
            return bool(default)
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ('1', 'true', 'yes', 'on'):
            return True
        if low in ('0', 'false', 'no', 'off', ''):
            return False
    return bool(default)


def normalize_directory_entry(payload: dict, *, remote_addr: str = '') -> dict:
    """Validate and sanitize a directory heartbeat payload into a public-safe record."""
    if not isinstance(payload, dict):
        raise ValueError('Directory registration payload must be a JSON object.')
    port = _clean_entry_int(payload.get('port'), 27016, 1024, 65535, clamp=False)

    raw_addr = str(payload.get('address') or '').strip()
    raw_host = str(payload.get('public_host') or '').strip()
    if raw_addr:
        address, port = _parse_address_and_port(raw_addr, port)
    elif raw_host:
        address, port = _parse_address_and_port(_format_host_port(raw_host, port), port)
    elif remote_addr:
        address, port = _parse_address_and_port(_format_host_port(remote_addr, port), port)
    else:
        raise ValueError('Server registration requires an explicit address or public_host.')

    server_name = _clean_single_line(payload.get('server_name'), 48, 'KotOR: Unscripted Server')
    raw_sid = _clean_single_line(payload.get('server_id'), 48, '')
    if not raw_sid:
        raw_sid = hashlib.sha1(f'{address}|{server_name}'.encode('utf-8')).hexdigest()[:16]

    galaxy_mode = sandbox_mod.normalize_galaxy_mode(payload.get('galaxy_mode') or 'k1')
    zone_id = _clean_single_line(payload.get('zone_id'), 24, sandbox_mod.DEFAULT_HUB_ZONE_ID).lower()
    if zone_id not in sandbox_mod.ZONE_BY_ID:
        zone_id = '301nar' if galaxy_mode == 'k2' else sandbox_mod.DEFAULT_HUB_ZONE_ID

    max_players = _clean_entry_int(payload.get('max_players'), 64, 1, 128)
    raw_zone_cap = payload.get('max_players_per_zone')
    max_players_per_zone = _clean_entry_int(
        raw_zone_cap,
        min(32, max_players),
        1,
        32,
    )
    players = _clean_entry_int(payload.get('players'), 0, 0, max_players)

    raw_xp = payload.get('xp_multiplier')
    if raw_xp is None or raw_xp == '':
        xp_val = 1.0
    elif isinstance(raw_xp, bool):
        raise ValueError(f'Boolean value is invalid for xp_multiplier: {raw_xp!r}')
    else:
        xp_val = float(raw_xp)
    if not math.isfinite(xp_val):
        xp_val = 1.0
    xp_multiplier = round(max(0.25, min(5.0, xp_val)), 2)

    ttl_sec = _clean_entry_int(payload.get('ttl_sec'), DEFAULT_DIRECTORY_TTL_SEC, 15, 300)
    return {
        'server_id': raw_sid,
        'server_name': server_name,
        'address': address,
        'port': port,
        'galaxy_mode': galaxy_mode,
        'zone_id': zone_id,
        'players': players,
        'max_players': max_players,
        'max_players_per_zone': max_players_per_zone,
        'has_password': _clean_entry_bool(payload.get('has_password'), False),
        'pvp_enabled': _clean_entry_bool(payload.get('pvp_enabled'), False),
        'xp_multiplier': xp_multiplier,
        'motd': _clean_single_line(payload.get('motd'), 160, ''),
        'version': _clean_single_line(payload.get('version'), 32, 'v0.8.0'),
        'ttl_sec': ttl_sec,
    }


class DirectoryStore:
    """Thread-safe TTL-expiring registry of opted-in public MMO servers."""

    def __init__(
        self,
        *,
        state_path: Path | str | None = None,
        max_entries: int = 500,
        max_per_ip: int = 12,
        default_ttl_sec: int = DEFAULT_DIRECTORY_TTL_SEC,
    ):
        self._lock = threading.Lock()
        self.state_path = Path(state_path).resolve() if state_path else None
        self.max_entries = max(10, int(max_entries))
        self.max_per_ip = max(1, int(max_per_ip))
        self.default_ttl_sec = max(15, min(300, int(default_ttl_sec)))
        self._records: dict[str, dict] = {}
        self._load()

    def _load(self):
        if self.state_path is None or not self.state_path.is_file():
            return
        try:
            raw = json.loads(self.state_path.read_text(encoding='utf-8'))
            items = raw.get('records') if isinstance(raw, dict) else {}
            if isinstance(items, dict):
                self._records = dict(items)
        except (OSError, ValueError):
            self._records = {}

    def _save_locked(self):
        if self.state_path is None:
            return
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix('.tmp')
        tmp.write_text(json.dumps({'records': self._records}, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        tmp.replace(self.state_path)

    @staticmethod
    def _hash_token(token: str) -> str:
        return hashlib.sha256(str(token or '').encode('utf-8')).hexdigest()

    def _prune_locked(self, now_ts: float) -> int:
        expired = [sid for sid, rec in self._records.items() if now_ts >= float(rec.get('expires_at') or 0.0)]
        for sid in expired:
            self._records.pop(sid, None)
        return len(expired)

    def prune_expired(self, *, now: float | None = None) -> int:
        now_ts = time.time() if now is None else float(now)
        with self._lock:
            n = self._prune_locked(now_ts)
            if n:
                self._save_locked()
            return n

    def register(
        self,
        payload: dict,
        *,
        remote_addr: str = '',
        token: str = '',
        now: float | None = None,
    ) -> tuple[dict, str]:
        now_ts = time.time() if now is None else float(now)
        merged = dict(payload or {})
        if not merged.get('ttl_sec'):
            merged['ttl_sec'] = self.default_ttl_sec
        entry = normalize_directory_entry(merged, remote_addr=remote_addr)
        if remote_addr and not _is_loopback_host(remote_addr):
            reg_host = _extract_host_from_address(entry['address'])
            try:
                reg_ip = ipaddress.ip_address(reg_host)
            except ValueError:
                reg_ip = None
            if _is_loopback_host(reg_host) or (
                reg_ip is not None and _is_disallowed_ip_obj(reg_ip, allow_loopback=False, allow_private=False)
            ):
                raise ValueError('Public directory rejects loopback or private RFC1918 addresses from remote hosts.')
        requested_sid = _clean_single_line(merged.get('server_id'), 48, '')
        supplied_token = str(token or merged.get('token') or '').strip()

        with self._lock:
            self._prune_locked(now_ts)
            existing = self._records.get(requested_sid) if requested_sid else None
            if existing is not None:
                sid = requested_sid
                expected_hash = str(existing.get('token_hash') or '')
                if expected_hash and not hmac.compare_digest(self._hash_token(supplied_token), expected_hash):
                    raise PermissionError('Invalid server directory token for existing server_id.')
                plain_token = supplied_token or secrets.token_urlsafe(24)
            else:
                if len(self._records) >= self.max_entries:
                    raise RuntimeError('Server directory is full; try again later.')
                if remote_addr:
                    ip_count = sum(1 for r in self._records.values() if r.get('remote_addr') == remote_addr)
                    if ip_count >= self.max_per_ip:
                        raise RuntimeError('Per-IP server listing limit exceeded.')
                sid = secrets.token_hex(8)
                while sid in self._records:
                    sid = secrets.token_hex(8)
                plain_token = supplied_token or secrets.token_urlsafe(24)
            entry['server_id'] = sid

            ttl = int(entry['ttl_sec'])
            expires_at = now_ts + ttl
            entry['last_seen'] = round(now_ts, 2)
            entry['expires_at'] = round(expires_at, 2)
            self._records[sid] = {
                'public': entry,
                'token_hash': self._hash_token(plain_token),
                'remote_addr': str(remote_addr or ''),
                'expires_at': expires_at,
            }
            self._save_locked()
            out = dict(entry)
            out['ttl_remaining_sec'] = ttl
            return out, plain_token

    def unregister(
        self,
        server_id: str,
        *,
        token: str = '',
        remote_addr: str = '',
        now: float | None = None,
    ) -> bool:
        now_ts = time.time() if now is None else float(now)
        sid = _clean_single_line(server_id, 48, '')
        if not sid:
            return False
        with self._lock:
            self._prune_locked(now_ts)
            rec = self._records.get(sid)
            if rec is None:
                return False
            expected_hash = str(rec.get('token_hash') or '')
            if expected_hash and not hmac.compare_digest(self._hash_token(token), expected_hash):
                raise PermissionError('Invalid server directory token.')
            self._records.pop(sid, None)
            self._save_locked()
            return True

    def list_servers(
        self,
        *,
        now: float | None = None,
        galaxy_mode: str = '',
        search: str = '',
    ) -> list[dict]:
        now_ts = time.time() if now is None else float(now)
        mode_filter = str(galaxy_mode or '').strip().lower()
        query = str(search or '').strip().lower()
        with self._lock:
            pruned = self._prune_locked(now_ts)
            if pruned:
                self._save_locked()
            items = []
            for rec in self._records.values():
                pub = dict(rec['public'])
                if mode_filter and mode_filter != 'all' and pub.get('galaxy_mode') != mode_filter:
                    continue
                if query:
                    hay = ' '.join((
                        str(pub.get('server_name') or ''),
                        str(pub.get('address') or ''),
                        str(pub.get('zone_id') or ''),
                        str(pub.get('motd') or ''),
                    )).lower()
                    if query not in hay:
                        continue
                pub['ttl_remaining_sec'] = max(0, int(round(float(rec['expires_at']) - now_ts)))
                items.append(pub)
        items.sort(key=lambda r: (-int(r.get('players') or 0), str(r.get('server_name') or '').lower(), str(r.get('address') or '')))
        return items


class DirectoryHttpServer:
    """Lightweight ThreadingHTTPServer wrapper serving public server directory JSON."""

    def __init__(self, host: str = '127.0.0.1', port: int = 0, *, store: DirectoryStore | None = None):
        self.store = store if store is not None else DirectoryStore()

        outer_store = self.store

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            timeout = 5.0

            def setup(self):
                super().setup()
                try:
                    self.request.settimeout(5.0)
                except OSError:
                    pass

            def log_message(self, format, *args):  # noqa: A002
                return

            def _send_json(self, status: int, body: dict):
                raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(raw)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path == '/health':
                    servers = outer_store.list_servers()
                    self._send_json(HTTPStatus.OK, {'ok': True, 'count': len(servers)})
                    return
                if parsed.path == '/servers':
                    qs = parse_qs(parsed.query)
                    mode = (qs.get('galaxy_mode') or [''])[0]
                    q = (qs.get('q') or [''])[0]
                    servers = outer_store.list_servers(galaxy_mode=mode, search=q)
                    self._send_json(HTTPStatus.OK, {'ok': True, 'servers': servers, 'count': len(servers)})
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'error': 'Not found'})

            def do_POST(self):
                parsed = urlparse(self.path)
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                except ValueError:
                    self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'error': 'Invalid Content-Length'})
                    return
                if length < 0:
                    self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'error': 'Invalid Content-Length'})
                    return
                if length > MAX_DIRECTORY_BODY_BYTES:
                    self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {'ok': False, 'error': 'Payload too large'})
                    return
                raw = self.rfile.read(length) if length > 0 else b'{}'
                def _reject_nonfinite(tok: str):
                    raise ValueError(f'Non-finite JSON constant not allowed: {tok}')
                try:
                    body = json.loads(raw.decode('utf-8'), parse_constant=_reject_nonfinite) if raw else {}
                except (UnicodeDecodeError, ValueError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'error': 'Invalid JSON payload'})
                    return
                if not isinstance(body, dict):
                    self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'error': 'Expected JSON object'})
                    return
                remote_ip = str((self.client_address or ('', 0))[0] or '')

                if parsed.path in ('/servers/heartbeat', '/servers/register'):
                    try:
                        entry, tok = outer_store.register(body, remote_addr=remote_ip)
                        self._send_json(HTTPStatus.OK, {'ok': True, 'server': entry, 'token': tok})
                    except PermissionError as exc:
                        self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'error': str(exc)})
                    except RuntimeError as exc:
                        self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {'ok': False, 'error': str(exc)})
                    except (ValueError, TypeError, OverflowError) as exc:
                        self._send_json(HTTPStatus.BAD_REQUEST, {'ok': False, 'error': str(exc)})
                    return

                if parsed.path == '/servers/unregister':
                    try:
                        removed = outer_store.unregister(
                            str(body.get('server_id') or ''),
                            token=str(body.get('token') or ''),
                            remote_addr=remote_ip,
                        )
                        self._send_json(HTTPStatus.OK, {'ok': True, 'removed': removed})
                    except PermissionError as exc:
                        self._send_json(HTTPStatus.FORBIDDEN, {'ok': False, 'error': str(exc)})
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {'ok': False, 'error': 'Not found'})

        self.httpd = ThreadingHTTPServer((host, int(port)), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    @property
    def base_url(self) -> str:
        host = str(self.httpd.server_address[0] or '127.0.0.1')
        if host == '0.0.0.0':
            host = '127.0.0.1'
        return f'http://{host}:{self.port}'

    def stop(self):
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass
        if self.thread.is_alive():
            self.thread.join(timeout=2.0)


def _opener_for_url(
    url: str,
    custom_opener=None,
    *,
    allow_loopback: bool = True,
    allow_private: bool = False,
):
    if custom_opener is not None:
        return custom_opener

    class _SafeDirectoryRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            hops = int(getattr(req, '_kotor_redirect_hops', 0)) + 1
            if hops > 3:
                raise urllib.error.URLError('Too many HTTP redirects from directory endpoint.')
            target = urljoin(req.full_url, str(newurl or ''))
            _validate_resolved_ips(target, allow_loopback=allow_loopback, allow_private=allow_private)
            next_req = super().redirect_request(req, fp, code, msg, headers, target)
            if next_req is not None:
                setattr(next_req, '_kotor_redirect_hops', hops)
            return next_req

    handlers = [_SafeDirectoryRedirectHandler]
    host = (urlparse(url).hostname or '').lower()
    if _is_loopback_host(host):
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def _http_json(
    url: str,
    *,
    method: str = 'GET',
    payload: dict | None = None,
    timeout: float = 3.0,
    opener=None,
    allow_loopback: bool = True,
    allow_private: bool = False,
) -> dict:
    parsed = urlparse(url)
    base = f'{parsed.scheme}://{parsed.netloc}'
    _validate_resolved_ips(base, allow_loopback=allow_loopback, allow_private=allow_private)
    headers = {
        'Accept': 'application/json',
        'User-Agent': 'KotOR-Unscripted/0.8.0',
    }
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        headers['Content-Type'] = 'application/json; charset=utf-8'
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    use_opener = _opener_for_url(
        url,
        opener,
        allow_loopback=allow_loopback,
        allow_private=allow_private,
    )
    with use_opener.open(req, timeout=float(timeout)) as resp:
        raw = resp.read(MAX_DIRECTORY_RESPONSE_BYTES)
    parsed_json = json.loads(raw.decode('utf-8')) if raw else {}
    if not isinstance(parsed_json, dict):
        raise ValueError('Directory endpoint returned non-object JSON.')
    return parsed_json


def fetch_directory(
    directory_url: str,
    *,
    galaxy_mode: str = '',
    search: str = '',
    timeout: float = 3.0,
    opener=None,
    allow_loopback: bool = True,
    allow_private: bool = False,
) -> dict:
    """Fetch public server entries from `directory_url`, degrading gracefully when offline.

    Raises `ValueError` immediately if `directory_url` has a non-HTTP(S) scheme, missing host, or forbidden IP.
    """
    clean_url = validate_directory_url(directory_url, allow_loopback=allow_loopback, allow_private=allow_private)
    params = {}
    if galaxy_mode and str(galaxy_mode).strip().lower() != 'all':
        params['galaxy_mode'] = str(galaxy_mode).strip().lower()
    if search and str(search).strip():
        params['q'] = str(search).strip()[:64]
    query_str = ('?' + urlencode(params, quote_via=quote)) if params else ''
    target = f'{clean_url}/servers{query_str}'
    try:
        data = _http_json(
            target,
            method='GET',
            timeout=timeout,
            opener=opener,
            allow_loopback=allow_loopback,
            allow_private=allow_private,
        )
        raw_list = data.get('servers') if isinstance(data.get('servers'), list) else []
        cleaned = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            try:
                norm = normalize_directory_entry(item)
                if 'ttl_remaining_sec' in item:
                    norm['ttl_remaining_sec'] = _clean_entry_int(item.get('ttl_remaining_sec'), 0, 0, 86400)
                cleaned.append(norm)
            except (ValueError, TypeError, OverflowError):
                continue
        return {
            'ok': bool(data.get('ok', True)),
            'offline': False,
            'directory_url': clean_url,
            'servers': cleaned,
            'count': len(cleaned),
            'fetched_at': datetime.now(timezone.utc).isoformat(),
            'error': str(data.get('error') or ''),
        }
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
        return {
            'ok': False,
            'offline': True,
            'directory_url': clean_url,
            'servers': [],
            'count': 0,
            'fetched_at': datetime.now(timezone.utc).isoformat(),
            'error': str(exc) or 'Directory server unreachable.',
        }


class DirectoryPublisher:
    """Opt-in dedicated server heartbeat publisher; inert when `public_listing=False`."""

    def __init__(
        self,
        config_getter,
        status_getter=None,
        *,
        opener=None,
        heartbeat_interval_sec: float = 30.0,
        timeout: float = 2.5,
        version: str = 'v0.8.0',
    ):
        self._config_getter = config_getter
        self._status_getter = status_getter
        self._opener = opener
        self.heartbeat_interval_sec = max(5.0, float(heartbeat_interval_sec))
        self.timeout = max(0.5, float(timeout))
        self.version = str(version or 'v0.8.0')
        self._last_heartbeat_at = 0.0
        self._server_id = ''
        self._token = ''
        self._registered_url = ''
        self.last_error = ''
        self.publish_count = 0

    def _get_config(self):
        return self._config_getter() if callable(self._config_getter) else self._config_getter

    @property
    def is_enabled(self) -> bool:
        cfg = self._get_config()
        return bool(getattr(cfg, 'public_listing', False))

    def build_payload(self) -> dict:
        cfg = self._get_config()
        live = self._status_getter() if callable(self._status_getter) else {}
        live = live if isinstance(live, dict) else {}
        players = int(live.get('players') or 0)
        zone_id = str(live.get('zone_id') or getattr(cfg, 'zone_id', sandbox_mod.DEFAULT_HUB_ZONE_ID) or sandbox_mod.DEFAULT_HUB_ZONE_ID)
        pub_host = str(getattr(cfg, 'public_host', '') or '').strip()
        port = int(getattr(cfg, 'port', 27016) or 27016)
        payload = {
            'server_name': str(getattr(cfg, 'server_name', '') or 'KotOR Galaxy Server'),
            'port': port,
            'galaxy_mode': str(getattr(cfg, 'galaxy_mode', 'k1') or 'k1'),
            'zone_id': zone_id,
            'players': max(0, players),
            'max_players': int(getattr(cfg, 'max_galaxy_players', 64) or 64),
            'max_players_per_zone': int(getattr(cfg, 'max_players', 16) or 16),
            'has_password': bool(str(getattr(cfg, 'password', '') or '')),
            'pvp_enabled': bool(getattr(cfg, 'pvp_enabled', False)),
            'xp_multiplier': float(getattr(cfg, 'xp_multiplier', 1.0) or 1.0),
            'motd': str(getattr(cfg, 'motd', '') or ''),
            'version': self.version,
            'ttl_sec': max(30, min(300, int(self.heartbeat_interval_sec * 3))),
        }
        if pub_host:
            payload['public_host'] = pub_host
            payload['address'] = _format_host_port(pub_host, port)
        if self._server_id:
            payload['server_id'] = self._server_id
        if self._token:
            payload['token'] = self._token
        return payload

    def maybe_publish(self, *, now: float | None = None, force: bool = False) -> dict | None:
        cfg = self._get_config()
        if not bool(getattr(cfg, 'public_listing', False)):
            return None
        ts = time.monotonic() if now is None else float(now)
        if not force and self._last_heartbeat_at and (ts - self._last_heartbeat_at) < self.heartbeat_interval_sec:
            return None
        self._last_heartbeat_at = ts

        raw_url = str(getattr(cfg, 'directory_url', '') or '').strip()
        if not raw_url:
            self.last_error = 'No directory_url configured.'
            return {'ok': False, 'error': self.last_error}
        try:
            clean_url = validate_directory_url(raw_url)
        except ValueError as exc:
            self.last_error = str(exc)
            return {'ok': False, 'error': self.last_error}

        payload = self.build_payload()
        try:
            res = _http_json(
                f'{clean_url}/servers/heartbeat',
                method='POST',
                payload=payload,
                timeout=self.timeout,
                opener=self._opener,
            )
            srv = res.get('server') if isinstance(res.get('server'), dict) else {}
            if srv.get('server_id'):
                self._server_id = str(srv['server_id'])
            if res.get('token'):
                self._token = str(res['token'])
            self._registered_url = clean_url
            self.last_error = ''
            self.publish_count += 1
            return {'ok': bool(res.get('ok', True)), 'server': srv}
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
            self.last_error = str(exc) or 'Directory heartbeat failed.'
            return {'ok': False, 'error': self.last_error}

    def unregister(self) -> bool:
        if not self._server_id or not self._registered_url:
            return False
        sid = self._server_id
        tok = self._token
        url = self._registered_url
        self._server_id = ''
        self._token = ''
        self._registered_url = ''
        try:
            res = _http_json(
                f'{url}/servers/unregister',
                method='POST',
                payload={'server_id': sid, 'token': tok},
                timeout=self.timeout,
                opener=self._opener,
            )
            return bool(res.get('removed', False))
        except Exception:
            return False
