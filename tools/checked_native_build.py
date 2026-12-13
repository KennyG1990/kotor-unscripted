"""Preflight an existing Ninja Release tree. Default is dry-run only.

For local Windows use in a VS x64 developer shell after taking the ghboard
build lock. --execute requires its operator to confirm the existing lock,
ownership of this checkout and the full approved Git revision. No staging.
This helper cannot grant or independently verify those permissions.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys


class Hold(RuntimeError):
    pass


LINKS = {
    'lib/game.lib': 'static library',
    'lib/resource.lib': 'static library',
    'bin/engine.exe': 'executable',
    'bin/tests.exe': 'executable',
}
FLOOR_MIB = 10240


def configuration(root):
    folder = root / 'local/b'
    if folder.resolve() != folder or (root / 'engine').resolve() != root / 'engine':
        raise Hold('Redirected build or source directory')
    keys = {}
    for line in (folder / 'CMakeCache.txt').read_text(encoding='utf-8').splitlines():
        if line.startswith('CMAKE_') and '=' in line:
            name, value = line.split('=', 1)
            keys[name.partition(':')[0]] = value
    ninja = Path(keys.get('CMAKE_MAKE_PROGRAM', ''))
    if (keys.get('CMAKE_BUILD_TYPE') != 'Release' or keys.get('CMAKE_GENERATOR') != 'Ninja'
            or keys.get('CMAKE_PROJECT_NAME') != 'reone'
            or Path(keys.get('CMAKE_CACHEFILE_DIR', '')) != folder
            or Path(keys.get('CMAKE_HOME_DIRECTORY', '')) != root / 'engine'
            or not ninja.is_absolute() or ninja.name.lower() != 'ninja.exe' or not ninja.is_file()):
        raise Hold('Wrong build tree or Ninja missing')
    return folder, ninja


def plan(text):
    if text.strip() == 'ninja: no work to do.':
        return [], []
    objects, links = [], []
    for line in text.replace('\\', '/').splitlines():
        obj = re.fullmatch(r'plan: Building CXX object ((?:src|test)/[a-zA-Z0-9_./-]+\.obj)', line)
        link = re.fullmatch(r'plan: Linking CXX (static library|executable) (.+)', line)
        if obj and '..' not in obj[1].split('/'):
            objects.append(obj[1])
        elif link and LINKS.get(link[2]) == link[1]:
            links.append(link[2])
        else:
            raise Hold('Unexpected step in native plan')
    if not objects and not links:
        raise Hold('No plan available')
    return objects, links


def build(run, sample):
    completed = set()
    while True:
        objects, links = plan(run(['tests', 'engine'], True))
        if not objects and not links:
            return
        # Small batches keep the Windows command line bounded. Check that
        # asking for objects alone would not run a linker as a dependency.
        targets = objects[:12] if objects else links[:1]
        if completed.intersection(targets):
            raise Hold('Build target became dirty again')
        pending, linking = plan(run(targets, True))
        if ((objects and (linking or sorted(pending) != sorted(targets)))
                or (not objects and (pending or linking != targets))):
            raise Hold('Build plan changed during preflight')
        free, busy = sample()
        if type(free) is not int or free < FLOOR_MIB or busy:
            raise Hold(f'Memory or process reserve unavailable ({free} MiB free)')
        print(f'{free} MiB available before {len(targets)} object(s)' if objects
              else f'{free} MiB available before linking {targets[0]}', flush=True)
        run(targets, False)
        completed.update(targets)


def resources():
    import psutil

    # Get-Process can report Windows system process names where psutil
    # cannot. A failed inventory must never be treated as an empty list.
    query = ("$ErrorActionPreference='Stop'; $all = @(Get-Process); "
             "if (!$all.Count -or ($all | Where-Object { !$_.ProcessName })) { exit 1 }; "
             "$all | Where-Object { $_.ProcessName -in 'engine','tests','ninja','cl','link','lib' } "
             "| Select-Object -ExpandProperty ProcessName")
    busy = subprocess.check_output(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', query],
                                   text=True, timeout=10).splitlines()
    return psutil.virtual_memory().available // (1024 * 1024), busy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('revision', help='Full Git SHA of the local candidate')
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--lock-held', action='store_true', help='Operator confirms the current ghboard build lock')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if sys.platform != 'win32' or args.execute and not args.lock_held:
        raise Hold('Windows required. Execution also requires a confirmed build lock.')
    folder, ninja = configuration(root)
    env = dict(os.environ, NINJA_STATUS='plan: ')

    def verify():
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
        dirty = subprocess.check_output(['git', 'status', '--porcelain', '--', 'engine'], cwd=root)
        if head != args.revision or dirty:
            raise Hold('Source revision changed')

    def run(targets, dry):
        cmd = [str(ninja), '-j1', *(['-n'] if dry else []), *targets]
        if dry:
            return subprocess.check_output(cmd, env=env, text=True, cwd=folder, stderr=subprocess.STDOUT)
        subprocess.run(cmd, env=env, cwd=folder, check=True)

    def sample():
        verify()
        return resources()

    verify()
    if args.execute:
        build(run, sample)
        verify()
    else:
        objects, links = plan(run(['tests', 'engine'], True))
        free, busy = resources()
        print(f'Dry plan only. {len(objects)} objects, {len(links)} links. {free} MiB free, {len(busy)} competing.')
        if free < FLOOR_MIB or busy:
            raise Hold('Reserve unavailable')


if __name__ == '__main__':
    try:
        main()
    except (Hold, OSError, ImportError, subprocess.CalledProcessError) as exc:
        print(f'Build held. {exc}', file=sys.stderr)
        sys.exit(1)
