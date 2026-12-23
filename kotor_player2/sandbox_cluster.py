"""Demand-Paged Multi-Shard Galaxy Coordinator (`SandboxClusterCoordinator`).

Hosts up to 16 independent players across demand-paged KotOR planet shards.
Player A can travel to Korriban via the Ebon Hawk and `NoticeKind::Redirect`
without pulling Player B off Dantooine; players traveling to the same planet
meet automatically on the same live shard, and empty non-gateway shards
hibernate cleanly after `idle_shard_ttl_sec`.
"""
import base64
import collections
import concurrent.futures
from dataclasses import asdict
from datetime import datetime, timezone
import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import queue
import secrets
import select
import shutil
import socket
import subprocess
import threading
import time

from . import vendor_expiry
from .load_telemetry import read_load_telemetry
from .mmo_server import admission, capacity, checkpoint, group_chat, held_recovery, npc_status, restart, roster, transit, travel_profiles, vaults, weekly_claims, world_slots
from .mmo_server.status_file import PUBLICATION_ERRORS, write_snapshot
from .mmo_server.handoff import HandoffRefused, destination_roster, prepare_character, prepare_stored_character, require_connected, seed_optional
from . import (
    ailive_cards as ailive_cards_mod,
    ailive_councils as ailive_councils_mod,
    cluster_store as store_mod,
    conquest as conquest_mod,
    diagnostics as diag_mod,
    engine as eng_mod,
    games as games_mod,
    github_updater as updater_mod,
    mmo_directory as dir_mod,
    mmo_raids as raids_mod,
    network_access,
    sandbox as sandbox_mod,
    sandbox_server as sbx_srv,
    society_sim as sim_mod,
)


MUX_ROUTE_MAGIC = b'KMUX'


def _module_for_zone(zone_id: str) -> str:
    key, _ = parse_shard_key(zone_id)
    if key in sandbox_mod.ZONE_BY_ID:
        return sandbox_mod.ZONE_BY_ID[key].engine_module
    return key


def parse_shard_key(shard_key: str) -> tuple[str, int]:
    """Parse `<zone_id>[#<instance>]` into `(base_zone_id, instance_num >= 1)`."""
    raw = str(shard_key or '').strip().lower()
    if '#' in raw:
        base, _, tail = raw.partition('#')
        try:
            inst = max(1, int(tail))
        except ValueError:
            inst = 1
        return base.strip(), inst
    return raw, 1


def format_shard_key(base_zone_id: str, instance_num: int = 1) -> str:
    base = str(base_zone_id or '').strip().lower()
    inst = max(1, int(instance_num or 1))
    return base if inst <= 1 else f'{base}#{inst}'


class ClusterUdpMux:
    """Hardened opt-in single-port UDP multiplexer for multi-shard firewall/NAT traversal."""

    def __init__(
        self,
        bind_host: str,
        front_port: int,
        default_backend_port: int,
        *,
        max_sessions: int = 128,
        idle_timeout_sec: float = 90.0,
        max_pps_per_ip: int = 450,
        max_pps_per_session: int | None = None,
        max_sessions_per_ip: int = 8,
        max_reserved_per_ip: int = 16,
        max_reserved_total: int = 512,
    ):
        self.bind_host = bind_host
        self.front_port = int(front_port)
        self.default_backend_port = int(default_backend_port)
        self.max_sessions = max(4, int(max_sessions))
        self.max_sessions_per_ip = max(2, int(max_sessions_per_ip))
        self.max_reserved_per_ip = max(2, int(max_reserved_per_ip))
        self.max_reserved_total = max(8, int(max_reserved_total))
        self.idle_timeout_sec = max(15.0, float(idle_timeout_sec))
        self.max_pps_per_ip = max(50, int(max_pps_per_ip))
        self.max_pps_per_session = max(
            50,
            int(self.max_pps_per_ip if max_pps_per_session is None else max_pps_per_session),
        )
        self._front_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._front_sock.bind((self.bind_host, self.front_port))
        self._front_sock.setblocking(False)
        self._tune_udp_socket(self._front_sock)
        self._lock = threading.Lock()
        self._sessions = {}  # client_addr -> [proxy_sock, backend_port, last_seen]
        self._sock_to_client = {}
        self._proxy_port_to_client = {}  # local proxy UDP port -> client_addr
        self._reserved = {}  # client_ip -> list[(backend_port, expires_at, nonce_bytes)]
        self._nonce_routes = {}  # nonce_bytes(8) -> (client_ip, backend_port, expires_at)
        self._active_ip_transfer = {}  # client_ip -> (nonce_hex, backend_port, expires_at)
        self._claimed_nonces = {}  # nonce_hex -> expiry_monotonic
        self._draining = {}  # old_client_addr -> deadline_monotonic after redirect delivery
        self._ip_rate = {}   # client_ip -> [window_sec_int, count]
        self._session_rate = {}  # client_addr -> [window_sec_int, count]
        self._transfer_nonce_rate = {}  # nonce_bytes(8) -> [window_sec_int, count]
        self.packets_forwarded = 0
        self.packets_dropped = 0
        self.transfer_matches = 0
        self.transfer_mismatches = 0
        self._last_gc = time.monotonic()
        self._stop_event = threading.Event()
        self._thread = threading.Thread(target=self._loop, name='ClusterUdpMux', daemon=True)
        self._thread.start()

    def resolve_client_addr(self, raw_addr: str):
        """Resolve real client `(ip, src_port)` from a muxed proxy port ('127.0.0.1:<proxy_port>') or direct IP:port."""
        raw = str(raw_addr or '').strip()
        host = raw
        port = 0
        if ':' in raw:
            h, p = raw.rsplit(':', 1)
            host = h.strip('[]')
            if p.isdigit():
                port = int(p)
        if host in ('127.0.0.1', 'localhost', '') and port:
            with self._lock:
                caddr = self._proxy_port_to_client.get(port)
                if caddr:
                    return (str(caddr[0]), int(caddr[1]))
        if host and port:
            return (host, port)
        return None

    def resolve_client_ip(self, raw_addr: str) -> str:
        """Resolve real client IP from a local muxed proxy port ('127.0.0.1:<proxy_port>') or direct IP:port."""
        caddr = self.resolve_client_addr(raw_addr)
        if caddr is not None:
            return str(caddr[0])
        raw = str(raw_addr or '').strip()
        if ':' in raw:
            return raw.rsplit(':', 1)[0].strip('[]') or '127.0.0.1'
        return raw or '127.0.0.1'

    @staticmethod
    def _tune_udp_socket(sock: socket.socket) -> None:
        for opt in (socket.SO_RCVBUF, socket.SO_SNDBUF):
            try:
                sock.setsockopt(socket.SOL_SOCKET, opt, 512 * 1024)
            except OSError:
                pass

    def _allow_packet(self, client_addr, data_len: int, now: float, data: bytes = b'') -> bool:
        if data_len < 2 or data_len > 2048:
            return False
        sec = int(now)
        is_tuple = isinstance(client_addr, tuple)
        ip = str(client_addr[0]) if is_tuple else str(client_addr)
        verified_nonce = None
        with self._lock:
            is_known_session = is_tuple and (client_addr in self._sessions)
            if not is_known_session and len(data) >= 12 and data[:4] == MUX_ROUTE_MAGIC:
                nb = data[4:12]
                nrec = self._nonce_routes.get(nb)
                if nrec is not None and nrec[0] == ip and now <= nrec[2]:
                    verified_nonce = nb
        if is_known_session:
            bucket = self._session_rate.get(client_addr)
            if bucket is None or bucket[0] != sec:
                self._session_rate[client_addr] = [sec, 1]
                if len(self._session_rate) > 512:
                    self._session_rate = {k: v for k, v in self._session_rate.items() if v[0] >= sec - 1}
                return True
            bucket[1] += 1
            return bucket[1] <= self.max_pps_per_session
        if verified_nonce is not None:
            bucket = self._transfer_nonce_rate.get(verified_nonce)
            if bucket is None or bucket[0] != sec:
                self._transfer_nonce_rate[verified_nonce] = [sec, 1]
                if len(self._transfer_nonce_rate) > 512:
                    self._transfer_nonce_rate = {k: v for k, v in self._transfer_nonce_rate.items() if v[0] >= sec - 1}
                return True
            bucket[1] += 1
            return bucket[1] <= 16
        bucket = self._ip_rate.get(ip)
        if bucket is None or bucket[0] != sec:
            self._ip_rate[ip] = [sec, 1]
            if len(self._ip_rate) > 512:
                self._ip_rate = {k: v for k, v in self._ip_rate.items() if v[0] >= sec - 1}
            return True
        bucket[1] += 1
        return bucket[1] <= self.max_pps_per_ip

    def _evict_stale_unlocked(self, now: float, *, include_idle: bool = True) -> None:
        stale = [
            caddr
            for caddr, (_ps, _bp, ts) in self._sessions.items()
            if (caddr in self._draining and now >= self._draining[caddr])
            or (include_idle and (now - ts) > self.idle_timeout_sec)
        ]
        for caddr in stale:
            self._draining.pop(caddr, None)
            psock, _bp, _ts = self._sessions.pop(caddr)
            self._sock_to_client.pop(psock, None)
            try:
                self._proxy_port_to_client.pop(int(psock.getsockname()[1]), None)
            except OSError:
                pass
            try:
                psock.close()
            except OSError:
                pass

    def _evict_idle(self, now: float):
        if (now - self._last_gc) < 1.0:
            return
        self._last_gc = now
        with self._lock:
            self._evict_stale_unlocked(now, include_idle=True)

    @staticmethod
    def _parse_nonce(transfer_nonce) -> tuple[str, bytes]:
        if transfer_nonce is None:
            raw = secrets.token_bytes(8)
            return raw.hex(), raw
        if isinstance(transfer_nonce, (bytes, bytearray)) and len(transfer_nonce) == 8:
            raw = bytes(transfer_nonce)
            return raw.hex(), raw
        s = str(transfer_nonce).strip().lower()
        if len(s) == 16:
            try:
                raw = bytes.fromhex(s)
                if len(raw) == 8:
                    return s, raw
            except ValueError:
                pass
        raise ValueError('transfer_nonce must be an 8-byte raw value or 16-hex-char token')

    def _prune_reservations_unlocked(self, now: float) -> None:
        expired_nonces = [nb for nb, (_ip, _bp, exp) in self._nonce_routes.items() if now > exp]
        for nb in expired_nonces:
            self._nonce_routes.pop(nb, None)
        for ipk in list(self._reserved.keys()):
            kept = [item for item in self._reserved[ipk] if now <= item[1]]
            if kept:
                self._reserved[ipk] = kept
            else:
                self._reserved.pop(ipk, None)
        for ipk in list(self._active_ip_transfer.keys()):
            if now > self._active_ip_transfer[ipk][2]:
                self._active_ip_transfer.pop(ipk, None)
        for nh in [k for k, exp in self._claimed_nonces.items() if now > exp]:
            self._claimed_nonces.pop(nh, None)

    def _consume_transfer_record_unlocked(self, ip_key: str, nonce_bytes: bytes, now: float) -> None:
        self._nonce_routes.pop(nonce_bytes, None)
        queue_list = list(self._reserved.get(ip_key) or ())
        queue_list = [item for item in queue_list if item[2] != nonce_bytes and now <= item[1]]
        if queue_list:
            self._reserved[ip_key] = queue_list
        else:
            self._reserved.pop(ip_key, None)
        nhex = nonce_bytes.hex()
        act = self._active_ip_transfer.get(ip_key)
        if act is not None and act[0] == nhex:
            self._active_ip_transfer.pop(ip_key, None)
        self._claimed_nonces[nhex] = now + 60.0

    def is_ip_transfer_inflight(self, client_ip: str) -> bool:
        now = time.monotonic()
        ip_key = str(client_ip)
        with self._lock:
            self._prune_reservations_unlocked(now)
            return bool(self._active_ip_transfer.get(ip_key) or self._reserved.get(ip_key))

    def transfer_claimed(self, nonce: str) -> bool:
        now = time.monotonic()
        nh = str(nonce or '').strip().lower()
        with self._lock:
            self._prune_reservations_unlocked(now)
            return nh in self._claimed_nonces

    def reserve_transfer(
        self,
        client_ip: str,
        backend_port: int,
        ttl_sec: float = 12.0,
        old_client_addr=None,
        *,
        transfer_nonce=None,
    ) -> str:
        """Reserve target `backend_port` isolated by cryptographically random nonce + `client_ip`."""
        now = time.monotonic()
        ip_key = str(client_ip)
        bport = int(backend_port)
        exp = now + max(1.0, float(ttl_sec))
        nonce_hex, nonce_bytes = self._parse_nonce(transfer_nonce)
        with self._lock:
            self._prune_reservations_unlocked(now)
            if len(self._nonce_routes) >= self.max_reserved_total:
                oldest = min(self._nonce_routes.items(), key=lambda kv: kv[1][2])[0]
                old_ip = self._nonce_routes[oldest][0]
                self._consume_transfer_record_unlocked(old_ip, oldest, now)
            res_queue = list(self._reserved.get(ip_key, ()))
            while len(res_queue) >= self.max_reserved_per_ip:
                _bp, _e, dropped_nb = res_queue.pop(0)
                self._nonce_routes.pop(dropped_nb, None)
            res_queue.append((bport, exp, nonce_bytes))
            self._reserved[ip_key] = res_queue
            self._nonce_routes[nonce_bytes] = (ip_key, bport, exp)
            self._active_ip_transfer[ip_key] = (nonce_hex, bport, exp)
            if old_client_addr is not None:
                caddr = (str(old_client_addr[0]), int(old_client_addr[1]))
                if caddr in self._sessions:
                    # Keep the pre-redirect socket open briefly so NoticeKind::Redirect delivers cleanly;
                    # never touch other (ip, other_port) players sharing this IP/NAT.
                    self._draining[caddr] = now + 8.0
        return nonce_hex

    def cancel_transfer(
        self,
        client_ip: str,
        backend_port: int,
        old_client_addr=None,
        *,
        transfer_nonce=None,
    ):
        """Rollback a queued transfer reservation when source_daemon.redirect_guest fails."""
        now = time.monotonic()
        ip_key = str(client_ip)
        bport = int(backend_port)
        target_nb = None
        if transfer_nonce is not None:
            _, target_nb = self._parse_nonce(transfer_nonce)
        with self._lock:
            self._prune_reservations_unlocked(now)
            queue_list = list(self._reserved.get(ip_key, ()))
            popped_nb = None
            for idx, (bp, _exp, nb) in enumerate(queue_list):
                if target_nb is not None:
                    if nb == target_nb:
                        popped_nb = queue_list.pop(idx)[2]
                        break
                elif int(bp) == bport:
                    popped_nb = queue_list.pop(idx)[2]
                    break
            if queue_list:
                self._reserved[ip_key] = queue_list
            else:
                self._reserved.pop(ip_key, None)
            rem_nb = popped_nb or target_nb
            if rem_nb is not None:
                self._nonce_routes.pop(rem_nb, None)
                act = self._active_ip_transfer.get(ip_key)
                if act is not None and act[0] == rem_nb.hex():
                    self._active_ip_transfer.pop(ip_key, None)
            else:
                act = self._active_ip_transfer.get(ip_key)
                if act is not None and int(act[1]) == bport:
                    self._active_ip_transfer.pop(ip_key, None)
            if old_client_addr is not None:
                self._draining.pop((str(old_client_addr[0]), int(old_client_addr[1])), None)

    def _bind_new_session_unlocked(self, client_addr, bport: int, now: float) -> socket.socket | None:
        if len(self._sessions) >= self.max_sessions:
            self._evict_stale_unlocked(now, include_idle=False)
            if len(self._sessions) >= self.max_sessions:
                return None
        ip = str(client_addr[0])
        ip_active = sum(1 for c in self._sessions if str(c[0]) == ip and c not in self._draining)
        ip_total = sum(1 for c in self._sessions if str(c[0]) == ip)
        if ip_active >= self.max_sessions_per_ip or ip_total >= self.max_sessions_per_ip * 2:
            return None
        psock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        psock.bind(('127.0.0.1', 0))
        psock.setblocking(False)
        self._tune_udp_socket(psock)
        self._sessions[client_addr] = [psock, int(bport), now]
        self._sock_to_client[psock] = client_addr
        self._proxy_port_to_client[int(psock.getsockname()[1])] = client_addr
        return psock

    def _route_packet_for_client(self, client_addr, data: bytes = b'') -> tuple[socket.socket | None, bytes]:
        now = time.monotonic()
        with self._lock:
            self._prune_reservations_unlocked(now)
            ip = str(client_addr[0])
            if len(data) >= 12 and data[:4] == MUX_ROUTE_MAGIC:
                nonce_bytes = data[4:12]
                payload = data[12:]
                nrec = self._nonce_routes.get(nonce_bytes)
                if nrec is None or nrec[0] != ip or now > nrec[2]:
                    self.transfer_mismatches += 1
                    return None, b''
                bport = int(nrec[1])
                entry = self._sessions.get(client_addr)
                if entry is not None:
                    self._consume_transfer_record_unlocked(ip, nonce_bytes, now)
                    entry[1] = bport
                    entry[2] = now
                    self.transfer_matches += 1
                    return entry[0], payload
                psock = self._bind_new_session_unlocked(client_addr, bport, now)
                if psock is None:
                    return None, b''
                self._consume_transfer_record_unlocked(ip, nonce_bytes, now)
                self.transfer_matches += 1
                return psock, payload

            entry = self._sessions.get(client_addr)
            if entry is not None:
                entry[2] = now
                return entry[0], data

            bport = self.default_backend_port
            matched_nonce = None
            res_queue = self._reserved.get(ip) or []
            while res_queue:
                res_port, exp, nb = res_queue.pop(0)
                if now <= exp:
                    bport = int(res_port)
                    matched_nonce = nb
                    break
            if res_queue:
                self._reserved[ip] = res_queue
            else:
                self._reserved.pop(ip, None)

            psock = self._bind_new_session_unlocked(client_addr, bport, now)
            if psock is None:
                if matched_nonce is not None:
                    # Restore reservation if session table rejected creation
                    self._reserved.setdefault(ip, []).insert(0, (bport, now + 4.0, matched_nonce))
                return None, b''
            if matched_nonce is not None:
                self._consume_transfer_record_unlocked(ip, matched_nonce, now)
                self.transfer_matches += 1
            return psock, data

    def _route_for_client(self, client_addr, data: bytes = b'') -> socket.socket | None:
        psock, _payload = self._route_packet_for_client(client_addr, data)
        return psock

    def _loop(self):
        while not self._stop_event.is_set():
            now = time.monotonic()
            self._evict_idle(now)
            with self._lock:
                socks = [self._front_sock] + list(self._sock_to_client.keys())
            try:
                readable, _, _ = select.select(socks, [], [], 0.05)
            except (OSError, ValueError):
                continue
            now = time.monotonic()
            for r in readable:
                if r is self._front_sock:
                    for _ in range(32):
                        try:
                            data, caddr = self._front_sock.recvfrom(4096)
                        except (BlockingIOError, OSError):
                            break
                        if not self._allow_packet(caddr, len(data), now, data=data):
                            self.packets_dropped += 1
                            continue
                        psock, fwd_data = self._route_packet_for_client(caddr, data)
                        if psock is None:
                            self.packets_dropped += 1
                            continue
                        with self._lock:
                            bport = (self._sessions.get(caddr) or [None, self.default_backend_port, 0.0])[1]
                        if fwd_data:
                            try:
                                psock.sendto(fwd_data, ('127.0.0.1', int(bport)))
                                self.packets_forwarded += 1
                            except OSError:
                                pass
                else:
                    for _ in range(32):
                        try:
                            data, _ = r.recvfrom(4096)
                        except (BlockingIOError, OSError):
                            break
                        if len(data) < 2 or len(data) > 2048:
                            self.packets_dropped += 1
                            continue
                        with self._lock:
                            caddr = self._sock_to_client.get(r)
                            if caddr and caddr in self._sessions:
                                self._sessions[caddr][2] = now
                        if caddr:
                            try:
                                self._front_sock.sendto(data, caddr)
                                self.packets_forwarded += 1
                            except OSError:
                                pass

    def stop(self):
        self._stop_event.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)
        with self._lock:
            for psock, _bport, _ts in self._sessions.values():
                try:
                    psock.close()
                except OSError:
                    pass
            self._sessions.clear()
            self._sock_to_client.clear()
            self._proxy_port_to_client.clear()
        try:
            self._front_sock.close()
        except OSError:
            pass


def build_dedicated_args(exe_path, game_dir, cfg: sbx_srv.SandboxServerConfig, control_port: int, *,
                         k1_dir=None, k2_dir=None, load_telemetry_path=None):
    """CLI arguments for a dedicated headless shard (--coop-enemy-scaling 0 for D20 solo balance)."""
    mod_name = _module_for_zone(cfg.zone_id)
    mode = sandbox_mod.normalize_galaxy_mode(getattr(cfg, 'galaxy_mode', 'k1'))
    zspec = sandbox_mod.ZONE_BY_ID.get(str(cfg.zone_id or '').strip().lower())
    shard_game = zspec.game_id if zspec is not None else 'k1'
    has_k2_overlay = (mode == 'combined')
    hud_profile = 'k2' if (mode in ('k2', 'combined') or shard_game == 'k2') else 'k1'
    args = [
        str(exe_path),
        '--game', str(game_dir),
        '--hud', hud_profile,
        '--dedicated',
        '--host', str(cfg.port),
        '--coop-max-players', str(cfg.max_players),
        '--coop-no-pause',
        '--coop-no-story',
        '--coop-host-only-scenes',
        '--coop-enemy-scaling', str(round(float(getattr(cfg, 'enemy_scaling_per_player', 0.0)), 2)),
        '--dedicated-save-slot', str(cfg.save_slot),
        '--dedicated-autosave', '300',
        '--dedicated-start-module', str(mod_name),
        '--dedicated-stdin', '0',
        '--control-port', str(control_port),
        '--run-unfocused', '1',
        '--logsev', '3',
    ]
    if shard_game == 'k1' and k2_dir and has_k2_overlay:
        args += ['--k2game', str(k2_dir), '--k2merge', '1', '--coop-require-k2']
    elif shard_game == 'k2':
        if k1_dir and ((mode == 'combined') or (Path(k1_dir) / 'chitin.key').is_file()):
            args += ['--k1game', str(k1_dir)]
        args += ['--coop-require-k2']
    if cfg.password:
        args += ['--coop-password', cfg.password]
    if load_telemetry_path:
        args += ['--load-telemetry', str(load_telemetry_path)]
    return args


def build_shard_launch_plan(
    cmd: list[str],
    runtime_dir: Path,
    base_env: dict[str, str],
    *,
    os_name: str | None = None,
    which_fn=shutil.which,
) -> tuple[list[str], dict[str, str]]:
    """Build cross-platform command and env for a dedicated shard.

    True Null-RHI shards (`--dedicated` / `--nullrhi`) run natively on headless POSIX
    hosts without `xvfb-run` or Mesa llvmpipe (`KOTOR_LEGACY_XVFB=1` restores Xvfb wrapping).
    Non-Null-RHI `--headless` visual screenshot shards keep Xvfb + Mesa software GL.
    """
    launch_cmd = [str(part) for part in cmd]
    env = dict(base_env)
    target_os = os.name if os_name is None else str(os_name).strip().lower()
    if target_os in ('nt', 'win32', 'windows'):
        return launch_cmd, env
    rt_str = str(Path(runtime_dir))
    existing_ld = env.get('LD_LIBRARY_PATH', '').strip()
    env['LD_LIBRARY_PATH'] = f'{rt_str}:{existing_ld}' if existing_ld else rt_str
    is_nullrhi = any(part in ('--dedicated', '--nullrhi') for part in launch_cmd) and env.get('KOTOR_LEGACY_XVFB') != '1'
    if is_nullrhi:
        env.setdefault('ALSOFT_DRIVERS', 'null')
        return launch_cmd, env
    has_display = bool(env.get('DISPLAY', '').strip())
    if (not has_display or env.get('KOTOR_FORCE_SOFTWARE_GL') == '1') and env.get('KOTOR_NO_SOFTWARE_GL') != '1':
        env.setdefault('LIBGL_ALWAYS_SOFTWARE', '1')
        env.setdefault('MESA_GL_VERSION_OVERRIDE', '4.0')
        env.setdefault('MESA_GLSL_VERSION_OVERRIDE', '400')
    if not has_display and which_fn and which_fn('xvfb-run'):
        launch_cmd = ['xvfb-run', '-a', '-s', '-screen 0 1280x720x24 +extension GLX'] + launch_cmd
    return launch_cmd, env


def wait_for_dedicated_world(
    host: eng_mod.Channel,
    zone_id: str,
    timeout: float = 90.0,
    *,
    telemetry_path=None,
    proc=None,
):
    """Advance through initial dedicated load cleanly until dedicated host runs `zone_id`."""
    target = _module_for_zone(zone_id)
    deadline = time.monotonic() + timeout
    stable = 0
    last_tick = -1
    autoskip_active = False

    def _ensure_autoskip():
        nonlocal autoskip_active
        if not autoskip_active:
            host.cmd('autoskipenable 1')
            host.cmd('autoskipentries ' + ' '.join(['1'] * 256))
            host.cmd('autoskipreplies ' + ' '.join(['1'] * 64))
            autoskip_active = True

    while time.monotonic() < deadline:
        if telemetry_path is not None:
            t_snap = read_load_telemetry(telemetry_path)
            if t_snap.get('fatal'):
                raise RuntimeError(
                    f"Dedicated shard ({zone_id}) failed in stage '{t_snap.get('stage') or 'load'}': "
                    f"{t_snap.get('fatal_detail') or 'fatal load error'}"
                )
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f'Dedicated shard ({zone_id}) exited during load with code {proc.returncode}')
        try:
            dstat = host.state('dedicated status')
        except RuntimeError:
            dstat = {}
        if dstat.get('state') == 'failed':
            raise RuntimeError(
                f"Dedicated shard ({zone_id}) entered failed state: {dstat.get('error') or 'unknown error'}"
            )
        state = host.state('dumpstate')
        mod = str(state.get('module') or '').strip().lower()
        conv = state.get('conversation')
        if state.get('movie') or conv or (mod and mod != target):
            _ensure_autoskip()
        if state.get('movie'):
            host.cmd('skipmovie')
        if conv:
            if mod == target:
                try:
                    host.cmd('coopsandbox abort_dialog')
                except RuntimeError:
                    pass
            if conv.get('entryEnded') and conv.get('replies'):
                try:
                    host.cmd('pickreply 0')
                except RuntimeError:
                    pass
        if state.get('paused'):
            host.cmd('key Space')
        mod = str(state.get('module') or '').strip().lower()
        ok = (
            dstat.get('state') == 'running'
            and mod == target
            and state.get('screen') == 'in_game'
            and not state.get('movie')
            and not state.get('conversation')
            and not state.get('paused')
        )
        tick = int(state.get('tick') or 0)
        stable = stable + 1 if ok and tick > last_tick else 0
        last_tick = tick
        if stable >= 2:
            if autoskip_active:
                host.cmd('autoskipenable 0')
            return state
        time.sleep(0.10)
    if autoskip_active:
        try:
            host.cmd('autoskipenable 0')
        except Exception:
            pass
    raise TimeoutError(f'Dedicated server did not reach module {zone_id} within {timeout}s')


class SandboxClusterCoordinator:
    """Manages Gateway + demand-paged per-planet dedicated server shards (up to 16 players)."""

    def __init__(
        self,
        root,
        state_dir,
        config: sbx_srv.SandboxServerConfig,
        *,
        shard_spawner=None,
        seed=42,
        ai_router=None,
        loopback_only: bool = True,
        isolated_runtime: bool = False,
        game_dir: Path | None = None,
        k2_game_dir: Path | None = None,
        async_shard_boot: bool | None = None,
        keep_store_open: bool | None = None,
        launcher_guard: int | None = None,
    ):
        self.root = Path(root)
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.game_dir = Path(game_dir) if game_dir is not None else (self.root / 'test-install')
        self.k2_game_dir = Path(k2_game_dir) if k2_game_dir is not None else Path(games_mod.copied_game_dir(self.root, 'k2')[0])
        self.config = config.clean()
        self.gateway_zone = self.config.zone_id
        self.seed = seed
        self.ai_router = ai_router if ai_router is not None else sbx_srv.SandboxAiRouter(self.root, self.config)
        self.loopback_only = bool(loopback_only)
        self.isolated_runtime = bool(isolated_runtime)
        self.launcher_guard = launcher_guard
        self.shard_spawner = shard_spawner
        self.async_shard_boot = (shard_spawner is None) if async_shard_boot is None else bool(async_shard_boot)
        self._keep_store_open_pref = keep_store_open
        keep_open = bool(keep_store_open) if keep_store_open is not None else False
        self.players_lock = threading.RLock()
        self.cluster_store = store_mod.ClusterStore(
            self.state_dir,
            lock=self.players_lock,
            keep_open=keep_open,
        )
        self.conquest_mgr = conquest_mod.ConquestManager(
            self.state_dir,
            galaxy_mode=self.config.galaxy_mode,
            lock=self.players_lock,
            cluster_store=self.cluster_store,
        )
        self.npc_cards = ailive_cards_mod.NpcCardStore(self.state_dir, lock=self.players_lock)
        self.caravan_sim = None
        self.council_mgr = ailive_councils_mod.CouncilManager(
            self.state_dir,
            conquest_mgr=self.conquest_mgr,
            config=self.config,
            ai_router=self.ai_router,
            lock=self.players_lock,
            caravan_sim=None,
        )
        self.shards = {}  # zone_id -> shard dict
        self._boot_lock = threading.RLock()
        self._boot_executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=3,
            thread_name_prefix='shard_boot',
        )
        self._step_executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=8,
            thread_name_prefix='shard_step',
        )
        self._transit = transit.Transit(self._boot_lock)
        self._booting_shards = self._transit.booting
        self._pending_transfers = self._transit.pending
        self._expected_shard_for_player = self._transit.arrivals
        self._expected_shard_expiry = self._transit.expires
        self._pending_gateway_vault_sync = set()
        self._gateway_known_players = set()
        self._preserve_stored_vault_sessions = set()
        self._closing = False
        self._incomplete_roster = False
        self._shutdown = held_recovery.Shutdown()
        self.last_step_ms = 0.0
        self.max_step_ms = 0.0
        self.cluster_events = []
        self._last_status_write = 0.0
        self._udp_mux = None
        self._chat_seen_seqs = collections.OrderedDict()
        self.started_at = time.time()
        self.recent_errors = []
        self.rcon_history = []
        self._shard_tick_state = {}
        self._shard_cached_npcs = {}
        self._rcon_queue = queue.Queue(maxsize=64)
        self._wake_event = threading.Event()
        self._rcon_server = None
        self._rcon_thread = None
        self._rcon_token = ''
        self._rcon_port = 0
        self.updater = updater_mod.GitHubUpdateManager(
            self.root,
            github_repo=self.config.github_repo,
            branch=self.config.github_branch,
            remote_url=self.config.github_remote_url,
        )
        self._last_update_check = time.monotonic()
        self.last_update_check = None
        self.update_restarts = 0
        self.directory_publisher = dir_mod.DirectoryPublisher(
            lambda: self.config,
            status_getter=self._directory_status_snapshot,
        )
        if getattr(self.config, 'society_sim_enabled', False):
            try:
                self.caravan_sim = sim_mod.CaravanLogisticsAdapter(
                    self.root,
                    self.state_dir,
                    config=self.config,
                )
            except Exception as err:
                self._record_error('cluster', 'caravan_sim', err)
                self.caravan_sim = None
            self.council_mgr.caravan_sim = self.caravan_sim

    def _allocate_shard_port(self) -> int:
        """Pick a contiguous UDP port from `[port + 1, port + shard_port_span - 1]` for firewall predictability."""
        with self._boot_lock:
            used = {int(s['port']) for s in self.shards.values()}
            used.update(int(b['port']) for b in self._booting_shards.values())
            span = max(2, int(getattr(self.config, 'shard_port_span', 16)))
            bind_host = '127.0.0.1' if self.loopback_only else '0.0.0.0'
            for cand in range(self.config.port + 1, self.config.port + span):
                if self.loopback_only and cand == 27015:
                    continue
                if cand in used:
                    continue
                probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    probe.bind((bind_host, cand))
                    return cand
                except OSError:
                    continue
                finally:
                    probe.close()
            cand = eng_mod.available_port(socket.SOCK_DGRAM)
            while cand == 27015 or cand in used:
                cand = eng_mod.available_port(socket.SOCK_DGRAM)
            return cand

    @staticmethod
    def _read_shard_log_tails(shard_dir: Path, runtime_dir: Path, max_lines: int = 12) -> str:
        sections = []
        for label, path in (
            ('dedicated-engine.log', Path(shard_dir) / 'dedicated-engine.log'),
            ('engine.log', Path(runtime_dir) / 'engine.log'),
        ):
            if not path.is_file():
                continue
            try:
                lines = [ln.strip() for ln in path.read_text(encoding='utf-8', errors='replace').splitlines() if ln.strip()]
            except OSError:
                continue
            if lines:
                sections.append(f'[{label} tail]\n' + '\n'.join(lines[-max_lines:]))
        return '\n'.join(sections)

    def _log_event(self, text: str):
        clean = ' '.join(str(text or '').split())[:180]
        if clean:
            with self._boot_lock:
                self.cluster_events.append(clean)
                self.cluster_events = self.cluster_events[-30:]

    def _default_spawn_shard(self, shard_cfg: sbx_srv.SandboxServerConfig, shard_dir: Path):
        eset = eng_mod.engine_set(self.root)
        prior_slot = world_slots.existing_slot(shard_dir)
        if prior_slot is not None and prior_slot != shard_cfg.save_slot:
            raise ValueError('World slot changed during server startup.')
        runtime_dir = shard_dir / 'host'
        if self.isolated_runtime:
            eng_mod.copy_runtime(eset['host'], runtime_dir)
        else:
            runtime_dir.mkdir(parents=True, exist_ok=True)
            for f in eset['host'].iterdir():
                dst = runtime_dir / f.name
                if f.is_file() and (
                    not dst.exists()
                    or dst.stat().st_size != f.stat().st_size
                    or int(dst.stat().st_mtime) != int(f.stat().st_mtime)
                ):
                    shutil.copy2(f, dst)
        exe_path = runtime_dir / str(eset.get('binary_name') or eng_mod.engine_binary_name())
        if os.name != 'nt' and exe_path.is_file():
            try:
                os.chmod(exe_path, exe_path.stat().st_mode | 0o111)
            except OSError:
                pass
        eng_mod.verify_engine(exe_path, eset['sha256'])
        mode = sandbox_mod.normalize_galaxy_mode(getattr(shard_cfg, 'galaxy_mode', 'k1'))
        zspec = sandbox_mod.ZONE_BY_ID.get(str(shard_cfg.zone_id or '').strip().lower())
        shard_game = zspec.game_id if zspec is not None else 'k1'
        k1_key = games_mod.find_child_ci(self.game_dir, 'chitin.key')
        k2_key = games_mod.find_child_ci(self.k2_game_dir, 'chitin.key')
        if mode == 'combined':
            if not (k1_key and k1_key.is_file()):
                raise RuntimeError('KotOR I data missing in test-install for Combined Galaxy mode.')
            if not (k2_key and k2_key.is_file()):
                raise RuntimeError('KotOR II data missing in games/k2 for Combined Galaxy mode.')
        elif mode == 'k2':
            if not (k2_key and k2_key.is_file()):
                raise RuntimeError('KotOR II data missing in games/k2.')
        elif not (k1_key and k1_key.is_file()):
            raise RuntimeError('Isolated game data missing in test-install.')
        game_dir = self.k2_game_dir if shard_game == 'k2' else self.game_dir

        control_port = eng_mod.available_port(socket.SOCK_STREAM)
        telemetry_path = self.state_dir / f"load-telemetry-{str(shard_cfg.zone_id).replace('#', '_')}.ndjson"
        telemetry_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            telemetry_path.unlink(missing_ok=True)
        except OSError:
            pass
        cmd = build_dedicated_args(
            exe_path,
            game_dir,
            shard_cfg,
            control_port,
            k1_dir=self.game_dir,
            k2_dir=self.k2_game_dir,
            load_telemetry_path=telemetry_path,
        )
        # In single_port_mux mode, bind all backend shards strictly to 127.0.0.1 so only the mux UDP port is exposed.
        bind_loopback = bool(self.loopback_only or getattr(self.config, 'single_port_mux', False))
        env = dict(os.environ, REONE_COOP_LOOPBACK='1' if bind_loopback else '0')
        env.setdefault('ALSOFT_DRIVERS', 'null')
        env.setdefault('REONE_DEDICATED_NO_AUDIO', '1')
        cmd, env = build_shard_launch_plan(cmd, runtime_dir, env)
        out_log = (shard_dir / 'dedicated-engine.log').open('ab')
        proc = subprocess.Popen(
            cmd,
            cwd=str(runtime_dir),
            stdout=out_log,
            **({"stdin": self.launcher_guard} if self.launcher_guard is not None else {}),
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        try:
            boot_timeout = float(os.environ.get('KOTOR_SHARD_BOOT_TIMEOUT') or 150.0)
        except ValueError:
            boot_timeout = 150.0
        boot_timeout = max(0.3, boot_timeout)
        host = None
        deadline = time.monotonic() + boot_timeout
        while time.monotonic() < deadline:
            t_snap = read_load_telemetry(telemetry_path)
            if t_snap.get('fatal'):
                try:
                    proc.terminate()
                    proc.wait(timeout=3.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                out_log.flush()
                out_log.close()
                msg = (
                    f"Dedicated shard ({shard_cfg.zone_id}) failed during '{t_snap.get('stage') or 'boot'}': "
                    f"{t_snap.get('fatal_detail') or 'fatal load error'}"
                )
                self._record_error(shard_cfg.zone_id, 'spawn_shard', msg)
                raise RuntimeError(msg)
            if proc.poll() is not None:
                out_log.flush()
                out_log.close()
                tail = self._read_shard_log_tails(shard_dir, runtime_dir)
                msg = f'Dedicated shard ({shard_cfg.zone_id}) exited early with code {proc.returncode}'
                if tail:
                    msg += f'\n{tail}'
                self._record_error(shard_cfg.zone_id, 'spawn_shard', msg)
                raise RuntimeError(msg)
            try:
                host = eng_mod.Channel(control_port)
                break
            except OSError:
                time.sleep(0.25)
        if host is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except Exception:
                pass
            out_log.flush()
            out_log.close()
            tail = self._read_shard_log_tails(shard_dir, runtime_dir)
            msg = f'Dedicated shard ({shard_cfg.zone_id}) control port did not open within {boot_timeout:.0f}s.'
            if tail:
                msg += f'\n{tail}'
            self._record_error(shard_cfg.zone_id, 'spawn_shard', msg)
            raise TimeoutError(msg)
        try:
            wait_for_dedicated_world(host, shard_cfg.zone_id, telemetry_path=telemetry_path, proc=proc)
            if prior_slot is not None:
                world_slots.check_resumed(host.state('dedicated status'), prior_slot)
        except Exception as err:
            tail = self._read_shard_log_tails(shard_dir, runtime_dir)
            detail = f'{err}\n{tail}' if tail else str(err)
            self._close_shard(
                dict(host=host, proc=proc, log_handle=out_log),
                # A normal shutdown saves. Never let a failed restore replace the old world.
                shutdown_sent=prior_slot is not None,
            )
            self._record_error(shard_cfg.zone_id, 'world_boot', detail)
            raise RuntimeError(detail) from err
        return dict(
            proc=proc,
            host=host,
            log_handle=out_log,
            runtime_dir=runtime_dir,
            control_port=control_port,
            telemetry_path=telemetry_path,
        )

    def _build_shard_plan(self, zone_id: str) -> dict:
        with self._boot_lock:
            base_zid, inst_idx = parse_shard_key(zone_id or self.gateway_zone)
            zid = format_shard_key(base_zid, inst_idx)
            is_gateway = (
                base_zid == self.gateway_zone
                and inst_idx == 1
                and zid not in self.shards
                and len(self.shards) == 0
                and zid not in self._booting_shards
            )
            single_mux = bool(getattr(self.config, 'single_port_mux', False))
            port = self.config.port if is_gateway and not single_mux else self._allocate_shard_port()
            shard_dir = self.state_dir / f"shard_{zid.replace('#', '_')}"
            save_slot = world_slots.choose_slot(shard_dir, self.config.save_slot, gateway=is_gateway)

            cfg_dict = asdict(self.config)
            cfg_dict.update(zone_id=base_zid, port=port, save_slot=save_slot)
            shard_cfg = sbx_srv.SandboxServerConfig(**cfg_dict).clean()
            shard_dir.mkdir(parents=True, exist_ok=True)
            return dict(
                shard_key=zid,
                zone_id=base_zid,
                instance_num=inst_idx,
                seed_offset=len(self.shards) + len(self._booting_shards),
                is_gateway=is_gateway,
                shard_cfg=shard_cfg,
                shard_dir=shard_dir,
                port=shard_cfg.port,
                save_slot=save_slot,
            )

    def _note_gateway_players(self, names) -> None:
        folded = {admission.folded(n) for n in (names or ()) if str(n or '').strip()}
        if not folded:
            return
        with self._boot_lock:
            self._gateway_known_players.update(folded)

    def _request_sync_to_gateway(self, names) -> None:
        self._note_gateway_players(names)
        self._queue_gateway_vault_sync(names)

    def _on_off_gateway_vault_persisted(self, names) -> None:
        with self._boot_lock:
            known = set(self._gateway_known_players)
        relevant = [
            str(n).strip() for n in (names or ())
            if str(n or '').strip() and admission.folded(n) in known
        ]
        if relevant:
            self._queue_gateway_vault_sync(relevant)

    def _queue_gateway_vault_sync(self, names) -> None:
        cleaned = [str(n).strip() for n in (names or ()) if str(n or '').strip()]
        if not cleaned:
            return
        with self._boot_lock:
            self._pending_gateway_vault_sync.update(cleaned)

    def _sync_gateway_vaults(self, *, gw_clients=None) -> None:
        with self._boot_lock:
            if (
                self._closing
                or self._incomplete_roster
                or self._transit.paused
                or not self._pending_gateway_vault_sync
            ):
                return
            gw = self.shards.get(self.gateway_zone)
            if not gw or gw.get('restart_uncertain'):
                return
            names = sorted(self._pending_gateway_vault_sync)
            self._pending_gateway_vault_sync.clear()
        gw_daemon = gw['daemon']
        if gw_clients is None:
            try:
                gw_clients = admission.checked_roster(gw['host'].state('netstatus'))['clients']
            except Exception:
                self._queue_gateway_vault_sync(names)
                return
        else:
            gw_clients = list(gw_clients)
        try:
            with self.cluster_store.transaction() as conn:
                owners = vaults.unique_owners(vaults.stored_owners(conn))
        except Exception:
            self._queue_gateway_vault_sync(names)
            return
        live_gw_clients = {
            admission.folded(admission.character(c)) for c in gw_clients
        } | {
            admission.folded(c.get('name') or admission.character(c)) for c in gw_clients
        }
        loading_gw_clients = {
            admission.folded(c.get('name') or admission.character(c))
            for c in gw_clients
            if not (c.get('guest') or {}).get('id')
        }
        active_gw_names = {
            admission.folded(n) for n in getattr(gw_daemon, '_active_guest_names', set())
        }
        pending_resume_gw = {
            admission.folded(n)
            for n in (
                set(getattr(gw_daemon, '_pending_resume_onboarding', {}) or ())
                | set(getattr(gw_daemon, '_deferred_resume_players', set()) or ())
                | set(getattr(gw_daemon, '_paused_resume_players', set()) or ())
                | set(getattr(gw_daemon, '_stale_gateway_vault_sessions', {}) or ())
                | set(getattr(gw_daemon, '_stale_gateway_vault_blocked', {}) or ())
            )
        }
        requeue = []
        for name in names:
            if name not in owners:
                continue
            key, _tok = owners[name]
            with self._boot_lock:
                busy = self._transit.has_pending_name(name, key)
            fn = admission.folded(name)
            fk = admission.folded(key)
            if fn in live_gw_clients or fk in live_gw_clients:
                if (
                    fn in pending_resume_gw
                    or busy
                    or fn in loading_gw_clients
                    or fk in loading_gw_clients
                    or admission.held(gw_daemon, name)
                    or name in getattr(gw_daemon, '_weekly_refresh_required', ())
                ):
                    requeue.append(name)
                continue
            if fn in active_gw_names or busy:
                requeue.append(name)
                continue
            if (
                admission.held(gw_daemon, name)
                or name in getattr(gw_daemon, '_weekly_refresh_required', ())
            ):
                requeue.append(name)
                continue
            try:
                ok = bool(gw_daemon.import_player_vault(name, require_ack=True))
            except Exception:
                ok = False
            if not ok:
                requeue.append(name)
        if requeue:
            self._queue_gateway_vault_sync(requeue)

    def _is_inbound_transit_arrival(self, shard_key: str, gname: str) -> bool:
        key = str(gname or '').strip().lower()
        if not key:
            return False
        with self._boot_lock:
            return self._transit.arrivals.get(key) == shard_key

    def _has_outbound_transit(self, source_daemon, guest_entry) -> bool:
        if guest_entry is None:
            return False
        with self._boot_lock:
            return self._transit.queued_destination(source_daemon, guest_entry) is not None

    def _has_overlapping_transit(self, guest_entry) -> bool:
        if guest_entry is None:
            return False
        with self._boot_lock:
            return self._transit.has_pending_identity(guest_entry)

    def _spawn_and_init_shard(self, plan: dict) -> dict:
        if self._closing:
            raise RuntimeError(f"Cluster shutting down before shard {plan['shard_key']} booted.")
        shard_cfg = plan['shard_cfg']
        shard_dir = plan['shard_dir']
        zid = plan['shard_key']
        base_zid = plan['zone_id']
        spawner = self.shard_spawner or self._default_spawn_shard
        spawned = spawner(shard_cfg, shard_dir)
        if self._closing:
            self._close_shard(spawned, shutdown_sent=False)
            raise RuntimeError(f"Cluster shutting down during shard {zid} spawn.")
        host = spawned['host']
        daemon = None
        try:
            zspec = sandbox_mod.ZONE_BY_ID.get(base_zid)
            shard_game_dir = self.k2_game_dir if (zspec is not None and zspec.game_id == 'k2') else self.game_dir
            daemon = sbx_srv.SandboxServerDaemon(
                self.root,
                host,
                self.state_dir,
                shard_cfg,
                ai_router=self.ai_router,
                seed=self.seed + plan['seed_offset'],
                transfer_callback=self.request_player_transfer,
                broadcast_callback=self.broadcast_world_event,
                shared_players_lock=self.players_lock,
                game_dir=shard_game_dir,
                k1_game_dir=self.game_dir,
                k2_game_dir=self.k2_game_dir,
                conquest_mgr=self.conquest_mgr,
                cluster_store=self.cluster_store,
                npc_cards=self.npc_cards,
                council_mgr=self.council_mgr,
                caravan_sim=getattr(self, 'caravan_sim', None),
            )
            daemon.shard_key = zid
            daemon.is_gateway = (base_zid == self.gateway_zone and plan['instance_num'] == 1)
            daemon._is_inbound_transit = lambda gname, sk=zid: self._is_inbound_transit_arrival(sk, gname)
            daemon._has_outbound_transit = lambda entry, d=daemon: self._has_outbound_transit(d, entry)
            daemon._has_overlapping_transit = self._has_overlapping_transit
            daemon._on_vault_persisted = (
                self._note_gateway_players if daemon.is_gateway else self._on_off_gateway_vault_persisted
            )
            daemon._request_gateway_vault_sync = self._request_sync_to_gateway
            daemon.travel_preflight = self._travel_preflight
            daemon.report_item_error = lambda problem: self._record_error(zid, 'loot.grant', problem)
            daemon.report_reward_error = lambda problem: self._record_error(zid, 'reward.grant', problem)
            # Only the direct child handle can establish an exit during a trade.
            child = spawned.get('proc')
            if (self.shard_spawner is None and isinstance(child, subprocess.Popen)
                    and Path(child.args[0]).resolve().parent == spawned['runtime_dir'].resolve()):
                daemon.market_process = child
                daemon.market_gateway = zid == self.gateway_zone and not self.shards
            boot = daemon.initialize_world()
        except Exception:
            self._close_shard(dict(spawned, daemon=daemon), shutdown_sent=False)
            raise
        if self._closing:
            self._close_shard(dict(spawned, daemon=daemon), shutdown_sent=False)
            raise RuntimeError(f"Cluster shutting down during shard {zid} world init.")
        now = time.monotonic()
        return dict(
            shard_key=zid,
            zone_id=base_zid,
            instance_num=plan['instance_num'],
            port=shard_cfg.port,
            save_slot=plan['save_slot'],
            is_gateway=(base_zid == self.gateway_zone and plan['instance_num'] == 1),
            shard_dir=shard_dir,
            daemon=daemon,
            host=host,
            proc=spawned.get('proc'),
            log_handle=spawned.get('log_handle'),
            boot=boot,
            booted_at=now,
            last_occupied_at=now,
            last_clients=[],
        )

    def _register_ready_shard(self, rec: dict) -> dict:
        zid = rec['shard_key']
        single_mux = bool(getattr(self.config, 'single_port_mux', False))
        with self._boot_lock:
            existing = self.shards.get(zid)
            if existing is not None:
                if rec is not existing:
                    self._close_shard(rec, shutdown_sent=False)
                return existing
            if rec.get('is_gateway') and single_mux and self._udp_mux is None:
                bind_host = '127.0.0.1' if self.loopback_only else '0.0.0.0'
                mux_cap = max(64, int(getattr(self.config, 'max_galaxy_players', 64) or 64) + 16)
                self._udp_mux = ClusterUdpMux(bind_host, self.config.port, int(rec['port']), max_sessions=mux_cap)
            self.shards[zid] = rec
        self._log_event(
            f"[CLUSTER] Shard {zid} online on UDP {rec['port']} "
            f"(max {self.config.max_players}/zone, {getattr(self.config, 'max_galaxy_players', 64)} galaxy)."
        )
        return rec

    def ensure_shard(self, zone_id: str):
        base_zid, inst_idx = parse_shard_key(zone_id or self.gateway_zone)
        zid = format_shard_key(base_zid, inst_idx)
        with self._boot_lock:
            if self._closing or self._transit.restart_owner not in (None, threading.get_ident()):
                raise RuntimeError('Cluster unavailable during shutdown or restart')
            if zid in self.shards:
                if self.shards[zid].get('restart_uncertain'):
                    raise RuntimeError('Area shutdown unresolved')
                return self.shards[zid]
            ticket = self._booting_shards.get(zid)
            starter = ticket is None
            if starter:
                plan = self._build_shard_plan(zid)
                ticket = self._transit.begin(plan)
        if starter:
            try:
                ticket['future'].set_result(self._spawn_and_init_shard(plan))
            except BaseException as exc:
                ticket['future'].set_exception(exc)
        return self._finish_boot(zid, ticket)

    def _finish_boot(self, key, ticket):
        return self._transit.complete(key, ticket, self.shards, self._register_ready_shard,
                                      self._close_shard, self._report_failed_boot)

    def _report_failed_boot(self, key, ticket, exc):
        self._record_error(key, 'async_boot', type(exc).__name__)
        for source, entry, name in ticket['waiters']:
            try:
                if self._live_source(source) and transit.connected(source, entry):
                    source._say_to_player(name, entry, f'[TRANSIT] Hyperspace jump to {key} aborted cleanly.')
            except Exception as notice:
                self._record_error(key, 'handoff_notice', type(notice).__name__)

    def _live_source(self, source):
        with self._boot_lock:
            return not self._closing and any(
                sh.get('daemon') is source and not sh.get('restart_uncertain') for sh in self.shards.values()
            )

    def broadcast_world_event(self, message: str):
        clean = str(message or '').strip()
        if not clean:
            return
        with self._boot_lock:
            items = list(self.shards.items())
        for zid, shard in items:
            try:
                shard['daemon']._say(f'[WORLD EVENT] {clean}')
            except Exception as err:
                self._record_error(zid, 'world_event', err)
        self._log_event(f'[WORLD EVENT] {clean}')

    def boot_gateway(self):
        if self.shard_spawner is None and self._keep_store_open_pref is not False:
            self.cluster_store.set_keep_open(True)
        if self.shard_spawner is None:
            gal_ok, gal_reason, _ = games_mod.validate_galaxy_installs(self.root, self.config.galaxy_mode)
            if not gal_ok:
                raise RuntimeError(gal_reason or 'Required game files are not installed.')
        return self.ensure_shard(self.gateway_zone)

    def _select_destination_shard_key(self, source_daemon: sbx_srv.SandboxServerDaemon, gname: str, base_zid: str, dest_spec) -> tuple[str | None, str]:
        teammates = capacity.raid_members(source_daemon, gname, dest_spec)
        with self._boot_lock:
            return self._choose_destination(base_zid, dest_spec, teammates)

    def _choose_destination(self, base_zid, spec, teammates):
        return capacity.choose(self._transit, self.shards, base_zid, spec.label, teammates,
                               self.config.max_players, self.config.shard_port_span,
                               parse_shard_key, format_shard_key)

    def _require_seat(self, key, dest, entry):
        name = entry['guest']['name'].lower()
        clients = destination_roster(dest['daemon'], entry)
        with self._boot_lock:
            if (self.shards.get(key) is not dest or dest.get('restart_uncertain')
                    or not self._transit.owns(entry, key) or self._transit.paused
                    or capacity.seats_used(self._transit, key, clients, departing=name) >= self.config.max_players):
                raise HandoffRefused('Destination no longer has a free seat')
        return clients

    def _can_depart(self, source, entry, *, dispatch=None):
        name, _ = transit.identity(entry)
        return (not self._incomplete_roster and not admission.held(source, name)
                and not self._transit.paused and self._live_source(source)
                and self._transit.available(source, entry, self.shards, dispatch=dispatch))

    def _travel_preflight(self, source, entry):
        # Avoid profile refreshes for a known conflict. Recheck when reserving the seat.
        with self._boot_lock:
            self._transit.expire(time.monotonic())
            return (self._can_depart(source, entry)
                    and self._transit.queued_destination(source, entry) is None)

    def _complete_player_transfer(self, source_daemon, guest_entry, dest_key, *, allow_nat_defer=True, now=None):
        guest_entry = transit.snapshot(guest_entry)
        name = transit.identity(guest_entry)[0].lower()
        with self._boot_lock:
            if not self._can_depart(source_daemon, guest_entry, dispatch=dest_key):
                return False
            self._transit.reserve(guest_entry, dest_key)
        return self._dispatch_reserved(source_daemon, guest_entry, name, dest_key, allow_nat_defer, now)

    def _dispatch_reserved(self, source_daemon, guest_entry, name, dest_key, allow_nat_defer=True, now=None,
                           *, start=False):
        try:
            if start:
                self.ensure_shard(dest_key)
            entry = transit.snapshot(guest_entry)
            if not transit.connected(source_daemon, entry):
                return False
            return self._redirect_player(source_daemon, entry, dest_key, allow_nat_defer=allow_nat_defer, now=now)
        except Exception as exc:
            self._record_error(dest_key, 'transfer_callback', type(exc).__name__)
            return False
        finally:
            with self._boot_lock:
                self._transit.active.pop(name, None)

    def _redirect_player(
        self,
        source_daemon: sbx_srv.SandboxServerDaemon,
        guest_entry: dict,
        dest_key: str,
        *,
        allow_nat_defer: bool = True,
        now: float | None = None,
    ) -> bool:
        now = time.monotonic() if now is None else float(now)
        dest = self.shards.get(dest_key)
        if not dest or dest.get('restart_uncertain'):
            return False
        zid, _ = parse_shard_key(dest_key)
        dest_spec = sandbox_mod.ZONE_BY_ID[zid]
        mode = sandbox_mod.normalize_galaxy_mode(getattr(self.config, 'galaxy_mode', 'k1'))
        gname = ((guest_entry.get('guest') or {}).get('name') or guest_entry.get('name') or 'Traveller')

        dest_backend_port = int(dest['port'])
        target_port = dest_backend_port
        mux_reserved = None
        if self._udp_mux is not None:
            raw_addr = str(guest_entry.get('address') or '')
            old_caddr = self._udp_mux.resolve_client_addr(raw_addr)
            client_ip = old_caddr[0] if old_caddr else self._udp_mux.resolve_client_ip(raw_addr)
            if allow_nat_defer and self._udp_mux.is_ip_transfer_inflight(client_ip):
                with self._boot_lock:
                    if self._closing:
                        return False
                    if not any(it['source_daemon'] is source_daemon and transit.same_session(it['guest_entry'], guest_entry)
                               for it in self._pending_transfers):
                        self._pending_transfers.append(dict(
                            kind='nat_wait',
                            source_daemon=source_daemon,
                            guest_entry=transit.snapshot(guest_entry),
                            gname=gname,
                            dest_key=dest_key,
                            client_ip=client_ip,
                            nat_deadline=now + 12.0,
                        ))
                return True
            nonce = self._udp_mux.reserve_transfer(client_ip, dest_backend_port, old_client_addr=old_caddr)
            mux_reserved = (client_ip, dest_backend_port, old_caddr, nonce)
            target_port = int(self.config.port)

        sess_key = (id(source_daemon), guest_entry.get('id'), gname.lower())
        with self._boot_lock:
            preserve_vault = sess_key in self._preserve_stored_vault_sessions
            self._preserve_stored_vault_sessions.discard(sess_key)

        dest['last_occupied_at'] = now
        cid = guest_entry.get('id')
        authoritative = self.config.authoritative_vault

        def check_destination():
            return self._require_seat(dest_key, dest, guest_entry)

        allow_stale = bool(preserve_vault or admission.stale_gateway(source_daemon, gname))
        try:
            check_destination()
            if getattr(source_daemon, 'cluster_store', None) is not None:
                travel_profiles.read(source_daemon, gname, allow_stale_gateway=allow_stale)
            if authoritative:
                if preserve_vault:
                    prepare_stored_character(source_daemon, dest['daemon'], guest_entry, check_destination=check_destination)
                else:
                    prepare_character(source_daemon, dest['daemon'], guest_entry, check_destination=check_destination)
            else:
                if preserve_vault and getattr(source_daemon, 'cluster_store', None) is not None:
                    try:
                        prepare_stored_character(source_daemon, dest['daemon'], guest_entry, check_destination=check_destination)
                    except (HandoffRefused, travel_profiles.Paused):
                        raise
                    except Exception as exc:
                        self._record_error(dest_key, 'optional_vault', type(exc).__name__)
                else:
                    # Optional seeding for hosts that allow client-owned characters.
                    try:
                        seed_optional(source_daemon, dest['daemon'], guest_entry, check_destination)
                    except (HandoffRefused, travel_profiles.Paused):
                        raise
                    except Exception as exc:
                        self._record_error(dest_key, 'optional_vault', type(exc).__name__)
            if sandbox_mod.is_ship_zone(zid):
                require_connected(source_daemon, guest_entry)
                if allow_stale:
                    sinfo = source_daemon._ship_instance_for(gname, refresh_owner=True, allow_stale_gateway=True)
                else:
                    sinfo = source_daemon._ship_instance_for(gname, refresh_owner=True)
                require_connected(source_daemon, guest_entry)
                check_destination()
                if not dest['daemon'].expect_player_phase(guest_entry.get('name') or gname, int(sinfo['phase_id'])):
                    raise HandoffRefused('Ship phase not confirmed')
        except Exception as exc:
            if mux_reserved is not None:
                self._udp_mux.cancel_transfer(*mux_reserved[:3], transfer_nonce=mux_reserved[3])
            reason = str(exc) if isinstance(exc, HandoffRefused) else type(exc).__name__
            self._record_error(dest_key, 'character_handoff', reason)
            try:
                require_connected(source_daemon, guest_entry)
                source_daemon._sandbox_op('say_to', cid, '[TRAVEL] Transfer cancelled. Your character could not be confirmed. Please retry.')
            except Exception as notice:
                self._record_error(dest_key, 'handoff_notice', type(notice).__name__)
            return False

        redirect_target = (
            f'{self.config.public_host}:{target_port}'
            if self.config.public_host
            else f':{target_port}'
        )
        if mode == 'combined' and dest_spec.game_id != source_daemon.zone.game_id:
            redirect_target = f'{redirect_target}|game={dest_spec.game_id}'
        tref = str(int(cid)) if cid is not None else gname
        try:
            # Serialize only the final dispatch with shutdown, not host I/O
            # under the global boot lock. Revalidate after all vault work.
            with self._transit.redirect_gate:
                if (self.shards.get(dest_key) is not dest or not self._live_source(source_daemon)
                        or not transit.connected(source_daemon, guest_entry)):
                    raise HandoffRefused('Transfer session changed')
                check_destination()
                ok = source_daemon.redirect_guest(
                    tref, redirect_target, prepared_name=gname, session=guest_entry,
                    check_destination=check_destination,
                )
                if ok:
                    with self._boot_lock:
                        self._transit.redirected(gname.lower())
        except Exception as exc:
            self._record_error(dest_key, 'redirect', type(exc).__name__)
            ok = False
        if not ok:
            if mux_reserved is not None and self._udp_mux is not None:
                self._udp_mux.cancel_transfer(
                    mux_reserved[0],
                    mux_reserved[1],
                    old_client_addr=mux_reserved[2],
                    transfer_nonce=mux_reserved[3],
                )
        if ok:
            if getattr(source_daemon, 'is_gateway', False):
                self._note_gateway_players([gname])
                if preserve_vault:
                    self._queue_gateway_vault_sync([gname])
            try:
                self._log_event(f"[SHUTTLE] {gname}: {source_daemon.zone.zone_id} -> {dest_key} (UDP {dest['port']}).")
                self.write_cluster_status(now=now)
            except Exception as exc:
                # The host already accepted this redirect. Never invite a retry.
                self._record_error(dest_key, 'transfer_status', type(exc).__name__)
        return ok

    def _poll_pending_transfers(self, now: float | None = None) -> None:
        if self._incomplete_roster:
            return
        now = time.monotonic() if now is None else float(now)
        with self._boot_lock:
            if self._closing or self._transit.paused:
                return
            self._transit.expire(now)
            finished = [(key, ticket) for key, ticket in self._booting_shards.items() if ticket['future'].done()]
        for key, ticket in finished:
            try:
                self._finish_boot(key, ticket)
            except Exception:
                # Failure is reported once by the consumer that retired this boot.
                continue
        self._transit.drain(now, self._udp_mux, self._live_source, self._complete_player_transfer, self._record_error)
        with self._boot_lock:
            if self._preserve_stored_vault_sessions:
                stale = [
                    sk for sk in self._preserve_stored_vault_sessions
                    if not self._transit.has_pending_name(sk[2])
                ]
                for sk in stale:
                    self._preserve_stored_vault_sessions.discard(sk)

    def request_player_transfer(self, source_daemon: sbx_srv.SandboxServerDaemon, guest_entry: dict, target_zone: str) -> bool:
        if self._closing or self._transit.paused or not self._live_source(source_daemon):
            return False
        guest_entry = transit.snapshot(guest_entry)
        zid, _ = parse_shard_key(target_zone)
        src_base, _ = parse_shard_key(getattr(source_daemon.zone, 'zone_id', ''))
        if zid not in sandbox_mod.ZONE_BY_ID or zid == src_base:
            return False
        dest_spec = sandbox_mod.ZONE_BY_ID[zid]
        mode = sandbox_mod.normalize_galaxy_mode(getattr(self.config, 'galaxy_mode', 'k1'))
        if mode == 'k1' and dest_spec.game_id == 'k2':
            return False
        if mode == 'k2' and dest_spec.game_id == 'k1':
            return False
        gname = ((guest_entry.get('guest') or {}).get('name') or guest_entry.get('name') or 'Traveller')
        try:
            if not transit.connected(source_daemon, guest_entry):
                return False
        except Exception as exc:
            self._record_error(zid, 'transfer_source', type(exc).__name__)
            return False

        def existing_request():
            if not self._can_depart(source_daemon, guest_entry):
                return False
            queued = self._transit.queued_destination(source_daemon, guest_entry)
            if queued is not None:
                return parse_shard_key(queued)[0] == zid
            return None

        with self._boot_lock:
            self._transit.expire(time.monotonic())
            result = existing_request()
            if result is not None:
                return result
        att_blk, att_msg = raids_mod.check_raid_attunement_gate(source_daemon, zid, gname, guest_entry, [gname])
        if att_blk:
            source_daemon._say_to_player(gname, guest_entry, att_msg)
            return False
        teammates = capacity.raid_members(source_daemon, gname, dest_spec)
        preserve_vault = (
            guest_entry.get('id'),
            gname.lower(),
        ) in (getattr(source_daemon, '_reconnect_resume_transfers', None) or ())
        with self._boot_lock:
            result = existing_request()
            if result is not None:
                return result
            dest_key, err_msg = self._choose_destination(zid, dest_spec, teammates)
            ready = dest_key in self.shards
            notify_player = self.async_shard_boot and not ready
            if dest_key and notify_player:
                ticket = self._booting_shards.get(dest_key)
                if ticket is None:
                    plan = self._build_shard_plan(dest_key)
                    ticket = self._transit.begin(plan, self._boot_executor.submit(self._spawn_and_init_shard, plan))
                ticket['waiters'].append((source_daemon, transit.snapshot(guest_entry), gname))
                if preserve_vault:
                    self._preserve_stored_vault_sessions.add(
                        (id(source_daemon), guest_entry.get('id'), gname.lower())
                    )
            elif dest_key:
                self._transit.reserve(guest_entry, dest_key)
                if preserve_vault:
                    self._preserve_stored_vault_sessions.add(
                        (id(source_daemon), guest_entry.get('id'), gname.lower())
                    )
        if not dest_key:
            source_daemon._say_to_player(gname, guest_entry, err_msg)
            return False
        if not notify_player:
            return self._dispatch_reserved(source_daemon, guest_entry, gname.lower(), dest_key, start=not ready)
        try:
            source_daemon._say_to_player(gname, guest_entry, f"[TRANSIT] Charting hyperspace coordinates for {dest_spec.label}...")
        except Exception:
            pass
        return True

    def _close_shard(self, shard: dict, *, shutdown_sent: bool = False):
        host = shard.get('host')
        proc = shard.get('proc')
        log_handle = shard.get('log_handle')
        daemon = shard.get('daemon')
        for _sim_attr in ('society_sim', 'hub_memory_sim'):
            sim = getattr(daemon, _sim_attr, None) if daemon is not None else None
            if sim is not None:
                setattr(daemon, _sim_attr, None)
                try:
                    sim.close()
                except Exception:
                    pass
        if daemon is not None and getattr(daemon, 'caravan_sim', None) is not None:
            csim = daemon.caravan_sim
            owns = bool(getattr(daemon, '_owns_caravan_sim', False))
            daemon.caravan_sim = None
            daemon._owns_caravan_sim = False
            if owns:
                try:
                    csim.close()
                except Exception:
                    pass
        if host is not None:
            if not shutdown_sent:
                try:
                    host.cmd('dedicated shutdown')
                except Exception:
                    try:
                        host.cmd('quit')
                    except Exception:
                        pass
            try:
                host.close()
            except Exception:
                pass
        if proc is not None and proc.poll() is None:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=6)
                except Exception:
                    proc.kill()
        if log_handle is not None:
            try:
                log_handle.close()
            except Exception:
                pass

    def _record_error(self, shard_id: str, source: str, err):
        msg = diag_mod.scrub_sensitive_text(f'{err}')[:240]
        entry = dict(
            utc=datetime.now(timezone.utc).isoformat(),
            ts=round(time.time(), 2),
            shard=str(shard_id or 'cluster'),
            source=str(source or 'runtime'),
            message=msg,
        )
        err_file = self.state_dir / 'errors.jsonl'
        with self._boot_lock:
            self.recent_errors.append(entry)
            self.recent_errors = self.recent_errors[-50:]
            try:
                if err_file.is_file() and err_file.stat().st_size > 1024 * 1024:
                    tail = err_file.read_text(encoding='utf-8', errors='replace').splitlines()[-200:]
                    err_file.write_text('\n'.join(tail) + '\n', encoding='utf-8')
                with err_file.open('a', encoding='utf-8') as handle:
                    handle.write(json.dumps(entry, ensure_ascii=False) + '\n')
            except OSError:
                pass

    @staticmethod
    def safe_config_snapshot(cfg: sbx_srv.SandboxServerConfig) -> dict:
        raw = asdict(cfg)
        raw['password_set'] = bool(raw.pop('password', ''))
        return json.loads(diag_mod.scrub_sensitive_text(json.dumps(raw, ensure_ascii=False)))

    def wait_next_tick(self, timeout: float = 0.45):
        self._wake_event.wait(max(0.05, float(timeout)))
        self._wake_event.clear()

    def _collect_shard_npcs(self, zid: str, shard: dict, net: dict | None = None, dstate: dict | None = None) -> list:
        daemon = shard['daemon']
        return npc_status.collect(
            clients=(net or {}).get('clients') or shard.get('last_clients') or (),
            nearby=(dstate or {}).get('nearby') or (),
            legends=(net or {}).get('legends') or (),
            boss=daemon.boss,
            camps=getattr(daemon, 'camps', ()) or (),
            patrols=getattr(daemon, 'patrols', ()) or (),
        )

    def perform_rolling_update_restart(self, reason='Applying update from GitHub and restarting...', *, apply_update: bool | None = None, deadline=None):
        """Stage a cancellable warning and send a restart Bye on shutdown,
        optionally apply a clean fast-forward Git update, then reboot the gateway on the same UDP port."""
        with self._transit.restart() as allowed:
            if not allowed or self._closing or restart.unresolved(self.shards):
                return dict(ok=False, gateway=None, update_result=None, update_restarts=self.update_restarts,
                            error='Restart deferred while travel, startup or shutdown is in progress.')
            return self._restart_when_idle(reason, apply_update, deadline)

    def _restart_when_idle(self, reason, apply_update, deadline):
        clean_reason = ' '.join(str(reason or 'Server updating...').split())[:140]
        should_apply = bool(self.updater and (self.config.auto_update_enabled or self.config.github_remote_url)) if apply_update is None else bool(apply_update)
        update_result = None
        if deadline is None:
            deadline = time.monotonic() + 20
        saved = checkpoint.request_saves(self, 'restart.save', deadline=deadline)

        def expired():
            saved['failed']['cluster'] = 'restart expired'
            self._record_error('cluster', 'restart.save', 'Restart expired before disconnect')
            return dict(ok=False, gateway=None, update_result=update_result, update_restarts=self.update_restarts,
                        checkpoint=saved, error='Restart expired. Server left running. Check status before retrying.')

        if time.monotonic() >= deadline:
            return expired()
        if saved['failed']:
            return dict(ok=False, gateway=None, update_result=None, update_restarts=self.update_restarts,
                        checkpoint=saved, error='Restart blocked. ' + checkpoint.describe(saved))
        if apply_update is True and self.updater:
            # Verify / pull cleanly BEFORE disconnecting active players so dirty-tree errors don't disrupt play.
            update_result = self.updater.apply_update()
            if not update_result.get('ok'):
                return dict(
                    ok=False,
                    gateway=None,
                    update_result=update_result,
                    update_restarts=self.update_restarts,
                    error=update_result.get('error') or 'update_failed',
                )

        if time.monotonic() >= deadline:
            return expired()
        refusal = restart.dispatch(self, clean_reason, deadline, time)
        if refusal:
            saved['failed']['cluster'] = refusal['error']
            saved['unconfirmed_cancellations'] = refusal['unconfirmed']
            if 'blocked_area' in refusal:
                saved['stopped_areas'] = refusal['stopped']
                saved['blocked_area'] = refusal['blocked_area']
            self._record_error('cluster', 'restart.dispatch', refusal['error'])
            return dict(ok=False, gateway=None, update_result=update_result, update_restarts=self.update_restarts,
                        checkpoint=saved, error=refusal['error'])

        if should_apply and apply_update is None and self.updater:
            update_result = self.updater.apply_update()
        if update_result is not None:
            if update_result.get('ok') and update_result.get('updated'):
                new_sha = str(update_result.get('new_sha') or '')[:8]
                self._log_event(f"[AUTO-UPDATE] Updated to commit {new_sha}; restarting gateway on UDP {self.config.port}.")
            elif not update_result.get('ok'):
                self._log_event(f"[AUTO-UPDATE] Pull skipped ({update_result.get('error')}); rebooting gateway safely.")

        if time.monotonic() >= deadline or self._closing:
            message = 'Restart interrupted after shutdown. Gateway stopped. Check status before starting manually.'
            saved['failed']['cluster'] = message
            saved['stopped_areas'] = list(saved['accepted'])
            self._record_error('cluster', 'restart.dispatch', message)
            return dict(ok=False, gateway=None, update_result=update_result, update_restarts=self.update_restarts,
                        checkpoint=saved, error=message)
        gw = self.boot_gateway()
        self.update_restarts += 1
        self._log_event(f"[CLUSTER] Gateway rebooted cleanly on UDP {self.config.port}; clients rejoining.")
        self._refresh_status()
        return dict(ok=True, gateway=gw, update_result=update_result, update_restarts=self.update_restarts)

    def _directory_status_snapshot(self) -> dict:
        players = sum(len(sh.get('last_clients') or ()) for sh in self.shards.values())
        return {'players': int(players), 'zone_id': self.gateway_zone}

    def step_all(self, *, now=None):
        with self._shutdown.tick():
            return self._step_all(now=now)

    def _step_all(self, *, now=None):
        t0 = time.monotonic()
        now = t0 if now is None else float(now)
        self._drain_rcon_queue()
        self._poll_pending_transfers(now)
        if self.config.auto_update_enabled and (now - self._last_update_check) >= float(self.config.update_check_interval_sec):
            self._last_update_check = now
            chk = self.updater.check_for_update()
            self.last_update_check = chk
            if chk.get('update_available') and not chk.get('blocked_reason'):
                summary = chk.get('summary') or 'GitHub update detected'
                self.perform_rolling_update_restart(reason=f"Updating server ({summary})...")
                return self._refresh_status(now=now)
        def _poll(zid, shard):
            try:
                return shard['daemon']._poll_tick()
            except Exception as err:
                self._record_error(zid, 'daemon.poll', err)
                return None

        def _step_one_shard(zid: str, shard: dict):
            proc = shard.get('proc')
            if proc is not None and proc.poll() is not None:
                self._record_error(zid, 'process_exit', f'Shard process exited with code {proc.returncode}')
            step_out = None
            try:
                if polls[zid] is None:
                    admission.select(shard['daemon'], [], incomplete=True)
                else:
                    step_out = shard['daemon']._advance_tick(polls[zid], collisions, incomplete=incomplete)
            except Exception as err:
                self._record_error(zid, 'daemon.step', err)
            advanced = isinstance(step_out, tuple) and len(step_out) == 2
            if advanced:
                net = step_out[0] if isinstance(step_out[0], dict) else {}
                dstate = step_out[1] if isinstance(step_out[1], dict) else {}
            else:
                try:
                    net = admission.checked_roster(shard['host'].state('netstatus'))
                except Exception as err:
                    self._record_error(zid, 'host.netstatus', err)
                    net = {}
                try:
                    dstate = shard['host'].state('dumpstate')
                except Exception:
                    dstate = {}
            return net, dstate, proc, advanced

        with self._boot_lock:
            active_shards = [(zid, sh) for zid, sh in list(self.shards.items()) if sh]
            # Parallel steps can redirect after another shard sampled its clients.
            observed = self._transit.expires.copy()
        # Poll all areas first. Choosing an owner in the first worker to
        # finish would make persistent progress depend on thread scheduling.
        if len(active_shards) > 1:
            pending = {zid: self._step_executor.submit(_poll, zid, sh) for zid, sh in active_shards}
            polls = {zid: job.result() for zid, job in pending.items()}
        else:
            polls = {zid: _poll(zid, sh) for zid, sh in active_shards}
        incomplete = self._incomplete_roster = any(sample is None for sample in polls.values())
        collisions = admission.conflicts(sample.net.get('clients') or ()
                                         for sample in polls.values() if sample is not None)
        vendor_expiry.route_returns(active_shards, polls, incomplete)
        if len(active_shards) > 1:
            futs = [self._step_executor.submit(_step_one_shard, zid, sh) for zid, sh in active_shards]
            step_results = [(zid, sh, fut.result()) for (zid, sh), fut in zip(active_shards, futs)]
        else:
            step_results = [(zid, sh, _step_one_shard(zid, sh)) for zid, sh in active_shards]

        for zid, shard, (net, dstate, proc, advanced) in step_results:
            clients = list((net or {}).get('clients') or ())
            if zid == self.gateway_zone:
                self._note_gateway_players(
                    [admission.character(c) for c in clients]
                    + list(getattr(shard['daemon'], '_active_guest_names', ()) or ())
                )
            with self._boot_lock:
                shard['last_clients'] = clients
                if advanced and not incomplete:
                    # A fallback read proves connectivity only. Release the
                    # reservation after the original guest passed admission.
                    arrivals = (c for c in polls[zid].net['clients']
                                if not admission.held(shard['daemon'], admission.character(c)))
                    self._transit.observe_arrivals(zid, arrivals, observed)
            shard['last_netstatus'] = net or {}
            shard['last_dstate'] = dstate or {}
            tick = int((dstate or {}).get('tick') or 0)
            prev_tick, prev_ts = self._shard_tick_state.get(zid, (-1, now))
            if tick != prev_tick or tick == 0:
                self._shard_tick_state[zid] = (tick, now)
            shard['last_tick'] = tick
            shard['tick_stalled'] = bool(proc is not None and (now - self._shard_tick_state[zid][1]) > 8.0)
            last_collected = float(shard.get('_npcs_collected_at', 0.0) or 0.0)
            if (zid not in self._shard_cached_npcs) or ((now - last_collected) >= 1.0):
                self._shard_cached_npcs[zid] = self._collect_shard_npcs(zid, shard, net=net, dstate=dstate)
                shard['_npcs_collected_at'] = now
            if clients:
                shard['last_occupied_at'] = now

        self._relay_cross_shard_chat()
        self._drain_rcon_queue()
        self._poll_pending_transfers(time.monotonic())
        gw_poll = polls.get(self.gateway_zone)
        gw_clients = gw_poll.net.get('clients') if (gw_poll is not None and isinstance(gw_poll.net, dict)) else None
        self._sync_gateway_vaults(gw_clients=gw_clients)
        if getattr(self, 'caravan_sim', None) is not None:
            try:
                active_cl = sum(len(sh.get('last_clients') or ()) for sh in self.shards.values())
                self.caravan_sim.step(now, conquest_mgr=self.conquest_mgr, active_players=active_cl)
                self.caravan_sim.maybe_save(now)
            except Exception as err:
                self._record_error('cluster', 'caravan_sim', err)
        if hasattr(self, 'council_mgr') and self.council_mgr is not None:
            for c_entry in self.council_mgr.maybe_tick_census(now=time.time(), async_dispatch=True):
                tag_ok = 'DECREE' if c_entry.get('accepted') else 'BLOCKED'
                self._log_event(
                    f"[COUNCIL {tag_ok}] {c_entry.get('short_name')}: "
                    f"{c_entry.get('chosen_move')} -> {c_entry.get('outcome')}"
                )

        # Reap idle non-gateway shards after grace window + idle_shard_ttl_sec
        for zid in list(self.shards.keys()):
            shard = self.shards.get(zid)
            if not shard or shard.get('is_gateway') or shard.get('restart_uncertain'):
                continue
            if incomplete or shard.get('last_clients') or shard['daemon']._held_profiles:
                continue
            since_boot = now - float(shard.get('booted_at') or now)
            since_occ = now - float(shard.get('last_occupied_at') or now)
            if since_boot >= 30.0 and since_occ >= float(self.config.idle_shard_ttl_sec):
                with self._boot_lock:
                    if self._transit.busy(zid) or self.shards.get(zid) is not shard:
                        continue
                    del self.shards[zid]
                self._close_shard(shard)
                self._shard_tick_state.pop(zid, None)
                self._shard_cached_npcs.pop(zid, None)
                self._log_event(f"[CLUSTER] Hibernated empty shard {zid}.")

        self.last_step_ms = round((time.monotonic() - t0) * 1000.0, 2)
        if self.last_step_ms > self.max_step_ms:
            self.max_step_ms = self.last_step_ms

        if now - self._last_status_write >= 1.5:
            self._last_status_write = now
            self.directory_publisher.maybe_publish(now=now)
            return self._refresh_status(now=now)
        self.directory_publisher.maybe_publish(now=now)
        return None

    def _relay_cross_shard_chat(self):
        """Relay Global (galaxy-wide), Planet (same-planet), and Party (cross-shard party) MMO chat."""
        shards = list(self.shards.items())
        if len(shards) < 2:
            for _zid, sh in shards:
                consume = getattr(sh.get('daemon'), 'consume_relay_messages', None)
                if callable(consume):
                    consume()
            return
        # Discover both ends before sending. A later shard may have upgraded,
        # or its chat poll may be unavailable this tick.
        pending = []
        for zid, shard in shards:
            daemon = shard['daemon']
            if getattr(daemon, '_supports_poll_events', None) is True:
                msgs = list(daemon.consume_relay_messages() or ())
            else:
                daemon._party_chat_ids = None
                try:
                    polled = daemon._sandbox_op('chat_poll')
                except Exception:
                    continue
                if not isinstance(polled, dict) or not isinstance(polled.get('messages'), list):
                    continue
                daemon._party_chat_ids = group_chat.capability(polled)
                msgs = polled['messages']
            if msgs:
                pending.append((zid, shard, msgs))

        for src_zid, src_shard, msgs in pending:
            sdaemon = src_shard['daemon']
            src_base_zid, _ = parse_shard_key(src_zid)
            src_zone = sandbox_mod.ZONE_BY_ID.get(src_base_zid)
            src_planet = str(getattr(src_zone, 'planet', '') or '').strip().lower()
            for m in msgs:
                seq = int(m.get('seq') or 0)
                key = (src_zid, seq)
                if key in self._chat_seen_seqs:
                    continue
                self._chat_seen_seqs[key] = None
                if len(self._chat_seen_seqs) > 4096:
                    for _ in range(min(512, len(self._chat_seen_seqs))):
                        self._chat_seen_seqs.popitem(last=False)
                ch = str(m.get('channel') or 'local').strip().lower()
                sender_name = str(m.get('name') or 'Player')
                if self._incomplete_roster:
                    continue
                if ch not in ('party', 'ops') and (admission.held(sdaemon, sender_name)
                        or m.get('sender') in getattr(sdaemon, '_held_senders', ())):
                    continue
                colour = int(m.get('colour') or 0)
                text = str(m.get('text') or '')
                phase = int(m.get('phase') or 0)
                if not text:
                    continue
                name_b64 = base64.b64encode(sender_name.encode('utf-8', 'replace')).decode('ascii')
                text_b64 = base64.b64encode(text.encode('utf-8', 'replace')).decode('ascii')

                if ch in ('party', 'ops'):
                    group = group_chat.source_group(src_shard, m, ch)
                    if not group:
                        continue

                for dst_zid, dst_shard in shards:
                    if dst_zid == src_zid:
                        continue
                    dst_base_zid, _ = parse_shard_key(dst_zid)
                    if ch == 'global':
                        try:
                            dst_shard['host'].cmd(f'coopsandbox chat_inject global {colour} {name_b64} {text_b64}')
                        except Exception:
                            pass
                    elif ch == 'planet':
                        if phase != 0 or src_base_zid == 'ebo_m12aa' or dst_base_zid == 'ebo_m12aa' or not src_planet:
                            continue
                        dst_zone = sandbox_mod.ZONE_BY_ID.get(dst_base_zid)
                        dst_planet = str(getattr(dst_zone, 'planet', '') or '').strip().lower()
                        if dst_planet == src_planet:
                            try:
                                dst_shard['host'].cmd(f'coopsandbox chat_inject planet {colour} {name_b64} {text_b64}')
                            except Exception:
                                pass
                    elif ch in ('party', 'ops'):
                        group_chat.deliver(dst_shard, ch, group, colour, name_b64, text_b64)

    def _refresh_status(self, *, now=None):
        # A transient diagnostic failure must not undo a tick or a completed restart.
        try:
            return self.write_cluster_status(now=now)
        except PUBLICATION_ERRORS as exc:
            self._record_error('cluster', 'status.publish', type(exc).__name__)
            return None

    def write_cluster_status(self, *, now=None):
        # Diagnostic reads must not initialize a new world if storage disappears.
        storage_ready, weekly_issue = weekly_claims.health_check(self.cluster_store)
        active_shards = []
        online_players = []
        recent_events = list(self.cluster_events)
        issues = []
        coord_rss = network_access.process_rss_mb(os.getpid())
        total_rss = coord_rss
        for zid, shard in self.shards.items():
            d = shard['daemon']
            clients = shard.get('last_clients') or []
            proc = shard.get('proc')
            pid = int(getattr(proc, 'pid', 0) or 0) if proc is not None else 0
            alive = True if proc is None else (proc.poll() is None)
            rss_mb = network_access.process_rss_mb(pid) if (pid and alive) else 0.0
            total_rss += rss_mb
            tick = int(shard.get('last_tick') or 0)
            tick_stalled = bool(shard.get('tick_stalled', False))
            npcs = list(
                self._shard_cached_npcs[zid]
                if zid in self._shard_cached_npcs
                else self._collect_shard_npcs(
                    zid, shard, net=shard.get('last_netstatus'), dstate=shard.get('last_dstate')
                )
            )
            bphase, btotal = d._boss_human_phase() if hasattr(d, '_boss_human_phase') else (1, 4)

            clients_detail, players, warnings = roster.shard_rows(
                zid, shard['port'], clients, d.players,
                self.cluster_store if storage_ready else None, d.config.galaxy_mode,
            )
            online_players.extend(players)
            issues.extend(warnings)

            if not alive:
                issues.append(f'Shard {zid} process exited unexpectedly')
            if tick_stalled:
                issues.append(f'Shard {zid} simulation tick stalled at {tick}')

            active_shards.append(dict(
                zone=zid,
                zone_label=d.zone.label,
                port=shard['port'],
                pid=pid,
                alive=alive,
                rss_mb=round(rss_mb, 1),
                tick=tick,
                tick_stalled=tick_stalled,
                is_gateway=bool(shard.get('is_gateway')),
                players_count=len(clients),
                clients_detail=clients_detail,
                npcs_count=len(npcs),
                npcs=npcs[:40],
                camps_alive=sum(len(c['mobs']) for c in d.camps),
                patrols_alive=sum(1 for p in getattr(d, 'patrols', ()) if p.get('mob_id') is not None),
                boss_alive=bool(d.boss and d.boss.get('id') is not None),
                boss_phase=(bphase if (d.boss and d.boss.get('id') is not None) else 0),
                boss_total_phases=(btotal if d.boss else 0),
            ))
            for ev in d.events[-4:]:
                if ev not in recent_events:
                    recent_events.append(ev)

        recovery_warning = held_recovery.warning(self.state_dir)
        if recovery_warning:
            issues.append(recovery_warning)
        if weekly_issue:
            issues.append(weekly_issue)
        health_status = 'healthy'
        if any((not s['alive']) for s in active_shards) or any(s['tick_stalled'] for s in active_shards):
            health_status = 'fault'
        elif issues or self.recent_errors:
            health_status = 'warn'

        mux_dropped = int(self._udp_mux.packets_dropped) if self._udp_mux is not None else 0
        mux_forwarded = int(self._udp_mux.packets_forwarded) if self._udp_mux is not None else 0
        mux_matches = int(self._udp_mux.transfer_matches) if self._udp_mux is not None else 0
        mux_mismatches = int(self._udp_mux.transfer_mismatches) if self._udp_mux is not None else 0
        with self._boot_lock:
            booting_list = sorted(self._booting_shards.keys())
            pending_count = len(self._pending_transfers)
        port_span = max(2, int(getattr(self.config, 'shard_port_span', 16)))
        single_mux = bool(getattr(self.config, 'single_port_mux', False))
        sim_shards = {}
        for szid, sh in self.shards.items():
            sd = sh.get('daemon')
            if sd is None:
                continue
            eco = getattr(sd, 'society_sim', None)
            hub = getattr(sd, 'hub_memory_sim', None)
            if eco is not None or hub is not None:
                sim_shards[szid] = dict(
                    ecology_active=bool(eco is not None and not getattr(eco, 'degraded', True)),
                    hub_memory_active=bool(hub is not None and not getattr(hub, 'degraded', True)),
                )
        car = getattr(self, 'caravan_sim', None)
        society_sim_snap = dict(
            enabled=bool(getattr(self.config, 'society_sim_enabled', False)),
            caravans_active=bool(car is not None and not getattr(car, 'degraded', True)),
            caravans=(car.snapshot_summary() if car is not None else None),
            shards=sim_shards,
        )
        summary = dict(
            mode='multishard_cluster',
            server_name=self.config.server_name,
            pid=os.getpid(),
            rcon_port=self._rcon_port,
            uptime_sec=round(max(0.0, time.time() - self.started_at), 1),
            port=self.config.port,
            single_port_mux=single_mux,
            port_range=str(self.config.port) if single_mux else f'{self.config.port}-{self.config.port + port_span - 1}',
            lan_ip=network_access.detect_lan_ipv4(),
            max_players=self.config.max_players,
            max_galaxy_players=int(getattr(self.config, 'max_galaxy_players', 64) or 64),
            zone=self.gateway_zone,
            gateway_zone=self.gateway_zone,
            coordinator_rss_mb=round(coord_rss, 1),
            total_rss_mb=round(total_rss, 1),
            active_shards=active_shards,
            booting_shards=booting_list,
            pending_transfers_count=pending_count,
            last_step_ms=round(float(self.last_step_ms), 2),
            max_step_ms=round(float(self.max_step_ms), 2),
            online_players=online_players,
            players=online_players,
            health=dict(
                status=health_status,
                issues=issues,
                recent_errors=list(self.recent_errors[-10:]),
                mux_dropped=mux_dropped,
                mux_forwarded=mux_forwarded,
                mux_transfer_matches=mux_matches,
                mux_transfer_mismatches=mux_mismatches,
            ),
            rcon_history=list(self.rcon_history[-25:]),
            events=recent_events[-12:],
            conquest=self.conquest_mgr.held_counts() if storage_ready else {},
            councils=self.council_mgr.summary_snapshot() if storage_ready and getattr(self, 'council_mgr', None) else {},
            ailive=self.ai_router.ai_telemetry_snapshot() if hasattr(self.ai_router, 'ai_telemetry_snapshot') else {},
            society_sim=society_sim_snap,
            updated_at=time.time() if now is None else now,
        )
        write_snapshot(self.state_dir, summary)
        return summary

    def _find_shard_for_target(self, zone_hint: str = ''):
        if zone_hint:
            z = zone_hint.strip().lower()
            if z in self.shards:
                return z, self.shards[z]
            raise ValueError(f'Unknown active shard zone: {zone_hint}')
        if self.gateway_zone in self.shards:
            return self.gateway_zone, self.shards[self.gateway_zone]
        if self.shards:
            zid = next(iter(self.shards.keys()))
            return zid, self.shards[zid]
        raise ValueError('No active shards running.')

    def _tail_shard_logs(self, limit_lines: int = 12) -> list[str]:
        lines = []
        for zid, shard in self.shards.items():
            lp = shard['shard_dir'] / 'dedicated-engine.log'
            if not lp.is_file():
                continue
            try:
                tail = lp.read_text(encoding='utf-8', errors='replace').splitlines()[-limit_lines:]
                for ln in tail:
                    if ln.strip():
                        lines.append(f'[{zid}] {ln.strip()}')
            except OSError:
                pass
        return lines[-limit_lines:]

    def execute_rcon(self, command_line: str, *, deadline=None) -> dict:
        """Execute an Arma-3 style admin RCON command synchronously on the cluster coordinator."""
        raw = str(command_line or '').strip()
        if not raw:
            return dict(ok=True, command='', output_text='', data={})
        if '\r' in raw or '\n' in raw or '\x00' in raw:
            raise ValueError('Multiline or NUL-byte RCON commands are not allowed.')
        parts = raw.split()
        verb = parts[0].lower()
        args = parts[1:]
        success = True
        output_lines = []
        data = {}

        if verb in ('help', '?'):
            output_lines = [
                'KotOR Dedicated Server RCON Commands:',
                '  status                 - Server uptime, IP/port shield, RAM MB, shard/player counts',
                '  health                 - Server health state, tick stalls, ENet errors, recent errors & logs',
                '  shards                 - List active planet shards with PID, UDP port, RAM, tick & NPC counts',
                '  players                - List connected players with ping, acks, resends & rejections',
                '  npcs [zone]            - List live NPC/boss/camp IDs, roles, HP and coordinates',
                '  config                 - Show current scrubbed server settings & multipliers',
                '  set <key> <value...>   - Live-update an allowed server setting (Conan-style knobs)',
                '  errors [limit]         - Show recent scrubbed runtime & RCON errors from errors.jsonl',
                '  animsync [zone]        - Inspect live shard tick, client netstats, and entity animations',
                '  dump <obj_id> [zone]   - Dump full engine state of an NPC/object ID',
                '  say <message...>       - Broadcast [SERVER] announcement across all shards',
                '  save                   - Save player vaults + world snapshots on all shards',
                '  revive <player>        - Revive a downed player on their current shard',
                '  kick <id|name> [zone]  - Kick player from shard',
                '  sethp <id> <hp> [zone] - Set NPC hit points cleanly',
                '  kill <id> [zone]       - Defeat NPC by object ID',
                '  reset_raid [zone]      - Reset a Flashpoint/Raid shard encounter to Stage 1',
                '  conquest [zone]        - Inspect 12-faction Galaxy War Map & territory control',
                '  councils               - Inspect 4X Faction Councils, autonomy & Influence Book',
                '  event <start|status|stop> [zone] - Manage Galaxy Invasion wave events',
                '  restart [reason]       - Rolling server restart (warns & holds connected players)',
                '  update_restart         - Pull clean GitHub fast-forward update + rolling restart',
                '  diag                   - Save sanitized System Info + Engine logs & show GitHub Issue URL',
                '  raw <zone> <cmd...>    - Execute low-level engine console command (diagnostics)',
            ]
        elif verb == 'status':
            snap = self.write_cluster_status()
            h = snap['health']
            output_lines = [
                f"Server: {snap['server_name']} | Health: {h['status'].upper()} | Uptime: {snap['uptime_sec']}s",
                f"LAN: {snap['lan_ip']}:{snap['port']} | Ports: {snap['port_range']} | Mux: {'ON (1-port shield)' if snap['single_port_mux'] else 'MULTI-PORT'}",
                f"Memory: {snap['total_rss_mb']} MB total (Coordinator {snap['coordinator_rss_mb']} MB) | Shards: {len(snap['active_shards'])} | Players: {len(snap['online_players'])}",
            ]
            data = snap
        elif verb == 'health':
            snap = self.write_cluster_status()
            h = snap['health']
            output_lines = [
                f"HEALTH: {h['status'].upper()} | Mux forwarded={h['mux_forwarded']} dropped={h['mux_dropped']} | Issues: {len(h['issues'])} | Errors: {len(h['recent_errors'])}",
            ]
            for iss in h['issues']:
                output_lines.append(f'  [ISSUE] {iss}')
            for err in h['recent_errors']:
                output_lines.append(f"  [ERR {err['shard']}/{err['source']}] {err['message']}")
            for logln in self._tail_shard_logs(6):
                output_lines.append(f'  [LOG] {logln}')
            if not h['issues'] and not h['recent_errors']:
                output_lines.append('  All shards alive, ticks advancing, zero runtime errors recorded.')
            data = h
        elif verb == 'shards':
            snap = self.write_cluster_status()
            for s in snap['active_shards']:
                output_lines.append(
                    f"  {s['zone']:10s} UDP:{s['port']} PID:{s['pid']} RAM:{s['rss_mb']}MB Tick:{s['tick']}{' [STALL]' if s['tick_stalled'] else ''} Players:{s['players_count']} NPCs:{s['npcs_count']} ({s['zone_label']})"
                )
            data = dict(shards=snap['active_shards'])
        elif verb in ('players', 'list'):
            snap = self.write_cluster_status()
            if not snap['online_players']:
                output_lines = ['No players currently connected.']
            else:
                for s in snap['active_shards']:
                    for c in s['clients_detail']:
                        output_lines.append(
                            f"  #{c['id']} {c['name']} [{s['zone']}] Lv{c['level']} HP:{c['hp']} Ping:{c['ping_ms']}ms Ack:{c['acks']} Resend:{c['resends']} Rej:{c['rejected']} Viol:{c['violations']} Addr:{c['address']}"
                        )
            data = dict(players=snap['online_players'])
        elif verb == 'npcs':
            target_z = args[0].lower() if args else ''
            snap = self.write_cluster_status()
            shown = 0
            for s in snap['active_shards']:
                if target_z and s['zone'] != target_z:
                    continue
                for n in s['npcs']:
                    pos_s = ','.join(f'{float(v):.1f}' for v in (n.get('pos') or [0, 0, 0])[:3])
                    output_lines.append(
                        f"  [{s['zone']}] id={n['id']} {n['name']} ({n['role']}) HP:{n['hp']}/{n['maxhp']} pos=({pos_s})"
                    )
                    shown += 1
            if not shown:
                output_lines = ['No tracked NPCs/entities found on target shard(s).']
            data = dict(count=shown)
        elif verb == 'config':
            cfg_snap = self.safe_config_snapshot(self.config)
            output_lines = [
                f"Preset Knobs: galaxy={cfg_snap['galaxy_mode']} xp={cfg_snap['xp_multiplier']}x credits={cfg_snap['credit_multiplier']}x loot={cfg_snap['loot_drop_multiplier']}x vendor={cfg_snap['vendor_price_multiplier']}x",
                f"Combat Knobs: enemy_hp={cfg_snap['enemy_hp_multiplier']}x enemy_dmg={cfg_snap['enemy_damage_multiplier']}x per_player={cfg_snap['enemy_scaling_per_player']} boss_hp={cfg_snap['boss_hp_multiplier']}x pvp={cfg_snap['pvp_enabled']}",
                f"Optional Rules: keyed_gear={cfg_snap.get('gear_attunement_enabled', False)} species_traits={cfg_snap.get('species_traits', False)} alignment_boons={cfg_snap.get('alignment_boons', False)} society_sim={cfg_snap.get('society_sim_enabled', False)} raid_attunement={cfg_snap.get('enforce_raid_attunement', True)}",
                f"MOTD: {cfg_snap['motd'] or '(none)'} | RCON Port: {self._rcon_port or cfg_snap['rcon_port'] or 'ephemeral'}",
            ]
            data = cfg_snap
        elif verb == 'set':
            if len(args) < 2:
                raise ValueError('Usage: set <key> <value...>')
            key = args[0].strip().lower()
            val_raw = ' '.join(args[1:]).strip()
            float_keys = {
                'xp_multiplier', 'boss_hp_multiplier', 'enemy_scaling_per_player',
                'enemy_hp_multiplier', 'enemy_damage_multiplier', 'boss_damage_multiplier',
                'credit_multiplier', 'loot_drop_multiplier', 'vendor_price_multiplier',
                'day_night_cycle_sec',
            }
            int_keys = {
                'bot_count', 'jedi_unlock_level', 'camp_respawn_sec', 'chest_respawn_sec',
                'boss_respawn_sec', 'patrol_respawn_sec', 'npc_respawn_sec', 'event_interval_sec',
                'idle_shard_ttl_sec', 'starting_level', 'starting_credits', 'death_credit_penalty_pct',
                'vendor_commission_pct', 'vendor_npc_buyer_window_sec',
                'vendor_npc_daily_cap_items', 'vendor_npc_daily_cap_credits',
                'max_llm_calls_per_hour', 'council_cadence_minutes', 'council_max_llm_calls_per_hour',
            }
            bool_keys = {
                'boss_force_ward', 'npc_barks_enabled', 'enforce_raid_level_gate',
                'enforce_raid_attunement', 'gear_attunement_enabled',
                'species_traits', 'alignment_boons',
                'pvp_enabled', 'council_enabled',
            }
            if key in float_keys:
                parsed_val = float(val_raw)
                if not math.isfinite(parsed_val):
                    raise ValueError(f'Value {val_raw!r} for {key} must be finite.')
            elif key in int_keys:
                fval = float(val_raw)
                if not math.isfinite(fval):
                    raise ValueError(f'Value {val_raw!r} for {key} must be finite.')
                parsed_val = int(fval)
            elif key in bool_keys:
                low = val_raw.lower()
                if low not in ('1', 'true', 'yes', 'on', '0', 'false', 'no', 'off'):
                    raise ValueError(f'Invalid boolean value {val_raw!r} for {key}.')
                parsed_val = low in ('1', 'true', 'yes', 'on')
            elif key == 'council_autonomy_mode':
                low = val_raw.lower()
                if low not in ('directives_only', 'autonomous_skirmishes', 'full_autonomous'):
                    raise ValueError(
                        "council_autonomy_mode must be 'directives_only', 'autonomous_skirmishes', or 'full_autonomous'."
                    )
                parsed_val = low
            elif key == 'motd':
                parsed_val = '' if val_raw in ('-', '""', "''") else val_raw
            else:
                raise ValueError(f'Setting {key!r} is locked or unknown and cannot be modified via RCON `set`.')
            setattr(self.config, key, parsed_val)
            self.config.clean()
            new_val = getattr(self.config, key)
            if hasattr(self, 'council_mgr') and self.council_mgr is not None and getattr(self.council_mgr, 'config', None) is not None:
                setattr(self.council_mgr.config, key, new_val)
            if getattr(self.ai_router, 'config', None) is not None:
                setattr(self.ai_router.config, key, new_val)
            for sh in self.shards.values():
                d = sh.get('daemon')
                if d is not None and getattr(d, 'config', None) is not None:
                    setattr(d.config, key, new_val)
                    d.config.clean()
                    if key == 'alignment_boons':
                        if isinstance(getattr(d, '_synced_align_boons', None), dict):
                            d._synced_align_boons.clear()
                        if hasattr(d, '_sync_alignment_boons_config'):
                            d._sync_alignment_boons_config()
                    elif key == 'species_traits':
                        if hasattr(d, '_sync_species_traits_config'):
                            d._sync_species_traits_config()
            output_lines = [f'Updated {key} = {new_val!r} across {len(self.shards)} active shard(s).']
            data = dict(key=key, value=new_val, config=self.safe_config_snapshot(self.config))
        elif verb == 'errors':
            limit = 20
            if args and args[0].isdigit():
                limit = max(1, min(100, int(args[0])))
            entries = list(self.recent_errors)
            err_file = self.state_dir / 'errors.jsonl'
            if err_file.is_file():
                disk_entries = []
                for ln in err_file.read_text(encoding='utf-8', errors='replace').splitlines()[-limit:]:
                    if ln.strip():
                        try:
                            disk_entries.append(json.loads(ln))
                        except ValueError:
                            pass
                if disk_entries:
                    entries = disk_entries
            entries = entries[-limit:]
            output_lines = [f'ERRORS ({len(entries)} recent entries):']
            for e in entries:
                output_lines.append(f"  [{e.get('shard', '?')}/{e.get('source', '?')}] {e.get('message', '')}")
            if not entries:
                output_lines.append('  (no recorded errors)')
            data = dict(count=len(entries), errors=entries)
        elif verb == 'animsync':
            target_z = args[0].strip().lower() if args else ''
            snap = self.write_cluster_status()
            shards_sync = []
            output_lines = ['ANIM & NETCODE SYNC SNAPSHOT:']
            for s in snap['active_shards']:
                zid = s['zone']
                if target_z and zid != target_z:
                    continue
                shard_obj = self.shards.get(zid)
                entities_sample = []
                if shard_obj and shard_obj.get('host'):
                    try:
                        ds = shard_obj['host'].state('dumpstate') or {}
                        for obj in (ds.get('objects') or ())[:25]:
                            entities_sample.append(dict(
                                id=obj.get('id'),
                                tag=obj.get('tag'),
                                type=obj.get('type'),
                                pos=obj.get('pos'),
                                anim=obj.get('anim', ''),
                            ))
                    except Exception as err:
                        self._record_error(zid, 'rcon.animsync', err)
                shards_sync.append(dict(
                    zone=zid,
                    tick=s['tick'],
                    tick_stalled=s['tick_stalled'],
                    clients=s['clients_detail'],
                    entities=entities_sample,
                ))
                output_lines.append(
                    f"  [{zid}] tick={s['tick']} clients={len(s['clients_detail'])} sampled_entities={len(entities_sample)}"
                )
            data = dict(shards=shards_sync)
        elif verb == 'dump':
            if not args or not args[0].isdigit():
                raise ValueError('Usage: dump <object_id> [zone]')
            zid, shard = self._find_shard_for_target(args[1] if len(args) >= 2 else '')
            dumped = shard['host'].state(f'dumpobject {int(args[0])}')
            output_lines = [f"[{zid}] object #{args[0]}: {json.dumps(dumped, ensure_ascii=False)}"]
            data = dumped
        elif verb in ('say', 'announce'):
            if not args:
                raise ValueError('Usage: say <message...>')
            msg = ' '.join(args)
            for zid, shard in self.shards.items():
                try:
                    shard['daemon']._say(f'[SERVER] {msg}')
                except Exception as err:
                    self._record_error(zid, 'rcon.say', err)
            self._log_event(f'[RCON SAY] {msg}')
            output_lines = [f'Broadcasted to {len(self.shards)} shard(s): [SERVER] {msg}']
        elif verb == 'save':
            data = checkpoint.request_saves(self, 'rcon.save', deadline=deadline)
            output_lines = [checkpoint.describe(data)]
            success = not data['failed']
        elif verb == 'revive':
            if not args:
                raise ValueError('Usage: revive <player>')
            target = args[0]
            hit = False
            for zid, shard in self.shards.items():
                g = shard['daemon']._find_guest_by_name(shard.get('last_clients'), target)
                if g is not None:
                    res = shard['daemon']._sandbox_op('revive', target, 0, 0, 0, 100)
                    output_lines = [f'[{zid}] Revived {target}: {json.dumps(res)}']
                    data = res
                    hit = True
                    break
            if not hit:
                raise ValueError(f'Player {target!r} not found on any active shard.')
        elif verb == 'kick':
            if not args:
                raise ValueError('Usage: kick <id|name> [zone]')
            who = args[0]
            zid, shard = self._find_shard_for_target(args[1] if len(args) >= 2 else '')
            res = shard['host'].cmd(f'dedicated kick {who}')
            output_lines = [f'[{zid}] Kicked {who}: ' + ' '.join(res.get('output') or ['ok'])]
        elif verb in ('sethp', 'kill'):
            if not args or not args[0].isdigit():
                raise ValueError(f'Usage: {verb} <npc_id>' + (' <hp> [zone]' if verb == 'sethp' else ' [zone]'))
            oid = int(args[0])
            if verb == 'sethp':
                if len(args) < 2:
                    raise ValueError('Usage: sethp <npc_id> <hp> [zone]')
                hpv = int(args[1])
                zid, shard = self._find_shard_for_target(args[2] if len(args) >= 3 else '')
                res = shard['daemon']._sandbox_op('sethp', oid, hpv)
                output_lines = [f'[{zid}] sethp #{oid} -> {hpv}: {json.dumps(res)}']
                data = res
            else:
                zid, shard = self._find_shard_for_target(args[1] if len(args) >= 2 else '')
                res = shard['daemon']._sandbox_op('kill', oid)
                output_lines = [f'[{zid}] kill #{oid}: {json.dumps(res)}']
                data = res
        elif verb == 'reset_raid':
            target_zone = args[0] if args else ''
            if not target_zone:
                for sz, sdata in self.shards.items():
                    if getattr(sdata.get('daemon'), 'flashpoint', None) is not None:
                        target_zone = sz
                        break
            zid, shard = self._find_shard_for_target(target_zone)
            fp = getattr(shard['daemon'], 'flashpoint', None)
            if fp is None:
                raise ValueError(f'Shard {zid} is not running a Flashpoint or Raid encounter.')
            rres = fp.reset_encounter(reason='admin', actor='RCON')
            output_lines = [f"[{zid}] Raid reset -> Stage {rres.get('stage')} (wipe_resets={rres.get('wipe_resets')})"]
            data = rres
        elif verb in ('restart', 'update_restart'):
            updating = verb == 'update_restart'
            reason = 'Applying GitHub update from RCON...' if updating else (' '.join(args) or 'Admin rolling restart via RCON')
            res = self.perform_rolling_update_restart(reason=reason, apply_update=updating, deadline=deadline)
            if not res.get('ok') and res.get('checkpoint'):
                success = False
                output_lines = [res['error']]
                data = res['checkpoint']
            elif not res.get('ok'):
                raise ValueError(f"Update blocked/failed: {res.get('error')} {res.get('update_result')}")
            elif updating:
                data = res.get('update_result') or {}
                output_lines = [
                    f"Update & Restart complete (old={str(data.get('old_sha') or '')[:8]} -> new={str(data.get('new_sha') or '')[:8]}, updated={data.get('updated')})."
                ]
            else:
                output_lines = [f"Rolling restart complete (restarts={res['update_restarts']}, gateway UDP {self.config.port})."]
                data = dict(ok=True, update_restarts=res['update_restarts'])
        elif verb in ('diag', 'bugreport', 'diagnostics'):
            reason = ' '.join(args) if args else 'Manual RCON diagnostic dump'
            bundle = diag_mod.collect_diagnostic_bundle(
                self.root,
                self.state_dir,
                reason=reason,
                config_dict=asdict(self.config),
            )
            json_path, md_path = diag_mod.save_crash_bundle(self.state_dir, bundle)
            issue_url = diag_mod.build_github_issue_url(bundle, repo=self.config.github_repo)
            si = bundle['system_info']
            output_lines = [
                f"Diagnostic bundle saved (sig={bundle['error_signature']}): {diag_mod.scrub_sensitive_text(str(md_path))}",
                f"System: {si['os']} | CPU: {si['cpu']} ({si['cpu_cores']} cores) | RAM: {si['ram_avail_mb']}/{si['ram_total_mb']} MB | ProgramFiles={si['in_program_files']}",
                f"GitHub Issue URL: {issue_url}",
            ]
            data = dict(json_path=str(json_path), md_path=str(md_path), signature=bundle['error_signature'], issue_url=issue_url)
        elif verb == 'raw':
            if len(args) < 2:
                raise ValueError('Usage: raw <zone> <engine_command...>')
            zid, shard = self._find_shard_for_target(args[0])
            sub_cmd = ' '.join(args[1:])
            if '\r' in sub_cmd or '\n' in sub_cmd:
                raise ValueError('Multiline raw RCON commands are not allowed.')
            sub_verb = args[1].lower()
            if sub_verb in ('quit', 'exit', 'shutdown', 'stop', 'dedicated'):
                raise ValueError('Use dedicated RCON verbs (`restart`, `status`, `save`, `kick`) instead of `raw` shutdown/dedicated commands.')
            res = shard['host'].cmd(sub_cmd)
            out_list = list(res.get('output') or ())
            output_lines = [f'[{zid}] > {sub_cmd}'] + ([f'  {ln}' for ln in out_list] if out_list else ['  (ok)'])
            data = res
        elif verb == 'conquest':
            target_z = args[0].strip().lower() if args else ''
            output_lines = self.conquest_mgr.format_conquest_status(target_z)
            data = self.conquest_mgr.galaxy_overview()
        elif verb == 'councils':
            csnap = self.council_mgr.summary_snapshot() if hasattr(self, 'council_mgr') and self.council_mgr is not None else {}
            recent = self.council_mgr.recent_book_entries(limit=6) if hasattr(self, 'council_mgr') and self.council_mgr is not None else []
            output_lines = [
                f"Councils enabled={csnap.get('enabled')} mode={csnap.get('autonomy_mode')} cadence={csnap.get('cadence_minutes')}m sittings={csnap.get('stats', {}).get('sittings', 0)}",
            ]
            for e in recent:
                output_lines.append(
                    f"  [{e.get('short_name')}] {e.get('chosen_move')} -> {e.get('outcome')} | Casus: {e.get('casus_belli')}"
                )
            if not recent:
                output_lines.append('  (Influence Book empty; zero frontier pressure yet.)')
            data = dict(summary=csnap, entries=recent)
        elif verb in ('event', 'trigger_event'):
            sub_e = 'start' if verb == 'trigger_event' else (args[0].lower() if args else 'status')
            z_arg = (args[0] if (verb == 'trigger_event' and args) else (args[1] if len(args) >= 2 else '')).strip().lower()
            if sub_e == 'status':
                output_lines = []
                statuses = {}
                for sz, sh in self.shards.items():
                    if z_arg and sz != z_arg:
                        continue
                    em = getattr(sh.get('daemon'), 'event_mgr', None)
                    if em is not None:
                        line = f"[{sz}] {em.status_summary(sh['daemon'])}"
                        output_lines.append(line)
                        statuses[sz] = dict(active_event=em.active_event.get('event_id') if em.active_event else None)
                if not output_lines:
                    output_lines = ['No matching active shard(s) for event status.']
                data = statuses
            elif sub_e == 'start':
                if not z_arg:
                    for sz, sh in self.shards.items():
                        em = getattr(sh.get('daemon'), 'event_mgr', None)
                        if em is not None and em.is_zone_eligible(sh['daemon'])[0]:
                            z_arg = sz
                            break
                zid_e, shard_e = self._find_shard_for_target(z_arg)
                em = getattr(shard_e['daemon'], 'event_mgr', None)
                if em is None:
                    raise ValueError(f'Shard {zid_e} has no GalaxyEventManager.')
                ok_ev, msg_ev = em.start_event(shard_e['daemon'], reason='rcon')
                if not ok_ev:
                    raise ValueError(msg_ev)
                output_lines = [f'[{zid_e}] {msg_ev}']
                data = dict(ok=True, zone=zid_e, event_id=em.active_event['event_id'] if em.active_event else '')
            elif sub_e == 'stop':
                zid_e, shard_e = self._find_shard_for_target(z_arg)
                em = getattr(shard_e['daemon'], 'event_mgr', None)
                cleared = em.cleanup(shard_e['daemon']) if em is not None else False
                output_lines = [f'[{zid_e}] ' + ('Active invasion event stopped and cleaned up.' if cleared else 'No active invasion event.')]
                data = dict(ok=True, zone=zid_e, cleared=cleared)
            else:
                raise ValueError('Usage: event <start|status|stop> [zone]')
        else:
            raise ValueError(f"Unknown RCON command {verb!r}. Type 'help' for available commands.")

        text = '\n'.join(output_lines)
        self.rcon_history.append(dict(ts=round(time.time(), 2), command=raw, ok=success, output=text))
        self.rcon_history = self.rcon_history[-60:]
        result = dict(ok=success, command=raw, output_text=text, data=data)
        if not success:
            result['error'] = text
        return result

    def _drain_rcon_queue(self):
        while True:
            try:
                cmd_line, fut = self._rcon_queue.get_nowait()
            except queue.Empty:
                break
            try:
                deadline = fut.get('deadline')
                if deadline is not None and time.monotonic() >= deadline:
                    fut['result'] = dict(ok=False, error='Command expired before execution.')
                    continue
                fut['result'] = self.execute_rcon(cmd_line, deadline=deadline)
            except Exception as err:
                err_txt = str(err)
                self._record_error('cluster', 'rcon', err_txt)
                self.rcon_history.append(dict(ts=round(time.time(), 2), command=cmd_line, ok=False, output=err_txt))
                self.rcon_history = self.rcon_history[-60:]
                fut['result'] = dict(ok=False, command=cmd_line, output_text=err_txt, error=err_txt)
            finally:
                fut['event'].set()

    def start_rcon_server(self) -> dict:
        """Start localhost-only token-authenticated RCON HTTP server for Launcher & local CLI."""
        if self._rcon_server is not None:
            return dict(host='127.0.0.1', port=self._rcon_port, token=self._rcon_token)
        token = secrets.token_hex(24)
        coord = self

        class RconHandler(BaseHTTPRequestHandler):
            timeout = 5.0

            def setup(self):
                super().setup()
                try:
                    self.request.settimeout(5.0)
                except OSError:
                    pass

            def log_message(self, fmt, *args):
                return

            def _send(self, code, payload):
                raw = json.dumps(payload).encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('X-Frame-Options', 'DENY')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                raw_host = str(self.headers.get('Host') or '').strip().lower()
                srv_port = int(self.server.server_port)
                allowed_hosts = {f'127.0.0.1:{srv_port}', f'localhost:{srv_port}', f'[::1]:{srv_port}'}
                if raw_host not in allowed_hosts:
                    self._send(HTTPStatus.FORBIDDEN, dict(ok=False, error='Forbidden RCON Host header.'))
                    return
                req_tok = str(self.headers.get('X-Rcon-Token') or '')
                if self.client_address[0] != '127.0.0.1' or not req_tok or not hmac.compare_digest(req_tok, token):
                    self._send(HTTPStatus.FORBIDDEN, dict(ok=False, error='Forbidden RCON token or source address.'))
                    return
                if self.path != '/rcon':
                    self._send(HTTPStatus.NOT_FOUND, dict(ok=False, error='Unknown RCON route.'))
                    return
                cl_hdr = self.headers.get('Content-Length')
                try:
                    length = int(cl_hdr) if cl_hdr is not None else 0
                except ValueError:
                    self._send(HTTPStatus.BAD_REQUEST, dict(ok=False, error='Invalid Content-Length header.'))
                    return
                if length < 0:
                    self._send(HTTPStatus.BAD_REQUEST, dict(ok=False, error='Negative Content-Length header.'))
                    return
                if length > 16384:
                    self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, dict(ok=False, error='RCON payload exceeds 16 KB limit.'))
                    return
                body_raw = self.rfile.read(length) if length > 0 else b'{}'
                try:
                    body = json.loads(body_raw.decode('utf-8')) if body_raw else {}
                except (UnicodeDecodeError, ValueError):
                    self._send(HTTPStatus.BAD_REQUEST, dict(ok=False, error='Invalid JSON.'))
                    return
                if not isinstance(body, dict):
                    self._send(HTTPStatus.BAD_REQUEST, dict(ok=False, error='Expected JSON object.'))
                    return
                cmd_line = str(body.get('command') or '').strip()
                fut = {'event': threading.Event(), 'result': None, 'deadline': time.monotonic() + 20}
                try:
                    coord._rcon_queue.put_nowait((cmd_line, fut))
                except queue.Full:
                    self._send(HTTPStatus.SERVICE_UNAVAILABLE, dict(ok=False, error='RCON command queue full; retry shortly.'))
                    return
                coord._wake_event.set()
                if not fut['event'].wait(timeout=25.0):
                    self._send(HTTPStatus.GATEWAY_TIMEOUT, dict(ok=False, error='RCON command timed out waiting for cluster step.'))
                    return
                res = fut['result'] or dict(ok=False, error='No RCON result.')
                self._send(HTTPStatus.OK if res.get('ok') else HTTPStatus.BAD_REQUEST, res)

        req_port = int(getattr(self.config, 'rcon_port', 0) or 0)
        srv = ThreadingHTTPServer(('127.0.0.1', req_port), RconHandler)
        self._rcon_server = srv
        self._rcon_token = token
        self._rcon_port = int(srv.server_port)
        self._rcon_thread = threading.Thread(target=srv.serve_forever, kwargs=dict(poll_interval=0.1), name='ClusterRconServer', daemon=True)
        self._rcon_thread.start()
        info = dict(host='127.0.0.1', port=self._rcon_port, token=self._rcon_token, pid=os.getpid())
        rcon_path = self.state_dir / 'rcon.json'
        rcon_tmp = rcon_path.with_suffix('.tmp')
        rcon_tmp.write_text(json.dumps(info, indent=2), encoding='utf-8')
        os.replace(rcon_tmp, rcon_path)
        try:
            os.chmod(rcon_path, 0o600)
        except OSError:
            pass
        return info

    def all_procs_alive(self) -> bool:
        if self.gateway_zone not in self.shards:
            return False
        for zone, shard in list(self.shards.items()):
            proc = shard.get('proc')
            if proc is not None and proc.poll() is not None:
                if shard.get('restart_uncertain') and zone != self.gateway_zone:
                    restart.retire(self, zone, shard)
                    continue
                return False
        return True

    def shutdown(self):
        def areas():
            return [(key, shard['daemon']) for key, shard in self.shards.items() if shard]
        return self._shutdown.finish(areas, self._shutdown_hosts)

    def _shutdown_hosts(self):
        with self._transit.redirect_gate, self._boot_lock:
            self._closing = True
            booting_items = self._transit.close()
        for ticket in booting_items:
            self._transit.retire(ticket, self._close_shard)
        try:
            self._boot_executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        try:
            self._step_executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        try:
            self.directory_publisher.unregister()
        except Exception:
            pass
        if self._rcon_server is not None:
            try:
                self._rcon_server.shutdown()
                self._rcon_server.server_close()
            except Exception:
                pass
            self._rcon_server = None
            self._rcon_port = 0
            try:
                rcon_file = self.state_dir / 'rcon.json'
                if rcon_file.exists():
                    rcon_file.unlink()
            except OSError:
                pass
        if self._udp_mux is not None:
            try:
                self._udp_mux.stop()
            except Exception:
                pass
            self._udp_mux = None
        active_shards = []
        for zid in list(self.shards.keys()):
            shard = self.shards.pop(zid, None)
            if shard:
                active_shards.append(shard)
                host = shard.get('host')
                if host is not None:
                    try:
                        host.cmd('dedicated shutdown')
                    except Exception:
                        pass
        for shard in active_shards:
            self._close_shard(shard, shutdown_sent=True)
        if getattr(self, 'caravan_sim', None) is not None:
            try:
                self.caravan_sim.close()
            except Exception:
                pass
            self.caravan_sim = None
        if hasattr(self.ai_router, 'shutdown'):
            self.ai_router.shutdown(wait=False)
        if getattr(self, 'cluster_store', None) is not None:
            try:
                self.cluster_store.close()
            except Exception:
                pass
        if self.isolated_runtime:
            eng_mod._discard_engine_copies(wait=15)

    stop = shutdown
