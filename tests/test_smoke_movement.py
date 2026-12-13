"""Check movement evidence independently of the smoke gate."""
import json

import pytest

from tools.smoke_movement import inspect_run


def probe(x, tick=100):
    snapshot = dict(tick=tick, generation=3, controlled=7, objects=[dict(id=7, pos=[x, 2, 0])])
    return dict(role='GuestPlayer', command='coopdump', reply=dict(ok=True, output=[json.dumps(snapshot)]))


def run(folder, *, accepted=False, offset=0, change=None):
    command = 'coopmove 3 2 0'
    reply = dict(ok=True, cmd=command, output=['coop move_to seq=4 actor=7 target=0'])
    events = [probe(0), dict(role='GuestPlayer', command=command, reply=reply), probe(offset, 112)]
    status = dict(mode='free', state='joined', generation=3, slot=dict(id=7), appliedTick=120,
                  lastResult=dict(seq=4, accepted=accepted, reason='none' if accepted else 'busy', hostTick=105))
    if change:
        change(status, events)
    (folder/'guest').mkdir()
    (folder/'result.json').write_text(json.dumps(dict(mode='free', engine_sha256='a'*64, failed=1)))
    (folder/'guest/failure-net.json').write_text(json.dumps(status))
    (folder/'transcript.jsonl').write_text('\n'.join(map(json.dumps, events)))
    return inspect_run(folder)


@pytest.mark.parametrize('accepted', [False, True])
@pytest.mark.parametrize('offset', [0, 0.5, 0.51])
def test_decision_is_separate_from_motion_and_original_verdict(tmp_path, accepted, offset):
    result = run(tmp_path, accepted=accepted, offset=offset)
    assert result['decision'] == ('accepted' if accepted else 'busy')
    assert result['moved'] == (offset > 0.5)
    assert result['run_failed']


@pytest.mark.parametrize('change', [
    lambda s, e: s.pop('lastResult'),
    lambda s, e: s['lastResult'].update(seq=5),
    lambda s, e: s['lastResult'].update(accepted='yes'),
    lambda s, e: s['lastResult'].update(hostTick=99),
    lambda s, e: s['lastResult'].update(hostTick=121),
    lambda s, e: s.update(generation=4),
    lambda s, e: s['slot'].update(id=8),
    lambda s, e: e[1]['reply'].update(ok=False),
    lambda s, e: e[1]['reply'].update(output=['private diagnostic']),
    lambda s, e: e[1]['reply'].update(output=['coop move_to seq=4 actor=8 target=0']),
    lambda s, e: e.pop(),
])
def test_missing_or_unrelated_receipt_is_inconclusive(tmp_path, change):
    result = run(tmp_path, change=change)
    assert result['decision'] == 'inconclusive'
    assert 'private' not in str(result)


def test_absent_run_is_inconclusive(tmp_path):
    assert inspect_run(tmp_path) == {'decision': 'inconclusive'}
