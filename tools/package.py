"""Build the player package: one folder (and a zip of it) with everything a player needs except the game itself.

  python tools/package.py                    # dist/KotOR-Unscripted-<version>/ and its zip
  python tools/package.py --no-python        # without the bundled Python; players then need their own

Use a fresh --out directory to repeat a version. An earlier folder may contain player saves.

What goes in: the engine fork's build (play/fork, without saves or logs), the Microsoft C++ runtime it needs (copied
beside it, so players need not install it), the companion program, the first-run setup, the guided OpenRouter setup
and its key locker, launchers, the player's readme, the Python it runs on, and every licence and notice (LICENSES/,
indexed in LICENSES/THIRD-PARTY.txt). The build stops if a library ships without a licence it knows.

The companion program is GPL-3.0 (Ken, 2026-11-22), as the engine is; its source is the Python in the package. The
libraries under the LGPL (OpenAL Soft, the game's sound; FFmpeg, its films) have their exact source archives put in
dist/<package>-sources/, to be attached to the same GitHub release (Ken, 2026-11-22). They come from vcpkg's own
download cache, the archives the engine was built from; the build stops if one is missing.

The game's Player2 Game Client ID goes in, as player2-game.json (Ken, 2026-11-22: "publish a player 2 game record.
Allow it to use this"). An explicit ID overrides the local registration, then the lab profile.
The registration file stays outside source control.

What never goes in: game files (the player's own KotOR is copied on first run), saves, logs, tests, the lab's private
local/ folder, or any key.
"""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from kotor_player2.registration import project_game_id, valid_game_id  # noqa: E402

NAME = 'KotOR-Unscripted'
ENGINE_SOURCE = ROOT / 'engine'                      # integrated GPL-3.0 engine source tree: licences and notices
# The Python bundled with the package: python.org's official embeddable build of the version the mod is tested on,
# downloaded 2026-11-22 with Ken's approval; python.exe and python312.dll checked as signed by the Python Software
# Foundation. Kept in the ignored packages/ folder; a file that does not match this hash is refused.
PYTHON_EMBED = ROOT / 'packages' / 'python-embed' / 'python-3.12.10-embed-amd64.zip'
PYTHON_EMBED_SHA256 = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'
PYTHON_EMBED_URL = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip'
# The Microsoft C++ runtime the engine imports (MSVCP140, VCRUNTIME140, VCRUNTIME140_1 and their companions), copied
# beside engine.exe from Visual Studio's own redistributable folder, as Microsoft allows for app-local deployment. Its
# Windows half (the Universal CRT) is part of Windows 10 and 11.
VC_REDIST_GLOBS = ('C:/Program Files (x86)/Microsoft Visual Studio/2022/*/VC/Redist/MSVC/14.*/x64/Microsoft.VC143.CRT',
                   'C:/Program Files/Microsoft Visual Studio/2022/*/VC/Redist/MSVC/14.*/x64/Microsoft.VC143.CRT')
VC_RUNTIME = ('msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll', 'msvcp140_atomic_wait.dll', 'msvcp140_codecvt_ids.dll',
              'vcruntime140.dll', 'vcruntime140_1.dll', 'vcruntime140_threads.dll', 'concrt140.dll')
ENGINE_FOLDERS = ('play/fork/host', 'play/fork/join')
LGPL_PORTS = ('openal-soft', 'ffmpeg')        # their source goes beside every release
COMPANION_COPYRIGHT = 'Copyright (C) 2026 KennyG1990'
# Each library the engine ships with: the vcpkg port its licence comes from, and where its source is.
LIBRARIES = (
    ('GameNetworkingSockets', 'gamenetworkingsockets', 'Valve GameNetworkingSockets', 'https://github.com/ValveSoftware/GameNetworkingSockets'),
    ('OpenAL32', 'openal-soft', 'OpenAL Soft', 'https://github.com/kcat/openal-soft'),
    ('SDL3', 'sdl3', 'SDL 3', 'https://github.com/libsdl-org/SDL'),
    ('abseil_dll', 'abseil', 'Abseil', 'https://github.com/abseil/abseil-cpp'),
    ('av', 'ffmpeg', 'FFmpeg (LGPL build)', 'https://ffmpeg.org/download.html'),
    ('sw', 'ffmpeg', 'FFmpeg (LGPL build)', 'https://ffmpeg.org/download.html'),
    ('boost_', 'boost-json', 'Boost', 'https://www.boost.org'),
    ('fmt', 'fmt', '{fmt}', 'https://github.com/fmtlib/fmt'),
    ('libcrypto', 'openssl', 'OpenSSL', 'https://github.com/openssl/openssl'),
    ('libprotobuf', 'protobuf', 'Protocol Buffers', 'https://github.com/protocolbuffers/protobuf'),
)
# (source, destination) folders and files copied whole, then filtered by SKIP.
TREES = ('kotor_player2', 'tools/launcher_exe', 'play/fork/host', 'play/fork/join')
FILES = ('tools/companion.py', 'tools/launcher.py', 'tools/setup_game.py', 'tools/setup_openrouter.py',
         'tools/key_locker.py', 'tools/sandbox_server.py', 'tools/sandbox_client.py',
         'tools/sandbox_runner.py', 'tools/server_directory.py', 'tools/custom_character_pipeline.py',
         'play/fork/engine.json')
SKIP = ('__pycache__', '*.pyc', '*.log', 'saves', 'imgui.ini', 'companion-process.log', 'engine.log', '*.dmp', 'Temp',
        'currentgame', 'gameinprogress', 'logs', '*.obj', '*.res', 'crash-reports')
# Anything matching these must never be in a package; the build stops if one turns up.
FORBIDDEN = ('profile.json', 'openrouter.json', 'openrouter-spend.json', 'openrouter-models-cache.json',
             '*.sqlite', '*.key', 'chitin.key', 'dialog.tlk', '*.bif', '*.rim',
             'swkotor.exe', '*.sav', 'locker.json', 'locker-session.json', 'server.json', 'launcher-server.json',
             'github-diag-token.json', 'github-diag-uploads.json', 'latest-crash-report.json')
GAME_FILE = 'player2-game.json'
FIND_PYTHON = r"""set "PY=%~dp0python\python.exe"
if not exist "%PY%" set "PY=py -3"
"""
LAUNCHER = r"""@echo off
rem KotOR: Unscripted. First run copies the game data from your own Knights of the Old Republic; then the game starts
rem with your companion. Your game folder, saves and mods are never changed.
setlocal
cd /d "%~dp0"
""" + FIND_PYTHON + r"""%PY% tools\setup_game.py --if-needed
if errorlevel 1 goto failed
%PY% tools\companion.py --play
if errorlevel 1 goto failed
exit /b 0
:failed
echo.
echo Something went wrong; the message above says what. Press a key to close.
pause >nul
exit /b 1
"""
OPENROUTER_LAUNCHER = r"""@echo off
rem KotOR: Unscripted. Set up OpenRouter for your companion, step by step, or go back to Player2.
setlocal
cd /d "%~dp0"
""" + FIND_PYTHON + r"""%PY% tools\setup_openrouter.py
echo.
echo Press a key to close.
pause >nul
"""
README = """KotOR: Unscripted
=================

Knights of the Old Republic with one more person in your party: a companion written new each time you play, who
remembers, judges what you do, argues, and grows. Their words come from an AI model, through the Player2 app or
through your own OpenRouter account.

What you need
- Knights of the Old Republic (the first game), installed from Steam, GOG or disc.
- Windows 10 or 11, 64-bit, and about {gb} GB free for a copy of the game data.
- One of the two ways to the AI model below.{needs}

Playing (Single-Player Companion, Dedicated Server, or MMO Client)
1. Run "KotOR-Unscripted-Setup-<version>.exe" to unpack into a clean folder, or unzip this folder anywhere and
   double-click "KotOR Unscripted.exe".
2. In the unified Setup & Launcher window:
   - Step 1: Choose Player2 or OpenRouter AI service + voice.
   - Step 2: Point at your Knights of the Old Republic folder (auto-detected for Steam & GOG). Setup copies and
     SHA-256 checks the game data into test-install\\ without ever modifying your retail game folder, saves, or mods.
   - Single-Player Companion: Click "Play KotOR: Unscripted".
   - Mini PC Dedicated Server: Open Multiplayer Sandbox -> Dedicated Server tab, configure port (UDP 27015+) /
     password / AI budget, and click "Start Dedicated Server". Includes live RCON console, server health,
     one-click UPnP port forwarding, and GitHub main update checks.
   - MMO Client: Open Multiplayer Sandbox -> Connect to Server, enter your server IP + port, choose your Starting
     World (Taris, Korriban, Dantooine, Kashyyyk, Tatooine, or Manaan), and click "Launch & Connect".

Where your companion's words come from
- Player2 (the usual way): install the Player2 app from https://player2.game, sign in, and leave it running while
  you play. You choose the model in the Player2 app.
- OpenRouter (your own account): double-click "Set up OpenRouter.cmd" and follow the steps. It explains what
  OpenRouter is and what it costs, opens OpenRouter's key page for you, keeps your key encrypted on this PC, checks
  it, and lets you pick a model (the one that played the character best in our tests comes first). You pay
  OpenRouter for what you use. Run it again any time to change the model or go back to Player2.

If your companion goes quiet
The game tells you on screen when the model can't answer and what to do: start or sign in to the Player2 app, top up,
pick another model, or use OpenRouter. When it answers again, the game says so.

Your companion's memory and settings stay in local\\ in this folder. To start over, delete local\\.
To remove the mod, delete this folder.

The companion program is free software under the GPL-3.0; its source is the Python in this folder.
Built {built} from the KotOR: Unscripted engine fork (GPL-3.0, source: {source}, commit {commit}).
The licences of the engine and of everything shipped with it are in LICENSES\\ (start with THIRD-PARTY.txt).
"""


def skipped(path):
    return any(fnmatch.fnmatch(part, pattern) for part in path.parts for pattern in SKIP)


def forbidden(path):
    return any(fnmatch.fnmatch(path.name, pattern) for pattern in FORBIDDEN)


def game_client_id(given=None):
    selected = project_game_id(ROOT) if given is None else valid_game_id(given)
    if not selected:
        raise SystemExit('Supply a valid --game-client-id or configure the lab registration.')
    return selected


def vc_runtime_folder(given=None):
    if given:
        return Path(given)
    for pattern in VC_REDIST_GLOBS:
        found = sorted(Path(pattern.split('/')[0] + '/').glob('/'.join(pattern.split('/')[1:])))
        if found:
            return found[-1]
    return None


def _engine_cmake_cache_text():
    """Read CMakeCache.txt from the monorepo `engine/build/` tree, falling back to legacy sibling build."""
    for cache_path in (
        ENGINE_SOURCE / 'build' / 'CMakeCache.txt',
        ROOT.parent / 'kotor-coop-player2' / 'build' / 'CMakeCache.txt',
    ):
        if cache_path.is_file():
            return cache_path.read_text(encoding='utf-8', errors='replace')
    return None


def vcpkg_share():
    """Where vcpkg keeps each installed library's licence: read from the engine build's own CMake cache."""
    try:
        cache = _engine_cmake_cache_text()
        if not cache:
            return None
        installed = re.search(r'^VCPKG_INSTALLED_DIR:PATH=(.+)$', cache, re.M).group(1).strip()
        return Path(installed) / 'x64-windows' / 'share'
    except (OSError, AttributeError):
        return None


def vcpkg_downloads():
    """vcpkg's download cache, where the source archives the libraries were built from are kept: read from the
    engine build's CMake cache."""
    try:
        cache = _engine_cmake_cache_text()
        if not cache:
            return None
        return Path(re.search(r'([A-Za-z]:[^\s;"=]*?/downloads)/', cache).group(1))
    except (OSError, AttributeError):
        return None


def source_archive(port, version):
    """The source archive vcpkg built this port's version from, or None."""
    downloads = vcpkg_downloads()
    plain = str(version).split('#')[0]
    if downloads is None or not plain or plain == '?':
        return None
    found = sorted(downloads.glob(f'*{port}*{plain}*.tar.*')) + sorted(downloads.glob(f'*{port}*{plain}*.zip'))
    return found[0] if found else None


def library_of(dll):
    for prefix, port, name, source in LIBRARIES:
        if dll.name.startswith(prefix):
            return port, name, source
    return None


def gather_licences(target, extra=(), python_bundled=False, vc_bundled=None, sources=None):
    """LICENSES/: the companion's and the engine's GPL and notices, each shipped library's licence, Python's and the
    C++ runtime's, and THIRD-PARTY.txt naming each one, its licence file and where its source is. Stops at a library it
    has no licence for. sources: the folder the LGPL libraries' source archives are put in (none: not gathered)."""
    out = target / 'LICENSES'
    out.mkdir(exist_ok=True)
    shutil.copy2(ROOT / 'LICENSE', out / 'companion-GPL-3.0.txt')
    rows = [('The companion program and native launcher (kotor_player2, tools, KotOR Unscripted.exe), ' + COMPANION_COPYRIGHT,
             'GPL-3.0', 'companion-GPL-3.0.txt', 'the Python and C++ source in this package (kotor_player2/, tools/)')]
    for name, as_name in (('COPYING', 'engine-GPL-3.0.txt'), ('NOTICE.md', 'engine-NOTICE.md'),
                          ('CONTRIBUTORS', 'engine-CONTRIBUTORS.txt')):
        if not (ENGINE_SOURCE / name).is_file():
            raise SystemExit(f'The engine fork\'s {name} is missing from {ENGINE_SOURCE}.')
        shutil.copy2(ENGINE_SOURCE / name, out / as_name)
    rows.append(('The engine: reone, KotOR Co-op and this fork', 'GPL-3.0', 'engine-GPL-3.0.txt, engine-NOTICE.md',
                 'https://github.com/KennyG1990/kotor-unscripted (engine/)'))
    for folder in sorted((ENGINE_SOURCE / 'extern').iterdir()):
        texts = [p for p in folder.iterdir() if p.is_file() and re.match(r'(licen[cs]e|copying)', p.name, re.I)]
        for text in texts:
            shutil.copy2(text, out / f'engine-extern-{folder.name}-{text.name}')
        if texts:
            rows.append((f'{folder.name} (built into the engine)', 'see file', f'engine-extern-{folder.name}-*', 'in the engine source, extern/'))
    share = vcpkg_share()
    dlls = sorted({p.name: p for folder in ENGINE_FOLDERS for p in (target / folder).glob('*.dll')}.values(),
                  key=lambda p: p.name)
    done = set()
    for dll in dlls:
        if vc_bundled and dll.name.lower() in VC_RUNTIME:
            continue
        found = library_of(dll)
        if found is None:
            raise SystemExit(f'Refused: {dll.name} would ship with no licence known for it (tools/package.py LIBRARIES).')
        port, name, source = found
        if port in done:
            continue
        copyright_file = share / port / 'copyright' if share else None
        if copyright_file is None or not copyright_file.is_file():
            raise SystemExit(f'Refused: no licence file for {name} ({copyright_file}).')
        shutil.copy2(copyright_file, out / f'{port}.txt')
        try:
            spdx = json.loads((share / port / 'vcpkg.spdx.json').read_text(encoding='utf-8'))['packages'][0]
            version, licence = spdx.get('versionInfo', '?'), spdx.get('licenseConcluded') or spdx.get('licenseDeclared') or ''
        except (OSError, ValueError, KeyError, IndexError):
            version, licence = '?', ''
        if port == 'ffmpeg':
            licence = 'LGPL-2.1-or-later'
        if sources is not None and port in LGPL_PORTS:
            archive = source_archive(port, version)
            if archive is None:
                raise SystemExit(f'Refused: the source archive of {name} {version} is not in vcpkg\'s download cache.')
            Path(sources).mkdir(parents=True, exist_ok=True)
            shutil.copy2(archive, Path(sources) / archive.name)
            source = f'{archive.name}, attached to this package\'s GitHub release (upstream: {source})'
        rows.append((f'{name} {version}', licence if licence and 'NOASSERTION' not in licence else 'see file',
                     f'{port}.txt', source))
        done.add(port)
    if python_bundled:
        rows.append(('Python 3.12.10 (embeddable build)', 'PSF-2.0', 'python\\LICENSE.txt', 'https://www.python.org'))
    if vc_bundled:
        (out / 'Microsoft-Visual-C++-runtime.txt').write_text(
            'Files: ' + ', '.join(vc_bundled) + ' (in play\\fork\\host and play\\fork\\join).\r\n\r\n'
            'These are the Microsoft Visual C++ 2015-2022 runtime libraries, Copyright (c) Microsoft Corporation, '
            'redistributed unmodified beside the program that uses them, as the Visual Studio 2022 licence allows for '
            'its Distributable Code (https://aka.ms/vs/17/redist.txt). They remain Microsoft\'s and are licensed under '
            'Microsoft\'s terms, not the GPL.\r\n', encoding='utf-8')
        rows.append(('Microsoft Visual C++ runtime', 'Microsoft Distributable Code', 'Microsoft-Visual-C++-runtime.txt',
                     'https://aka.ms/vs/17/redist.txt'))
    for licence in extra:
        shutil.copy2(licence, out / Path(licence).name)
    width = max(len(r[0]) for r in rows)
    index = ['KotOR: Unscripted ships with the software below. Each keeps its own licence; the file named holds it.',
             'Libraries under the LGPL are separate DLLs you may replace with your own build of the same version.', '']
    index += [f'{r[0]:<{width}}  {r[1]}\r\n{"":<{width}}  file: {r[2]}\r\n{"":<{width}}  source: {r[3]}' for r in rows]
    (out / 'THIRD-PARTY.txt').write_text('\r\n'.join(index) + '\r\n', encoding='utf-8')
    return rows


def setup_exe_path(out_dir, version):
    return Path(out_dir) / f'{NAME}-Setup-{version}.exe'


def _resolve_lab_commit(given=None):
    if given:
        return str(given).strip()
    try:
        res = subprocess.run(
            ['git', '-C', str(ROOT), 'rev-parse', 'HEAD'],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5.0,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except OSError:
        pass
    return ''


def _resolve_release_tag(given=None):
    if given:
        return str(given).strip()
    try:
        res = subprocess.run(
            ['git', '-C', str(ROOT), 'describe', '--tags', '--abbrev=0'],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5.0,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except OSError:
        pass
    return 'v0.6.0-rc1'


def reserve_output(out_dir, version):
    # A portable package may already be someone's installation. Even a failed
    # previous build is kept for inspection. Never clear or reuse its files.
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*', version) or version.endswith('.'):
        raise SystemExit('Use a single version label such as v1.2.3 or a commit hash.')
    target = Path(out_dir) / f'{NAME}-{version}'
    sources = target.with_name(target.name + '-sources')
    archive = target.with_name(target.name + '.zip')
    for path in (target, sources, archive, setup_exe_path(out_dir, version)):
        if os.path.lexists(path):
            raise SystemExit(f'Existing output preserved: {path}. Choose a fresh --out directory.')
    # Exclusive creation also covers another build starting after the checks.
    target.mkdir(parents=True)
    sources.mkdir()
    return target, sources, archive


def write_archive(target, archive):
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED) as packed:
        packed.write(target, target.name)
        for path in sorted(target.rglob('*')):
            packed.write(path, path.relative_to(target.parent))


def build(out_dir, python_zip=None, licences=(), version=None, *, game_id=None, vc_folder=None, launcher_exe=True,
          lab_commit=None, release_tag=None):
    game_id = game_client_id(game_id)
    manifest = json.loads((ROOT / 'play/fork/engine.json').read_text(encoding='utf-8'))
    engine = ROOT / 'play/fork/host/engine.exe'
    if hashlib.sha256(engine.read_bytes()).hexdigest() != manifest['sha256']:
        raise SystemExit('play/fork/host/engine.exe does not match play/fork/engine.json; stage the build first.')
    version = version or manifest.get('source_commit', 'dev')[:7]
    target, sources, archive = reserve_output(out_dir, version)
    copied = []
    for tree in TREES:
        for path in sorted((ROOT / tree).rglob('*')):
            relative = path.relative_to(ROOT)
            if path.is_dir() or skipped(relative):
                continue
            if forbidden(path):
                raise SystemExit(f'Refused: {relative} must never be in a package.')
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target / relative)
            copied.append(relative)
    for name in FILES:
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target / name)
        copied.append(Path(name))
    (target / GAME_FILE).write_text(json.dumps(dict(game='KotOR: Unscripted', game_client_id=game_id), indent=2) + '\n',
                                    encoding='utf-8')
    resolved_lab = _resolve_lab_commit(lab_commit)
    resolved_tag = _resolve_release_tag(release_tag)
    (target / 'build-version.json').write_text(
        json.dumps(dict(
            release_tag=resolved_tag,
            engine_commit=manifest.get('source_commit', ''),
            lab_commit=resolved_lab,
            branch='main',
            repo='KennyG1990/kotor-unscripted',
        ), indent=2) + '\n',
        encoding='utf-8',
    )
    vc_bundled = None
    if vc_folder is not None:
        missing = [n for n in VC_RUNTIME if not (Path(vc_folder) / n).is_file()]
        if missing:
            raise SystemExit(f'The C++ runtime folder {vc_folder} lacks {", ".join(missing)}.')
        for folder in ENGINE_FOLDERS:
            for name in VC_RUNTIME:
                shutil.copy2(Path(vc_folder) / name, target / folder / name)
        vc_bundled = VC_RUNTIME
    if python_zip:
        if hashlib.sha256(Path(python_zip).read_bytes()).hexdigest() != PYTHON_EMBED_SHA256:
            raise SystemExit(f'{python_zip} is not the verified Python embeddable build ({PYTHON_EMBED_URL}).')
        with zipfile.ZipFile(python_zip) as bundled:
            bundled.extractall(target / 'python')
        # The embeddable Python ignores PYTHONPATH and the script's folder unless told; the package's root is added.
        for pth in (target / 'python').glob('python*._pth'):
            lines = pth.read_text(encoding='utf-8').splitlines()
            if '..' not in lines:
                pth.write_text('\n'.join(lines + ['..', 'import site']) + '\n', encoding='utf-8')
    gather_licences(target, licences, python_bundled=bool(python_zip), vc_bundled=vc_bundled, sources=sources)
    (target / 'Play KotOR Unscripted.cmd').write_text(LAUNCHER.replace('\n', '\r\n'), encoding='utf-8')
    (target / 'Set up OpenRouter.cmd').write_text(OPENROUTER_LAUNCHER.replace('\n', '\r\n'), encoding='utf-8')
    compiled_stub = None
    if launcher_exe:
        sys.path.insert(0, str(ROOT))
        from tools.launcher_exe.build_exe import compile_launcher_exe, make_self_extracting_setup
        compiled_stub = compile_launcher_exe(target / 'KotOR Unscripted.exe')
    needs = ''
    if not vc_bundled:
        needs += '\n- The Microsoft Visual C++ 2015-2022 Redistributable (x64), which most PCs already have.'
    if not python_zip:
        needs += '\n- Python 3.12 or newer (this package does not carry its own).'
    from datetime import datetime, timezone
    (target / 'README.txt').write_text(README.format(
        gb=5, built=datetime.now(timezone.utc).strftime('%Y-%m-%d'), source=manifest.get('source', ''),
        commit=manifest.get('source_commit', '')[:12], needs=needs).replace('\n', '\r\n'), encoding='utf-8')
    for path in target.rglob('*'):
        if path.is_file() and forbidden(path):
            raise SystemExit(f'Refused: {path.relative_to(target)} must never be in a package.')
    write_archive(target, archive)
    if compiled_stub is not None:
        make_self_extracting_setup(compiled_stub, archive, setup_exe_path(out_dir, version))
    size = sum(p.stat().st_size for p in target.rglob('*') if p.is_file())
    return target, archive, len(copied), size, sources


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--out', default=str(ROOT / 'dist'), help='use a fresh directory when rebuilding a version')
    parser.add_argument('--python', default=str(PYTHON_EMBED) if PYTHON_EMBED.is_file() else None,
                        help=f'the Python embeddable zip to bundle (default: {PYTHON_EMBED.name} when it is there)')
    parser.add_argument('--no-python', action='store_true', help='leave Python out; players must have it installed')
    parser.add_argument('--vc-runtime', help='the Microsoft.VC143.CRT folder to copy the C++ runtime from '
                        '(default: found in Visual Studio 2022)')
    parser.add_argument('--no-vc-runtime', action='store_true', help='leave the C++ runtime out; players install it')
    parser.add_argument('--no-launcher-exe', action='store_true', help='skip compiling native KotOR Unscripted.exe')
    parser.add_argument('--game-client-id', help='the Player2 Game Client ID to ship (default: registration file, then lab profile)')
    parser.add_argument('--licence', action='append', default=[], help='another licence file to include (repeat)')
    parser.add_argument('--version')
    parser.add_argument('--lab-commit', help='explicit 40-char commit sha of kotor-unscripted to record in build-version.json')
    parser.add_argument('--release-tag', default=None, help='release tag recorded in build-version.json (default: git describe tag)')
    args = parser.parse_args(argv)
    vc_folder = None if args.no_vc_runtime else vc_runtime_folder(args.vc_runtime)
    if vc_folder is None and not args.no_vc_runtime:
        raise SystemExit('The Visual C++ runtime folder was not found; give --vc-runtime, or --no-vc-runtime.')
    target, archive, count, size, sources = build(args.out, None if args.no_python else args.python, args.licence, args.version,
                                         game_id=game_client_id(args.game_client_id), vc_folder=vc_folder,
                                         launcher_exe=not args.no_launcher_exe,
                                         lab_commit=args.lab_commit, release_tag=args.release_tag)
    print(f'Package: {target} ({count} files from the lab, {size / 1024 ** 2:.0f} MB)')
    print(f'Zip: {archive} ({archive.stat().st_size / 1024 ** 2:.0f} MB)')
    ver = target.name.removeprefix(NAME + '-')
    setup_exe = setup_exe_path(args.out, ver)
    if not args.no_launcher_exe and setup_exe.is_file():
        print(f'Installer EXE: {setup_exe} ({setup_exe.stat().st_size / 1024 ** 2:.1f} MB)')
    print(f'Attach to the same release: {sources} ({", ".join(p.name for p in sorted(sources.iterdir()))})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
