"""Compare local package outputs before tagging. This does not run or sign the installer."""
import json
import struct
import zipfile
import zlib

# tools/launcher_exe/inflate_zip.hpp::inspect_self_trailer
TRAILER = struct.Struct('<QQ8s')


def _compare(left, right, size, description):
    while size:
        count = min(size, 1024 * 1024)
        chunk = left.read(count)
        if len(chunk) != count or chunk != right.read(count):
            raise ValueError(f'Installer and portable ZIP have different {description}.')
        size -= count


def check_pair(setup, archive, tag, commit):
    """Read both artifacts without extracting them or loading the entire ZIP into memory."""
    with setup.open('rb') as installer, archive.open('rb') as portable:
        total = installer.seek(0, 2)
        if total < 64:
            raise ValueError('Incomplete installer.')
        installer.seek(-TRAILER.size, 2)
        offset, size, magic = TRAILER.unpack(installer.read(TRAILER.size))
        if (magic != b'KOTORUNS' or not offset or size <= 22 or offset + size + TRAILER.size != total
                or size != portable.seek(0, 2)):
            raise ValueError('Installer trailer does not describe the complete portable ZIP.')
        installer.seek(offset)
        portable.seek(0)
        _compare(installer, portable, size, 'payloads')
        portable.seek(0)
        try:
            with zipfile.ZipFile(portable) as packed:
                _check_contents(packed, installer, offset, tag, commit)
        except (zipfile.BadZipFile, zlib.error, EOFError, KeyError) as exc:
            raise ValueError('Unreadable or incomplete portable ZIP.') from exc


def _check_contents(packed, installer, offset, tag, commit):
    root = f'KotOR-Unscripted-{tag}/'
    names = packed.namelist()
    if len(names) != len(set(names)) or not all(name.startswith(root) for name in names):
        raise ValueError('Expected one versioned package root with distinct entries.')
    version = json.loads(packed.read(root + 'build-version.json'))
    if not isinstance(version, dict) or version.get('release_tag') != tag or version.get('lab_commit') != commit:
        raise ValueError('Package version does not match the requested tag and checkout commit.')
    launcher = packed.getinfo(root + 'KotOR Unscripted.exe')
    if launcher.file_size != offset:
        raise ValueError('Installer launcher size differs from the portable launcher.')
    installer.seek(0)
    with packed.open(launcher) as stub:
        _compare(installer, stub, offset, 'launchers')
    if packed.testzip() is not None:
        raise ValueError('Portable ZIP failed its file integrity check.')
