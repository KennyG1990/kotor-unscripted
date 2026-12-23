"""Compare a Windows runtime fixture with one development engine directory.

Run once per seat, passing the host or join build directory, the reference
fixture directory and the pinned engine SHA-256. Requires pefile locally.
Only compares local EXE/DLL files and static imports (including delay loads).
Imports absent from both folders (including system libraries), dynamic loading
and full packaging are separate checks.
"""
import argparse
import hashlib
from pathlib import Path
import stat

if __package__:
    from . import package
else:
    import package


def imports(path):
    import pefile

    with pefile.PE(str(path), fast_load=True) as image:
        image.parse_data_directories(directories=[
            pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT'],
            pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT'],
        ])
        for table in ('DIRECTORY_ENTRY_IMPORT', 'DIRECTORY_ENTRY_DELAY_IMPORT'):
            for entry in getattr(image, table, ()):
                yield entry.dll.decode('ascii')


def binaries(folder):
    info = folder.lstat()
    if (not stat.S_ISDIR(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Expected a non-redirected binary directory.')
    files = {}
    for file in folder.iterdir():
        if file.suffix.lower() not in ('.exe', '.dll'):
            continue
        key = file.name.casefold()
        info = file.lstat()
        if (key in files or not stat.S_ISREG(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(f'Ambiguous or redirected binary: {file.name}')
        files[key] = file
    if 'engine.exe' not in files:
        raise ValueError('Missing engine.exe')
    return files


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def compare(build, fixture, expected, read_imports=imports):
    source, target = binaries(build), binaries(fixture)
    if digest(source['engine.exe']) != expected.lower():
        raise ValueError('Development engine differs from the pinned revision.')
    reached = set()
    pending = ['engine.exe']
    while pending:
        name = pending.pop()
        if name in reached:
            continue
        if name not in target:
            raise ValueError(f'Missing runtime binary: {name}')
        if digest(target[name]) != digest(source[name]):
            raise ValueError(f'Runtime binary differs: {name}')
        if name != 'engine.exe' and name not in package.VC_RUNTIME and not package.library_of(target[name]):
            raise ValueError(f'Unrecognized runtime library: {name}')
        reached.add(name)
        for entry in read_imports(source[name]):
            key = entry.casefold()
            if key in source:
                pending.append(key)
    extras = target.keys() - reached
    if extras:
        raise ValueError('Unexpected runtime binaries: ' + ', '.join(sorted(extras)))
    unused = source.keys() - reached
    if unused - {'gmock_main.dll'}:
        raise ValueError('Unexplained development binaries: ' + ', '.join(sorted(unused)))
    return len(reached), sorted(unused)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('fixture', type=Path)
    parser.add_argument('sha256')
    args = parser.parse_args()
    try:
        count, unused = compare(args.build, args.fixture, args.sha256)
    except ImportError:
        parser.error('Install pefile in the diagnostic environment to inspect Windows binaries.')
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(f'{count} matching local binaries. Development only: {", ".join(unused) or "none"}.')


if __name__ == '__main__':
    main()
