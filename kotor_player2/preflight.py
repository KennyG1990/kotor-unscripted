"""Deterministic 5-Point Post-Install & Pre-Launch AI/Voice Verifier (`kotor_player2/preflight.py`).

Runs before the player launches KotOR: Unscripted (and right after first-time unpacking/game-data copy) so a broken
install, missing runtime DLL, unreachable Player2 app, invalid OpenRouter key, or silent LLM model is caught and
explained with one-click fixes BEFORE the 3D engine opens.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

from . import backend
from . import games
from . import openrouter_setup
from .budget import joules_balance
from .player2 import Player2Client, Player2Error, shipped_game_id
from .registration import UNREGISTERED, project_game_id
from .profile import ProfileStore
from .voice import VoiceClient, VoiceError

SMOKE_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['ready', 'line'],
    properties=dict(
        ready=dict(type='boolean'),
        line=dict(type='string', maxLength=140),
    ),
)

CORE_ENGINE_DLLS = ('SDL3.dll', 'OpenAL32.dll', 'GameNetworkingSockets.dll')
VC_DLLS = ('vcruntime140.dll', 'msvcp140.dll')
PLAYER2_URL = 'https://player2.game'


def resolve_game_client_id(root):
    # OpenRouter can run without a Player2 game. Player2 itself rejects the nil ID.
    return project_game_id(root) or UNREGISTERED


def ensure_shipped_id_saved(root):
    """Ensure a fresh install copies `player2-game.json` into `local/player2/profile.json`."""
    root = Path(root)
    shipped = shipped_game_id(root)
    if not shipped:
        return resolve_game_client_id(root)
    private = root / 'local' / 'player2'
    private.mkdir(parents=True, exist_ok=True)
    store = ProfileStore(private / 'profile.json')
    if not store.snapshot().get('game_client_id'):
        store.configure({'game_client_id': shipped})
    return shipped


def find_player2_executable(env=None):
    """Locate the installed Player2 desktop app on Windows (read-only), or None if not found."""
    env = os.environ if env is None else env
    candidates = []
    local_app = env.get('LOCALAPPDATA')
    if local_app:
        candidates += [
            Path(local_app) / 'Programs' / 'Player2' / 'Player2.exe',
            Path(local_app) / 'Programs' / 'player2' / 'Player2.exe',
            Path(local_app) / 'Player2' / 'Player2.exe',
        ]
    for prog in (env.get('ProgramFiles'), env.get('ProgramFiles(x86)')):
        if prog:
            candidates.append(Path(prog) / 'Player2' / 'Player2.exe')
    for path in candidates:
        if path.is_file():
            return path
    return None


def start_player2_app(exe_path=None):
    """Launch the local Player2 desktop application if installed. Returns `(ok, message)`."""
    exe = Path(exe_path) if exe_path else find_player2_executable()
    if exe is None or not exe.is_file():
        return False, 'Player2 desktop app was not found in standard folders. Download it at player2.game.'
    flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    try:
        subprocess.Popen([str(exe)], cwd=str(exe.parent), close_fds=True, creationflags=flags)
        return True, f'Starting Player2 ({exe.name})... give it a few seconds to sign in.'
    except OSError as error:
        return False, f'Could not start Player2: {error}'


def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        while chunk := handle.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def check_engine_integrity(root):
    """Gate 1: Verify `play/fork/engine.json` and SHA-256 of both `host/engine.exe` and `join/engine.exe`."""
    root = Path(root)
    manifest_path = root / 'play' / 'fork' / 'engine.json'
    if not manifest_path.is_file():
        return dict(
            id='engine_integrity',
            label='Co-Op Engine & Dual Seat Binaries',
            status='fail',
            summary='Missing play/fork/engine.json manifest.',
            detail='Unpack the full KotOR: Unscripted archive or run Repair.',
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        expected = str(manifest.get('sha256') or '').strip().lower()
    except (OSError, ValueError) as error:
        return dict(
            id='engine_integrity',
            label='Co-Op Engine & Dual Seat Binaries',
            status='fail',
            summary='Engine manifest could not be read.',
            detail=str(error),
        )
    host_exe = root / 'play' / 'fork' / 'host' / 'engine.exe'
    join_exe = root / 'play' / 'fork' / 'join' / 'engine.exe'
    missing = [name for name, p in (('host/engine.exe', host_exe), ('join/engine.exe', join_exe)) if not p.is_file()]
    if missing:
        return dict(
            id='engine_integrity',
            label='Co-Op Engine & Dual Seat Binaries',
            status='fail',
            summary='Missing engine executable: ' + ', '.join(missing),
            detail='Antivirus or an incomplete unpack may have removed engine.exe.',
        )
    host_sha = _sha256_file(host_exe)
    join_sha = _sha256_file(join_exe)
    if host_sha != expected or join_sha != expected:
        return dict(
            id='engine_integrity',
            label='Co-Op Engine & Dual Seat Binaries',
            status='fail',
            summary='Engine SHA-256 mismatch against manifest.',
            detail=f'Expected {expected[:12]}..., got host={host_sha[:12]}... join={join_sha[:12]}...',
        )
    commit = str(manifest.get('source_commit') or expected)[:7]
    return dict(
        id='engine_integrity',
        label='Co-Op Engine & Dual Seat Binaries',
        status='pass',
        summary=f'Verified build {commit} (SHA-256 matched on host & companion seats).',
        detail=f'sha256:{expected[:16]}… • party_seats={manifest.get("party_seats", 1)}',
    )


def check_runtime_deps(root):
    """Gate 2: Verify Python >= 3.12 and required C++ / audio / SDL3 DLLs."""
    root = Path(root)
    bundled_py = root / 'python' / 'python.exe'
    if bundled_py.is_file():
        py_note = 'Bundled Python 3.12 runtime present'
    elif sys.version_info >= (3, 12):
        py_note = f'System Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} active'
    else:
        return dict(
            id='runtime_deps',
            label='Python 3.12 & Visual C++ Runtime',
            status='fail',
            summary=f'Python 3.12+ required (found {sys.version.split()[0]}).',
            detail='Use the full KotOR: Unscripted Setup package with bundled Python 3.12.',
        )

    host_dir = root / 'play' / 'fork' / 'host'
    missing_core = [dll for dll in CORE_ENGINE_DLLS if not (host_dir / dll).is_file()]
    if missing_core:
        return dict(
            id='runtime_deps',
            label='Python 3.12 & Visual C++ Runtime',
            status='fail',
            summary='Missing engine runtime libraries: ' + ', '.join(missing_core),
            detail='Re-extract the mod package so play/fork/host keeps all shipped DLLs.',
        )

    sys32 = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32'
    missing_vc = [
        dll for dll in VC_DLLS
        if not (host_dir / dll).is_file() and not (sys32 / dll).is_file()
    ]
    if missing_vc:
        return dict(
            id='runtime_deps',
            label='Python 3.12 & Visual C++ Runtime',
            status='fail',
            summary='Missing Microsoft Visual C++ Runtime (' + ', '.join(missing_vc) + ').',
            detail='Install Microsoft Visual C++ 2015–2022 Redistributable (x64).',
        )

    return dict(
        id='runtime_deps',
        label='Python 3.12 & Visual C++ Runtime',
        status='pass',
        summary=f'{py_note}; SDL3, OpenAL32, networking & VC++ DLLs ready.',
        detail='Zero admin rights or system PATH edits required.',
    )


def check_game_data(root, game_id='k1'):
    """Gate 3: Verify isolated KotOR game data copy (`test-install/`) and retail save isolation."""
    copied_dir, valid = games.copied_game_dir(root, game_id)
    if not valid:
        retail = games.find_retail_install(game_id)
        hint = f'Auto-detected retail KotOR at {retail}' if retail else 'Select your Steam or GOG KotOR folder in Step 2.'
        reason = games.check_game_source(game_id, copied_dir) if copied_dir.exists() else 'Game data has not been copied yet.'
        return dict(
            id='game_data',
            label='KotOR I Isolated Game Data',
            status='needs_setup',
            summary=reason,
            detail=hint,
            copied_dir=str(copied_dir),
            retail_detected=str(retail) if retail else None,
        )

    bifs = list((copied_dir / 'data').glob('*.bif'))
    rims = list((copied_dir / 'modules').glob('*.rim'))
    tlk_size = (copied_dir / 'dialog.tlk').stat().st_size if (copied_dir / 'dialog.tlk').is_file() else 0
    if not bifs or not rims or tlk_size < 1024:
        return dict(
            id='game_data',
            label='KotOR I Isolated Game Data',
            status='fail',
            summary='Game data folder is missing core .bif/.rim archives or dialog.tlk is truncated.',
            detail=f'Found {len(bifs)} .bif files, {len(rims)} module .rim files in {copied_dir}.',
            copied_dir=str(copied_dir),
        )

    return dict(
        id='game_data',
        label='KotOR I Isolated Game Data',
        status='pass',
        summary=f'Verified isolated copy ({len(bifs)} data archives, {len(rims)} module archives).',
        detail=f'{copied_dir} • Your retail Steam/GOG saves and Override remain untouched.',
        copied_dir=str(copied_dir),
    )


def check_workspace(root):
    """Gate 4: Verify writable `local/player2/` profile folder and ephemeral loopback sockets."""
    root = Path(root)
    private = root / 'local' / 'player2'
    probe_file = private / '.launcher-write-probe'
    try:
        private.mkdir(parents=True, exist_ok=True)
        probe_file.write_text('ok', encoding='utf-8')
        probe_file.unlink(missing_ok=True)
    except OSError as error:
        return dict(
            id='workspace_ready',
            label='Writable Companion Memory & Loopback',
            status='fail',
            summary=f'Cannot write to {private}.',
            detail=f'Move KotOR: Unscripted out of protected folders like Program Files ({error}).',
        )

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tcp:
            tcp.bind(('127.0.0.1', 0))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.bind(('127.0.0.1', 0))
    except OSError as error:
        return dict(
            id='workspace_ready',
            label='Writable Companion Memory & Loopback',
            status='fail',
            summary='Localhost 127.0.0.1 loopback socket blocked.',
            detail=str(error),
        )

    free_gb = shutil.disk_usage(root).free / (1024 ** 3)
    return dict(
        id='workspace_ready',
        label='Writable Companion Memory & Loopback',
        status='pass',
        summary=f'Local profile unlocked & loopback sockets healthy ({free_gb:.1f} GB free on drive).',
        detail=str(private),
    )


def check_ai_service(root, *, deep=False, client_factory=Player2Client, balance_fn=None,
                     voice_client_factory=VoiceClient, prompt_current=None):
    """Gate 5: Verify Player2 or OpenRouter reachability, auth, credits/joules, and optional live LLM smoke ping."""
    root = Path(root)
    active_provider = backend.provider(root)
    use_or, or_model, or_key_hint = openrouter_setup.chosen(root)
    game_id = resolve_game_client_id(root)
    p2_exe = find_player2_executable()

    base_info = dict(
        id='ai_service',
        label='AI connection and voice',
        provider=active_provider,
        openrouter_model=or_model,
        openrouter_key_hint=or_key_hint,
        player2_installed=bool(p2_exe),
        player2_exe=str(p2_exe) if p2_exe else None,
        joules=None,
        voice_ready=False,
        voice_count=0,
        latency_ms=None,
        answering_model=None,
        sample_line=None,
    )

    try:
        client = client_factory(game_id, root=root)
        t0 = time.monotonic()
        health_note = client.health()
        health_ms = round((time.monotonic() - t0) * 1000)
    except Player2Error as error:
        action = 'start_player2' if (active_provider == 'player2' and p2_exe) else (
            'get_player2' if active_provider == 'player2' else 'setup_openrouter'
        )
        return dict(
            base_info,
            status='fail',
            summary=str(error),
            detail=('Click "Start Player2 App" or "Configure OpenRouter" below, then click Re-Verify.'
                    if active_provider == 'player2'
                    else 'Open "AI & OpenRouter Setup" below to paste/verify your key or switch back to Player2.'),
            recommended_action=action,
        )

    # Check Joule balance & TTS voice catalog when Player2 is reachable
    if active_provider == 'player2':
        try:
            bal = joules_balance(root) if balance_fn is None else balance_fn()
            if isinstance(bal, (int, float)):
                base_info['joules'] = float(bal)
        except Exception:
            pass
        try:
            voices = voice_client_factory().list_voices(game_id)
            base_info['voice_ready'] = bool(voices)
            base_info['voice_count'] = len(voices)
        except Exception:
            base_info['voice_ready'] = False

    if not deep:
        if active_provider == 'player2':
            bal = base_info['joules']
            bal_txt = f' • {bal:,.0f} Joules' if bal is not None else ''
            v_txt = f' • {base_info["voice_count"]} TTS voices ready' if base_info['voice_ready'] else ''
            summary = f'Player2 v{health_note} connected ({health_ms} ms){bal_txt}{v_txt}.'
            status = 'warn' if (bal is not None and bal < 200) else 'pass'
        else:
            summary = f'{health_note} ({health_ms} ms)'
            status = 'pass'
        return dict(
            base_info,
            status=status,
            latency_ms=health_ms,
            summary=summary,
            detail='Use "Test AI reply" for a live prompt. This may use credits.',
        )

    # An explicit test may have been superseded during health or voice discovery.
    if prompt_current is not None and not prompt_current():
        return dict(base_info, status='warn', summary='Replaced by a newer check.', detail='No prompt sent.')

    # Only the optional live check asks the model to generate a reply.
    messages = [
        dict(
            role='system',
            content=(
                'You are an Old Republic spacer checking your comm-link before boarding the Ebon Hawk. '
                'Reply with JSON {"ready": true, "line": "<one short upbeat in-world sentence under 14 words>"}.'
            ),
        ),
        dict(role='user', content='Comm check before takeoff.'),
    ]

    def _check_smoke(val):
        if not isinstance(val, dict) or val.get('ready') is not True or not str(val.get('line') or '').strip():
            raise ValueError('unexpected smoke payload')
        return dict(ready=True, line=' '.join(str(val['line']).split())[:140])

    try:
        t1 = time.monotonic()
        ans = client._structured_call(
            messages, 'launcher_preflight_smoke', SMOKE_SCHEMA, 'companion-intent',
            _check_smoke, temperature=0.5, max_tokens=200, failed='The AI model did not answer the preflight check.',
            wait=25,
        )
        smoke_ms = round((time.monotonic() - t1) * 1000)
    except Player2Error as error:
        return dict(
            base_info,
            status='fail',
            summary=f'{active_provider.title()} is reachable, but the live model test failed: {error}',
            detail='Pick a working model in Player2 or configure OpenRouter before launching.',
            recommended_action='setup_openrouter' if active_provider == 'openrouter' else 'check_model',
        )

    model_used = client.last_model or (or_model if active_provider == 'openrouter' else 'Player2 active model')
    bal = base_info['joules']
    bal_txt = f' • {bal:,.0f} J' if bal is not None else ''
    return dict(
        base_info,
        status='warn' if (bal is not None and bal < 200) else 'pass',
        latency_ms=smoke_ms,
        answering_model=model_used,
        sample_line=ans['line'],
        summary=f'Live AI verified on {model_used} in {smoke_ms} ms{bal_txt}!',
        detail=f'Comm check reply: "{ans["line"]}"',
    )


def run_preflight(root, *, game_id='k1', deep_ai=False, client_factory=Player2Client,
                  balance_fn=None, voice_client_factory=VoiceClient, prompt_current=None):
    """Execute all 5 post-install & pre-launch gates and compute overall readiness (`thumbs_up`)."""
    root = Path(root)
    ensure_shipped_id_saved(root)
    checks = [
        check_engine_integrity(root),
        check_runtime_deps(root),
        check_game_data(root, game_id=game_id),
        check_workspace(root),
        check_ai_service(
            root, deep=deep_ai, client_factory=client_factory,
            balance_fn=balance_fn, voice_client_factory=voice_client_factory, prompt_current=prompt_current,
        ),
    ]
    game_installed = checks[2]['status'] == 'pass'
    all_passed = all(c['status'] in ('pass', 'warn') for c in checks)
    return dict(
        game_id=game_id,
        deep_ai=bool(deep_ai),
        game_installed=game_installed,
        all_passed=all_passed,
        thumbs_up=bool(all_passed and game_installed),
        checks=checks,
        checked_at=round(time.time(), 2),
    )


def preview_companion_voice(root, *, text=None, voice_client=None):
    """Play a short live companion TTS test line through the local Player2 app (`POST /v1/tts/speak`)."""
    game_id = resolve_game_client_id(root)
    vc = voice_client or VoiceClient()
    line = text or "Comm link's clear, partner. Ship's warm, blasters are charged — ready whenever you are."
    try:
        voices = vc.list_voices(game_id)
        picked = voices[0] if voices else None
        audio_b64 = vc.speak(
            game_id,
            line,
            voice_id=picked['id'] if picked else '',
            language=picked.get('language') if picked else None,
            instructions='Warm, confident Old Republic spacer checking comms before takeoff.',
            play_in_app=True,
        )
        return dict(
            ok=True,
            voice_name=picked['name'] if picked else 'Player2 Default',
            line=line,
            has_audio_b64=bool(audio_b64),
            audio_b64=audio_b64 or '',
        )
    except VoiceError as error:
        return dict(ok=False, error=str(error))
