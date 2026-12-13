"""Synthetic dependency graph, no Windows binary or pefile installation required."""
import pytest

from tools import check_runtime_fixture as fixture


@pytest.fixture
def pair(tmp_path):
    build, runtime = tmp_path / 'build', tmp_path / 'runtime'
    for directory in build, runtime:
        directory.mkdir()
        for name in ('engine.exe', 'SDL3.dll', 'fmt.dll'):
            (directory / name).write_bytes(name.encode())
    (build / 'gmock_main.dll').write_bytes(b'test only')
    graph = {'engine.exe': ['sdl3.DLL', 'system.dll'], 'SDL3.dll': ['fmt.dll'], 'fmt.dll': ['SDL3.dll']}
    return build, runtime, fixture.digest(build / 'engine.exe'), graph


def test_local_graph_includes_transitive_dependencies_and_cycles(pair):
    build, runtime, pin, graph = pair
    assert fixture.compare(build, runtime, pin, lambda p: graph[p.name]) == (3, ['gmock_main.dll'])


@pytest.mark.parametrize('fault', ['omit', 'alter', 'pin', 'extra', 'unknown', 'unexplained', 'test', 'required_test'])
def test_incomplete_or_ambiguous_proof_is_refused(pair, fault):
    build, runtime, pin, graph = pair
    if fault == 'omit':
        (runtime / 'fmt.dll').unlink()
    elif fault == 'alter':
        (runtime / 'SDL3.dll').write_bytes(b'different')
    elif fault == 'pin':
        pin = '0' * 64
    elif fault == 'extra':
        (runtime / 'extra.exe').touch()
    elif fault == 'unknown':
        for directory in build, runtime:
            (directory / 'unknown.dll').touch()
        graph['engine.exe'].append('unknown.dll')
    elif fault == 'unexplained':
        (build / 'unknown.dll').touch()
    elif fault == 'test':
        (runtime / 'gmock_main.dll').write_bytes(b'test only')
    else:
        graph['engine.exe'].append('gmock_main.dll')
    with pytest.raises(ValueError):
        fixture.compare(build, runtime, pin, lambda p: graph[p.name])


def test_reads_both_import_tables(monkeypatch):
    import sys
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    image = MagicMock()
    image.DIRECTORY_ENTRY_IMPORT = [SimpleNamespace(dll=b'normal.dll')]
    image.DIRECTORY_ENTRY_DELAY_IMPORT = [SimpleNamespace(dll=b'delayed.dll')]
    pe = MagicMock()
    pe.PE.return_value.__enter__.return_value = image
    pe.DIRECTORY_ENTRY = {'IMAGE_DIRECTORY_ENTRY_IMPORT': 1, 'IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT': 13}
    monkeypatch.setitem(sys.modules, 'pefile', pe)
    assert list(fixture.imports('engine.exe')) == ['normal.dll', 'delayed.dll']
    image.parse_data_directories.assert_called_once_with(directories=[1, 13])


def test_redirected_fixture_root_refused(pair, monkeypatch):
    import stat
    from types import SimpleNamespace
    from pathlib import Path

    build, runtime, pin, graph = pair
    real = Path.lstat

    def redirected(path):
        if path == runtime:
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return real(path)

    monkeypatch.setattr(Path, 'lstat', redirected)
    with pytest.raises(ValueError, match='non-redirected'):
        fixture.compare(build, runtime, pin, lambda p: graph[p.name])
