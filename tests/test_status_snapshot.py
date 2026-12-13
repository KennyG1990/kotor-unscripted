"""Status file readers, writers, contention and managed area ownership."""
from unittest.mock import Mock

import pytest

import test_server_checkpoint

cluster = test_server_checkpoint.cluster
standalone = test_server_checkpoint.standalone


@pytest.mark.parametrize('kind', ['cluster', 'standalone'])
def test_status_readers_see_previous_snapshot_until_replacement(kind, request, monkeypatch):
    import json
    from kotor_player2.mmo_server import status_file

    owner = request.getfixturevalue(kind)
    folder = owner.state_dir if kind == 'cluster' else owner.server_dir
    publish = owner.write_cluster_status if kind == 'cluster' else owner.write_status
    target = folder / 'server-status.json'
    target.write_bytes(b'{"old":true}')
    observed = []

    def interrupt(staged, dest):
        assert staged.parent == folder and dest == target
        observed.append((json.loads(dest.read_bytes()), json.loads(staged.read_bytes())))
        raise OSError('status publication interrupted')

    with monkeypatch.context() as patch:
        patch.setattr(status_file, '_publish', interrupt)
        with pytest.raises(OSError, match='interrupted'):
            publish()
    assert len(observed) == 1
    previous, pending = observed[0]
    assert previous == {'old': True} and pending['zone'] == 'tar_m02aa'
    assert target.read_bytes() == b'{"old":true}'
    assert not list(folder.glob('.server-status-*.tmp'))
    report = publish()
    assert json.loads(target.read_bytes()) == json.loads(json.dumps(report))


@pytest.mark.parametrize('winerror,failures,attempts', [(32, 1, 2), (5, 2, 3), (32, 9, 3), (99, 1, 1)])
def test_status_reader_contention_is_bounded(tmp_path, monkeypatch, winerror, failures, attempts):
    from kotor_player2.mmo_server import status_file

    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')
    other = tmp_path / '.server-status-other.tmp'
    other.write_bytes(b'writing')
    replace = status_file.os.replace
    calls = []

    def busy(staged, dest):
        calls.append(staged)
        assert dest.read_bytes() == b'{}'
        if len(calls) <= failures:
            error = PermissionError('busy')
            error.winerror = winerror
            raise error
        replace(staged, dest)

    with monkeypatch.context() as patch:
        patch.setattr(status_file.os, 'replace', busy)
        if failures >= attempts:
            with pytest.raises(PermissionError, match='busy'):
                status_file.write_snapshot(tmp_path, {'next': True})
            assert target.read_bytes() == b'{}'
        else:
            status_file.write_snapshot(tmp_path, {'next': True})
            assert target.read_text(encoding='utf-8') == '{\n  "next": true\n}'
    assert len(calls) == attempts and len(set(calls)) == 1
    assert other.read_bytes() == b'writing' and not calls[0].exists()


def test_status_never_initializes_missing_world_or_replaces_good_data_on_bad_json(tmp_path):
    from kotor_player2.mmo_server.status_file import write_snapshot

    missing = tmp_path / 'lost'
    with pytest.raises(FileNotFoundError):
        write_snapshot(missing, {})
    assert not missing.exists()
    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')
    with pytest.raises(TypeError):
        write_snapshot(tmp_path, {'broken': object()})
    assert target.read_bytes() == b'{}' and not list(tmp_path.glob('*.tmp'))


def test_partial_status_write_cannot_truncate_visible_file(tmp_path, monkeypatch):
    from kotor_player2.mmo_server import status_file

    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')
    create = status_file.tempfile.NamedTemporaryFile

    def partial(**options):
        stream = create(**options)
        write = stream.write

        def interrupt(text):
            write(text[:4])
            stream.flush()
            assert target.read_bytes() == b'{}'
            raise OSError('partial status write')

        stream.write = interrupt
        return stream

    monkeypatch.setattr(status_file.tempfile, 'NamedTemporaryFile', partial)
    with pytest.raises(OSError, match='partial status write'):
        status_file.write_snapshot(tmp_path, dict(players=['Guest']))
    assert list(tmp_path.iterdir()) == [target] and target.read_bytes() == b'{}'


def test_status_read_recovers_from_brief_lock_and_handles_invalid_json(tmp_path, monkeypatch):
    from kotor_player2.mmo_server import status_file

    assert status_file.read_snapshot(tmp_path) == {}
    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{')
    assert status_file.read_snapshot(tmp_path) == {}
    error = PermissionError('reader busy')
    error.winerror = 32
    read = Mock(side_effect=[error, b'{"ok": true}', error, error, error])
    monkeypatch.setattr(type(target), 'read_bytes', read)
    assert status_file.read_snapshot(tmp_path) == {'ok': True}
    assert status_file.read_snapshot(tmp_path) == {}
    assert read.call_count == 5


def test_windows_status_reader_does_not_block_another_world(tmp_path):
    import os
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from kotor_player2.mmo_server import status_file

    if os.name != 'nt':
        pytest.skip('Windows status mutex')
    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')
    other = tmp_path / 'other'
    other.mkdir()
    ready = threading.Event()
    done = threading.Event()

    def hold():
        with status_file._access(target):
            ready.set()
            assert done.wait(5)

    with ThreadPoolExecutor(max_workers=1) as pool:
        held = pool.submit(hold)
        try:
            assert ready.wait(2)
            status_file.write_snapshot(other, {'other': True})
            assert status_file.read_snapshot(other) == {'other': True}
            with pytest.raises(TimeoutError, match='busy'):
                status_file.write_snapshot(tmp_path, {'changed': True})
            assert target.read_bytes() == b'{}'
        finally:
            done.set()
        held.result(timeout=2)
    status_file.write_snapshot(tmp_path, {'recovered': True})
    assert status_file.read_snapshot(tmp_path) == {'recovered': True}


@pytest.mark.parametrize('kind', ['cluster', 'standalone'])
def test_periodic_status_timeout_survives_and_retries(kind, request, monkeypatch):
    from kotor_player2.mmo_server import status_file

    owner = request.getfixturevalue(kind)
    grouped = kind == 'cluster'
    folder = owner.state_dir if grouped else owner.server_dir
    tick = owner.step_all if grouped else owner.step
    last = '_last_status_write' if grouped else 'last_status_write'
    target = folder / 'server-status.json'
    target.write_bytes(b'{"old":true}')

    def busy(staged, dest):
        raise TimeoutError('status busy')

    with monkeypatch.context() as patch:
        patch.setattr(status_file, '_publish', busy)
        setattr(owner, last, -100)
        tick()
    assert target.read_bytes() == b'{"old":true}'
    if grouped:
        assert any(row['source'] == 'status.publish' for row in owner.recent_errors)
    else:
        assert any('Status refresh delayed' in row for row in owner.events)
    setattr(owner, last, -100)
    tick()
    assert status_file.read_snapshot(folder)['zone'] == 'tar_m02aa'


@pytest.mark.parametrize('payload', [b'null', b'[]', b'["row"]', b'3'])
def test_status_reader_rejects_non_object_json(tmp_path, payload):
    from kotor_player2.mmo_server import status_file

    (tmp_path / 'server-status.json').write_bytes(payload)
    assert status_file.read_snapshot(tmp_path) == {}


def test_periodic_status_does_not_hide_other_timeouts(cluster, monkeypatch):
    monkeypatch.setattr(cluster, 'write_cluster_status', Mock(side_effect=TimeoutError('unrelated timeout')))
    cluster._last_status_write = -100
    with pytest.raises(TimeoutError, match='unrelated timeout'):
        cluster.step_all()


def test_completed_restart_is_not_repeated_for_a_busy_status_file(cluster, monkeypatch):
    from kotor_player2.mmo_server import status_file

    publish = status_file._publish

    def busy_cluster_only(staged, target):
        if target.parent == cluster.state_dir:
            raise PermissionError('rotation denied')
        publish(staged, target)

    with monkeypatch.context() as patch:
        patch.setattr(status_file, '_publish', busy_cluster_only)
        result = cluster.perform_rolling_update_restart(apply_update=False)
        assert result['ok'] and cluster.update_restarts == 1
        assert cluster.recent_errors[-1]['source'] == 'status.publish'
        with pytest.raises(PermissionError):
            cluster.write_cluster_status()
    cluster.write_cluster_status()
    assert status_file.read_snapshot(cluster.state_dir)['zone'] == cluster.gateway_zone
    assert cluster.update_restarts == 1


@pytest.mark.parametrize('zone', ['ebo_m12aa', 'raid_star_forge'])
def test_area_boot_preserves_complete_galaxy_status(cluster, zone):
    from kotor_player2.mmo_server.status_file import read_snapshot

    snapshot = cluster.write_cluster_status()
    before = (cluster.state_dir / 'server-status.json').read_bytes()
    assert snapshot['mode'] == 'multishard_cluster'
    cluster.ensure_shard(zone)
    assert (cluster.state_dir / 'server-status.json').read_bytes() == before
    cluster.write_cluster_status()
    current = read_snapshot(cluster.state_dir)
    assert {row['zone'] for row in current['active_shards']} == {zone, cluster.gateway_zone}


def test_standalone_world_initialization_publishes_its_status(standalone):
    from kotor_player2.mmo_server.status_file import read_snapshot

    standalone.initialize_world()
    assert read_snapshot(standalone.server_dir)['zone'] == standalone.zone.zone_id


def test_status_cleanup_failure_keeps_original_error(tmp_path, monkeypatch):
    from kotor_player2.mmo_server import status_file

    target = tmp_path / 'server-status.json'
    target.write_bytes(b'{}')

    def busy(staged, dest):
        raise PermissionError('replace denied')

    def locked(*args, **kwargs):
        raise PermissionError('cleanup denied')

    with monkeypatch.context() as patch:
        patch.setattr(status_file, '_publish', busy)
        patch.setattr(type(target), 'unlink', locked)
        with pytest.raises(status_file.SnapshotDenied, match='replace denied') as caught:
            status_file.write_snapshot(tmp_path, {'new': True})
    assert 'cleanup' in caught.value.__notes__[0]
    assert target.read_bytes() == b'{}'
    assert len(list(tmp_path.glob('.server-status-*.tmp'))) == 1
