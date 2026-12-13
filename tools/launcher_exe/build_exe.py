"""Compile the native Win32 C++17 `KotOR Unscripted.exe` launcher & self-unpacker (`tools/launcher_exe/build_exe.py`).

Uses Visual Studio 2022 `vcvars64.bat` + `rc.exe` + `cl.exe /O2 /EHsc /std:c++17 /MT` so the resulting executable:
- Requires zero external DLLs (static CRT `/MT`, Windows system DLLs only)
- Requires zero UAC admin elevation (`asInvoker` manifest embedded via resource)
- Carries the custom multi-resolution `unscripted.ico` icon and version metadata
- Works both as installed `KotOR Unscripted.exe` and as single-file `KotOR-Unscripted-Setup-<ver>.exe` when a ZIP +
  24-byte `KOTORUNS` trailer is appended by `tools/package.py`.
"""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TRAILER_MAGIC = b'KOTORUNS'

VCVARS_CANDIDATES = (
    Path(r'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat'),
    Path(r'C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat'),
    Path(r'C:\Program Files\Microsoft Visual Studio\2022\Professional\VC\Auxiliary\Build\vcvars64.bat'),
    Path(r'C:\Program Files\Microsoft Visual Studio\2022\Enterprise\VC\Auxiliary\Build\vcvars64.bat'),
)


def find_vcvars64():
    for path in VCVARS_CANDIDATES:
        if path.is_file():
            return path
    return None


def compile_launcher_exe(output_exe):
    """Compile `tools/launcher_exe/main.cpp` + `launcher.rc` to `output_exe` and return its Path."""
    vcvars = find_vcvars64()
    if vcvars is None:
        raise RuntimeError('Visual Studio 2022 vcvars64.bat was not found on this machine.')
    output_exe = Path(output_exe).resolve()
    output_exe.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as build_tmp:
        tmp = Path(build_tmp)
        res_file = tmp / 'launcher.res'
        obj_file = tmp / 'main.obj'
        bat_file = tmp / 'compile_launcher.bat'
        bat_file.write_text(
            '@echo off\r\n'
            f'call "{vcvars}" >nul || exit /b 1\r\n'
            f'rc.exe /nologo /fo "{res_file}" "{HERE / "launcher.rc"}" || exit /b 1\r\n'
            f'cl.exe /nologo /O2 /EHsc /std:c++17 /MT /utf-8 '
            f'"{HERE / "main.cpp"}" "{res_file}" '
            f'/Fe:"{output_exe}" /Fo:"{obj_file}" '
            f'/link /SUBSYSTEM:WINDOWS /INCREMENTAL:NO || exit /b 1\r\n',
            encoding='utf-8',
        )
        completed = subprocess.run(['cmd.exe', '/d', '/c', str(bat_file)], cwd=str(HERE), capture_output=True, text=True)
        if completed.returncode != 0 or not output_exe.is_file():
            raise RuntimeError(
                f'Failed to compile KotOR Unscripted.exe (exit {completed.returncode}):\n'
                f'{completed.stdout}\n{completed.stderr}'
            )
    return output_exe


def make_self_extracting_setup(stub_exe, zip_path, output_setup_exe):
    """Build single-file `KotOR-Unscripted-Setup-<ver>.exe` by appending `zip_path` + 24-byte `KOTORUNS` trailer."""
    stub_bytes = Path(stub_exe).read_bytes()
    zip_path = Path(zip_path)
    zip_size = zip_path.stat().st_size
    zip_offset = len(stub_bytes)
    trailer = struct.pack('<QQ8s', zip_offset, zip_size, TRAILER_MAGIC)

    output_setup_exe = Path(output_setup_exe).absolute()
    output_setup_exe.parent.mkdir(parents=True, exist_ok=True)
    with output_setup_exe.open('xb') as out:
        out.write(stub_bytes)
        with zip_path.open('rb') as zin:
            while chunk := zin.read(4 * 1024 * 1024):
                out.write(chunk)
        out.write(trailer)
    return output_setup_exe


if __name__ == '__main__':
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else (ROOT / 'dist' / 'KotOR Unscripted.exe')
    built = compile_launcher_exe(target)
    print(f'Compiled: {built} ({built.stat().st_size / 1024:.1f} KB)')
