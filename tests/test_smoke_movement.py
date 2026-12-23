"""Check movement evidence independently of the smoke gate."""
import json

import pytest

from tools.smoke_movement import inspect_run
from tools.smoke_reone import _should_retry_tutorial_busy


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


def host_evidence(folder, change=None):
    row = dict(id=5, generation=3, welcomed=True, guest=dict(id=7))
    host = dict(role='host', mode='free', module='end_m01aa', generation=3, tick=150, clients=[row])
    end = dict(normal=True, dialog='end_trask01', entry=45, tick=107)
    state = dict(module='end_m01aa', tick=140, coop=dict(role='host'), conversationEnds=[end])
    (folder/'host').mkdir()
    if change:
        change(host, state)
    (folder/'host/failure-net.json').write_text(json.dumps(host))
    (folder/'host/failure-state.json').write_text(json.dumps(state))
    return run(folder, change=lambda s, e: s.update(role='client', module='end_m01aa', clientId=5))


@pytest.mark.parametrize('delta', [-10, 0, 2, 13])
def test_tutorial_end_is_relative_to_reported_host_tick(tmp_path, delta):
    result = host_evidence(tmp_path, lambda h, s: s['conversationEnds'][0].update(tick=105+delta))
    assert result['tutorial_end_minus_receipt_ticks'] == delta
    assert result['decision'] == 'busy' and not result['moved']


@pytest.mark.parametrize('change', [
    lambda h, s: h.update(generation=4),
    lambda h, s: h.update(module='unrelated'),
    lambda h, s: h.update(tick=139),
    lambda h, s: h['clients'][0].update(id=9),
    lambda h, s: h['clients'][0]['guest'].update(id=8),
    lambda h, s: h['clients'].append(h['clients'][0]),
    lambda h, s: s.update(tick=103),
    lambda h, s: s['conversationEnds'].append(s['conversationEnds'][0]),
    lambda h, s: s['conversationEnds'][0].update(entry=73),
    lambda h, s: s['conversationEnds'][0].update(normal=False),
    lambda h, s: s['conversationEnds'][0].update(tick=True),
    lambda h, s: s['conversationEnds'][0].update(tick=141),
    lambda h, s: s['conversationEnds'][0].update(dialog='private'),
    lambda h, s: s.update(conversationEnds=None),
])
def test_unrelated_tutorial_evidence_never_changes_movement_result(tmp_path, change):
    result = host_evidence(tmp_path, change)
    assert result['decision'] == 'busy' and 'tutorial_end_minus_receipt_ticks' not in result
    assert 'private' not in str(result)


def busy_details(host, **update):
    item = dict(actor=7, generation=3, seq=4, hostTick=105, source='clicks')
    item.update(update)
    host['clients'][0]['lastBusyMove'] = item


@pytest.mark.parametrize('source', ['world', 'movie', 'screen', 'conversation', 'commandable', 'clicks', 'script'])
def test_only_exact_busy_receipt_explains_rejection(tmp_path, source):
    result = host_evidence(tmp_path, lambda h, s: busy_details(h, source=source))
    assert result['busy_source'] == source and result['decision'] == 'busy'


@pytest.mark.parametrize('wrong', [
    dict(actor=8), dict(seq=5), dict(seq=4.0), dict(hostTick=104), dict(generation=2), dict(source='private'),
])
def test_different_busy_move_cannot_explain_the_command(tmp_path, wrong):
    result = host_evidence(tmp_path, lambda h, s: busy_details(h, **wrong))
    assert result['decision'] == 'busy' and 'busy_source' not in result
    assert 'private' not in str(result)


@pytest.mark.parametrize('source', ['clicks', 'conversation'])
def test_tutorial_busy_retry_allows_known_tutorial_sources_only(source):
    assert _should_retry_tutorial_busy('free', 'end_m01aa', {'source': source}) is True


@pytest.mark.parametrize('source', ['commandable', 'script', 'world', 'movie', 'screen', '', None])
def test_tutorial_busy_retry_refuses_unexpected_busy_sources(source):
    assert _should_retry_tutorial_busy('free', 'end_m01aa', {'source': source}) is False


@pytest.mark.parametrize('mode,module,last_busy', [
    ('story', 'end_m01aa', {'source': 'clicks'}),
    ('story', 'end_m01aa', {'source': 'conversation'}),
    ('free', 'tar_m02aa', {'source': 'clicks'}),
    ('free', None, {'source': 'clicks'}),
    ('free', 'end_m01aa', None),
])
def test_tutorial_busy_retry_requires_free_mode_endar_spire_with_receipt(mode, module, last_busy):
    assert _should_retry_tutorial_busy(mode, module, last_busy) is False
