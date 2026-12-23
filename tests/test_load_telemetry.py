"""LOAD-1 progress reporting through the coordinator's existing public import."""
import json

import pytest

from kotor_player2 import sandbox_cluster as cluster


def test_complete_lines_and_paging_across_truncation(tmp_path):
    path = tmp_path / 'load.ndjson'
    read = cluster.read_load_telemetry
    assert not read(path)['exists']
    path.write_bytes(b'{"stage":"init"}\n[]\nno-json\n{"loaded_count":9}\n{"kind":"ready"}')
    first = read(path, max_events=1)
    assert first['next_cursor'] == 1 and first['loaded_count'] == 9
    assert first['events'][0]['stage'] == 'init' and not first['ready']
    with path.open('ab') as writer:
        writer.write(b'\n')
    tail = read(path, cursor=1)
    assert [ev['kind'] for ev in tail['events']] == ['stage', 'ready']
    assert tail['ready'] and tail['next_cursor'] == 3
    path.write_bytes(b'{"stage":"mount_k2"}\n')
    restarted = read(path, cursor=3)
    assert restarted['next_cursor'] == 1 and restarted['events'][0]['stage'] == 'mount_k2'
    assert not restarted['ready']


@pytest.mark.parametrize('field,value', [
    ('loaded_count', '?'), ('missing_count', [1]), ('error_count', {}), ('ts_ms', 'nan'),
    ('ms', 'unknown'), ('ms', 'inf'), ('ms', 'nan'), ('loaded_count', '1e500'),
])
def test_bad_metric_preserves_fatal_event_and_other_counts(tmp_path, field, value):
    path = tmp_path / 'load.ndjson'
    fatal = dict(kind='fatal', stage='mount_k2', detail='missing', **{field: value})
    path.write_text('{"loaded_count":47}\n' + json.dumps(fatal) + '\n')
    snapshot = cluster.read_load_telemetry(path)
    assert snapshot['events'][1][field] == 0
    assert snapshot['loaded_count'] == 47
    assert snapshot['fatal'] and snapshot['fatal_detail'] == 'missing'
    json.dumps(snapshot, allow_nan=False)


def test_fatal_stays_visible_outside_the_current_page(tmp_path):
    path = tmp_path / 'load.ndjson'
    path.write_bytes(b'{"kind":"ready"}\n{"fatal":true,"stage":"mount_k1","detail":"missing"}\n'
                     b'{"kind":"ready","stage":"ready"}\n')
    result = cluster.read_load_telemetry(path, cursor=2)
    assert result['fatal'] and not result['ready']
    assert result['stage'] == 'mount_k1'
    assert result['next_cursor'] == 3 and result['events'][0]['kind'] == 'ready'


def test_bad_progress_does_not_hide_dedicated_boot_failure(tmp_path):
    path = tmp_path / 'load.ndjson'
    path.write_bytes(b'{"missing_count":"?"}\n{"kind":"fatal","stage":"init","detail":"missing"}\n')
    with pytest.raises(RuntimeError, match="failed in stage 'init'.*missing"):
        cluster.wait_for_dedicated_world(None, 'tar_m02aa', timeout=1, telemetry_path=path)
