"""HTTP backend & state machine for the unified KotOR: Unscripted Setup + Verifier + Daily Launcher.

Serves `launcher_ui.html`, the 16-slide convention hype deck (`/slides/*`), and JSON endpoints on `127.0.0.1:<port>` for:
- Multi-game profile catalog (`k1` active, `k2` Coming Soon)
- Source KotOR auto-detection, native Windows folder picker, and background SHA-256 game-data copying
- Deterministic 5-point post-install & pre-launch AI/voice readiness verification (including live LLM smoke ping)
- Guided OpenRouter encrypted key-locker setup, Player2 one-click launch, and live Companion TTS voice test
- Desktop shortcut creation and launching `tools/companion.py --play`
"""
from contextlib import nullcontext
from dataclasses import asdict
from datetime import date
from functools import wraps
import hmac
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
from urllib.parse import parse_qs, urlparse
import urllib.request
import webbrowser

from . import backend
from .mmo_server.status_file import read_snapshot
from . import budget as mod_budget
from . import diagnostics as diag_mod
from . import engine as engine_mod
from . import epilogue
from . import games
from . import github_updater
from . import hype_deck
from . import install_repair
from . import join_code as join_code_mod
from . import mmo_directory as dir_mod
from . import network_access
from . import openrouter_catalog
from . import openrouter_setup
from . import preflight
from . import retire
from . import sandbox as sandbox_mod
from . import sandbox_server as sandbox_srv
from . import server_guard
from .mmo_server import held_recovery
from . import settings as mod_settings
from .society_sim import society_sim_availability
from .locker import Locker, LockerError
from .profile import ProfileStore

UI_HTML_PATH = Path(__file__).resolve().parent / 'launcher_ui.html'


def find_app_browser():
    """Find Microsoft Edge or Chrome on Windows to open a clean chromeless `--app=` desktop window."""
    candidates = []
    for env_key in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        base = os.environ.get(env_key)
        if not base:
            continue
        candidates += [
            Path(base) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe',
            Path(base) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe',
        ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def open_launcher_window(url):
    """Open `url` in a native-feeling chromeless desktop `--app` window (falling back to default browser)."""
    browser = find_app_browser()
    if browser is not None:
        profile_dir = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'KotOR-Unscripted-Launcher-UI'
        args = [
            str(browser),
            f'--app={url}',
            '--window-size=1240,820',
            f'--user-data-dir={profile_dir}',
            '--no-first-run',
            '--disable-extensions',
        ]
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        try:
            return subprocess.Popen(args, close_fds=True, creationflags=flags)
        except OSError:
            pass
    webbrowser.open(url)
    return None


def _is_unc_or_device_path(raw: str) -> bool:
    """Return True if `raw` is a UNC/SMB network path, Win32 device namespace, or contains NUL bytes."""
    text = str(raw or '').strip().strip('"')
    if not text or '\x00' in text:
        return '\x00' in str(raw or '')
    return text.startswith(('\\\\', '//'))


def pick_folder_dialog(initial_dir='', title='Select your Star Wars: Knights of the Old Republic folder'):
    """Open a native Windows folder picker dialog via STA PowerShell (zero external dependencies)."""
    if os.name != 'nt':
        return None
    title_str = str(title or 'Select Folder')
    init_str = str(initial_dir or '')
    if '\x00' in title_str or '\x00' in init_str or _is_unc_or_device_path(init_str):
        return None
    script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "[System.Windows.Forms.Application]::EnableVisualStyles(); "
        "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$dlg.Description = [string]$env:KOTOR_DLG_TITLE; "
        "$dlg.ShowNewFolderButton = $false; "
        "$dlg.AutoUpgradeEnabled = $true; "
        "if ($env:KOTOR_DLG_INIT -and (Test-Path -LiteralPath $env:KOTOR_DLG_INIT)) { $dlg.SelectedPath = $env:KOTOR_DLG_INIT }; "
        "$top = New-Object System.Windows.Forms.Form; $top.TopMost = $true; "
        "if ($dlg.ShowDialog($top) -eq [System.Windows.Forms.DialogResult]::OK) { "
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Write-Output $dlg.SelectedPath }"
    )
    env = dict(os.environ)
    env['KOTOR_DLG_TITLE'] = title_str
    env['KOTOR_DLG_INIT'] = init_str
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        completed = subprocess.run(
            ['powershell', '-NoProfile', '-Sta', '-Command', script],
            capture_output=True, text=True, encoding='utf-8', timeout=180, creationflags=flags, env=env,
        )
        chosen = (completed.stdout or '').strip()
        return chosen or None
    except (OSError, subprocess.SubprocessError):
        return None


def _persist_install_dir_if_packaged(root, *, subkey=r'Software\KotOR Unscripted'):
    """Remember packaged install path in HKCU so future setup updates auto-target it without prompting."""
    if os.name != 'nt':
        return False
    root_path = Path(root).resolve()
    if not ((root_path / 'KotOR Unscripted.exe').is_file() and (root_path / 'build-version.json').is_file()):
        return False
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, str(subkey)) as key:
            winreg.SetValueEx(key, 'InstallDir', 0, winreg.REG_SZ, str(root_path))
        return True
    except OSError:
        return False


def create_desktop_shortcut(root):
    """Create a `KotOR Unscripted.lnk` shortcut on the user's Desktop pointing to the installed launcher."""
    if os.name != 'nt':
        return False, 'Desktop shortcuts are only supported on Windows.'
    root = Path(root).resolve()
    exe_target = root / 'KotOR Unscripted.exe'
    cmd_target = root / 'Play KotOR Unscripted.cmd'
    if exe_target.is_file():
        target = exe_target
        args = ''
    elif cmd_target.is_file():
        target = cmd_target
        args = ''
    else:
        py = root / 'python' / 'python.exe'
        target = py if py.is_file() else Path(sys.executable)
        args = f'"{root / "tools" / "launcher.py"}"'

    desktop = Path(os.environ.get('USERPROFILE', str(Path.home()))) / 'Desktop'
    if not desktop.is_dir():
        return False, f'Desktop folder not found at {desktop}.'
    lnk_path = desktop / 'KotOR Unscripted.lnk'
    ico_path = root / 'kotor_player2' / 'media' / 'unscripted.ico'

    if any('\x00' in str(x) for x in (lnk_path, target, root, args, ico_path)):
        return False, 'Could not create shortcut: invalid NUL byte in path.'

    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$s = $ws.CreateShortcut($env:KOTOR_LNK_PATH); "
        "$s.TargetPath = $env:KOTOR_LNK_TARGET; "
        "$s.WorkingDirectory = $env:KOTOR_LNK_WORKDIR; "
        "if ($env:KOTOR_LNK_ARGS) { $s.Arguments = $env:KOTOR_LNK_ARGS }; "
        "if ($env:KOTOR_LNK_ICON) { $s.IconLocation = ($env:KOTOR_LNK_ICON + ',0') }; "
        "$s.Description = 'Launch KotOR: Unscripted Setup & Companion'; $s.Save()"
    )
    env = dict(os.environ)
    env['KOTOR_LNK_PATH'] = str(lnk_path)
    env['KOTOR_LNK_TARGET'] = str(target)
    env['KOTOR_LNK_WORKDIR'] = str(root)
    env['KOTOR_LNK_ARGS'] = str(args or '')
    env['KOTOR_LNK_ICON'] = str(ico_path) if ico_path.is_file() else ''
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        subprocess.run(['powershell', '-NoProfile', '-Command', ps], check=True, timeout=15, creationflags=flags, env=env)
        return True, f'Shortcut created on Desktop ({lnk_path.name}).'
    except (OSError, subprocess.SubprocessError) as error:
        return False, f'Could not create shortcut: {error}'


def _serialize_game_launch(method):
    """Keep the running check, spawn and registration together for the shared game slot."""
    @wraps(method)
    def launch(self, *args, **kwargs):
        # Preflight also takes the state lock. Keep status and heartbeat requests responsive.
        with self._game_launch_lock:
            with self._lock:
                if self.copy_job['state'] == 'running':
                    raise ValueError('Wait for the game copy or repair to finish before launching.')
            for game_id in games.GAME_PROFILES:
                install_repair.require_clear(self.root, game_id)
            return method(self, *args, **kwargs)
    return launch


class LauncherState:
    """Thread-safe state controller for the Launcher HTTP server."""

    def __init__(self, root, *, client_factory=None, balance_fn=None, voice_client_factory=None,
                 folder_picker=pick_folder_dialog, sandbox_spawner=None,
                 server_spawner=None, client_spawner=None, sandbox_client_factory=None,
                 coop_host_spawner=None, coop_join_spawner=None,
                 coop_relay_spawner=None, coop_control_fn=None,
                 updater=None, network_manager=None, local_rcon_fn=None,
                 sandbox_server_dir=None, sandbox_loopback_only=False):
        self.root = Path(root).resolve()
        self._lock = threading.Lock()
        self._game_launch_lock = threading.RLock()
        self._closing_children = []
        self._client_factory = client_factory
        self._balance_fn = balance_fn
        self._voice_client_factory = voice_client_factory
        self._folder_picker = folder_picker
        self._sandbox_spawner = sandbox_spawner
        self._server_spawner = server_spawner
        self._client_spawner = client_spawner
        self._sandbox_client_factory = sandbox_client_factory
        self._coop_host_spawner = coop_host_spawner
        self._coop_join_spawner = coop_join_spawner
        self._coop_relay_spawner = coop_relay_spawner
        self._coop_control_fn = coop_control_fn
        self.updater = updater if updater is not None else github_updater.GitHubUpdateManager(self.root)
        self.network_manager = network_manager if network_manager is not None else network_access.NetworkAccessManager()
        self._access_lease = server_guard.AccessLease(self.root)
        if isinstance(self.network_manager, network_access.NetworkAccessManager):
            self.network_manager.launcher_lease = self._access_lease
        self._local_rcon_fn = local_rcon_fn
        self.csrf_token = secrets.token_hex(24)
        self._last_github_check = None
        self._last_github_check_ts = 0.0
        self.sandbox_server_proc = None
        self._server_run = None
        self._stop_pending = None
        self._stop_warning = ""
        self._sandbox_loopback_only = bool(sandbox_loopback_only)
        if sandbox_server_dir is not None:
            self._custom_sandbox_server_dir = Path(sandbox_server_dir).resolve()
            self.sandbox_server_dir = self._custom_sandbox_server_dir
            self.root_writable = True
            self.storage_redirect_note = ''
        else:
            self._custom_sandbox_server_dir = None
            (
                self.sandbox_server_dir,
                self.root_writable,
                self.storage_redirect_note,
            ) = diag_mod.resolve_sandbox_server_dir(self.root)
        self._last_captured_exit = None
        self.selected_game = 'k1'
        self.copy_job = dict(
            state='idle',          # idle | running | done | error
            phase='',
            files_done=0,
            files_total=0,
            bytes_done=0,
            bytes_total=0,
            current_file='',
            mb_per_sec=0.0,
            source='',
            destination='',
            error='',
            logs=[],
        )
        self.last_preflight = None
        self._preflight_revision = 0
        self._configuring_ai = False
        self.game_proc = None
        self.game_client_name = ''
        self.game_client_profile_dir = None
        self.game_client_last_exit = None
        self.sandbox_client_telemetry_path = (
            self.sandbox_server_dir / 'load-telemetry-client.ndjson'
            if self._custom_sandbox_server_dir is not None
            else (self.root / 'local' / 'player2' / 'load-telemetry-client.ndjson')
        )
        self.coop_host_proc = None
        self.coop_host_control_port = 0
        self.coop_host_meta = {}
        self.coop_relay_proc = None
        self.coop_relay_addr = ''
        self.coop_join_proc = None
        self.coop_join_meta = {}
        self.companion_panel_url = ''
        self.ui_seen = False
        self.last_ui_heartbeat = time.monotonic()
        if sandbox_server_dir is None:
            _persist_install_dir_if_packaged(self.root)

    def touch_ui_heartbeat(self):
        with self._lock:
            self.ui_seen = True
            self.last_ui_heartbeat = time.monotonic()

    def has_active_children(self) -> bool:
        with self._lock:
            self._closing_children = [p for p in self._closing_children if p.poll() is None]
            closing = bool(self._closing_children)
            copy_running = self.copy_job.get('state') == 'running'
            srv_alive = self.sandbox_server_proc is not None and self.sandbox_server_proc.poll() is None
            game_alive = self.game_proc is not None and self.game_proc.poll() is None
            coop_host_alive = self.coop_host_proc is not None and self.coop_host_proc.poll() is None
            coop_join_alive = self.coop_join_proc is not None and self.coop_join_proc.poll() is None
            coop_relay_alive = self.coop_relay_proc is not None and self.coop_relay_proc.poll() is None
        return bool(closing or copy_running or srv_alive or game_alive or coop_host_alive or coop_join_alive or coop_relay_alive)

    def _preflight_kwargs(self, *, deep_ai=False, game_id=None):
        kw = dict(game_id=game_id or self.selected_game, deep_ai=deep_ai)
        if self._client_factory is not None:
            kw['client_factory'] = self._client_factory
        if self._balance_fn is not None:
            kw['balance_fn'] = self._balance_fn
        if self._voice_client_factory is not None:
            kw['voice_client_factory'] = self._voice_client_factory
        return kw

    def _begin_preflight(self, game_id):
        """Caller holds _lock. Polls can display progress without a second service call."""
        self._preflight_revision += 1
        previous = self.last_preflight
        if previous is not None:
            self.last_preflight = dict(
                game_id=game_id, revision=self._preflight_revision, pending=True,
                deep_ai=False, all_passed=False, thumbs_up=False,
                game_installed=previous['game_installed'] and previous['game_id'] == game_id,
                checks=[dict(id='ai_service', status='pending', label='Checking AI connection', summary='Please wait.')],
            )
        return self._preflight_revision

    def refresh_preflight(self, *, deep_ai=False, game_id=None, expected_revision=None):
        # Never lock across a service call or retry a prompt that may cost credits.
        with self._lock:
            outdated = expected_revision is not None and (
                type(expected_revision) is not int or expected_revision != self._preflight_revision)
            if deep_ai and (self._configuring_ai or outdated):
                return dict(superseded=True)
            revision = self._begin_preflight(game_id or self.selected_game)

        def current():
            with self._lock:
                return revision == self._preflight_revision

        try:
            report = preflight.run_preflight(self.root, prompt_current=current,
                                             **self._preflight_kwargs(deep_ai=deep_ai, game_id=game_id))
        except Exception:
            with self._lock:
                if revision == self._preflight_revision:
                    self.last_preflight = None
            raise
        with self._lock:
            # A launch or installation still needs its own checks. Only the
            # newest request can publish its result to the shared UI.
            if revision != self._preflight_revision:
                return dict(report, revision=revision, superseded=True)
            self.last_preflight = dict(report, revision=revision)
            return self.last_preflight

    def _initial_preflight(self, selected):
        # Passive first polls must never supersede an explicit live check.
        with self._lock:
            revision = self._preflight_revision
        report = preflight.run_preflight(self.root, **self._preflight_kwargs(game_id=selected))
        with self._lock:
            if self.last_preflight is not None:
                return self.last_preflight
            initial = dict(report, revision=revision, passive=True)
            if revision == self._preflight_revision:
                self.last_preflight = initial
            return initial

    def _read_companion_panel_url(self):
        srv = self.root / 'local' / 'player2' / 'server.json'
        if not srv.is_file():
            return ''
        try:
            data = json.loads(srv.read_text(encoding='utf-8'))
            return str(data.get('url') or '')
        except (OSError, ValueError):
            return ''

    def gallery_entries(self):
        """Return active + archived companion chronicles for the Launcher Chronicles modal & HTML exporter."""
        folder = self.root / 'local' / 'player2'
        out = []
        active_file = folder / 'companion.json'
        if active_file.is_file() and not active_file.is_symlink():
            try:
                prof = json.loads(active_file.read_text(encoding='utf-8'))
                if isinstance(prof, dict) and prof.get('sheet'):
                    entry = retire.build_gallery_entry(prof)
                    entry['is_active'] = True
                    entry['parted_at'] = dict(place='Active Campaign', module='')
                    out.append(entry)
            except (OSError, ValueError):
                pass
        for past in reversed(retire.load_gallery(folder)):
            item = dict(past)
            item['is_active'] = False
            out.append(item)
        return out

    def render_chronicle_card(self, index=0):
        entries = self.gallery_entries()
        if not entries:
            raise ValueError('No companion chronicles recorded yet — step into a campaign first!')
        idx = max(0, min(len(entries) - 1, int(index or 0)))
        entry = entries[idx]
        slug = ''.join(ch if ch.isalnum() else '-' for ch in str(entry.get('name') or 'companion').lower()).strip('-') or 'companion'
        return epilogue.render_chronicle_card_html(entry), f'{slug}-chronicle.html'

    def _budget_status(self, chosen):
        """Read today's local joule budget file without triggering network calls."""
        daily_now = float(chosen.get('joules_per_day') or mod_budget.DAILY_JOULES)
        share_now = float(chosen.get('background_share') if chosen.get('background_share') is not None else mod_budget.DAY_BACKGROUND_SHARE)
        spent_now = 0.0
        day_path = self.root / 'local' / 'player2' / 'joules-today.json'
        try:
            day = json.loads(day_path.read_text(encoding='utf-8'))
            if isinstance(day, dict) and day.get('date') == date.today().isoformat():
                calls_spent = float(day.get('calls') or 0) * mod_budget.CALL_JOULES
                fallen = 0.0
                start = day.get('start')
                with self._lock:
                    pf = self.last_preflight
                bal = (pf or {}).get('player2_balance')
                if isinstance(start, (int, float)) and isinstance(bal, (int, float)):
                    fallen = max(0.0, float(start) - float(bal))
                spent_now = round(max(fallen, calls_spent), 1)
        except (OSError, ValueError, TypeError):
            spent_now = 0.0
        exhausted = bool(daily_now and spent_now >= daily_now)
        paused_bg = bool(daily_now and (share_now <= 0 or spent_now >= daily_now * share_now))
        note = ''
        if exhausted:
            note = f"Today's daily budget ({daily_now:g} joules) is used up; companions stay quiet until tomorrow."
        elif paused_bg and share_now <= 0:
            note = 'Background lore is turned off (0% background share); direct chat still works.'
        elif paused_bg:
            note = (
                f'Background lore is paused for today ({spent_now:g} of {daily_now:g} joules spent — '
                f'past the {share_now:.0%} soft cap; direct chat still works).'
            )
        return dict(
            provider=backend.provider(self.root),
            spent_today=spent_now,
            daily=daily_now,
            background_share=share_now,
            background_paused=paused_bg,
            daily_exhausted=exhausted,
            note=note,
        )

    def get_mod_settings(self):
        """Return schema + current global (`settings.json`) and companion (`profile.json`) settings."""
        store = mod_settings.GlobalSettings(self.root)
        chosen = store.snapshot()
        prof_path = self.root / 'local' / 'player2' / 'profile.json'
        prof = ProfileStore(prof_path).snapshot() if prof_path.is_file() else {}
        return dict(
            schema=mod_settings.ui_schema(),
            global_settings=chosen,
            companion=mod_settings.companion_snapshot(prof),
            companion_name=(prof.get('name') or 'Companion'),
            has_companion=bool(prof.get('sheet')),
            budget_status=self._budget_status(chosen),
        )

    def update_mod_settings(self, payload):
        """Validate and persist global + per-companion settings atomically."""
        if not isinstance(payload, dict):
            raise ValueError('Settings request must be a JSON object.')
        store = mod_settings.GlobalSettings(self.root)
        prof_path = self.root / 'local' / 'player2' / 'profile.json'
        prof_path.parent.mkdir(parents=True, exist_ok=True)
        prof_store = ProfileStore(prof_path)
        if payload.get('reset') is True:
            store.reset()
            prof_store.configure(dict(mod_settings.COMPANION_DEFAULTS))
            return dict(
                ok=True,
                message='Restored all mod and companion settings to their defaults.',
                mod_settings=self.get_mod_settings(),
            )
        g_changes = payload.get('global_settings') if 'global_settings' in payload else {}
        c_changes = payload.get('companion') if 'companion' in payload else {}
        if not isinstance(g_changes, dict) or not isinstance(c_changes, dict):
            raise ValueError('Both global_settings and companion must be JSON objects.')
        for key, value in g_changes.items():
            if key not in mod_settings.DEFAULTS:
                raise ValueError(f'Unknown global mod setting: {key!r}.')
            if not any(mod_settings._same_choice(value, opt_val) for opt_val, _ in mod_settings.choices(key)):
                raise ValueError(f'{mod_settings.title(key)} cannot be {value!r}.')
        for key, value in c_changes.items():
            if key not in mod_settings.COMPANION_DEFAULTS:
                raise ValueError(f'Unknown companion setting: {key!r}.')
            if not mod_settings.valid_companion_value(key, value):
                raise ValueError(f'{mod_settings.companion_title(key)} cannot be {value!r}.')
        for key, value in g_changes.items():
            store.set(key, value)
        if c_changes:
            prof_store.configure(c_changes)
        return dict(
            ok=True,
            message='Mod & Companion settings saved.',
            mod_settings=self.get_mod_settings(),
        )

    def snapshot(self):
        with self._lock:
            pf = self.last_preflight
            copy_snap = dict(self.copy_job, logs=list(self.copy_job['logs'][-12:]))
            proc = self.game_proc
            running = proc is not None and proc.poll() is None
            selected = self.selected_game
        if pf is None:
            pf = self._initial_preflight(selected)
        use_or, or_model, or_key = openrouter_setup.chosen(self.root)
        layers, efforts, usd_cap = backend.openrouter_layers_and_efforts(self.root)
        spend = openrouter_catalog.spend_summary(self.root)
        free_gb = round(shutil.disk_usage(self.root).free / (1024 ** 3), 1)
        panel_url = self._read_companion_panel_url() if running else ''
        return dict(
            root=str(self.root),
            selected_game=selected,
            free_gb=free_gb,
            games=games.catalog_snapshot(self.root),
            slides=hype_deck.slides_payload('/slides/'),
            preflight=pf,
            copy_job=copy_snap,
            ai_config=dict(
                provider=backend.provider(self.root),
                use_openrouter=use_or,
                openrouter_model=or_model or openrouter_setup.MODELS[0][0],
                openrouter_model_explicit=or_model,
                openrouter_key_hint=or_key,
                models=[dict(id=m[0], note=m[1], price=m[2]) for m in openrouter_setup.MODELS],
                layers=layers,
                efforts=efforts,
                layer_defs=list(openrouter_catalog.LAYERS),
                usd_hour_cap=usd_cap,
                spend=spend,
                models_status=openrouter_catalog.models_status_text(),
                keys_url=openrouter_setup.KEYS_PAGE,
                player2_url=preflight.PLAYER2_URL,
            ),
            game_running=running,
            client_status=self._client_status_snapshot(),
            companion_panel_url=panel_url,
            chronicles_count=len(self.gallery_entries()),
            mod_settings=self.get_mod_settings(),
            coop_join=self.coop_status_snapshot(),
            sandbox=sandbox_mod.launcher_catalog(self.root, galaxy_mode=self._load_sandbox_cfg().galaxy_mode),
            sandbox_server=self.sandbox_server_snapshot(),
        )

    def inspect_source_folder(self, folder, game_id='k1'):
        raw = str(folder or '').strip().strip('"')
        if not raw:
            return dict(valid=False, path='', reason='Select or paste your KotOR installation folder.')
        if _is_unc_or_device_path(raw):
            return dict(valid=False, path='', reason='Network/UNC paths are not allowed; choose a local drive folder.')
        path = Path(raw)
        reason = games.check_game_source(game_id, path)
        free_bytes = shutil.disk_usage(self.root).free
        needed_gb = games.profile_for(game_id)['estimated_gb'] + games.profile_for(game_id)['headroom_gb']
        return dict(
            valid=(reason is None),
            path=str(path),
            reason=reason or 'Valid Knights of the Old Republic installation ready to copy (read-only).',
            free_gb=round(free_bytes / (1024 ** 3), 1),
            needed_gb=round(needed_gb, 1),
        )

    def start_copy(self, source_folder, *, game_id='k1', repair=False):
        with self._game_launch_lock:
            if self.has_active_children():
                if self.copy_job['state'] == 'running':
                    return dict(started=False, message='Game data copy is already in progress.')
                raise ValueError('Close the game and server before starting a copy or repair.')
            with server_guard.reserve(self.root):
                pass  # Immediate rejection. The worker acquires again for the entire switch.
            return self._start_copy(source_folder, game_id=game_id, repair=repair)

    def _start_copy(self, source_folder, *, game_id='k1', repair=False):
        spec = games.profile_for(game_id)
        if not spec['enabled']:
            raise ValueError(f'{spec["short_title"]} support is Coming Soon.')
        raw_src = str(source_folder or '').strip().strip('"')
        if _is_unc_or_device_path(raw_src):
            raise ValueError('Network/UNC paths are not allowed; choose a local drive folder.')
        src = Path(raw_src)
        reason = games.check_game_source(game_id, src)
        if reason:
            raise ValueError(reason)
        install_repair.require_clear(self.root, game_id)
        dest = install_repair.destination(self.root, game_id)
        with self._lock:
            if self.copy_job['state'] == 'running':
                return dict(started=False, message='Game data copy is already in progress.')
            if dest.exists() and not repair and games.check_game_source(game_id, dest) is None:
                return dict(started=False, already_copied=True, message='Game data is already copied and verified.')
            self.copy_job = dict(
                state='running',
                phase='starting',
                files_done=0,
                files_total=0,
                bytes_done=0,
                bytes_total=0,
                current_file='',
                mb_per_sec=0.0,
                source=str(src),
                destination=str(dest),
                error='',
                logs=[f'Preparing isolated game copy from {src}...'],
            )

        def worker():
            try:
                def log_line(msg):
                    with self._lock:
                        self.copy_job['logs'].append(str(msg))

                def on_prog(ev):
                    elapsed = max(0.001, float(ev.get('elapsed') or 0.001))
                    mb_s = (float(ev.get('bytes_done') or 0) / (1024 ** 2)) / elapsed
                    with self._lock:
                        self.copy_job.update(
                            phase=ev.get('phase', 'copying'),
                            files_done=int(ev.get('files_done') or 0),
                            files_total=int(ev.get('files_total') or 0),
                            bytes_done=int(ev.get('bytes_done') or 0),
                            bytes_total=int(ev.get('bytes_total') or 0),
                            current_file=str(ev.get('current_file') or ''),
                            mb_per_sec=round(mb_s, 1),
                        )

                with server_guard.reserve(self.root):
                    install_repair.copy_verified(self.root, game_id, src, dest, log_line, on_prog)
                with self._lock:
                    self.copy_job['phase'] = 'verifying'
                    self.copy_job['logs'].append('Running 5-point post-install & AI verification...')
                try:
                    self.refresh_preflight(deep_ai=False, game_id=game_id)
                except Exception as error:
                    raise ValueError(f'Game data installed. Post-install verification failed: {error}') from error
                with self._lock:
                    self.copy_job['state'] = 'done'
                    self.copy_job['phase'] = 'done'
            except Exception as error:  # noqa: BLE001
                with self._lock:
                    self.copy_job['state'] = 'error'
                    self.copy_job['error'] = str(error)
                    self.copy_job['logs'].append('Error: ' + str(error))

        threading.Thread(target=worker, name='launcher-copy-worker', daemon=True).start()
        return dict(started=True, message=f'Copying and SHA-256 verifying {spec["short_title"]} game data...')

    def configure_ai(self, payload):
        with self._lock:
            if self._configuring_ai:
                raise ValueError('An AI configuration change is already in progress.')
            self._configuring_ai = True
            revision = self._begin_preflight(self.selected_game)
        try:
            return self._configure_ai(payload)
        finally:
            with self._lock:
                self._configuring_ai = False
                if revision == self._preflight_revision:
                    self.last_preflight = None

    def _configure_ai(self, payload):
        provider = str(payload.get('provider') or 'player2').strip().lower()
        if provider == 'player2':
            openrouter_setup.write_choice(self.root, False)
            pf = self.refresh_preflight(deep_ai=False)
            return dict(ok=True, message='Switched active AI backend to Player2.', preflight=pf)

        if provider != 'openrouter':
            raise ValueError('Provider must be "player2" or "openrouter".')

        model = str(payload.get('model') if 'model' in payload else openrouter_setup.MODELS[0][0]).strip()
        if model and not (backend.MODEL_NAME.fullmatch(model) and '/' in model):
            raise ValueError('Choose a valid OpenRouter model ID (such as anthropic/claude-haiku-5.5).')
        if not model and not payload.get('account_default'):
            model = openrouter_setup.MODELS[0][0]

        layers_arg = openrouter_setup._UNSET
        if payload.get('clear_layers') is True:
            layers_arg = {}
        elif 'layers' in payload:
            raw_layers = payload.get('layers')
            if not isinstance(raw_layers, dict):
                raise ValueError('layers must be a JSON object.')
            for lk, lm in raw_layers.items():
                if lk not in openrouter_catalog.LAYER_BY_KEY:
                    raise ValueError(f'Unknown OpenRouter layer: {lk!r}.')
                if isinstance(lm, str) and lm.strip() and not (backend.MODEL_NAME.fullmatch(lm.strip()) and '/' in lm.strip()):
                    raise ValueError(f'Invalid model ID {lm!r} for layer {lk}.')
            layers_arg = raw_layers

        efforts_arg = openrouter_setup._UNSET
        if payload.get('clear_layers') is True:
            efforts_arg = {}
        elif 'efforts' in payload:
            raw_efforts = payload.get('efforts')
            if not isinstance(raw_efforts, dict):
                raise ValueError('efforts must be a JSON object.')
            for lk, eff in raw_efforts.items():
                if lk not in openrouter_catalog.LAYER_BY_KEY:
                    raise ValueError(f'Unknown OpenRouter layer: {lk!r}.')
                if str(eff or 'auto').strip().lower() not in openrouter_catalog.EFFORTS:
                    raise ValueError(f'Invalid thinking effort {eff!r} for layer {lk}.')
            efforts_arg = raw_efforts

        cap_arg = payload['usd_hour_cap'] if 'usd_hour_cap' in payload else openrouter_setup._UNSET

        raw_key = str(payload.get('api_key') or '').strip()
        locker = Locker(self.root)
        if raw_key:
            try:
                if locker.exists() and not locker.locked():
                    locker.put('openrouter', raw_key)
                elif not locker.exists():
                    locker.put('openrouter', raw_key, new_passphrase='')
                else:
                    passphrase = str(payload.get('passphrase') or '')
                    locker.put('openrouter', raw_key, passphrase=passphrase)
            except LockerError as error:
                raise ValueError(str(error)) from error
        elif not locker.has('openrouter'):
            raise ValueError('Paste or capture your OpenRouter API key first (encrypted in your local key locker).')

        # Validate the key against OpenRouter before committing!
        openrouter_setup.check_key(self.root)
        openrouter_setup.write_choice(
            self.root, True, model,
            layers=layers_arg, efforts=efforts_arg, usd_hour_cap=cap_arg,
        )
        pf = self.refresh_preflight(deep_ai=False)
        chosen_label = model or 'Account Default'
        return dict(ok=True, message=f'OpenRouter key checked. Saved {chosen_label}.', preflight=pf)

    @_serialize_game_launch
    def launch_game(self, *, allow_unverified_ai=False):
        with self._lock:
            if self.game_proc is not None and self.game_proc.poll() is None:
                return dict(ok=True, already_running=True, message='KotOR: Unscripted is already running.')

        pf = self.refresh_preflight(deep_ai=False)
        by_id = {c['id']: c for c in pf['checks']}
        for must_pass in ('engine_integrity', 'runtime_deps', 'game_data', 'workspace_ready'):
            if by_id[must_pass]['status'] != 'pass':
                raise ValueError(f'Cannot launch yet: {by_id[must_pass]["label"]} — {by_id[must_pass]["summary"]}')
        if by_id['ai_service']['status'] == 'fail' and not allow_unverified_ai:
            raise ValueError(
                'AI service is not reachable yet (' + by_id['ai_service']['summary'] + '). '
                'Start Player2 or configure OpenRouter first so your companion has a voice and brain!'
            )

        bundled_py = self.root / 'python' / 'python.exe'
        py_exe = bundled_py if bundled_py.is_file() else Path(sys.executable)
        companion_script = self.root / 'tools' / 'companion.py'
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        log_path = self.root / 'local' / 'player2' / 'launcher-play.log'
        log_path.parent.mkdir(parents=True, exist_ok=True)
        out_handle = log_path.open('ab')
        try:
            proc = subprocess.Popen(
                [str(py_exe), str(companion_script), '--play'],
                cwd=str(self.root),
                stdout=out_handle,
                stderr=subprocess.STDOUT,
                close_fds=True,
                creationflags=flags,
            )
        finally:
            out_handle.close()
        with self._lock:
            self.game_proc = proc
            # A companion game has no Persistent Galaxy client profile.
            self.game_client_name = ''
            self.game_client_profile_dir = None
        return dict(ok=True, pid=proc.pid, message='Launching KotOR: Unscripted! Stepping aboard...')

    @_serialize_game_launch
    def launch_sandbox(self, *, player_name='', class_key='guardian', zone_id=sandbox_mod.DEFAULT_HUB_ZONE_ID, bot_count=16):
        with self._lock:
            if self.game_proc is not None and self.game_proc.poll() is None:
                return dict(ok=True, already_running=True, message='A KotOR: Unscripted session is already running.')

        pf = self.refresh_preflight(deep_ai=False)
        by_id = {c['id']: c for c in pf['checks']}
        for must_pass in ('engine_integrity', 'runtime_deps', 'game_data', 'workspace_ready'):
            if by_id[must_pass]['status'] != 'pass':
                raise ValueError(f'Cannot launch Sandbox yet: {by_id[must_pass]["label"]} — {by_id[must_pass]["summary"]}')

        resolved_name = sandbox_mod.sanitize_player_name(player_name)
        resolved_cls, resolved_zone = sandbox_mod.resolve_player_selection(class_key, zone_id, root=self.root)
        bots = max(0, min(sandbox_mod.MAX_TOTAL_BOTS, int(bot_count)))

        cfg_path = self.root / 'local' / 'player2' / 'sandbox-config.json'
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_payload = dict(
            player_name=resolved_name,
            class_key=resolved_cls.key,
            zone_id=resolved_zone.zone_id,
            bot_count=bots,
        )
        cfg_path.write_text(json.dumps(cfg_payload, indent=2), encoding='utf-8')

        bundled_py = self.root / 'python' / 'python.exe'
        py_exe = bundled_py if bundled_py.is_file() else Path(sys.executable)
        runner_script = self.root / 'tools' / 'sandbox_runner.py'
        cmd = [str(py_exe), str(runner_script), '--play', '--config', str(cfg_path)]

        if self._sandbox_spawner is not None:
            proc = self._sandbox_spawner(cmd, cfg_payload)
        else:
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            log_path = self.root / 'local' / 'player2' / 'launcher-sandbox.log'
            out_handle = log_path.open('ab')
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(self.root),
                    stdout=out_handle,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                    creationflags=flags,
                )
            finally:
                out_handle.close()
        with self._lock:
            self.game_proc = proc
            self.game_client_name = player_name
            safe_folder = ''.join(c if c.isalnum() or c in '-_' else '_' for c in player_name)
            self.game_client_profile_dir = self.root / 'local' / 'sandbox-client' / safe_folder
        return dict(
            ok=True,
            pid=getattr(proc, 'pid', 0),
            resolved=cfg_payload,
            message=(
                f'Dropping {resolved_name} ({resolved_cls.label}) onto {resolved_zone.label} '
                f'with {bots} Galaxy AI travellers...'
            ),
        )

    def _load_sandbox_cfg(self) -> sandbox_srv.SandboxServerConfig:
        if self._custom_sandbox_server_dir is None:
            return sandbox_srv.load_server_config(self.root)
        cfg_path = self.sandbox_server_dir / 'server-config.json'
        if cfg_path.is_file():
            try:
                raw = json.loads(cfg_path.read_text(encoding='utf-8'))
                if isinstance(raw, dict):
                    fields = sandbox_srv.SandboxServerConfig.__dataclass_fields__
                    known = {k: v for k, v in raw.items() if k in fields}
                    return sandbox_srv.SandboxServerConfig(**known).clean()
            except (OSError, ValueError, TypeError):
                pass
        return sandbox_srv.SandboxServerConfig(galaxy_mode=games.default_mmo_galaxy_mode(self.root)).clean()

    def _save_sandbox_cfg(self, cfg: sandbox_srv.SandboxServerConfig):
        if self._custom_sandbox_server_dir is None:
            return sandbox_srv.save_server_config(self.root, cfg)
        cleaned = cfg.clean()
        cfg_path = self.sandbox_server_dir / 'server-config.json'
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(asdict(cleaned), indent=2, allow_nan=False) + '\n', encoding='utf-8')
        return cleaned, cfg_path

    def _server_storage_warning(self, exit_code):
        return (held_recovery.exit_warning(exit_code) or self._stop_warning
                or held_recovery.warning(self.sandbox_server_dir))

    def sandbox_server_snapshot(self):
        from dataclasses import asdict
        with self._lock:
            srv_proc = self.sandbox_server_proc
        srv_running = srv_proc is not None and srv_proc.poll() is None
        exit_code = srv_proc.poll() if (srv_proc is not None and not srv_running) else None
        cfg = self._load_sandbox_cfg()
        live_status = read_snapshot(self.sandbox_server_dir) if srv_running else {}
        log_tail = []
        srv_log = self.sandbox_server_dir / 'launcher-server.log'
        if srv_log.is_file():
            try:
                log_tail = srv_log.read_text(encoding='utf-8', errors='replace').splitlines()[-18:]
            except OSError:
                log_tail = []
        rcon_ready = bool(srv_running and ((self.sandbox_server_dir / 'rcon.json').is_file() or self._local_rcon_fn is not None))
        cli_parts = [
            f'python tools/sandbox_server.py --port {cfg.port}',
            f'--max-players {cfg.max_players} --max-galaxy-players {getattr(cfg, "max_galaxy_players", 64)} --xp-mult {cfg.xp_multiplier}',
            f'--jedi-level {cfg.jedi_unlock_level} --bots {cfg.bot_count}',
        ]
        if cfg.galaxy_mode != 'k1':
            cli_parts.append(f'--galaxy-mode {cfg.galaxy_mode}')
        if cfg.single_port_mux:
            cli_parts.append('--single-port-mux')
        if getattr(cfg, 'public_listing', False):
            cli_parts.append('--public')
        if not getattr(cfg, 'council_enabled', True):
            cli_parts.append('--no-councils')
        elif getattr(cfg, 'council_autonomy_mode', 'directives_only') != 'directives_only':
            cli_parts.append(f'--council-mode {cfg.council_autonomy_mode}')
        if cfg.pvp_enabled:
            cli_parts.append('--pvp')
        if getattr(cfg, 'gear_attunement_enabled', False):
            cli_parts.append('--gear-attunement')
        if getattr(cfg, 'species_traits', False):
            cli_parts.append('--species-traits')
        if getattr(cfg, 'alignment_boons', False):
            cli_parts.append('--alignment-boons')
        if getattr(cfg, 'society_sim_enabled', False):
            cli_parts.append('--society-sim')
        if cfg.password:
            cli_parts.append('--password <REDACTED>')
        if exit_code not in (None, 0, held_recovery.SAVED, held_recovery.FAILED):
            exit_key = (getattr(srv_proc, 'pid', 0), exit_code)
            if self._last_captured_exit != exit_key:
                self._last_captured_exit = exit_key
                try:
                    lat_p = self.sandbox_server_dir / 'latest-crash-report.json'
                    fresh = lat_p.is_file() and (time.time() - lat_p.stat().st_mtime) < 12.0
                    if not fresh:
                        bundle = diag_mod.collect_diagnostic_bundle(
                            self.root,
                            self.sandbox_server_dir,
                            exit_code=exit_code,
                            config_dict=asdict(cfg),
                        )
                        diag_mod.save_crash_bundle(self.sandbox_server_dir, bundle)
                except Exception:
                    pass
        latest_diag = diag_mod.load_latest_crash_report(self.sandbox_server_dir)
        tok_cfg = diag_mod.load_diag_token_settings(self.sandbox_server_dir)
        net_snap = self.network_manager.status_snapshot(cfg.port)
        local_sha = ''
        try:
            local_sha = str(self.updater.current_head() or '')
        except Exception:
            local_sha = ''
        gal_ok, gal_reason, gal_paths = games.validate_galaxy_installs(self.root, cfg.galaxy_mode)
        public_cfg = asdict(cfg)
        has_pw = bool(public_cfg.get('password'))
        public_cfg.pop('password', None)
        public_cfg['has_password'] = has_pw
        return dict(
            running=srv_running,
            pid=getattr(srv_proc, 'pid', 0) if srv_running else 0,
            exit_code=exit_code,
            rcon_ready=rcon_ready,
            has_password=has_pw,
            lan_ip=net_snap['lan_ip'],
            network_access=net_snap,
            github_update=self._last_github_check,
            local_sha=local_sha,
            log_tail=[diag_mod.scrub_sensitive_text(ln, extra_secrets=(cfg.password,)) for ln in log_tail],
            storage_warning=' '.join(filter(None, (self.storage_redirect_note,
                                                     self._server_storage_warning(exit_code)))),
            diagnostics=dict(
                has_crash_report=bool(latest_diag.get('md_path') or latest_diag.get('json_path')),
                latest_report_path=diag_mod.scrub_sensitive_text(str(latest_diag.get('md_path') or '')),
                latest_error_signature=str(latest_diag.get('error_signature') or ''),
                latest_reason=diag_mod.scrub_sensitive_text(str(latest_diag.get('reason') or '')),
                latest_issue_url=str(latest_diag.get('issue_url') or ''),
                github_token_configured=bool(tok_cfg.get('configured')),
                github_token_hint=str(tok_cfg.get('token_hint') or ''),
                auto_upload_enabled=bool(tok_cfg.get('auto_upload') or getattr(cfg, 'auto_report_crashes', False)),
                from_env=bool(tok_cfg.get('from_env')),
            ),
            config=public_cfg,
            society_sim=society_sim_availability(getattr(cfg, 'society_sim_binary', ''), root=self.root),
            status=live_status,
            active_shards=list(live_status.get('active_shards') or []),
            cli_preview=' '.join(cli_parts),
            presets=sandbox_srv.SERVER_PRESETS,
            models=[m[0] for m in openrouter_setup.MODELS],
            galaxy_validation=dict(
                ok=bool(gal_ok),
                reason=str(gal_reason or ''),
                k1_ready=bool(gal_paths.get('k1')),
                k2_ready=bool(gal_paths.get('k2')),
            ),
        )

    def _require_core_install(self, galaxy_mode='k1'):
        mode = sandbox_mod.normalize_galaxy_mode(galaxy_mode)
        pf = self.refresh_preflight(deep_ai=False)
        by_id = {c['id']: c for c in pf['checks']}
        required = ('engine_integrity', 'runtime_deps', 'game_data', 'workspace_ready') if mode in ('k1', 'combined') else ('engine_integrity', 'runtime_deps', 'workspace_ready')
        for must_pass in required:
            if by_id[must_pass]['status'] != 'pass':
                raise ValueError(f'Cannot launch yet: {by_id[must_pass]["label"]} — {by_id[must_pass]["summary"]}')
        if mode in ('k2', 'combined'):
            gal_ok, gal_reason, _ = games.validate_galaxy_installs(self.root, mode)
            if not gal_ok:
                raise ValueError(f'Cannot launch {mode} galaxy yet: {gal_reason or "KotOR II installation missing."}')

    def ping_sandbox_ai(self, payload):
        api_key = str((payload or {}).get('api_key') or '').strip()
        return sandbox_srv.ping_ai_backend(
            self.root,
            payload if isinstance(payload, dict) else {},
            explicit_key=api_key,
            client_factory=self._sandbox_client_factory,
        )

    @_serialize_game_launch
    def start_sandbox_server(self, payload):
        with self._lock:
            previous = self.sandbox_server_proc
            exit_code = previous.poll() if previous is not None else None
        if previous is not None and exit_code is None:
            return dict(ok=True, already_running=True, server=self.sandbox_server_snapshot(),
                        message='Dedicated Sandbox Server is already running.')
        with server_guard.reserve(self.root) as guard:
            if self._stop_pending is not None:
                self._finish_server_stop(self._stop_pending, exit_code)
            elif previous is not None and held_recovery.exit_warning(exit_code):
                self._stop_warning = held_recovery.exit_warning(exit_code)
            # Recheck after acquiring across launchers. A prior repair may have crashed.
            for game_id in games.GAME_PROFILES:
                install_repair.require_clear(self.root, game_id)
            return self._start_guarded_server(payload, guard)

    def _start_guarded_server(self, payload, guard):
        cfg = self._load_sandbox_cfg()
        next_mode = sandbox_mod.normalize_galaxy_mode((payload or {}).get('galaxy_mode', cfg.galaxy_mode) if isinstance(payload, dict) else cfg.galaxy_mode)
        self._require_core_install(galaxy_mode=next_mode)
        if isinstance(payload, dict) and payload.get('preset'):
            preset_val = str(payload.get('preset') or '').strip().lower()
            if preset_val and preset_val != 'custom':
                sandbox_srv.apply_server_preset(cfg, preset_val)
        for key in (
            'server_name', 'port', 'max_players', 'max_galaxy_players', 'password', 'galaxy_mode', 'zone_id', 'bot_count',
            'xp_multiplier', 'jedi_unlock_level', 'camp_respawn_sec', 'chest_respawn_sec',
            'boss_respawn_sec', 'patrol_respawn_sec', 'npc_respawn_sec', 'boss_hp_multiplier',
            'boss_damage_multiplier', 'enemy_hp_multiplier', 'enemy_damage_multiplier',
            'enemy_scaling_per_player', 'credit_multiplier', 'loot_drop_multiplier',
            'vendor_price_multiplier', 'starting_level', 'starting_credits',
            'death_credit_penalty_pct', 'pvp_enabled', 'enforce_raid_attunement',
            'enforce_raid_level_gate', 'gear_attunement_enabled', 'species_traits', 'alignment_boons', 'society_sim_enabled', 'motd',
            'public_host', 'public_listing', 'directory_url', 'idle_shard_ttl_sec', 'single_port_mux',
            'auto_update_enabled', 'github_repo', 'github_branch', 'github_remote_url',
            'ai_provider', 'primary_model', 'fallback_models', 'temperature', 'usd_hour_cap',
            'max_llm_calls_per_hour', 'council_enabled', 'council_autonomy_mode',
            'council_cadence_minutes', 'council_max_llm_calls_per_hour',
        ):
            if isinstance(payload, dict) and key in payload:
                setattr(cfg, key, payload[key])
        if not (isinstance(payload, dict) and 'zone_id' in payload and str(payload.get('zone_id') or '').strip()):
            cfg.zone_id = '301nar' if next_mode == 'k2' else sandbox_mod.DEFAULT_HUB_ZONE_ID
        cfg, cfg_path = self._save_sandbox_cfg(cfg)

        (self.sandbox_server_dir / 'stop-server').unlink(missing_ok=True)
        stale_rcon = self.sandbox_server_dir / 'rcon.json'
        if stale_rcon.exists():
            try:
                stale_rcon.unlink()
            except OSError:
                pass

        bundled_py = self.root / 'python' / 'python.exe'
        py_exe = bundled_py if bundled_py.is_file() else Path(sys.executable)
        script = self.root / 'tools' / 'sandbox_server.py'
        self._access_lease.starting(cfg.port)
        run = server_guard.ServerRun(self.sandbox_server_dir, cfg.port)
        cmd = [str(py_exe), str(script), '--config', str(cfg_path), '--launcher-guard', run.name]
        if self._custom_sandbox_server_dir is not None:
            cmd += ['--state-dir', str(self.sandbox_server_dir)]
        if self._sandbox_loopback_only:
            cmd.append('--loopback-only')
        if self._server_spawner is not None:
            proc = self._server_spawner(cmd, cfg_path)
        else:
            self.sandbox_server_dir.mkdir(parents=True, exist_ok=True)
            log_path = self.sandbox_server_dir / 'launcher-server.log'
            out_handle = log_path.open('ab')
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(self.root),
                    stdin=guard,
                    stdout=out_handle,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
            finally:
                out_handle.close()
        with self._lock:
            self.sandbox_server_proc = proc
            self._server_run = run
        return dict(
            ok=True,
            pid=getattr(proc, 'pid', 0),
            address=f'127.0.0.1:{cfg.port}',
            server=self.sandbox_server_snapshot(),
            message=f'Dedicated Server booting on UDP {cfg.port} ({cfg.galaxy_mode} galaxy, Lv {cfg.jedi_unlock_level} Jedi/Sith gate).',
        )

    def stop_sandbox_server(self):
        with self._game_launch_lock:
            proc = self.sandbox_server_proc
            run = self._server_run
            try:
                exit_code = proc.poll() if proc is not None else None
                if proc is not None and exit_code is None:
                    if run is None:
                        raise server_guard.Unavailable('Cannot identify this server launch.')
                    run.request_stop(self.network_manager)
                    exit_code = proc.wait(timeout=15)
                with server_guard.reserve(self.root):
                    if proc is None:
                        return dict(ok=True, message='No server is running in this launcher.')
                    self._finish_server_stop(proc, exit_code)
                    warning = self._stop_warning
            except (server_guard.Unavailable, OSError, subprocess.SubprocessError) as error:
                if proc is not None and run is not None and self._stop_pending is None:
                    self._stop_pending = proc
                    threading.Thread(target=self._await_server_exit, args=(proc,),
                                     name='launcher-stop-cleanup', daemon=True).start()
                message = ('Server shutdown is unconfirmed. Wait for all areas to close before '
                           'starting another server or repairing. Check local storage access.')
                return dict(ok=False, message=message, error=str(error))
        return dict(ok=not warning, server=self.sandbox_server_snapshot(),
                    message=warning or 'Dedicated Sandbox Server stopped.')

    def _await_server_exit(self, proc):
        # The Stop button disappears when the coordinator exits. Finish late
        # cleanup without relying on another click or blocking the HTTP server.
        while True:
            time.sleep(1)
            with self._game_launch_lock:
                if self._stop_pending is not proc:
                    return
                try:
                    exit_code = proc.poll()
                    if exit_code is None:
                        continue
                    with server_guard.reserve(self.root):
                        self._finish_server_stop(proc, exit_code)
                    return
                except (server_guard.Unavailable, OSError, subprocess.SubprocessError):
                    continue

    def _finish_server_stop(self, proc, exit_code=None):
        if self.sandbox_server_proc is not proc:
            return
        run = self._server_run
        with self._lock:
            self._stop_warning = held_recovery.exit_warning(exit_code)
            if exit_code and not self._stop_warning:
                self._stop_warning = 'Server exited with an error. Check the local server log.'
            self.sandbox_server_proc = None
            self._server_run = None
            self._stop_pending = None
        if run is not None:
            run.finish(self.network_manager)

    def send_sandbox_rcon(self, command: str):
        cmd_line = str(command or '').strip()
        if not cmd_line:
            raise ValueError('Enter an RCON command (type `help` for a list).')
        if len(cmd_line) > 512:
            raise ValueError('RCON command is too long (max 512 chars).')
        if self._local_rcon_fn is not None:
            res = dict(self._local_rcon_fn(cmd_line))
            res.setdefault('command', cmd_line)
            res['server'] = self.sandbox_server_snapshot()
            return res
        rcon_file = self.sandbox_server_dir / 'rcon.json'
        if not rcon_file.is_file():
            raise ValueError('Dedicated Server RCON is not ready yet (start or wait for gateway shard to finish booting).')
        info = json.loads(rcon_file.read_text(encoding='utf-8'))
        url = f"http://127.0.0.1:{int(info['port'])}/rcon"
        req = urllib.request.Request(
            url,
            data=json.dumps(dict(command=cmd_line)).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'X-Rcon-Token': str(info['token'])},
            method='POST',
        )
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=25.0) as resp:
                res = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as err:
            err_body = err.read().decode('utf-8', 'replace')
            try:
                parsed = json.loads(err_body)
                msg = parsed.get('error') or parsed.get('output_text') or err_body
            except ValueError:
                msg = err_body or str(err)
            res = dict(ok=False, command=cmd_line, output_text=str(msg), error=str(msg))
        res['server'] = self.sandbox_server_snapshot()
        return res

    def restart_sandbox_server(self, reason: str = 'Admin restart from Launcher RCON'):
        with self._lock:
            srv_proc = self.sandbox_server_proc
        srv_running = srv_proc is not None and srv_proc.poll() is None
        rcon_file = self.sandbox_server_dir / 'rcon.json'
        if srv_running and (rcon_file.is_file() or self._local_rcon_fn is not None):
            clean_reason = ' '.join(str(reason or 'Admin restart').split())[:140]
            return self.send_sandbox_rcon(f'restart {clean_reason}')
        if srv_running:
            raise ValueError('Restart blocked. Wait for server controls to confirm a save checkpoint.')
        res = self.start_sandbox_server({})
        res['output_text'] = res.get('message', 'Dedicated Server restarted.')
        return res

    def check_github_update(self, *, force: bool = False):
        now = time.monotonic()
        if not force and self._last_github_check is not None and (now - self._last_github_check_ts) < 120.0:
            return dict(self._last_github_check, cached=True)
        cfg_exists = (self.sandbox_server_dir / 'server-config.json').is_file() if self._custom_sandbox_server_dir is not None else sandbox_srv.server_config_path(self.root).is_file()
        if cfg_exists:
            cfg = self._load_sandbox_cfg()
            if getattr(cfg, 'github_repo', '') and hasattr(self.updater, 'github_repo'):
                self.updater.github_repo = cfg.github_repo
            if getattr(cfg, 'github_branch', '') and hasattr(self.updater, 'branch'):
                self.updater.branch = cfg.github_branch
            if getattr(cfg, 'github_remote_url', '') and hasattr(self.updater, 'remote_url'):
                self.updater.remote_url = cfg.github_remote_url
        res = dict(self.updater.check_for_update())
        res['checked_at'] = round(time.time(), 1)
        res['branch'] = getattr(self.updater, 'branch', '')
        res['repo'] = getattr(self.updater, 'github_repo', '')
        self._last_github_check = res
        self._last_github_check_ts = now
        return res

    def apply_github_update(self, *, restart_server: bool = True):
        with self._lock:
            srv_proc = self.sandbox_server_proc
        srv_running = srv_proc is not None and srv_proc.poll() is None
        rcon_file = self.sandbox_server_dir / 'rcon.json'

        if self.updater.is_git_checkout() and srv_running and restart_server and (rcon_file.is_file() or self._local_rcon_fn is not None):
            rcon_res = self.send_sandbox_rcon('update_restart')
            self._last_github_check_ts = 0.0
            chk = self.check_github_update(force=True)
            ok = bool(rcon_res.get('ok'))
            return dict(
                ok=ok,
                updated=bool((rcon_res.get('data') or {}).get('updated', ok)),
                restart_triggered=ok,
                message=rcon_res.get('output_text') or ('Updated and restarted server.' if ok else rcon_res.get('error', '')),
                error='' if ok else str(rcon_res.get('error') or rcon_res.get('output_text') or 'Update & restart failed.'),
                github_update=chk,
                server=self.sandbox_server_snapshot(),
            )

        if srv_running and not restart_server:
            raise ValueError('Use Update & Restart Server while Dedicated Server is running.')

        if srv_running and restart_server:
            raise ValueError('Update blocked. The running server cannot confirm a save checkpoint through this path.')
        upd = dict(self.updater.apply_update())
        self._last_github_check_ts = 0.0
        chk = self.check_github_update(force=True)
        if not upd.get('ok'):
            return dict(
                ok=False,
                updated=False,
                restart_triggered=False,
                old_sha=upd.get('old_sha', ''),
                new_sha=upd.get('new_sha', ''),
                dirty_files=upd.get('dirty_files', []),
                error=upd.get('error') or 'update_failed',
                message=f"GitHub update refused ({upd.get('error')}).",
                github_update=chk,
                server=self.sandbox_server_snapshot(),
            )
        if upd.get('installer_launched'):
            new_tag = str(upd.get('new_tag') or upd.get('new_sha') or 'latest release')
            return dict(
                ok=True,
                updated=True,
                installer_launched=True,
                restart_triggered=True,
                old_sha=upd.get('old_sha', ''),
                new_sha=upd.get('new_sha', ''),
                old_tag=upd.get('old_tag', ''),
                new_tag=new_tag,
                error='',
                message=f'Installing {new_tag} in-place — Launcher will restart shortly...',
                github_update=chk,
                server=self.sandbox_server_snapshot(),
            )
        restarted = False
        if restart_server:
            self.start_sandbox_server({})
            restarted = True
        return dict(
            ok=True,
            updated=bool(upd.get('updated')),
            restart_triggered=restarted,
            old_sha=upd.get('old_sha', ''),
            new_sha=upd.get('new_sha', ''),
            error='',
            message=(
                f"Updated {str(upd.get('old_sha', ''))[:8]} -> {str(upd.get('new_sha', ''))[:8]}"
                + (' and restarted Dedicated Server.' if restarted else '.')
            ),
            github_update=chk,
            server=self.sandbox_server_snapshot(),
        )

    def configure_network_access(self, payload: dict):
        with self._game_launch_lock:
            return self._configure_network_access(payload)

    def _configure_network_access(self, payload):
        body = payload if isinstance(payload, dict) else {}
        action = str(body.get('action') or 'status').strip().lower()
        cfg = self._load_sandbox_cfg()
        if action == 'open':
            cfg.single_port_mux = True
            self._save_sandbox_cfg(cfg)
            upnp = bool(body.get('open_upnp', True))
            with self._access_lease.opening(cfg.port) if upnp else nullcontext():
                res = self.network_manager.enable_one_click_access(
                    cfg.port,
                    open_upnp=upnp,
                    open_firewall=bool(body.get('open_firewall', False)),
                )
        elif action == 'close':
            res = self.network_manager.disable_access(
                cfg.port,
                remove_firewall=bool(body.get('remove_firewall', False)),
            )
        elif action == 'status':
            fw = self.network_manager.check_windows_firewall_rule(cfg.port, use_cache=False)
            res = self.network_manager.status_snapshot(cfg.port)
            res['ok'] = True
            res['firewall_rule_present'] = fw
        else:
            raise ValueError(f'Unknown network access action: {action!r}')
        res['server'] = self.sandbox_server_snapshot()
        return res

    def get_sandbox_diagnostics(self, *, exit_code=None, reason: str = ''):
        cfg = self._load_sandbox_cfg()
        with self._lock:
            srv_proc = self.sandbox_server_proc
        if exit_code is None and srv_proc is not None and srv_proc.poll() is not None:
            exit_code = srv_proc.poll()
        bundle = diag_mod.collect_diagnostic_bundle(
            self.root,
            self.sandbox_server_dir,
            exit_code=exit_code,
            reason=reason,
            config_dict=asdict(cfg),
        )
        issue_url = diag_mod.build_github_issue_url(bundle, repo=cfg.github_repo)
        tok = diag_mod.load_diag_token_settings(self.sandbox_server_dir)
        return dict(
            ok=True,
            bundle=bundle,
            issue_url=issue_url,
            token_configured=bool(tok['configured']),
            token_hint=tok['token_hint'],
            auto_upload_enabled=bool(tok['auto_upload'] or cfg.auto_report_crashes),
            from_env=bool(tok['from_env']),
            storage_warning=self.storage_redirect_note,
        )

    def _latest_server_telemetry_path(self) -> Path | None:
        if not self.sandbox_server_dir.is_dir():
            return None
        candidates = [
            p for p in self.sandbox_server_dir.glob('load-telemetry-*.ndjson')
            if p.is_file() and p.name != 'load-telemetry-client.ndjson'
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return candidates[0]

    def get_load_events(self, *, source: str = 'all', cursor: int = 0, max_events: int = 200) -> dict:
        from kotor_player2 import sandbox_cluster as sbx_clu

        clean_source = str(source or 'all').strip().lower()
        if clean_source not in ('all', 'server', 'client'):
            clean_source = 'all'
        srv_path = self._latest_server_telemetry_path()
        cli_path = self.sandbox_client_telemetry_path if self.sandbox_client_telemetry_path.is_file() else None
        if clean_source == 'server':
            active_path, chosen = srv_path, 'server'
        elif clean_source == 'client':
            active_path, chosen = cli_path, 'client'
        else:
            both = [(p.stat().st_mtime, k, p) for k, p in (('server', srv_path), ('client', cli_path)) if p is not None]
            if both:
                both.sort(key=lambda t: t[0], reverse=True)
                _, chosen, active_path = both[0]
            else:
                active_path, chosen = None, 'server'
        snap = sbx_clu.read_load_telemetry(active_path, cursor=cursor, max_events=max_events)
        return dict(
            ok=True,
            requested_source=clean_source,
            source=chosen,
            stream_file=(active_path.name if active_path is not None else ''),
            server_available=srv_path is not None,
            client_available=cli_path is not None,
            **{k: v for k, v in snap.items() if k != 'ok'},
        )

    def report_sandbox_issue(self, payload: dict, *, opener=None):
        body = payload if isinstance(payload, dict) else {}
        mode = str(body.get('mode') or 'open_browser').strip().lower()
        cfg = self._load_sandbox_cfg()

        if mode == 'save_settings':
            token_val = body.get('token')
            clear_tok = bool(body.get('clear_token', False))
            auto_up = body.get('auto_upload')
            saved_tok = diag_mod.save_diag_token_settings(
                self.sandbox_server_dir,
                token=(str(token_val).strip() if token_val else None),
                auto_upload=auto_up,
                clear_token=clear_tok,
            )
            if auto_up is not None:
                cfg.auto_report_crashes = bool(auto_up)
                self._save_sandbox_cfg(cfg)
            return dict(
                ok=True,
                mode='save_settings',
                token_configured=bool(saved_tok['configured']),
                token_hint=saved_tok['token_hint'],
                auto_upload_enabled=bool(saved_tok['auto_upload']),
                message='Saved diagnostic auto-report settings locally (never synced to public packages).',
                server=self.sandbox_server_snapshot(),
            )

        with self._lock:
            srv_proc = self.sandbox_server_proc
        exit_code = srv_proc.poll() if (srv_proc is not None and srv_proc.poll() is not None) else body.get('exit_code')
        bundle = diag_mod.collect_diagnostic_bundle(
            self.root,
            self.sandbox_server_dir,
            exit_code=exit_code,
            reason=str(body.get('reason') or ''),
            config_dict=asdict(cfg),
        )
        json_path, md_path = diag_mod.save_crash_bundle(self.sandbox_server_dir, bundle)
        issue_url = diag_mod.build_github_issue_url(bundle, repo=cfg.github_repo)

        if mode == 'api_upload':
            tok = str(body.get('token') or diag_mod.load_diag_token_settings(self.sandbox_server_dir).get('token') or '').strip()
            up = diag_mod.upload_github_issue(
                bundle,
                repo=cfg.github_repo,
                token=tok,
                state_dir=self.sandbox_server_dir,
                opener=opener,
            )
            return dict(
                ok=bool(up.get('ok')),
                mode='api_upload',
                issue_url=up.get('issue_url') or issue_url,
                issue_number=int(up.get('issue_number') or 0),
                deduplicated=bool(up.get('deduplicated')),
                markdown=bundle['markdown'],
                saved_path=diag_mod.scrub_sensitive_text(str(md_path)),
                error=up.get('error', ''),
                message=up.get('message', ''),
                server=self.sandbox_server_snapshot(),
            )

        if mode == 'open_browser':
            if body.get('open_browser', True):
                webbrowser.open(issue_url)
            return dict(
                ok=True,
                mode='open_browser',
                issue_url=issue_url,
                markdown=bundle['markdown'],
                saved_path=diag_mod.scrub_sensitive_text(str(md_path)),
                json_path=diag_mod.scrub_sensitive_text(str(json_path)),
                message='Prepared scrubbed diagnostic bundle & opened GitHub Issue form.',
                server=self.sandbox_server_snapshot(),
            )

        if mode == 'export_zip':
            exported = diag_mod.export_bug_report_zip(
                self.root,
                note=str(body.get('note') or body.get('reason') or ''),
                server_dir=self.sandbox_server_dir,
            )
            exported['server'] = self.sandbox_server_snapshot()
            return exported

        raise ValueError(f'Unknown report mode: {mode!r}')

    def get_public_directory(self, *, directory_url: str = '', galaxy_mode: str = '', search: str = '') -> dict:
        cfg = self._load_sandbox_cfg()
        raw_url = str(directory_url or '').strip() or str(getattr(cfg, 'directory_url', '') or '').strip() or dir_mod.DEFAULT_DIRECTORY_URL
        allow_lb = bool(self._sandbox_loopback_only)
        clean_url = dir_mod.validate_directory_url(raw_url, allow_loopback=allow_lb, allow_private=False)
        return dir_mod.fetch_directory(
            clean_url,
            galaxy_mode=galaxy_mode,
            search=search,
            allow_loopback=allow_lb,
            allow_private=False,
        )

    def _is_allowed_external_url(self, url: str) -> bool:
        raw = str(url or '').strip()
        if not raw or len(raw) > 1024 or any(ch.isspace() or ord(ch) < 32 for ch in raw):
            return False
        parsed = urlparse(raw)
        if parsed.username is not None or parsed.password is not None or '@' in (parsed.netloc or ''):
            return False
        scheme = (parsed.scheme or '').lower()
        if scheme not in ('http', 'https'):
            return False
        host = (parsed.hostname or '').lower()
        if not host:
            return False
        if raw in (preflight.PLAYER2_URL, openrouter_setup.KEYS_PAGE):
            return True
        if scheme == 'https' and host == 'github.com':
            cfg_repo = str(getattr(self._load_sandbox_cfg(), 'github_repo', '') or '').strip()
            upd_repo = str(getattr(self.updater, 'github_repo', '') or '').strip()
            for repo_slug in (cfg_repo, upd_repo):
                if repo_slug and '/' in repo_slug and '..' not in repo_slug:
                    if parsed.path == f'/{repo_slug}' or parsed.path.startswith(f'/{repo_slug}/'):
                        return True
            return False
        if scheme == 'http' and host in ('127.0.0.1', 'localhost'):
            try:
                port = parsed.port
            except ValueError:
                return False
            return port is not None and 1 <= int(port) <= 65535
        return False

    def _client_status_snapshot(self):
        with self._lock:
            proc = self.game_proc
            pname = self.game_client_name
            pdir = self.game_client_profile_dir
        running = proc is not None and proc.poll() is None
        exit_code = proc.poll() if (proc is not None and not running) else None
        logs = [self.root / 'local' / 'player2' / 'launcher-client.log']
        if pdir is not None:
            logs.append(Path(pdir) / 'engine.log')
        elif pname:
            safe_folder = ''.join(c if c.isalnum() or c in '-_' else '_' for c in pname)
            logs.append(self.root / 'local' / 'sandbox-client' / safe_folder / 'engine.log')
        rej = engine_mod.parse_client_reject_from_log(logs) if (proc is not None or any(Path(lp).is_file() for lp in logs)) else {'reason': '', 'message': ''}
        err_msg = str(rej.get('message') or '')
        if not running and exit_code not in (None, 0) and not err_msg:
            err_msg = f'Client process exited with code {exit_code}.'
        return {
            'running': bool(running),
            'pid': int(getattr(proc, 'pid', 0) or 0) if proc is not None else 0,
            'player_name': pname,
            'exit_code': exit_code,
            'reject_reason': str(rej.get('reason') or ''),
            'error_message': err_msg,
        }

    @_serialize_game_launch
    def connect_sandbox_client(self, payload):
        with self._lock:
            if self.game_proc is not None and self.game_proc.poll() is None:
                return dict(ok=True, already_running=True, message='A KotOR: Unscripted client is already running.')
        body = payload if isinstance(payload, dict) else {}
        address, invite_mode = sandbox_mod.parse_server_invite(body.get('address') or '')
        if not address:
            raise ValueError('Enter a server IP:Port (or join code) to connect.')
        galaxy_mode = sandbox_mod.normalize_galaxy_mode(
            invite_mode or body.get('galaxy_mode') or self._load_sandbox_cfg().galaxy_mode
        )
        self._require_core_install(galaxy_mode=galaxy_mode)
        player_name = sandbox_mod.sanitize_player_name(body.get('player_name') or 'Wanderer')
        password = str(body.get('password') or '').strip()
        base_class = str(body.get('base_class') or 'soldier').strip().lower()
        raw_start = str(body.get('start_zone') or '').strip().lower()
        start_zone = sandbox_mod.resolve_starting_zone(raw_start) if raw_start else ''
        if raw_start and start_zone is None:
            raise ValueError(f'Unknown starting zone: {raw_start!r}')
        if start_zone and start_zone != 'choose':
            start_spec = sandbox_mod.ZONE_BY_ID.get(start_zone)
            if start_spec is not None:
                if start_spec.game_id == 'k2':
                    if galaxy_mode == 'k1':
                        raise ValueError(f'Starting world {start_spec.label} requires KotOR II or Combined Galaxy mode.')
                    k2_ok, k2_reason, _ = games.validate_galaxy_installs(self.root, 'k2')
                    if not k2_ok:
                        raise ValueError(k2_reason or f'Starting world {start_spec.label} requires a valid KotOR II installation.')
                elif start_spec.game_id == 'k1' and galaxy_mode == 'k2':
                    raise ValueError(f'Starting world {start_spec.label} is not available in KotOR II Only mode.')

        bundled_py = self.root / 'python' / 'python.exe'
        py_exe = bundled_py if bundled_py.is_file() else Path(sys.executable)
        script = self.root / 'tools' / 'sandbox_client.py'
        telemetry_path = self.sandbox_client_telemetry_path
        telemetry_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            telemetry_path.unlink(missing_ok=True)
        except OSError:
            pass
        cmd = [
            str(py_exe), str(script),
            '--name', player_name,
            '--address', address,
            '--base-class', base_class,
            '--galaxy-mode', galaxy_mode,
            '--load-telemetry', str(telemetry_path),
        ]
        if start_zone:
            cmd += ['--start-zone', start_zone]
        if password:
            cmd += ['--password', password]

        if self._client_spawner is not None:
            proc = self._client_spawner(
                cmd, dict(player_name=player_name, address=address, base_class=base_class,
                          start_zone=start_zone or '', galaxy_mode=galaxy_mode,
                          load_telemetry_path=str(telemetry_path))
            )
        else:
            log_path = self.root / 'local' / 'player2' / 'launcher-client.log'
            log_path.parent.mkdir(parents=True, exist_ok=True)
            out_handle = log_path.open('ab')
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(self.root),
                    stdout=out_handle,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
            finally:
                out_handle.close()
        with self._lock:
            self.game_proc = proc
            self.game_client_name = player_name
            safe_folder = ''.join(c if c.isalnum() or c in '-_' else '_' for c in player_name)
            self.game_client_profile_dir = self.root / 'local' / 'sandbox-client' / safe_folder
        return dict(
            ok=True,
            pid=getattr(proc, 'pid', 0),
            address=address,
            player_name=player_name,
            start_zone=start_zone or '',
            message=f'Connecting {player_name} to {address} (real-time combat enabled)...',
        )

    def _coop_join_cfg_path(self) -> Path:
        return self.root / 'local' / 'player2' / 'coop-join-config.json'

    def _load_coop_join_cfg(self) -> dict:
        defaults = dict(
            coop_server='',
            coop_mode='free',
            player_name='Wanderer',
            relay_only=False,
            use_local_relay=False,
            host_port=join_code_mod.DEFAULT_COOP_UDP_PORT,
        )
        cfg_file = self._coop_join_cfg_path()
        if not cfg_file.is_file() or cfg_file.is_symlink():
            return defaults
        try:
            raw = json.loads(cfg_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return defaults
        if not isinstance(raw, dict):
            return defaults
        if isinstance(raw.get('coop_server'), str) and raw['coop_server'].strip():
            try:
                defaults['coop_server'] = join_code_mod.validate_coop_server(raw['coop_server'])[0]
            except ValueError:
                pass
        if isinstance(raw.get('coop_mode'), str):
            try:
                defaults['coop_mode'] = join_code_mod.validate_coop_mode(raw['coop_mode'])[0]
            except ValueError:
                pass
        if isinstance(raw.get('player_name'), str) and raw['player_name'].strip():
            defaults['player_name'] = sandbox_mod.sanitize_player_name(raw['player_name'])
        if 'relay_only' in raw:
            defaults['relay_only'] = bool(raw.get('relay_only'))
        if 'use_local_relay' in raw:
            defaults['use_local_relay'] = bool(raw.get('use_local_relay'))
        if 'host_port' in raw:
            try:
                defaults['host_port'] = join_code_mod.validate_host_port(raw.get('host_port'))
            except ValueError:
                pass
        return defaults

    def _save_coop_join_cfg(self, updates: dict) -> dict:
        cfg = self._load_coop_join_cfg()
        for k in ('coop_server', 'coop_mode', 'player_name', 'relay_only', 'use_local_relay', 'host_port'):
            if k in updates:
                cfg[k] = updates[k]
        cfg_file = self._coop_join_cfg_path()
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text(json.dumps(cfg, indent=2) + '\n', encoding='utf-8')
        return cfg

    def _ensure_coop_runtime(self, src_dir: Path, dst_dir: Path, expected_sha: str) -> Path:
        dst_dir = Path(dst_dir)
        dst_dir.mkdir(parents=True, exist_ok=True)
        for item in Path(src_dir).iterdir():
            if item.is_symlink():
                raise RuntimeError(f'Linked runtime file refused: {item.name}')
            if item.is_file():
                dst = dst_dir / item.name
                if dst.is_symlink():
                    raise RuntimeError(f'Linked runtime destination refused: {dst.name}')
                if (
                    not dst.exists()
                    or dst.stat().st_size != item.stat().st_size
                    or int(dst.stat().st_mtime) != int(item.stat().st_mtime)
                ):
                    shutil.copy2(item, dst)
        exe_path = dst_dir / engine_mod.engine_binary_name()
        engine_mod.verify_engine(exe_path, expected_sha)
        return exe_path

    def _query_coop_control(self, control_port: int, command: str) -> dict:
        if int(control_port or 0) <= 0:
            return {}
        if self._coop_control_fn is not None:
            raw = self._coop_control_fn(int(control_port), str(command))
            if isinstance(raw, dict):
                return dict(raw)
            if isinstance(raw, str):
                text = raw.strip()
                if text.startswith('{'):
                    try:
                        parsed = json.loads(text)
                        if isinstance(parsed, dict):
                            return parsed
                    except ValueError:
                        pass
                return {'text': text}
            return {}
        ch = engine_mod.Channel(int(control_port), timeout=2.0)
        try:
            res = ch.cmd(command)
            text = ''.join(res.get('output', [])).strip()
            if text.startswith('{'):
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        return parsed
                except ValueError:
                    pass
            return {'text': text}
        finally:
            ch.close()

    def _terminate_proc(self, proc, *, wait_sec: float = 3.0) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is not None:
                return
        except Exception:
            return
        try:
            proc.terminate()
            proc.wait(timeout=wait_sec)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except Exception:
                pass

    def _start_local_coop_relay(self) -> tuple[str, int]:
        with self._lock:
            existing = self.coop_relay_proc
            existing_addr = self.coop_relay_addr
        if existing is not None and existing.poll() is None and existing_addr:
            return existing_addr, int(getattr(existing, 'pid', 0) or 0)

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s_tcp:
            s_tcp.bind(('127.0.0.1', 0))
            tcp_port = int(s_tcp.getsockname()[1])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s_udp:
            s_udp.bind(('127.0.0.1', 0))
            udp_port = int(s_udp.getsockname()[1])

        script = self.root / 'engine' / 'tools' / 'coopserver' / 'coopserver.py'
        bundled_py = self.root / 'python' / 'python.exe'
        py_exe = bundled_py if bundled_py.is_file() else Path(sys.executable)
        cmd = [
            str(py_exe),
            str(script),
            '--listen', f'127.0.0.1:{tcp_port}',
            '--builtin-turn', f'127.0.0.1:{udp_port}',
            '--allow-private-peers',
        ]
        addr = f'127.0.0.1:{tcp_port}'
        if self._coop_relay_spawner is not None:
            proc = self._coop_relay_spawner(cmd, dict(address=addr, tcp_port=tcp_port, udp_port=udp_port))
        else:
            if not script.is_file():
                raise RuntimeError(f'Local Co-Op relay script not found at {script}.')
            log_path = self.root / 'local' / 'player2' / 'coop-relay.log'
            log_path.parent.mkdir(parents=True, exist_ok=True)
            out_handle = log_path.open('ab')
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(self.root),
                    stdout=out_handle,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
            finally:
                out_handle.close()
            deadline = time.monotonic() + 5.0
            ready = False
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f'Built-in Co-Op relay exited early (code {proc.returncode}).')
                if join_code_mod.probe_coopserver_ping('127.0.0.1', tcp_port, timeout=0.4):
                    ready = True
                    break
                time.sleep(0.1)
            if not ready:
                self._terminate_proc(proc)
                raise RuntimeError('Built-in Co-Op relay did not become ready in time.')

        with self._lock:
            self.coop_relay_proc = proc
            self.coop_relay_addr = addr
        return addr, int(getattr(proc, 'pid', 0) or 0)

    def coop_status_snapshot(self) -> dict:
        with self._lock:
            host_proc = self.coop_host_proc
            host_ctrl = int(self.coop_host_control_port or 0)
            host_meta = dict(self.coop_host_meta or {})
            join_proc = self.coop_join_proc
            join_meta = dict(self.coop_join_meta or {})
            relay_proc = self.coop_relay_proc
            relay_addr = str(self.coop_relay_addr or '')

        cfg = self._load_coop_join_cfg()
        host_running = host_proc is not None and host_proc.poll() is None
        host_exit = host_proc.poll() if (host_proc is not None and not host_running) else None
        if host_running and host_ctrl > 0:
            try:
                live = self._query_coop_control(host_ctrl, 'coopcode')
                if isinstance(live, dict) and ('code' in live or 'state' in live or 'online' in live):
                    host_meta['online'] = bool(live.get('online', False))
                    host_meta['state'] = str(live.get('state') or ('hosted' if live.get('code') else 'connecting'))
                    if live.get('code'):
                        host_meta['code'] = str(live.get('code') or '')
                    host_meta['error'] = str(live.get('error') or '')
                    with self._lock:
                        self.coop_host_meta.update(host_meta)
            except Exception as exc:  # noqa: BLE001
                host_meta.setdefault('state', 'starting')
                host_meta.setdefault('error', '')
                _ = exc
        elif not host_running and host_proc is not None:
            host_meta['online'] = False
            if host_exit not in (None, 0) and not host_meta.get('error'):
                host_meta['error'] = f'Co-Op host exited with code {host_exit}.'

        join_running = join_proc is not None and join_proc.poll() is None
        join_exit = join_proc.poll() if (join_proc is not None and not join_running) else None
        join_logs = [self.root / 'local' / 'player2' / 'coop-join.log']
        if join_meta.get('runtime_dir'):
            join_logs.append(Path(join_meta['runtime_dir']) / 'engine.log')
        rej = (
            engine_mod.parse_client_reject_from_log(join_logs)
            if (join_proc is not None or any(Path(p).is_file() for p in join_logs))
            else {'reason': '', 'message': ''}
        )
        join_err = str(rej.get('message') or '')
        if not join_running and join_exit not in (None, 0) and not join_err:
            join_err = f'Co-Op client exited with code {join_exit}.'

        relay_running = relay_proc is not None and relay_proc.poll() is None
        extra_rejoin_dirs = []
        if join_meta.get('runtime_dir'):
            extra_rejoin_dirs.append(Path(join_meta['runtime_dir']))
        rejoin_info = join_code_mod.inspect_rejoin_stores(self.root, extra_dirs=extra_rejoin_dirs)

        raw_join_code = str(join_meta.get('code') or '')
        code_hint = join_code_mod.redact_session_key(f'code:{raw_join_code}')[1] if raw_join_code else ''
        host_mode = host_meta.get('coop_mode') or cfg['coop_mode']
        max_players = 8 if host_mode == 'free' else 3
        return dict(
            config=cfg,
            host=dict(
                running=host_running,
                pid=int(getattr(host_proc, 'pid', 0) or 0) if host_running else 0,
                exit_code=host_exit,
                coop_server=str(host_meta.get('coop_server') or ''),
                coop_mode=host_mode,
                max_players=max_players,
                relay_only=bool(host_meta.get('relay_only', cfg.get('relay_only', False))),
                player_name=str(host_meta.get('player_name') or cfg.get('player_name') or 'Host'),
                online=bool(host_meta.get('online', False)) if host_running else False,
                state=str(host_meta.get('state') or ('starting' if host_running else 'stopped')),
                code=str(host_meta.get('code') or '') if host_running else '',
                error=str(host_meta.get('error') or ''),
            ),
            join=dict(
                running=join_running,
                pid=int(getattr(join_proc, 'pid', 0) or 0) if join_running else 0,
                exit_code=join_exit,
                coop_server=str(join_meta.get('coop_server') or ''),
                coop_mode=str(join_meta.get('coop_mode') or cfg['coop_mode']),
                relay_only=bool(join_meta.get('relay_only', False)),
                player_name=str(join_meta.get('player_name') or cfg['player_name']),
                code_hint=code_hint,
                reject_reason=str(rej.get('reason') or ''),
                error_message=join_err,
            ),
            relay=dict(
                running=relay_running,
                pid=int(getattr(relay_proc, 'pid', 0) or 0) if relay_running else 0,
                address=relay_addr if relay_running else '',
            ),
            rejoin=rejoin_info,
        )

    @_serialize_game_launch
    def start_coop_host(self, payload: dict) -> dict:
        body = payload if isinstance(payload, dict) else {}
        cfg = self._load_coop_join_cfg()
        coop_mode, _ = join_code_mod.validate_coop_mode(body.get('coop_mode') or cfg.get('coop_mode') or 'free')
        host_port = join_code_mod.validate_host_port(body['host_port'] if 'host_port' in body else cfg.get('host_port'))
        player_name = sandbox_mod.sanitize_player_name(body.get('player_name') or cfg.get('player_name') or 'Host')
        relay_only = bool(body.get('relay_only', cfg.get('relay_only', False)))
        use_local_relay = bool(body.get('use_local_relay', False))
        password = join_code_mod._sanitize_password(body.get('password') or '')
        ask_join = bool(body.get('ask_join', True))
        raw_srv = body['coop_server'] if 'coop_server' in body else cfg.get('coop_server', '')
        validated_srv = ''
        if not use_local_relay:
            validated_srv, _, _ = join_code_mod.validate_coop_server(str(raw_srv or ''))

        with self._lock:
            running = self.coop_host_proc is not None and self.coop_host_proc.poll() is None
        if running:
            snap = self.coop_status_snapshot()
            return dict(
                ok=True,
                already_running=True,
                code=snap['host']['code'],
                coop_server=snap['host']['coop_server'],
                coop_mode=snap['host']['coop_mode'],
                max_players=snap['host']['max_players'],
                relay_only=snap['host']['relay_only'],
                online=snap['host']['online'],
                state=snap['host']['state'],
                status=snap,
                message='Friends Co-Op host is already running.',
            )

        self._require_core_install(galaxy_mode='k1')
        if use_local_relay:
            coop_server, _ = self._start_local_coop_relay()
        else:
            coop_server = validated_srv

        eset = engine_mod.engine_set(self.root)
        runtime_dir = self.root / 'local' / 'coop-host'
        exe_path = self._ensure_coop_runtime(eset['host'], runtime_dir, eset['sha256'])
        k1_dir, _ = games.copied_game_dir(self.root, 'k1')
        k2_dir, k2_ok = games.copied_game_dir(self.root, 'k2')
        ctrl_port = engine_mod.available_port(socket.SOCK_STREAM)
        cmd = join_code_mod.build_coop_host_args(
            exe_path,
            k1_dir,
            player_name,
            coop_server,
            host_port=host_port,
            coop_mode=coop_mode,
            relay_only=relay_only,
            password=password,
            control_port=ctrl_port,
            ask_join=ask_join,
            visible=bool(body.get('visible', True)),
            k2_dir=(k2_dir if k2_ok else None),
        )
        meta = dict(
            coop_server=coop_server,
            coop_mode=coop_mode,
            host_port=host_port,
            player_name=player_name,
            relay_only=relay_only,
            use_local_relay=use_local_relay,
            control_port=ctrl_port,
            runtime_dir=str(runtime_dir),
        )
        if self._coop_host_spawner is not None:
            proc = self._coop_host_spawner(cmd, meta)
        else:
            log_path = self.root / 'local' / 'player2' / 'coop-host.log'
            log_path.parent.mkdir(parents=True, exist_ok=True)
            out_handle = log_path.open('ab')
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(runtime_dir),
                    stdout=out_handle,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                )
            finally:
                out_handle.close()

        with self._lock:
            self.coop_host_proc = proc
            self.coop_host_control_port = ctrl_port
            self.coop_host_meta = dict(meta, code='', online=False, state='starting', error='')

        # Poll briefly for live join code from the engine's `coopcode` control command
        if self._coop_control_fn is not None:
            try:
                live = self._query_coop_control(ctrl_port, 'coopcode')
                if isinstance(live, dict):
                    with self._lock:
                        self.coop_host_meta.update(
                            online=bool(live.get('online', False)),
                            state=str(live.get('state') or ('hosted' if live.get('code') else 'starting')),
                            code=str(live.get('code') or ''),
                            error=str(live.get('error') or ''),
                        )
            except Exception:
                pass
        else:
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    live = self._query_coop_control(ctrl_port, 'coopcode')
                    if isinstance(live, dict) and (live.get('code') or live.get('error')):
                        with self._lock:
                            self.coop_host_meta.update(
                                online=bool(live.get('online', False)),
                                state=str(live.get('state') or ('hosted' if live.get('code') else 'starting')),
                                code=str(live.get('code') or ''),
                                error=str(live.get('error') or ''),
                            )
                        break
                except Exception:
                    pass
                time.sleep(0.12)

        saved_updates = dict(
            coop_mode=coop_mode,
            player_name=player_name,
            relay_only=relay_only,
            use_local_relay=use_local_relay,
            host_port=host_port,
        )
        if not use_local_relay:
            saved_updates['coop_server'] = coop_server
        self._save_coop_join_cfg(saved_updates)

        snap = self.coop_status_snapshot()
        live_code = snap['host']['code']
        msg = (
            f'Hosting Friends Co-Op ({coop_mode}, up to {snap["host"]["max_players"]}p) — Join Code: {live_code}'
            if live_code
            else f'Booting Friends Co-Op host ({coop_mode}) via {coop_server}...'
        )
        return dict(
            ok=True,
            pid=int(getattr(proc, 'pid', 0) or 0),
            coop_server=coop_server,
            coop_mode=coop_mode,
            max_players=snap['host']['max_players'],
            relay_only=relay_only,
            use_local_relay=use_local_relay,
            code=live_code,
            online=snap['host']['online'],
            state=snap['host']['state'],
            status=snap,
            message=msg,
        )

    @_serialize_game_launch
    def start_coop_join(self, payload: dict) -> dict:
        body = payload if isinstance(payload, dict) else {}
        cfg = self._load_coop_join_cfg()
        canonical_code, display_code = join_code_mod.validate_join_code(
            body.get('join_code') if 'join_code' in body else (body.get('code') or '')
        )
        coop_mode, _ = join_code_mod.validate_coop_mode(body.get('coop_mode') or cfg.get('coop_mode') or 'free')
        raw_srv = str(body.get('coop_server') or '').strip()
        if not raw_srv:
            with self._lock:
                relay_alive = self.coop_relay_proc is not None and self.coop_relay_proc.poll() is None
                relay_addr = self.coop_relay_addr
            if relay_alive and relay_addr:
                coop_server = relay_addr
            else:
                raw_srv = str(cfg.get('coop_server') or '').strip()
                coop_server, _, _ = join_code_mod.validate_coop_server(raw_srv)
        else:
            coop_server, _, _ = join_code_mod.validate_coop_server(raw_srv)
        player_name = sandbox_mod.sanitize_player_name(body.get('player_name') or cfg.get('player_name') or 'Wanderer')
        relay_only = bool(body.get('relay_only', cfg.get('relay_only', False)))
        password = join_code_mod._sanitize_password(body.get('password') or '')

        with self._lock:
            running = self.coop_join_proc is not None and self.coop_join_proc.poll() is None
        if running:
            snap = self.coop_status_snapshot()
            return dict(
                ok=True,
                already_running=True,
                code=display_code,
                coop_server=snap['join']['coop_server'],
                coop_mode=snap['join']['coop_mode'],
                player_name=snap['join']['player_name'],
                relay_only=snap['join']['relay_only'],
                status=snap,
                message='Friends Co-Op client is already running.',
            )

        self._require_core_install(galaxy_mode='k1')
        eset = engine_mod.engine_set(self.root)
        safe_folder = ''.join(ch if ch.isalnum() or ch in '-_' else '_' for ch in player_name) or 'Wanderer'
        runtime_dir = self.root / 'local' / 'coop-join' / safe_folder
        exe_path = self._ensure_coop_runtime(eset['join'], runtime_dir, eset['sha256'])
        k1_dir, _ = games.copied_game_dir(self.root, 'k1')
        k2_dir, k2_ok = games.copied_game_dir(self.root, 'k2')
        cmd = join_code_mod.build_coop_join_args(
            exe_path,
            k1_dir,
            player_name,
            canonical_code,
            coop_server,
            coop_mode=coop_mode,
            relay_only=relay_only,
            password=password,
            visible=bool(body.get('visible', True)),
            k2_dir=(k2_dir if k2_ok else None),
        )
        meta = dict(
            code=canonical_code,
            display_code=display_code,
            coop_server=coop_server,
            coop_mode=coop_mode,
            player_name=player_name,
            relay_only=relay_only,
            runtime_dir=str(runtime_dir),
        )
        if self._coop_join_spawner is not None:
            proc = self._coop_join_spawner(cmd, meta)
        else:
            log_path = self.root / 'local' / 'player2' / 'coop-join.log'
            log_path.parent.mkdir(parents=True, exist_ok=True)
            out_handle = log_path.open('ab')
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(runtime_dir),
                    stdout=out_handle,
                    stderr=subprocess.STDOUT,
                    close_fds=True,
                )
            finally:
                out_handle.close()

        with self._lock:
            self.coop_join_proc = proc
            self.coop_join_meta = meta

        saved_updates = dict(coop_mode=coop_mode, player_name=player_name, relay_only=relay_only)
        with self._lock:
            is_local_ephemeral = bool(self.coop_relay_addr and coop_server == self.coop_relay_addr)
        if not is_local_ephemeral:
            saved_updates['coop_server'] = coop_server
        self._save_coop_join_cfg(saved_updates)

        snap = self.coop_status_snapshot()
        return dict(
            ok=True,
            pid=int(getattr(proc, 'pid', 0) or 0),
            code=display_code,
            coop_server=coop_server,
            coop_mode=coop_mode,
            player_name=player_name,
            relay_only=relay_only,
            status=snap,
            message=f'Joining Friends Co-Op session {display_code} as {player_name}...',
        )

    def reissue_coop_code(self) -> dict:
        with self._lock:
            host_proc = self.coop_host_proc
            ctrl_port = int(self.coop_host_control_port or 0)
            old_code = str((self.coop_host_meta or {}).get('code') or '')
        if host_proc is None or host_proc.poll() is not None or ctrl_port <= 0:
            raise ValueError('Start hosting a Join-Code Co-Op session first before requesting a new code.')

        self._query_coop_control(ctrl_port, 'coopreissue')
        if self._coop_control_fn is not None:
            live = self._query_coop_control(ctrl_port, 'coopcode')
        else:
            live = {}
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline and host_proc.poll() is None:
                live = self._query_coop_control(ctrl_port, 'coopcode')
                new_code = str(live.get('code') or '')
                if (new_code and new_code != old_code) or live.get('error'):
                    break
                time.sleep(0.12)
        if isinstance(live, dict):
            with self._lock:
                self.coop_host_meta.update(
                    online=bool(live.get('online', False)),
                    state=str(live.get('state') or ('hosted' if live.get('code') else 'starting')),
                    code=str(live.get('code') or ''),
                    error=str(live.get('error') or ''),
                )
        snap = self.coop_status_snapshot()
        new_code = snap['host']['code']
        return dict(
            ok=True,
            code=new_code,
            status=snap,
            message=(f'Issued new join code: {new_code} (previous code invalidated).' if new_code else 'Requested a new join code.'),
        )

    def stop_coop_session(self, target: str = 'all') -> dict:
        which = str(target or 'all').strip().lower()
        if which not in ('all', 'host', 'join', 'relay'):
            raise ValueError(f'Unknown Co-Op stop target: {target!r}')
        stopped = []
        with self._lock:
            host_proc = self.coop_host_proc if which in ('all', 'host') else None
            join_proc = self.coop_join_proc if which in ('all', 'join') else None
            relay_proc = self.coop_relay_proc if which in ('all', 'relay') else None
            self._closing_children.extend(p for p in (host_proc, join_proc, relay_proc) if p is not None)
            if which in ('all', 'host'):
                self.coop_host_proc = None
                self.coop_host_control_port = 0
                self.coop_host_meta = {}
            if which in ('all', 'join'):
                self.coop_join_proc = None
                self.coop_join_meta = {}
            if which in ('all', 'relay'):
                self.coop_relay_proc = None
                self.coop_relay_addr = ''
        if host_proc is not None:
            self._terminate_proc(host_proc)
            stopped.append('host')
        if join_proc is not None:
            self._terminate_proc(join_proc)
            stopped.append('join')
        if relay_proc is not None:
            self._terminate_proc(relay_proc)
            stopped.append('relay')
        snap = self.coop_status_snapshot()
        return dict(ok=True, stopped=stopped, status=snap, message='Stopped Co-Op session processes.')


def make_launcher_server(state, port=0):
    """Create a localhost-only `ThreadingHTTPServer` serving the unified Setup & Launcher UI."""

    class Handler(BaseHTTPRequestHandler):
        timeout = 5.0

        def setup(self):
            super().setup()
            try:
                self.request.settimeout(5.0)
            except OSError:
                pass

        def log_message(self, fmt, *args):
            return  # keep background launcher quiet

        def _send_security_headers(self, *, is_html=False):
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            if is_html:
                csp = (
                    "default-src 'self'; "
                    "script-src 'self' 'unsafe-inline'; "
                    "style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data:; "
                    "connect-src 'self'; "
                    "frame-ancestors 'none'; "
                    "base-uri 'none'; "
                    "form-action 'self'"
                )
            else:
                csp = "default-src 'none'; frame-ancestors 'none'"
            self.send_header('Content-Security-Policy', csp)

        def _send_json(self, payload, status=HTTPStatus.OK):
            body = json.dumps(payload).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self._send_security_headers(is_html=False)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path, content_type):
            data = Path(path).read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header('Content-Type', content_type)
            self.send_header('Cache-Control', 'public, max-age=300')
            self._send_security_headers(is_html=False)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _check_host_header(self) -> bool:
            raw_host = str(self.headers.get('Host') or '').strip().lower()
            srv_port = int(self.server.server_port)
            allowed_hosts = {f'127.0.0.1:{srv_port}', f'localhost:{srv_port}', f'[::1]:{srv_port}'}
            if srv_port == 80:
                allowed_hosts.update({'127.0.0.1', 'localhost', '[::1]'})
            if raw_host not in allowed_hosts:
                self._send_json(
                    dict(ok=False, error=f'Forbidden Host header ({raw_host}); DNS rebinding blocked.'),
                    HTTPStatus.FORBIDDEN,
                )
                return False
            return True

        def _check_launcher_token(self) -> bool:
            tok = str(self.headers.get('X-Launcher-Token') or '')
            if not tok or not hmac.compare_digest(tok, str(state.csrf_token)):
                self._send_json(
                    dict(ok=False, error='Missing or invalid X-Launcher-Token CSRF header.'),
                    HTTPStatus.FORBIDDEN,
                )
                return False
            return True

        def _check_post_security(self) -> bool:
            if not self._check_host_header():
                return False
            ctype = str(self.headers.get('Content-Type') or '').strip().lower()
            if not ctype.startswith('application/json'):
                self._send_json(
                    dict(ok=False, error='Forbidden Content-Type; expected application/json.'),
                    HTTPStatus.FORBIDDEN,
                )
                return False
            sfs = str(self.headers.get('Sec-Fetch-Site') or '').strip().lower()
            if sfs and sfs not in ('same-origin', 'none'):
                self._send_json(dict(ok=False, error=f'Blocked cross-site fetch ({sfs}).'), HTTPStatus.FORBIDDEN)
                return False
            origin = str(self.headers.get('Origin') or '').strip().lower()
            if origin:
                srv_port = int(self.server.server_port)
                allowed_origins = (f'http://127.0.0.1:{srv_port}', f'http://localhost:{srv_port}', f'http://[::1]:{srv_port}')
                if origin not in allowed_origins:
                    self._send_json(
                        dict(ok=False, error=f'Forbidden cross-origin request ({origin}).'),
                        HTTPStatus.FORBIDDEN,
                    )
                    return False
            if not self._check_launcher_token():
                return False
            return True

        def do_GET(self):
            if not self._check_host_header():
                return
            parsed = urlparse(self.path)
            route = parsed.path
            if route in ('/', '/index.html'):
                html_text = UI_HTML_PATH.read_text(encoding='utf-8')
                csrf_meta = f'<meta name="launcher-csrf" content="{state.csrf_token}">'
                if '</head>' in html_text:
                    html_text = html_text.replace('</head>', f'  {csrf_meta}\n</head>', 1)
                html_bytes = html_text.encode('utf-8')
                self.send_response(HTTPStatus.OK)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self._send_security_headers(is_html=True)
                self.send_header('Content-Length', str(len(html_bytes)))
                self.end_headers()
                self.wfile.write(html_bytes)
                return
            if route.startswith('/slides/'):
                name = Path(route).name
                slide_file = (hype_deck.SLIDES_DIR / name).resolve()
                if slide_file.parent == hype_deck.SLIDES_DIR.resolve() and slide_file.is_file():
                    self._send_file(slide_file, 'image/jpeg')
                    return
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            if route == '/api/state':
                state.touch_ui_heartbeat()
                self._send_json(state.snapshot())
                return
            if route == '/api/heartbeat':
                state.touch_ui_heartbeat()
                self._send_json(dict(ok=True, active_children=state.has_active_children()))
                return
            if route == '/api/gallery':
                self._send_json(dict(ok=True, entries=state.gallery_entries()))
                return
            if route == '/api/mod-settings':
                self._send_json(dict(ok=True, **state.get_mod_settings()))
                return
            if route == '/api/chronicle-card':
                qs = parse_qs(parsed.query)
                try:
                    idx = int((qs.get('index') or ['0'])[0])
                except ValueError:
                    self._send_json(dict(ok=False, error='Invalid chronicle index.'), HTTPStatus.BAD_REQUEST)
                    return
                try:
                    card_html, fname = state.render_chronicle_card(idx)
                except ValueError as error:
                    self._send_json(dict(ok=False, error=str(error)), HTTPStatus.NOT_FOUND)
                    return
                body_bytes = card_html.encode('utf-8')
                self.send_response(HTTPStatus.OK)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                if (qs.get('download') or ['0'])[0] == '1':
                    self.send_header('Content-Disposition', f'attachment; filename="{fname}"')
                self.send_header('Cache-Control', 'no-store')
                self._send_security_headers(is_html=True)
                self.send_header('Content-Length', str(len(body_bytes)))
                self.end_headers()
                self.wfile.write(body_bytes)
                return
            if route == '/api/check-source':
                if not self._check_launcher_token():
                    return
                qs = parse_qs(parsed.query)
                folder = (qs.get('path') or [''])[0]
                if _is_unc_or_device_path(folder):
                    self._send_json(
                        dict(
                            ok=False,
                            valid=False,
                            path='',
                            error='Network/UNC paths are not allowed.',
                            reason='Network/UNC paths are not allowed.',
                        ),
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                gid = (qs.get('game') or ['k1'])[0]
                self._send_json(state.inspect_source_folder(folder, game_id=gid))
                return
            if route == '/api/sandbox/server-status':
                self._send_json(dict(ok=True, **state.sandbox_server_snapshot()))
                return
            if route == '/api/coop/status':
                if not self._check_launcher_token():
                    return
                self._send_json(dict(ok=True, **state.coop_status_snapshot()))
                return
            if route == '/api/sandbox/github-status':
                self._send_json(state.check_github_update(force=False))
                return
            if route == '/api/sandbox/diagnostics':
                if not self._check_launcher_token():
                    return
                self._send_json(state.get_sandbox_diagnostics())
                return
            if route == '/api/sandbox/load-events':
                if not self._check_launcher_token():
                    return
                qs = parse_qs(parsed.query)
                src = (qs.get('source') or ['all'])[0]
                try:
                    cur = int((qs.get('cursor') or ['0'])[0] or 0)
                except ValueError:
                    self._send_json(dict(ok=False, error='Invalid cursor parameter.'), HTTPStatus.BAD_REQUEST)
                    return
                self._send_json(state.get_load_events(source=src, cursor=cur))
                return
            if route == '/api/sandbox/directory':
                if not self._check_launcher_token():
                    return
                qs = parse_qs(parsed.query)
                try:
                    res = state.get_public_directory(
                        directory_url=(qs.get('url') or [''])[0],
                        galaxy_mode=(qs.get('galaxy_mode') or [''])[0],
                        search=(qs.get('q') or [''])[0],
                    )
                    self._send_json(res)
                except ValueError as exc:
                    self._send_json(
                        dict(ok=False, offline=False, servers=[], count=0, error=str(exc)),
                        HTTPStatus.BAD_REQUEST,
                    )
                return
            if route == '/api/openrouter/models':
                qs = parse_qs(parsed.query)
                force = (qs.get('refresh') or ['0'])[0] == '1'
                try:
                    page_num = int((qs.get('page') or ['1'])[0] or 1)
                    per_num = int((qs.get('per') or ['12'])[0] or 12)
                except ValueError:
                    self._send_json(dict(ok=False, error='Invalid pagination parameter.'), HTTPStatus.BAD_REQUEST)
                    return
                models_list, fetch_state, err = (
                    openrouter_catalog.fetch_models(force=True)
                    if force
                    else (openrouter_catalog.current_models(), 'cached', '')
                )
                view = openrouter_catalog.filter_models(
                    models_list,
                    cost=(qs.get('cost') or ['any'])[0],
                    kind=(qs.get('kind') or ['any'])[0],
                    q=(qs.get('q') or [''])[0],
                    sort=(qs.get('sort') or ['tested'])[0],
                    layer=(qs.get('layer') or [''])[0],
                    page=page_num,
                    per=per_num,
                )
                self._send_json(dict(
                    ok=True,
                    fetch_state=fetch_state,
                    error=err,
                    status=openrouter_catalog.models_status_text(),
                    **view,
                ))
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self):
            if not self._check_post_security():
                return
            parsed = urlparse(self.path)
            route = parsed.path
            cl_hdr = self.headers.get('Content-Length')
            try:
                length = int(cl_hdr) if cl_hdr is not None else 0
            except ValueError:
                self._send_json(dict(ok=False, error='Invalid Content-Length header.'), HTTPStatus.BAD_REQUEST)
                return
            if length < 0:
                self._send_json(dict(ok=False, error='Negative Content-Length header.'), HTTPStatus.BAD_REQUEST)
                return
            if length > 64 * 1024:
                self._send_json(dict(ok=False, error='Request payload exceeds 64 KB limit.'), HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return
            raw = self.rfile.read(length) if length > 0 else b'{}'
            try:
                body = json.loads(raw.decode('utf-8')) if raw else {}
            except (UnicodeDecodeError, ValueError):
                self._send_json(dict(ok=False, error='Invalid JSON request.'), HTTPStatus.BAD_REQUEST)
                return
            if not isinstance(body, dict):
                self._send_json(dict(ok=False, error='JSON request body must be an object.'), HTTPStatus.BAD_REQUEST)
                return

            try:
                if route == '/api/verify':
                    deep = body.get('deep') is True
                    gid = str(body.get('game_id') or state.selected_game)
                    report = state.refresh_preflight(deep_ai=deep, game_id=gid,
                                                     expected_revision=body.get('expected_revision'))
                    if report.get('superseded'):
                        self._send_json(dict(ok=False, superseded=True))
                    else:
                        self._send_json(dict(ok=True, preflight=report))
                    return
                if route == '/api/browse-folder':
                    chosen = state._folder_picker(initial_dir=str(body.get('initial_dir') or ''))
                    if not chosen:
                        self._send_json(dict(ok=False, cancelled=True))
                        return
                    check = state.inspect_source_folder(chosen, game_id=str(body.get('game_id') or 'k1'))
                    self._send_json(dict(ok=True, cancelled=False, **check))
                    return
                if route == '/api/start-copy':
                    res = state.start_copy(
                        body.get('source'),
                        game_id=str(body.get('game_id') or 'k1'),
                        repair=bool(body.get('repair', False)),
                    )
                    self._send_json(dict(ok=True, **res))
                    return
                if route == '/api/start-player2':
                    ok, msg = preflight.start_player2_app()
                    time.sleep(1.2 if ok else 0.0)
                    pf = state.refresh_preflight(deep_ai=False)
                    self._send_json(dict(ok=ok, message=msg, preflight=pf))
                    return
                if route == '/api/configure-ai':
                    res = state.configure_ai(body)
                    self._send_json(res)
                    return
                if route == '/api/openrouter/key-clipboard':
                    res = openrouter_catalog.save_key_from_clipboard(
                        state.root, passphrase=(body.get('passphrase') or None)
                    )
                    self._send_json(dict(
                        ok=True,
                        message=f"Saved OpenRouter key ({res['hint']}) from clipboard & scrubbed clipboard.",
                        ai_config=state.snapshot()['ai_config'],
                        **res,
                    ))
                    return
                if route == '/api/openrouter/key-check':
                    res = openrouter_catalog.check_key_credits(state.root)
                    self._send_json(res)
                    return
                if route == '/api/openrouter/key-forget':
                    res = openrouter_catalog.forget_key(
                        state.root, passphrase=(body.get('passphrase') or None)
                    )
                    pf = state.refresh_preflight(deep_ai=False)
                    snap = state.snapshot()
                    self._send_json(dict(ok=True, message=res['message'], preflight=pf, ai_config=snap['ai_config']))
                    return
                if route == '/api/mod-settings':
                    res = state.update_mod_settings(body)
                    self._send_json(res)
                    return
                if route == '/api/test-voice':
                    res = preflight.preview_companion_voice(
                        state.root,
                        voice_client=(state._voice_client_factory() if state._voice_client_factory else None),
                    )
                    self._send_json(res)
                    return
                if route == '/api/create-shortcut':
                    ok, msg = create_desktop_shortcut(state.root)
                    self._send_json(dict(ok=ok, message=msg))
                    return
                if route == '/api/open-folder':
                    if os.name == 'nt':
                        os.startfile(str(state.root))  # noqa: S606
                    self._send_json(dict(ok=True))
                    return
                if route == '/api/open-url':
                    url = str(body.get('url') or '').strip()
                    if not state._is_allowed_external_url(url):
                        raise ValueError('Refused external URL outside approved endpoints.')
                    webbrowser.open(url)
                    self._send_json(dict(ok=True))
                    return
                if route == '/api/launch':
                    res = state.launch_game(allow_unverified_ai=bool(body.get('allow_unverified_ai', False)))
                    self._send_json(res)
                    return
                if route == '/api/launch-sandbox':
                    res = state.launch_sandbox(
                        player_name=str(body.get('player_name') or ''),
                        class_key=str(body.get('class_key') or 'guardian'),
                        zone_id=str(body.get('zone_id') or sandbox_mod.DEFAULT_HUB_ZONE_ID),
                        bot_count=int(body.get('bot_count', sandbox_mod.DEFAULT_TOTAL_BOTS)),
                    )
                    self._send_json(res)
                    return
                if route == '/api/sandbox/ping-ai':
                    res = state.ping_sandbox_ai(body)
                    self._send_json(res)
                    return
                if route == '/api/sandbox/start-server':
                    res = state.start_sandbox_server(body)
                    self._send_json(res)
                    return
                if route == '/api/sandbox/stop-server':
                    res = state.stop_sandbox_server()
                    self._send_json(res)
                    return
                if route == '/api/sandbox/connect-client':
                    res = state.connect_sandbox_client(body)
                    self._send_json(res)
                    return
                if route == '/api/sandbox/rcon':
                    res = state.send_sandbox_rcon(str(body.get('command') or ''))
                    self._send_json(res)
                    return
                if route == '/api/sandbox/restart-server':
                    res = state.restart_sandbox_server(str(body.get('reason') or 'Admin restart from Launcher RCON'))
                    self._send_json(res)
                    return
                if route == '/api/sandbox/check-update':
                    res = state.check_github_update(force=True)
                    self._send_json(res)
                    return
                if route == '/api/sandbox/apply-update':
                    res = state.apply_github_update(restart_server=bool(body.get('restart_server', True)))
                    self._send_json(res)
                    return
                if route == '/api/sandbox/network-access':
                    res = state.configure_network_access(body)
                    self._send_json(res)
                    return
                if route == '/api/sandbox/report-issue':
                    res = state.report_sandbox_issue(body)
                    self._send_json(res)
                    return
                if route == '/api/coop/host':
                    res = state.start_coop_host(body)
                    self._send_json(res)
                    return
                if route == '/api/coop/join':
                    res = state.start_coop_join(body)
                    self._send_json(res)
                    return
                if route == '/api/coop/reissue':
                    res = state.reissue_coop_code()
                    self._send_json(res)
                    return
                if route == '/api/coop/stop':
                    res = state.stop_coop_session(target=str(body.get('target') or 'all'))
                    self._send_json(res)
                    return
                self.send_error(HTTPStatus.NOT_FOUND)
            except Exception as error:  # noqa: BLE001
                err_payload = dict(ok=False, error=str(error))
                if isinstance(error, join_code_mod.JoinCodeValidationError):
                    err_payload['field'] = error.field
                self._send_json(err_payload, HTTPStatus.BAD_REQUEST)

    return ThreadingHTTPServer(('127.0.0.1', int(port)), Handler)
