"""Hardened One-Click UPnP UDP Port Mapper, LAN IP Detector, Firewall Checker, and Process Memory Telemetry.

Security invariants:
- SSRF Protection: SSDP LOCATION & UPnP control URLs MUST resolve to an RFC 1918 private IPv4 address
  (10/8, 172.16/12, 192.168/16), blocking loopback, link-local / cloud metadata (169.254.169.254), and public URLs.
- XXE Protection: Reject XML bodies containing <!ENTITY or <!DOCTYPE before parsing.
- UDP Game Port Only: UpnpPortMapper strictly allows UDP mappings in [1024, 65535] with a finite lease
  (default 3600s) and best-effort cleanup. Launchers require a current local ownership claim.
  Launcher HTTP & RCON never leave 127.0.0.1.
"""
import atexit
import ctypes
from ctypes import wintypes
import ipaddress
import os
from pathlib import Path
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


MAX_UPNP_XML_BYTES = 65536
SSDP_MULTICAST = ('239.255.255.250', 1900)
UPNP_WAN_SERVICES = (
    'urn:schemas-upnp-org:service:WANIPConnection:2',
    'urn:schemas-upnp-org:service:WANIPConnection:1',
    'urn:schemas-upnp-org:service:WANPPPConnection:1',
)
_RULE_PREFIX = 'KotOR Unscripted UDP '


def detect_lan_ipv4() -> str:
    """Return this machine's primary outbound LAN IPv4 without transmitting any packets."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(('10.255.255.255', 1))
        ip = str(sock.getsockname()[0] or '').strip()
        if ip and not ip.startswith('127.'):
            return ip
    except OSError:
        pass
    finally:
        sock.close()
    return '127.0.0.1'


def mask_ip(ip: str) -> str:
    """Mask the lower octets of an IPv4 address for UI display unless explicitly revealed."""
    parts = str(ip or '').strip().split('.')
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        return f'{parts[0]}.{parts[1]}.***.***'
    return '***' if ip else ''


def is_rfc1918_private_ip(host: str) -> bool:
    """Strictly validate an RFC 1918 private IPv4 literal (blocks loopback, 169.254/16 metadata, IPv6, DNS names)."""
    raw = str(host or '').strip()
    if not raw:
        return False
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return False
    if addr.version != 4 or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:
        return False
    rfc1918_nets = (
        ipaddress.IPv4Network('10.0.0.0/8'),
        ipaddress.IPv4Network('172.16.0.0/12'),
        ipaddress.IPv4Network('192.168.0.0/16'),
    )
    return any(addr in net for net in rfc1918_nets)


def _validate_port(port: int) -> int:
    val = int(port)
    if not (1024 <= val <= 65535):
        raise ValueError(f'Port must be between 1024 and 65535 (got {val}).')
    return val


def process_rss_mb(pid: int) -> float:
    """Return resident working-set memory in MB for `pid` using pure Python stdlib/ctypes."""
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return 0.0
    if pid_int <= 0:
        return 0.0
    if os.name == 'nt':
        try:
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ('cb', wintypes.DWORD),
                    ('PageFaultCount', wintypes.DWORD),
                    ('PeakWorkingSetSize', ctypes.c_size_t),
                    ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t),
                    ('PeakPagefileUsage', ctypes.c_size_t),
                ]

            k32 = ctypes.windll.kernel32
            k32.OpenProcess.restype = wintypes.HANDLE
            k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
            k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
            k32.CloseHandle.argtypes = [wintypes.HANDLE]

            handle = k32.OpenProcess(0x1000 | 0x0400, False, pid_int)
            if not handle:
                return 0.0
            try:
                counters = PROCESS_MEMORY_COUNTERS()
                counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
                if k32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                    return round(float(counters.WorkingSetSize) / (1024.0 * 1024.0), 1)
            finally:
                k32.CloseHandle(handle)
        except Exception:
            return 0.0
        return 0.0
    try:
        statm = Path(f'/proc/{pid_int}/statm').read_text(encoding='utf-8').split()
        pages = int(statm[1]) if len(statm) > 1 else 0
        page_sz = os.sysconf('SC_PAGE_SIZE') if hasattr(os, 'sysconf') else 4096
        return round((pages * page_sz) / (1024.0 * 1024.0), 1)
    except Exception:
        return 0.0


def _xml_escape(text: str) -> str:
    return (
        str(text or '')
        .replace('&', '&amp;')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
        .replace('"', '&quot;')
        .replace("'", '&apos;')
    )


def _safe_parse_xml(raw_xml: str) -> ET.Element:
    low = str(raw_xml or '').upper()
    if '<!ENTITY' in low or '<!DOCTYPE' in low:
        raise ValueError('Rejected unsafe XML descriptor containing DTD/ENTITY declaration.')
    return ET.fromstring(raw_xml)


class UpnpPortMapper:
    """Minimal pure-stdlib UPnP IGD UDP port mapper with strict SSRF & XXE defenses."""

    def __init__(self, *, ssdp_fn=None, http_fn=None):
        self._ssdp_fn = ssdp_fn
        self._http_fn = http_fn
        self._cached_gateway = None

    def _default_ssdp(self, service_type: str, timeout: float) -> list[str]:
        msg = (
            'M-SEARCH * HTTP/1.1\r\n'
            f'HOST: {SSDP_MULTICAST[0]}:{SSDP_MULTICAST[1]}\r\n'
            'MAN: "ssdp:discover"\r\n'
            'MX: 2\r\n'
            f'ST: {service_type}\r\n\r\n'
        ).encode('ascii')
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.settimeout(timeout)
        locations = []
        try:
            sock.sendto(msg, SSDP_MULTICAST)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    data, _addr = sock.recvfrom(8192)
                except OSError:
                    break
                text = data.decode('utf-8', 'replace')
                for line in text.splitlines():
                    if line.lower().startswith('location:'):
                        loc = line.split(':', 1)[1].strip()
                        if loc and loc not in locations:
                            locations.append(loc)
        finally:
            sock.close()
        return locations

    def _default_http(self, url: str, *, method: str = 'GET', body: bytes | None = None, headers: dict | None = None, timeout: float = 3.5) -> tuple[int, str]:
        safe_url, initial_host = self._validated_router_url(url)
        mapper = self

        class _SafeRouterRedirectHandler(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                target = urllib.parse.urljoin(req.full_url, str(newurl or ''))
                mapper._validated_router_url(target, expected_host=initial_host)
                return super().redirect_request(req, fp, code, msg, headers, target)

        opener = urllib.request.build_opener(_SafeRouterRedirectHandler, urllib.request.ProxyHandler({}))
        req = urllib.request.Request(safe_url, data=body, headers=dict(headers or {}), method=method)
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(MAX_UPNP_XML_BYTES + 1)
                if len(raw) > MAX_UPNP_XML_BYTES:
                    raise ValueError('UPnP response exceeded 64 KB limit.')
                return int(getattr(resp, 'status', 200)), raw.decode('utf-8', 'replace')
        except urllib.error.HTTPError as err:
            raw = err.read(MAX_UPNP_XML_BYTES)
            return int(err.code), raw.decode('utf-8', 'replace')

    def _validated_router_url(self, url: str, *, expected_host: str = '') -> tuple[str, str]:
        raw = str(url or '').strip()
        if not raw or any(ch.isspace() or ord(ch) < 32 for ch in raw):
            raise ValueError(f'Rejected invalid UPnP URL: {url!r}')
        parsed = urllib.parse.urlparse(raw)
        if parsed.username is not None or parsed.password is not None or '@' in (parsed.netloc or ''):
            raise ValueError(f'Rejected UPnP URL containing userinfo credentials: {url!r}')
        if parsed.scheme.lower() != 'http' or not parsed.hostname:
            raise ValueError(f'Rejected non-HTTP or hostless UPnP URL: {url!r}')
        host = parsed.hostname
        if not is_rfc1918_private_ip(host):
            raise ValueError(f'Blocked UPnP SSRF target outside RFC1918 LAN: {host!r}')
        if expected_host and host != expected_host:
            raise ValueError(f'Blocked UPnP control URL host mismatch ({host!r} != {expected_host!r}).')
        return parsed.geturl(), host

    def discover_gateway(self, timeout: float = 2.0) -> dict:
        ssdp = self._ssdp_fn or self._default_ssdp
        http = self._http_fn or self._default_http
        last_err = 'No UPnP IGD router discovered on LAN.'
        for service in UPNP_WAN_SERVICES:
            try:
                locs = ssdp(service, timeout)
            except Exception as err:
                last_err = str(err)
                continue
            for loc in locs or ():
                try:
                    safe_loc, router_host = self._validated_router_url(loc)
                    code, xml_text = http(safe_loc, method='GET', timeout=max(2.0, timeout))
                    if code >= 400 or not xml_text:
                        continue
                    root = _safe_parse_xml(xml_text)
                    for svc in root.iter():
                        if not svc.tag.lower().endswith('service'):
                            continue
                        st_text = ''
                        ctrl_text = ''
                        for child in svc:
                            t = child.tag.lower()
                            if t.endswith('servicetype') and child.text:
                                st_text = child.text.strip()
                            elif t.endswith('controlurl') and child.text:
                                ctrl_text = child.text.strip()
                        if st_text in UPNP_WAN_SERVICES and ctrl_text:
                            ctrl_full = urllib.parse.urljoin(safe_loc, ctrl_text)
                            safe_ctrl, _ = self._validated_router_url(ctrl_full, expected_host=router_host)
                            gw = dict(router_host=router_host, service_type=st_text, control_url=safe_ctrl, location=safe_loc)
                            self._cached_gateway = gw
                            return gw
                except ValueError:
                    raise
                except Exception as err:
                    last_err = str(err)
        raise RuntimeError(last_err)

    def _soap_call(self, gw: dict, action: str, inner_xml: str) -> str:
        http = self._http_fn or self._default_http
        stype = gw['service_type']
        envelope = (
            '<?xml version="1.0"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
            f'<s:Body><u:{action} xmlns:u="{_xml_escape(stype)}">{inner_xml}</u:{action}></s:Body>'
            '</s:Envelope>'
        ).encode('utf-8')
        headers = {
            'Content-Type': 'text/xml; charset="utf-8"',
            'SOAPACTION': f'"{stype}#{action}"',
        }
        code, resp_text = http(gw['control_url'], method='POST', body=envelope, headers=headers, timeout=4.0)
        if code >= 400:
            raise RuntimeError(f'Router UPnP {action} failed (HTTP {code}).')
        return resp_text

    def get_external_ip(self, gw: dict) -> str:
        resp_text = self._soap_call(gw, 'GetExternalIPAddress', '')
        low = str(resp_text or '').upper()
        if '<!ENTITY' in low or '<!DOCTYPE' in low:
            raise ValueError('Rejected unsafe XML descriptor containing DTD/ENTITY declaration.')
        try:
            root = _safe_parse_xml(resp_text)
            for elem in root.iter():
                if elem.tag.lower().endswith('newexternalipaddress') and elem.text:
                    return elem.text.strip()
        except ET.ParseError:
            m = re.search(r'<(?:\w+:)?NewExternalIPAddress>\s*([^<\s]+)\s*</', resp_text, re.IGNORECASE)
            if m:
                return m.group(1).strip()
        return ''

    def open_udp_port(self, external_port: int, internal_ip: str, lease_seconds: int = 3600,
                      description: str = 'KotOR-Unscripted-UDP') -> dict:
        port = _validate_port(external_port)
        lease = max(300, min(86400, int(lease_seconds)))
        if not is_rfc1918_private_ip(internal_ip):
            raise ValueError(f'UPnP internal client IP must be RFC1918 private IPv4 (got {internal_ip!r}).')
        gw = self._cached_gateway or self.discover_gateway()
        body = (
            '<NewRemoteHost></NewRemoteHost>'
            f'<NewExternalPort>{port}</NewExternalPort>'
            '<NewProtocol>UDP</NewProtocol>'
            f'<NewInternalPort>{port}</NewInternalPort>'
            f'<NewInternalClient>{_xml_escape(internal_ip)}</NewInternalClient>'
            '<NewEnabled>1</NewEnabled>'
            f'<NewPortMappingDescription>{_xml_escape(description[:48])}</NewPortMappingDescription>'
            f'<NewLeaseDuration>{lease}</NewLeaseDuration>'
        )
        self._soap_call(gw, 'AddPortMapping', body)
        ext_ip = ''
        try:
            ext_ip = self.get_external_ip(gw)
        except Exception:
            ext_ip = ''
        return dict(
            ok=True,
            method='upnp',
            port=port,
            protocol='UDP',
            internal_ip=internal_ip,
            external_ip=ext_ip,
            lease_seconds=lease,
            router_host=gw['router_host'],
            message=f'UPnP opened UDP {port} -> {internal_ip}:{port} (lease {lease}s).',
        )

    def close_udp_port(self, external_port: int) -> dict:
        port = _validate_port(external_port)
        gw = self._cached_gateway or self.discover_gateway()
        body = (
            '<NewRemoteHost></NewRemoteHost>'
            f'<NewExternalPort>{port}</NewExternalPort>'
            '<NewProtocol>UDP</NewProtocol>'
        )
        self._soap_call(gw, 'DeletePortMapping', body)
        return dict(ok=True, port=port, protocol='UDP', message=f'UPnP closed UDP {port}.')


class NetworkAccessManager:
    """Manages safe 1-click UDP forwarding & read-only LAN/Firewall visibility for the Launcher."""

    def __init__(self, *, mapper: UpnpPortMapper | None = None, firewall_runner=None,
                 lan_ip_fn=None, register_atexit: bool = True):
        self.mapper = mapper or UpnpPortMapper()
        self._firewall_runner = firewall_runner
        self._lan_ip_fn = lan_ip_fn or detect_lan_ipv4
        self.launcher_lease = None
        self.upnp_active = False
        self.active_port = 0
        self.external_ip = ''
        self.internal_ip = ''
        self.lease_expires_at = 0.0
        self.last_error = ''
        self._fw_cache = {}  # port -> (checked_ts, bool)
        if register_atexit:
            atexit.register(self.cleanup)

    def cleanup(self):
        if self.launcher_lease is not None:
            return self.launcher_lease.cleanup(self)
        if self.upnp_active and self.active_port:
            try:
                self.disable_access(self.active_port)
            except Exception:
                pass

    def check_windows_firewall_rule(self, port: int, *, use_cache: bool = True) -> bool:
        if os.name != 'nt' and self._firewall_runner is None:
            return False
        port = _validate_port(port)
        now = time.monotonic()
        if use_cache and port in self._fw_cache and (now - self._fw_cache[port][0]) < 60.0:
            return bool(self._fw_cache[port][1])
        rule_name = f'{_RULE_PREFIX}{port}'
        cmd = ['netsh', 'advfirewall', 'firewall', 'show', 'rule', f'name={rule_name}']
        ok = False
        try:
            if self._firewall_runner is not None:
                res = self._firewall_runner('show', port, cmd)
                ok = bool(res)
            else:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3.0)
                ok = (proc.returncode == 0 and rule_name.lower() in (proc.stdout or '').lower())
        except Exception:
            ok = False
        self._fw_cache[port] = (now, ok)
        return ok

    def _add_windows_firewall_rule(self, port: int) -> tuple[bool, str]:
        port = _validate_port(port)
        rule_name = f'{_RULE_PREFIX}{port}'
        add_args = (
            f'advfirewall firewall add rule name="{rule_name}" dir=in action=allow '
            f'protocol=UDP localport={port}'
        )
        if self._firewall_runner is not None:
            res = self._firewall_runner('add', port, ['netsh'] + add_args.split())
            self._fw_cache.pop(port, None)
            return bool(res), ('Firewall rule verified.' if res else 'Firewall rule command declined.')
        if os.name != 'nt':
            return False, 'Windows Firewall rule applies on Windows only.'
        # First check if already present without invoking UAC
        if self.check_windows_firewall_rule(port, use_cache=False):
            return True, f'Firewall rule "{rule_name}" already active.'
        try:
            # Try non-elevated first in case Launcher is already Admin; else ask ShellExecuteW 'runas' (standard Windows UAC prompt).
            proc = subprocess.run(
                ['netsh', 'advfirewall', 'firewall', 'add', 'rule', f'name={rule_name}',
                 'dir=in', 'action=allow', 'protocol=UDP', f'localport={port}'],
                capture_output=True, text=True, timeout=4.0,
            )
            if proc.returncode == 0:
                self._fw_cache.pop(port, None)
                return True, f'Windows Firewall UDP {port} inbound rule created.'
            rc = ctypes.windll.shell32.ShellExecuteW(None, 'runas', 'netsh', add_args, None, 0)
            if int(rc) > 32:
                time.sleep(1.0)
                present = self.check_windows_firewall_rule(port, use_cache=False)
                return present, (
                    f'Windows Firewall UDP {port} rule active.' if present
                    else 'UAC accepted; rule may take a moment or retry Refresh.'
                )
            return False, 'Windows UAC prompt was cancelled or declined.'
        except Exception as err:
            return False, str(err)

    def firewall_cli_hint(self, port: int, *, os_name: str | None = None) -> str:
        port = _validate_port(port)
        target_os = os.name if os_name is None else str(os_name).strip().lower()
        if target_os not in ('nt', 'win32', 'windows'):
            return f'sudo ufw allow {port}/udp comment "KotOR Unscripted Persistent Galaxy"'
        return f'netsh advfirewall firewall add rule name="{_RULE_PREFIX}{port}" dir=in action=allow protocol=UDP localport={port}'

    def enable_one_click_access(self, port: int, *, open_upnp: bool = True, open_firewall: bool = False) -> dict:
        port = _validate_port(port)
        lan_ip = str(self._lan_ip_fn() or '127.0.0.1')
        self.internal_ip = lan_ip
        self.last_error = ''
        notes = []
        fw_ok = self.check_windows_firewall_rule(port, use_cache=False)
        if open_firewall and not fw_ok:
            fw_ok, fw_msg = self._add_windows_firewall_rule(port)
            notes.append(fw_msg)

        if open_upnp:
            try:
                upnp = self.mapper.open_udp_port(port, lan_ip, lease_seconds=3600)
                self.upnp_active = True
                self.active_port = port
                self.external_ip = str(upnp.get('external_ip') or '')
                self.lease_expires_at = time.monotonic() + float(upnp.get('lease_seconds') or 3600)
                notes.append(upnp['message'])
            except Exception as err:
                self.upnp_active = False
                self.last_error = str(err)
                notes.append(f'UPnP unavailable ({err}). LAN IP {lan_ip}:{port} works on your network; for internet friends, forward UDP {port} in your router or use Tailscale/ZeroTier.')
        snap = self.status_snapshot(port)
        snap['ok'] = bool(self.upnp_active or fw_ok or not open_upnp)
        snap['message'] = ' | '.join(notes) if notes else 'Network status updated.'
        return snap

    def disable_access(self, port: int, *, remove_firewall: bool = False) -> dict:
        port = _validate_port(port)
        notes = []
        if self.upnp_active or self.active_port == port:
            try:
                res = self.mapper.close_udp_port(port)
                notes.append(res['message'])
            except Exception as err:
                self.last_error = str(err)
                notes.append(f'UPnP cleanup note: {err}')
        self.upnp_active = False
        self.active_port = 0
        self.lease_expires_at = 0.0
        if remove_firewall:
            rule_name = f'{_RULE_PREFIX}{port}'
            try:
                if self._firewall_runner is not None:
                    self._firewall_runner('delete', port, ['netsh', 'advfirewall', 'firewall', 'delete', 'rule', f'name={rule_name}'])
                elif os.name == 'nt':
                    subprocess.run(['netsh', 'advfirewall', 'firewall', 'delete', 'rule', f'name={rule_name}'],
                                   capture_output=True, text=True, timeout=4.0)
                self._fw_cache.pop(port, None)
            except Exception:
                pass
        snap = self.status_snapshot(port)
        snap['ok'] = True
        snap['message'] = ' | '.join(notes) if notes else f'Closed public UPnP mapping on UDP {port}.'
        return snap

    def status_snapshot(self, port: int) -> dict:
        try:
            p = _validate_port(port)
        except ValueError:
            p = 27016
        lan_ip = str(self._lan_ip_fn() or '127.0.0.1')
        remaining = max(0, int(self.lease_expires_at - time.monotonic())) if self.upnp_active else 0
        return dict(
            lan_ip=lan_ip,
            port=p,
            upnp_active=bool(self.upnp_active and self.active_port == p),
            external_ip=self.external_ip if self.upnp_active else '',
            external_ip_masked=mask_ip(self.external_ip) if (self.upnp_active and self.external_ip) else '',
            lease_remaining_sec=remaining,
            firewall_rule_present=bool((self._fw_cache.get(p) or (0.0, False))[1]),
            firewall_cli_hint=self.firewall_cli_hint(p),
            last_error=self.last_error,
        )
