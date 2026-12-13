"""Sanitized System Telemetry, Writeable-State Fallback & GitHub Crash Reporter.

Solves two problems discovered on real Mini PC deployments:
1. Installs inside UAC write-protected `C:\\Program Files (x86)\\...` silently
   fail or hit VirtualStore when writing server logs/configs/shards.
   `resolve_sandbox_server_dir(root)` detects read-only roots cleanly and
   redirects mutable server state to `%LOCALAPPDATA%\\KotOR Unscripted\\local\\sandbox-server`.
2. When a dedicated server fails or stalls, operators need rich system telemetry
   (OS, CPU, RAM, GPU, disk, DLLs, Program Files UAC status, config & shard engine logs)
   with ZERO secret leakage:
   - Tier 1 (Zero-Secret Default): Saves a scrubbed crash bundle locally and opens
     a pre-filled GitHub Issue URL in the user's normal signed-in browser.
   - Tier 2 (Optional Unattended Auto-Dump): If the server owner stores a local
     fine-grained GitHub Issues PAT in `github-diag-token.json` or
     `KOTOR_GITHUB_DIAG_TOKEN`, automatically uploads deduplicated, rate-limited
     crash issues to GitHub via the Issues REST API.
"""
import base64
from datetime import datetime, timezone
import ctypes
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path, PureWindowsPath
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import time
from urllib.parse import quote
import urllib.error
import urllib.request

from . import join_code as join_code_mod
from . import locker as locker_mod
from .mmo_server.status_file import read_snapshot

_DIAG_TOKEN_ENTROPY = b'kotor-diag-token-v1'

DEFAULT_GITHUB_REPO = 'KennyG1990/kotor-unscripted'
REPO_SLUG_RE = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')
CORE_AND_VC_DLLS = (
    'SDL3.dll',
    'OpenAL32.dll',
    'GameNetworkingSockets.dll',
    'vcruntime140.dll',
    'msvcp140.dll',
)

_SECRET_PATTERNS = (
    re.compile(r'sk-or-(?:v1-)?[A-Za-z0-9_.-]{8,}', re.IGNORECASE),
    re.compile(r'\bsk-[A-Za-z0-9_-]{16,}\b'),
    re.compile(r'\bgithub_pat_[A-Za-z0-9_]{12,}\b'),
    re.compile(r'\bgh[pousr]_[A-Za-z0-9]{12,}\b'),
    re.compile(r'(--(?:coop-)?(?:password|rcon-token|rejoin-token|api-key)(?:\s+|=))(\S+)', re.IGNORECASE),
    re.compile(
        r'("(?:password|coop_password|rcon_password|token|api_key|rcon_token|rejoin_token|rejoinToken|'
        r'csrf_token|launcher_token|access_token|refresh_token|session_token|auth_token|'
        r'token_dpapi|x-launcher-token|Authorization|secret)"\s*:\s*")([^"]+)(")',
        re.IGNORECASE,
    ),
    re.compile(r'(Authorization\s*:\s*(?:Bearer|Basic|Token)\s+)([^\s"\';,]+)', re.IGNORECASE),
    re.compile(r'((?:X-Launcher-Token|X-API-Key|X-Auth-Token|X-Rcon-Token)\s*:\s*)([^\s"\';,]+)', re.IGNORECASE),
    re.compile(r'(Bearer\s+)([A-Za-z0-9_.-]{10,})', re.IGNORECASE),
    re.compile(r'(https?://[^/\s:@]+:)([^/\s@]+)(@)', re.IGNORECASE),
)
_BENIGN_SECRET_PLACEHOLDERS = frozenset({
    'true', 'false', 'none', 'null', '0', '1', '<set>', '<redacted>', '<redacted_key>', 'redacted', '',
})
_KV_SECRET_RE = re.compile(
    r'(?<![A-Za-z0-9_-])((?:coop_)?password|rcon_password|rcon_token|rejoin_token|rejoinToken|'
    r'api_key|launcher_token|csrf_token|access_token|refresh_token|session_token|auth_token|'
    r'token_dpapi|token|client_secret|secret_key|orkey)(\s*=\s*)([^\s&;,)"\'\]\}]+)',
    re.IGNORECASE,
)


def _scrub_kv_secret_match(match: re.Match) -> str:
    val = match.group(3)
    if val.strip('"\'').lower() in _BENIGN_SECRET_PLACEHOLDERS:
        return match.group(0)
    return f'{match.group(1)}{match.group(2)}<REDACTED>'
_WIN_HOME_RE = re.compile(r'([A-Za-z]:[\\/]+Users[\\/]+)([^\\/\s"\':;]+)', re.IGNORECASE)
_UNIX_HOME_RE = re.compile(r'(/(?:Users|home)/)([^/\s"\':;]+)')
_IPV4_RE = re.compile(r'(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?![\w.])')


def is_program_files_path(path) -> bool:
    """True when `path` resides inside Windows `Program Files` or `Program Files (x86)`."""
    parts = [p.lower() for p in PureWindowsPath(path).parts]
    return any(p in ('program files', 'program files (x86)') or p.startswith('program files') for p in parts)


def is_dir_writable(path: Path) -> bool:
    """Deterministically verify create/write/delete inside `path` without touching real user files."""
    try:
        target = Path(path)
        target.mkdir(parents=True, exist_ok=True)
        probe = target / f'.write_probe_{os.getpid()}_{time.monotonic_ns()}'
        probe.write_text('ok', encoding='utf-8')
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _fallback_app_data_root() -> Path:
    base = (
        os.environ.get('LOCALAPPDATA')
        or os.environ.get('APPDATA')
        or os.environ.get('XDG_STATE_HOME')
        or tempfile.gettempdir()
    )
    return Path(base) / 'KotOR Unscripted' / 'local' / 'sandbox-server'


def resolve_sandbox_server_dir(root, *, probe_fn=None) -> tuple[Path, bool, str]:
    """Return `(writable_server_dir, is_local_to_root, warning_note)`.

    Falls back to `%LOCALAPPDATA%\\KotOR Unscripted\\local\\sandbox-server` when the
    install folder is UAC write-protected (e.g. `C:\\Program Files (x86)\\...`).
    """
    root_path = Path(root).resolve()
    preferred = root_path / 'local' / 'sandbox-server'
    checker = probe_fn if probe_fn is not None else is_dir_writable
    if checker(preferred):
        note = ''
        if is_program_files_path(root_path):
            note = (
                'Installed inside Program Files; recommended location is '
                '%LOCALAPPDATA%\\Programs\\KotOR Unscripted to avoid Windows UAC restrictions.'
            )
        return preferred, True, note

    fallback = _fallback_app_data_root()
    fallback.mkdir(parents=True, exist_ok=True)
    return (
        fallback,
        False,
        'Install folder is write-protected by Windows UAC (Program Files); '
        f'redirected server runtime state & logs cleanly to {fallback}.',
    )


def _scrub_ipv4_match(match: re.Match) -> str:
    candidate = match.group(1)
    start = match.start(1)
    text = match.string
    if start > 0 and text[start - 1] in ('v', 'V'):
        return candidate
    prefix = text[max(0, start - 16):start].lower()
    if any(prefix.endswith(tok) for tok in ('drv ', 'driver ', 'driver=', 'version ', 'version=', 'ver ', 'build ')):
        return candidate
    if candidate.startswith('10.0.') and text.lower().startswith('10.0.', start):
        # Leave Windows build strings like 10.0.22631.1 intact (also private 10/8 anyway)
        return candidate
    try:
        addr = ipaddress.IPv4Address(candidate)
    except ValueError:
        return candidate
    if addr.is_global and not addr.is_multicast:
        return '<PUBLIC_IP>'
    return candidate


def scrub_sensitive_text(text: str, *, extra_secrets=()) -> str:
    """Deterministically scrub API keys, tokens, passwords, usernames, and public WAN IPs."""
    out = str(text or '')
    if not out:
        return out
    for secret in sorted({str(s) for s in (extra_secrets or ()) if s and len(str(s)) >= 3}, key=len, reverse=True):
        out = out.replace(secret, '<REDACTED>')

    try:
        home_str = str(Path.home())
        if len(home_str) >= 4:
            out = re.compile(re.escape(home_str), re.IGNORECASE).sub('<USER_HOME>', out)
    except Exception:
        pass
    user_env = os.environ.get('USERNAME') or os.environ.get('USER') or ''
    if len(user_env) >= 2:
        out = re.compile(rf'([\\/])({re.escape(user_env)})([\\/])', re.IGNORECASE).sub(r'\1<USER>\3', out)

    out = _WIN_HOME_RE.sub(r'\1<USER>', out)
    out = _UNIX_HOME_RE.sub(r'\1<USER>', out)
    for pat in _SECRET_PATTERNS[:4]:
        out = pat.sub('<REDACTED_KEY>', out)
    out = _SECRET_PATTERNS[4].sub(r'\1<REDACTED>', out)
    out = _SECRET_PATTERNS[5].sub(r'\1<REDACTED>\3', out)
    out = _SECRET_PATTERNS[6].sub(r'\1<REDACTED>', out)
    out = _SECRET_PATTERNS[7].sub(r'\1<REDACTED>', out)
    out = _SECRET_PATTERNS[8].sub(r'\1<REDACTED>', out)
    out = _SECRET_PATTERNS[9].sub(r'\1<REDACTED>\3', out)
    out = _KV_SECRET_RE.sub(_scrub_kv_secret_match, out)
    out = _IPV4_RE.sub(_scrub_ipv4_match, out)
    return out


def _windows_ram_mb() -> tuple[int, int]:
    if os.name != 'nt':
        return _linux_ram_mb()

    class _MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ('dwLength', ctypes.c_uint32),
            ('dwMemoryLoad', ctypes.c_uint32),
            ('ullTotalPhys', ctypes.c_uint64),
            ('ullAvailPhys', ctypes.c_uint64),
            ('ullTotalPageFile', ctypes.c_uint64),
            ('ullAvailPageFile', ctypes.c_uint64),
            ('ullTotalVirtual', ctypes.c_uint64),
            ('ullAvailVirtual', ctypes.c_uint64),
            ('sullAvailExtendedVirtual', ctypes.c_uint64),
        ]

    try:
        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(st)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return int(st.ullTotalPhys // (1024 * 1024)), int(st.ullAvailPhys // (1024 * 1024))
    except Exception:
        pass
    return 0, 0


def _linux_ram_mb(meminfo_path: Path = Path('/proc/meminfo')) -> tuple[int, int]:
    """Read MemTotal and MemAvailable in MB from `/proc/meminfo` cleanly on POSIX."""
    try:
        lines = Path(meminfo_path).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return 0, 0
    kv = {}
    for line in lines:
        if ':' not in line:
            continue
        k, rest = line.split(':', 1)
        parts = rest.strip().split()
        if parts and parts[0].isdigit():
            kv[k.strip()] = int(parts[0])
    total_kb = kv.get('MemTotal', 0)
    avail_kb = kv.get('MemAvailable', kv.get('MemFree', 0))
    return total_kb // 1024, avail_kb // 1024


def _is_windows_admin() -> bool:
    if os.name != 'nt':
        geteuid = getattr(os, 'geteuid', None)
        return bool(geteuid is not None and geteuid() == 0)
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _query_windows_hardware() -> dict:
    if os.name != 'nt':
        return {}
    ps_script = (
        "$cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name); "
        "$gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { "
        "[PSCustomObject]@{ name=$_.Name; driver=$_.DriverVersion } }); "
        "[PSCustomObject]@{ cpu=$cpu; gpus=$gpus } | ConvertTo-Json -Compress"
    )
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        res = subprocess.run(
            ['powershell', '-NoProfile', '-NonInteractive', '-Command', ps_script],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=4.5,
            creationflags=flags,
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout.strip())
            if isinstance(data, dict):
                return data
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return {}


def collect_system_info(root, state_dir=None, *, hw_probe_fn=None) -> dict:
    """Collect privacy-scrubbed host OS, CPU, RAM, GPU, disk, UAC, and install metadata."""
    root_path = Path(root).resolve()
    resolved_dir, root_writable, redirect_note = resolve_sandbox_server_dir(root_path)
    active_state_dir = Path(state_dir).resolve() if state_dir is not None else resolved_dir

    ram_total_mb, ram_avail_mb = _windows_ram_mb()
    hw = hw_probe_fn() if hw_probe_fn is not None else _query_windows_hardware()
    cpu_name = str(hw.get('cpu') or platform.processor() or platform.machine() or 'unknown').strip()
    gpus_raw = hw.get('gpus') or []
    if isinstance(gpus_raw, dict):
        gpus_raw = [gpus_raw]
    gpus = []
    for item in gpus_raw:
        if isinstance(item, dict) and item.get('name'):
            gpus.append(f"{item['name']} (drv {item.get('driver') or '?'})")

    try:
        du = shutil.disk_usage(active_state_dir if active_state_dir.exists() else root_path)
        disk_total_gb = round(du.total / (1024 ** 3), 1)
        disk_free_gb = round(du.free / (1024 ** 3), 1)
    except OSError:
        disk_total_gb = 0.0
        disk_free_gb = 0.0

    manifest = {}
    manifest_path = root_path / 'play' / 'fork' / 'engine.json'
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            manifest = {}

    build_info = {}
    bv_path = root_path / 'build-version.json'
    if bv_path.is_file():
        try:
            build_info = json.loads(bv_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            build_info = {}

    host_dir = root_path / 'play' / 'fork' / 'host'
    engine_bin = 'engine.exe' if os.name == 'nt' else 'engine'
    sys32_dir = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' if os.name == 'nt' else None
    dlls = {}
    if os.name == 'nt':
        for name in CORE_AND_VC_DLLS:
            present = (host_dir / name).is_file()
            if not present and sys32_dir is not None and name in ('vcruntime140.dll', 'msvcp140.dll'):
                present = (sys32_dir / name).is_file()
            dlls[name] = present
    double_nested = (root_path.name.lower() == root_path.parent.name.lower()) if root_path.parent else False

    return dict(
        os=platform.platform(),
        os_release=platform.release(),
        arch=platform.machine(),
        python_version=sys.version.split()[0],
        bundled_python=(root_path / 'python' / 'python.exe').is_file(),
        cpu=cpu_name,
        cpu_cores=os.cpu_count() or 0,
        ram_total_mb=ram_total_mb,
        ram_avail_mb=ram_avail_mb,
        gpus=gpus,
        disk_total_gb=disk_total_gb,
        disk_free_gb=disk_free_gb,
        install_root=scrub_sensitive_text(str(root_path)),
        state_dir=scrub_sensitive_text(str(active_state_dir)),
        in_program_files=is_program_files_path(root_path),
        double_nested_dir=double_nested,
        root_writable=root_writable,
        state_dir_redirected=(not root_writable) or (active_state_dir != root_path / 'local' / 'sandbox-server'),
        storage_warning=scrub_sensitive_text(redirect_note),
        is_admin=_is_windows_admin(),
        engine_exe_present=(host_dir / engine_bin).is_file(),
        engine_sha256=str(manifest.get('sha256') or '')[:16],
        engine_commit=str(manifest.get('source_commit') or '')[:12],
        lab_commit=str(build_info.get('lab_commit') or '')[:12],
        release_tag=str(build_info.get('release_tag') or ''),
        k1_installed=(root_path / 'test-install' / 'chitin.key').is_file(),
        k2_installed=(root_path / 'games' / 'k2' / 'chitin.key').is_file(),
        dlls=dlls,
    )


def _tail_lines(path: Path, limit: int = 55) -> list[str]:
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        return lines[-limit:]
    except OSError:
        return []


def _diagnose_hints(sys_info: dict, reason: str, logs_blob: str) -> list[str]:
    hints = []
    if sys_info.get('in_program_files'):
        hints.append('Installed inside Windows Program Files (UAC-protected); prefer `%LOCALAPPDATA%\\Programs\\KotOR Unscripted`.')
    if sys_info.get('double_nested_dir'):
        hints.append('Double-nested install folder detected (`KotOR Unscripted\\KotOR Unscripted`).')
    if not sys_info.get('engine_exe_present'):
        bin_label = 'play/fork/host/engine.exe' if os.name == 'nt' else 'play/fork/host/engine'
        hints.append(f'`{bin_label}` is missing — re-unpack or Repair installation.')
    missing_dlls = [k for k, ok in (sys_info.get('dlls') or {}).items() if not ok]
    if missing_dlls:
        hints.append('Missing runtime DLLs beside `host/engine.exe`: ' + ', '.join(missing_dlls))
    if not sys_info.get('k1_installed'):
        hints.append('KotOR I data (`test-install/chitin.key`) is missing.')
    combined = f'{reason}\n{logs_blob}'.lower()
    if 'control port did not open' in combined:
        hints.append('Shard control port did not open before timeout — check `engine.log` for OpenGL/GLSL/Audio/filesystem stall.')
    if 'sdl_gl_createcontext' in combined or 'opengl' in combined:
        if os.name == 'nt':
            hints.append('OpenGL context / shader compilation failure — verify iGPU/GPU OpenGL 4.0 driver support.')
        else:
            hints.append('OpenGL context / shader compilation failure — run under `Xvfb` with `LIBGL_ALWAYS_SOFTWARE=1 MESA_GL_VERSION_OVERRIDE=4.0`.')
    if 'alcopendevice' in combined or 'openal' in combined:
        hints.append('Audio device initialization failure in headless mode (requires `ALSOFT_DRIVERS=null`).')
    return hints


def _collect_known_secrets(
    root_path: Path,
    sdir: Path,
    *,
    config_dict: dict | None = None,
    extra_secrets=(),
) -> tuple[str, ...]:
    """Gather all local credential/secret values so diagnostic bundles and ZIPs scrub identically."""
    found: list[str] = [str(s) for s in (extra_secrets or ()) if s and len(str(s)) >= 3]
    seen = set(found)

    def _add(val):
        s = str(val or '').strip()
        if len(s) >= 3 and s not in seen:
            seen.add(s)
            found.append(s)

    # A labelled value in the included log can recur unlabelled in the F12 notes.
    # Keep the same redaction on hosts without an unlocked Windows locker.
    lines = _tail_lines(sdir / 'launcher-server.log', 65)
    if not lines:
        lines = _tail_lines(root_path / 'local' / 'sandbox-server' / 'launcher-server.log', 65)
    for line in lines:
        for match in _KV_SECRET_RE.finditer(line):
            value = match.group(3).strip('"')
            if match.group(1).lower() == 'orkey' and value.lower() not in _BENIGN_SECRET_PLACEHOLDERS:
                _add(value)

    for cfg_obj in (config_dict or {},):
        if isinstance(cfg_obj, dict):
            for key in ('password', 'rcon_password', 'rcon_token', 'token', 'api_key'):
                _add(cfg_obj.get(key))

    for cfg_cand in (sdir / 'server-config.json', root_path / 'local' / 'sandbox-server' / 'server-config.json'):
        if cfg_cand.is_file():
            try:
                loaded = json.loads(cfg_cand.read_text(encoding='utf-8', errors='replace'))
                if isinstance(loaded, dict):
                    for key in ('password', 'rcon_password', 'rcon_token', 'token', 'api_key'):
                        _add(loaded.get(key))
            except (OSError, ValueError):
                pass

    tok_info = load_diag_token_settings(sdir)
    _add(tok_info.get('token'))
    _add(os.environ.get('KOTOR_GITHUB_DIAG_TOKEN'))

    for rcon_cand in (sdir / 'rcon.json', root_path / 'local' / 'sandbox-server' / 'rcon.json'):
        if rcon_cand.is_file():
            try:
                rcon_data = json.loads(rcon_cand.read_text(encoding='utf-8', errors='replace'))
                if isinstance(rcon_data, dict):
                    _add(rcon_data.get('token'))
            except (OSError, ValueError):
                pass

    try:
        lck = locker_mod.Locker(root_path)
        if lck.exists() and not lck.locked():
            opened = lck.open()
            for name in opened.names():
                _add(opened.get(name))
    except Exception:
        pass

    try:
        for rejoin_file in join_code_mod._candidate_rejoin_files(root_path):
            if rejoin_file.is_symlink() or not rejoin_file.is_file():
                continue
            if rejoin_file.stat().st_size > join_code_mod._MAX_REJOIN_STORE_BYTES:
                continue
            raw_obj = json.loads(rejoin_file.read_text(encoding='utf-8', errors='replace'))
            if isinstance(raw_obj, dict):
                for entry in raw_obj.values():
                    if isinstance(entry, dict):
                        _add(entry.get('token'))
    except (OSError, ValueError):
        pass

    return tuple(found)


def collect_diagnostic_bundle(
    root,
    state_dir=None,
    *,
    exit_code=None,
    reason: str = '',
    config_dict: dict | None = None,
    extra_secrets=(),
    hw_probe_fn=None,
) -> dict:
    """Build a complete, deterministically scrubbed crash/error + system-info diagnostic bundle."""
    root_path = Path(root).resolve()
    resolved_dir, _, _ = resolve_sandbox_server_dir(root_path)
    sdir = Path(state_dir).resolve() if state_dir is not None else resolved_dir

    cfg_raw = dict(config_dict or {})
    if not cfg_raw:
        for candidate in (sdir / 'server-config.json', root_path / 'local' / 'sandbox-server' / 'server-config.json'):
            if candidate.is_file():
                try:
                    loaded = json.loads(candidate.read_text(encoding='utf-8'))
                    if isinstance(loaded, dict):
                        cfg_raw = loaded
                        break
                except (OSError, ValueError):
                    pass
    secret_tuple = _collect_known_secrets(root_path, sdir, config_dict=cfg_raw, extra_secrets=extra_secrets)
    if cfg_raw.get('password'):
        cfg_raw['password'] = '<SET>'
    sys_info = collect_system_info(root_path, sdir, hw_probe_fn=hw_probe_fn)

    server_status = read_snapshot(sdir)

    logs = {}
    srv_log_lines = _tail_lines(sdir / 'launcher-server.log', 65)
    if not srv_log_lines:
        srv_log_lines = _tail_lines(root_path / 'local' / 'sandbox-server' / 'launcher-server.log', 65)
    if srv_log_lines:
        logs['launcher-server.log'] = scrub_sensitive_text('\n'.join(srv_log_lines), extra_secrets=secret_tuple)

    if sdir.is_dir():
        shard_dirs = sorted(
            [p for p in sdir.glob('shard_*') if p.is_dir()],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for sh in shard_dirs[:3]:
            ded_lines = _tail_lines(sh / 'dedicated-engine.log', 50)
            if ded_lines:
                logs[f'{sh.name}/dedicated-engine.log'] = scrub_sensitive_text(
                    '\n'.join(ded_lines), extra_secrets=secret_tuple
                )
            eng_lines = _tail_lines(sh / 'host' / 'engine.log', 50)
            if eng_lines:
                logs[f'{sh.name}/host/engine.log'] = scrub_sensitive_text(
                    '\n'.join(eng_lines), extra_secrets=secret_tuple
                )

    # Collect latest progressive LOAD-1 telemetry NDJSON streams (server + client).
    telemetry_candidates = []
    for cand_dir in (sdir, root_path / 'local' / 'sandbox-server', root_path / 'local' / 'player2'):
        if cand_dir.is_dir():
            for tp in cand_dir.glob('load-telemetry-*.ndjson'):
                if tp.is_file():
                    telemetry_candidates.append(tp)
    sbx_clients_dir = root_path / 'local' / 'sandbox-client'
    if sbx_clients_dir.is_dir():
        for tp in sbx_clients_dir.glob('*/load-telemetry-*.ndjson'):
            if tp.is_file():
                telemetry_candidates.append(tp)
    telemetry_candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    seen_telem_names: set[str] = set()
    for tp in telemetry_candidates[:4]:
        tlines = _tail_lines(tp, 120)
        if not tlines:
            continue
        tname = tp.name
        if tname in seen_telem_names:
            tname = f'{tp.parent.name}_{tp.name}'
        seen_telem_names.add(tname)
        logs[tname] = scrub_sensitive_text('\n'.join(tlines), extra_secrets=secret_tuple)

    clean_reason = scrub_sensitive_text(reason, extra_secrets=secret_tuple).strip()
    if not clean_reason:
        for line in reversed(srv_log_lines):
            if any(tok in line for tok in ('Error:', 'Exception', 'RuntimeError', 'TimeoutError', 'FATAL', 'failed')):
                clean_reason = scrub_sensitive_text(line.strip(), extra_secrets=secret_tuple)
                break
    if not clean_reason:
        clean_reason = (
            f'Dedicated Server exited with code {exit_code}'
            if exit_code is not None
            else 'Manual diagnostic dump'
        )

    logs_joined = '\n'.join(logs.values())
    hints = [scrub_sensitive_text(h, extra_secrets=secret_tuple) for h in _diagnose_hints(sys_info, clean_reason, logs_joined)]

    zone = str(cfg_raw.get('zone_id') or server_status.get('gateway_zone') or 'unknown')
    sig_seed = f'{clean_reason}|{zone}|{exit_code}|{sys_info.get("engine_sha256")}'
    error_sig = hashlib.sha256(sig_seed.encode('utf-8', 'replace')).hexdigest()[:12]
    ts_utc = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    cfg_clean_json = scrub_sensitive_text(json.dumps(cfg_raw, indent=2, default=str), extra_secrets=secret_tuple)
    gpu_line = ', '.join(sys_info['gpus']) if sys_info.get('gpus') else 'Unknown / Headless'
    dll_line = ', '.join(f'{k}:{"OK" if v else "MISSING"}' for k, v in (sys_info.get('dlls') or {}).items())

    md_parts = [
        '### KotOR: Unscripted — Server Diagnostic & System Info Report',
        f'- **Timestamp (UTC):** `{ts_utc}`',
        f'- **Signature:** `{error_sig}` | **Exit Code:** `{exit_code}`',
        f'- **Summary / Error:** `{clean_reason[:220]}`',
        '',
        '#### System & Install Environment',
        f'- **OS:** `{sys_info["os"]}` (`{sys_info["arch"]}`)',
        f'- **CPU:** `{sys_info["cpu"]}` ({sys_info["cpu_cores"]} cores)',
        f'- **RAM:** `{sys_info["ram_avail_mb"]} MB free / {sys_info["ram_total_mb"]} MB total`',
        f'- **GPU:** `{gpu_line}`',
        f'- **Disk:** `{sys_info["disk_free_gb"]} GB free / {sys_info["disk_total_gb"]} GB total`',
        f'- **Python:** `{sys_info["python_version"]}` (bundled={sys_info["bundled_python"]})',
        f'- **Install Root:** `{sys_info["install_root"]}` (in_program_files={sys_info["in_program_files"]}, root_writable={sys_info["root_writable"]}, admin={sys_info["is_admin"]})',
        f'- **State Dir:** `{sys_info["state_dir"]}` (redirected={sys_info["state_dir_redirected"]})',
        f'- **Build:** tag=`{sys_info["release_tag"] or "dev"}` lab=`{sys_info["lab_commit"] or "dirty"}` engine=`{sys_info["engine_sha256"] or "missing"}`',
        f'- **Data & DLLs:** k1={sys_info["k1_installed"]} k2={sys_info["k2_installed"]} | `{dll_line}`',
    ]
    if hints:
        md_parts.append('')
        md_parts.append('#### Automated Root-Cause Hints')
        for h in hints:
            md_parts.append(f'- {h}')
    if cfg_raw:
        md_parts.extend([
            '',
            '<details><summary>Sanitized Server Config</summary>',
            '',
            '```json',
            cfg_clean_json,
            '```',
            '</details>',
        ])
    for log_name, log_body in logs.items():
        md_parts.extend([
            '',
            f'<details><summary>{log_name}</summary>',
            '',
            '```text',
            log_body,
            '```',
            '</details>',
        ])

    markdown = scrub_sensitive_text('\n'.join(md_parts), extra_secrets=secret_tuple)
    title_reason = clean_reason.splitlines()[-1][:72]
    issue_title = scrub_sensitive_text(
        f'[Server Diagnostics] {zone}: {title_reason}',
        extra_secrets=secret_tuple,
    )
    return dict(
        timestamp_utc=ts_utc,
        error_signature=error_sig,
        exit_code=exit_code,
        reason=clean_reason,
        hints=hints,
        system_info=sys_info,
        server_config=json.loads(cfg_clean_json) if cfg_raw else {},
        logs=logs,
        issue_title=issue_title,
        markdown=markdown,
    )


def save_crash_bundle(state_dir, bundle: dict, *, keep: int = 20) -> tuple[Path, Path]:
    """Persist scrubbed crash bundle (.json + .md) under `state_dir/crash-reports/` and update latest pointer."""
    sdir = Path(state_dir).resolve()
    reports_dir = sdir / 'crash-reports'
    reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    sig = str(bundle.get('error_signature') or 'manual')[:8]
    stem = f'crash-{stamp}-{sig}'
    json_path = reports_dir / f'{stem}.json'
    md_path = reports_dir / f'{stem}.md'
    json_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    md_path.write_text(str(bundle.get('markdown') or '') + '\n', encoding='utf-8')

    latest = dict(
        json_path=str(json_path),
        md_path=str(md_path),
        error_signature=bundle.get('error_signature', ''),
        timestamp_utc=bundle.get('timestamp_utc', ''),
        reason=bundle.get('reason', ''),
        exit_code=bundle.get('exit_code'),
        issue_url=bundle.get('uploaded_issue_url', ''),
    )
    (sdir / 'latest-crash-report.json').write_text(json.dumps(latest, indent=2) + '\n', encoding='utf-8')

    existing = sorted(reports_dir.glob('crash-*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in existing[max(1, int(keep)):]:
        try:
            stale.unlink(missing_ok=True)
            stale.with_suffix('.md').unlink(missing_ok=True)
        except OSError:
            pass
    return json_path, md_path


def load_latest_crash_report(state_dir) -> dict:
    p = Path(state_dir) / 'latest-crash-report.json'
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def build_github_issue_url(bundle: dict, repo: str = DEFAULT_GITHUB_REPO, *, max_url_len: int = 7800) -> str:
    """Build a zero-secret pre-filled GitHub New Issue URL within safe browser length limits."""
    clean_repo = str(repo or DEFAULT_GITHUB_REPO).strip()
    if not REPO_SLUG_RE.fullmatch(clean_repo):
        clean_repo = DEFAULT_GITHUB_REPO
    title = str(bundle.get('issue_title') or '[Server Diagnostics] Dedicated Server Issue')[:140]
    body = str(bundle.get('markdown') or '')
    base = f'https://github.com/{clean_repo}/issues/new?labels=bug,server-diagnostics&title={quote(title, safe="")}&body='

    budget = max(400, int(max_url_len) - len(base))
    encoded_body = quote(body, safe='')
    if len(encoded_body) <= budget:
        return base + encoded_body

    notice = '\n\n...(truncated for URL length — full sanitized report saved locally / copied to clipboard)...'
    lo, hi = 0, len(body)
    best = ''
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = quote(body[:mid] + notice, safe='')
        if len(cand) <= budget:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return base + best


def _token_file_path(state_dir) -> Path:
    return Path(state_dir).resolve() / 'github-diag-token.json'


def load_diag_token_settings(state_dir) -> dict:
    p = _token_file_path(state_dir)
    out = dict(token='', token_hint='', auto_upload=False, from_env=False)
    env_tok = str(os.environ.get('KOTOR_GITHUB_DIAG_TOKEN') or '').strip()
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                tok = ''
                b64 = str(raw.get('token_dpapi') or '').strip()
                if b64 and sys.platform == 'win32':
                    try:
                        tok = locker_mod._dpapi(base64.b64decode(b64), _DIAG_TOKEN_ENTROPY, False).decode('utf-8').strip()
                    except (ValueError, UnicodeDecodeError, locker_mod.LockerError, OSError):
                        tok = ''
                if not tok:
                    tok = str(raw.get('token') or '').strip()
                out['token'] = tok
                out['auto_upload'] = bool(raw.get('auto_upload', False))
        except (OSError, ValueError):
            pass
    if not out['token'] and env_tok:
        out['token'] = env_tok
        out['from_env'] = True
    if out['token']:
        t = out['token']
        out['token_hint'] = f'{t[:7]}...{t[-4:]}' if len(t) > 12 else '***'
    out['configured'] = bool(out['token'])
    return out


def save_diag_token_settings(state_dir, *, token=None, auto_upload=None, clear_token: bool = False) -> dict:
    sdir = Path(state_dir).resolve()
    sdir.mkdir(parents=True, exist_ok=True)
    current = load_diag_token_settings(sdir)
    next_tok = '' if clear_token else (str(token).strip() if token is not None else ('' if current['from_env'] else current['token']))
    next_auto = current['auto_upload'] if auto_upload is None else bool(auto_upload)
    p = _token_file_path(sdir)
    if sys.platform == 'win32':
        payload = dict(v=1, auto_upload=next_auto)
        if next_tok:
            enc = locker_mod._dpapi(next_tok.encode('utf-8'), _DIAG_TOKEN_ENTROPY, True)
            payload['token_dpapi'] = base64.b64encode(enc).decode('ascii')
    else:
        payload = dict(v=1, token=next_tok, auto_upload=next_auto)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, p)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return load_diag_token_settings(sdir)


def should_auto_upload(state_dir, cfg=None) -> bool:
    st = load_diag_token_settings(state_dir)
    if not st['configured']:
        return False
    return bool(st['auto_upload'] or (cfg is not None and getattr(cfg, 'auto_report_crashes', False)))


def upload_github_issue(
    bundle: dict,
    *,
    repo: str = DEFAULT_GITHUB_REPO,
    token: str,
    state_dir=None,
    opener=None,
    cooldown_sec: float = 600.0,
    max_per_hour: int = 5,
    timeout: float = 10.0,
) -> dict:
    """Upload a scrubbed crash bundle to GitHub Issues API with signature deduplication & rate limiting."""
    clean_tok = str(token or '').strip()
    if not clean_tok:
        return dict(ok=False, error='No GitHub diagnostic token configured.', message='Missing GitHub token.')
    clean_repo = str(repo or DEFAULT_GITHUB_REPO).strip()
    if not REPO_SLUG_RE.fullmatch(clean_repo):
        return dict(ok=False, error=f'Invalid GitHub repo slug: {clean_repo!r}', message='Invalid GitHub repo slug.')

    sig = str(bundle.get('error_signature') or 'manual')
    now = time.time()
    ledger_path = (Path(state_dir).resolve() / 'github-diag-uploads.json') if state_dir is not None else None
    uploads = []
    if ledger_path is not None and ledger_path.is_file():
        try:
            loaded = json.loads(ledger_path.read_text(encoding='utf-8'))
            if isinstance(loaded, list):
                uploads = [u for u in loaded if isinstance(u, dict)]
        except (OSError, ValueError):
            uploads = []

    for item in reversed(uploads):
        if item.get('error_signature') == sig and (now - float(item.get('uploaded_at') or 0)) < float(cooldown_sec):
            return dict(
                ok=True,
                deduplicated=True,
                issue_url=str(item.get('issue_url') or ''),
                issue_number=int(item.get('issue_number') or 0),
                message=f'Same crash signature ({sig}) already uploaded recently; reusing existing issue.',
            )

    recent_hour = [u for u in uploads if (now - float(u.get('uploaded_at') or 0)) < 3600.0]
    if len(recent_hour) >= int(max_per_hour):
        return dict(
            ok=False,
            rate_limited=True,
            error=f'Upload rate limit reached ({max_per_hour}/hour). Use browser issue link instead.',
            message=f'Crash upload rate-limited ({max_per_hour}/hour max).',
        )

    url = f'https://api.github.com/repos/{clean_repo}/issues'
    payload = dict(
        title=str(bundle.get('issue_title') or '[Server Diagnostics] Dedicated Server Crash')[:200],
        body=str(bundle.get('markdown') or '')[:60000],
        labels=['bug', 'server-diagnostics'],
    )
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Accept': 'application/vnd.github+json',
            'Authorization': f'Bearer {clean_tok}',
            'Content-Type': 'application/json',
            'X-GitHub-Api-Version': '2022-11-28',
            'User-Agent': 'KotOR-Unscripted-Diagnostics',
        },
        method='POST',
    )
    open_fn = opener if opener is not None else urllib.request.urlopen
    try:
        with open_fn(req, timeout=float(timeout)) as resp:
            raw = resp.read().decode('utf-8', 'replace')
            data = json.loads(raw) if raw else {}
    except urllib.error.HTTPError as err:
        detail = err.read().decode('utf-8', 'replace')[:240]
        return dict(ok=False, error=f'GitHub API HTTP {err.code}: {detail}', message=f'GitHub API HTTP {err.code}')
    except (OSError, ValueError) as err:
        return dict(ok=False, error=str(err), message=f'GitHub API error: {err}')

    issue_url = str(data.get('html_url') or '')
    issue_num = int(data.get('number') or 0)
    if ledger_path is not None:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        uploads.append(dict(error_signature=sig, issue_url=issue_url, issue_number=issue_num, uploaded_at=round(now, 1)))
        uploads = uploads[-40:]
        ledger_path.write_text(json.dumps(uploads, indent=2) + '\n', encoding='utf-8')
        latest_path = Path(state_dir).resolve() / 'latest-crash-report.json'
        if latest_path.is_file():
            try:
                lat = json.loads(latest_path.read_text(encoding='utf-8'))
                if isinstance(lat, dict):
                    lat['issue_url'] = issue_url
                    lat['issue_number'] = issue_num
                    latest_path.write_text(json.dumps(lat, indent=2) + '\n', encoding='utf-8')
            except (OSError, ValueError):
                pass
    return dict(
        ok=True,
        deduplicated=False,
        issue_url=issue_url,
        issue_number=issue_num,
        message=f'Uploaded diagnostic issue #{issue_num} to {clean_repo}.',
    )


def find_latest_f12_reports(root, *, limit: int = 5, bug_report_dirs=None) -> list[dict]:
    """Discover F12 in-game bug report JSONs (`f12-*-report.json`) newest-first."""
    root_path = Path(root).resolve()
    candidates: list[Path] = []
    if bug_report_dirs is not None:
        for d in bug_report_dirs:
            if d:
                candidates.append(Path(d))
    else:
        env_dir = (os.environ.get('KOTOR_BUGREPORT_DIR') or '').strip()
        if env_dir:
            candidates.append(Path(env_dir))
        candidates.extend([
            root_path / 'bug-reports',
            root_path / 'local' / 'bug-reports',
            root_path / 'play' / 'fork' / 'host' / 'bug-reports',
            root_path / 'play' / 'fork' / 'join' / 'bug-reports',
        ])

    seen_dirs: set[Path] = set()
    hits: list[tuple[float, str, Path]] = []
    for d in candidates:
        try:
            resolved = d.resolve()
        except OSError:
            resolved = d
        if resolved in seen_dirs or not resolved.is_dir():
            continue
        seen_dirs.add(resolved)
        for rep in resolved.glob('f12-*-report.json'):
            if not rep.is_file():
                continue
            try:
                mtime = rep.stat().st_mtime
            except OSError:
                mtime = 0.0
            stem = rep.name[:-len('-report.json')]
            hits.append((mtime, stem, rep))

    hits.sort(key=lambda item: (item[0], item[1]), reverse=True)
    out: list[dict] = []
    for mtime, stem, rep in hits[:max(1, int(limit or 5))]:
        shot = None
        for shot_name in (f'{stem}.tga', f'{stem}-screenshot.tga', f'{stem}.png'):
            cand = rep.parent / shot_name
            if cand.is_file():
                shot = cand
                break
        out.append({
            'stem': stem,
            'report_path': rep,
            'screenshot_path': shot,
            'mtime': mtime,
        })
    return out


def _render_tga_to_png_bytes(tga_path: Path) -> bytes | None:
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(tga_path) as img:
            buf = io.BytesIO()
            img.save(buf, format='PNG', optimize=True)
            return buf.getvalue()
    except Exception:
        return None


def export_bug_report_zip(
    root,
    *,
    note: str = '',
    bug_report_dirs=None,
    out_dir=None,
    server_dir=None,
    keep: int = 20,
    max_bytes: int = 20 * 1024 * 1024,
    extra_secrets=(),
) -> dict:
    """Package scrubbed diagnostics, logs, latest F12 breadcrumbs, and PNG screenshot into a `.zip`."""
    root_path = Path(root).resolve()
    sdir = Path(server_dir).resolve() if server_dir is not None else resolve_sandbox_server_dir(root_path)[0]
    bundle = collect_diagnostic_bundle(root_path, sdir, reason=note, extra_secrets=extra_secrets)
    secrets = list(_collect_known_secrets(root_path, sdir, extra_secrets=extra_secrets))

    f12_hits = find_latest_f12_reports(root_path, limit=3, bug_report_dirs=bug_report_dirs)
    latest_f12 = f12_hits[0] if f12_hits else None

    target_dir = Path(out_dir).resolve() if out_dir is not None else (root_path / 'local' / 'bug-reports')
    if not is_dir_writable(target_dir):
        target_dir = sdir / 'bug-reports'
    target_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    sig = str(bundle.get('error_signature') or 'manual')[:8]
    zip_name = f'bug-report-{stamp}-{sig}.zip'
    zip_path = target_dir / zip_name
    counter = 1
    while zip_path.exists():
        counter += 1
        zip_name = f'bug-report-{stamp}-{sig}-{counter}.zip'
        zip_path = target_dir / zip_name

    members_written: list[str] = []
    screenshot_included = False
    f12_stem = latest_f12['stem'] if latest_f12 else ''

    # Build scrubbed JSON payload for bundle summary
    bundle_payload = dict(bundle)
    bundle_payload['note'] = scrub_sensitive_text(str(note or ''), extra_secrets=secrets)
    bundle_json_text = scrub_sensitive_text(
        json.dumps(bundle_payload, indent=2, ensure_ascii=False) + '\n',
        extra_secrets=secrets,
    )
    readme_text = scrub_sensitive_text(
        str(bundle.get('markdown') or '') + '\n',
        extra_secrets=secrets,
    )

    entries: list[tuple[str, bytes]] = [
        ('README.md', readme_text.encode('utf-8')),
        ('diagnostic-bundle.json', bundle_json_text.encode('utf-8')),
    ]

    for log_name, log_body in (bundle.get('logs') or {}).items():
        safe_name = re.sub(r'[^A-Za-z0-9._-]+', '_', str(log_name)) or 'engine.log'
        clean_log = scrub_sensitive_text(str(log_body or ''), extra_secrets=secrets)
        entries.append((f'logs/{safe_name}', clean_log.encode('utf-8')))

    if latest_f12 is not None:
        raw_rep = latest_f12['report_path'].read_text(encoding='utf-8', errors='replace')
        clean_rep = scrub_sensitive_text(raw_rep, extra_secrets=secrets)
        entries.append((f'f12/{f12_stem}-report.json', clean_rep.encode('utf-8')))

        shot_path = latest_f12.get('screenshot_path')
        if shot_path is not None and shot_path.is_file():
            if shot_path.suffix.lower() == '.png':
                entries.append((f'f12/{f12_stem}.png', shot_path.read_bytes()))
                screenshot_included = True
            else:
                png_bytes = _render_tga_to_png_bytes(shot_path)
                if png_bytes:
                    entries.append((f'f12/{f12_stem}.png', png_bytes))
                    screenshot_included = True
                else:
                    entries.append((f'f12/{shot_path.name}', shot_path.read_bytes()))
                    screenshot_included = True

    total_written = 0
    with zipfile.ZipFile(zip_path, mode='w', compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, raw_bytes in entries:
            if total_written + len(raw_bytes) > max_bytes:
                # Never exceed the bounded max_bytes safety cap cleanly.
                if arcname.startswith('logs/'):
                    continue
                raise ValueError(f'Bug report bundle exceeded {max_bytes} byte limit before {arcname}')
            zf.writestr(arcname, raw_bytes)
            total_written += len(raw_bytes)
            members_written.append(arcname)

    zip_bytes = zip_path.stat().st_size if zip_path.is_file() else 0
    if zip_bytes > max_bytes:
        zip_path.unlink(missing_ok=True)
        raise ValueError(f'Compressed bug report zip {zip_bytes} exceeds limit {max_bytes}')

    if keep > 0:
        existing = sorted(target_dir.glob('bug-report-*.zip'), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
        for old in existing[int(keep):]:
            try:
                old.unlink()
            except OSError:
                pass

    return dict(
        ok=True,
        mode='export_zip',
        zip_path=scrub_sensitive_text(str(zip_path), extra_secrets=secrets),
        filename=zip_name,
        size_bytes=int(zip_bytes),
        members=members_written,
        f12_stem=f12_stem,
        screenshot_included=screenshot_included,
        error_signature=str(bundle.get('error_signature') or ''),
        scrubbed=True,
        markdown=readme_text,
        message=f'Exported sanitized bug report zip: {zip_name} ({len(members_written)} files, {zip_bytes} bytes).',
    )
