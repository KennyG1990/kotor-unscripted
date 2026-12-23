"""Exercise the performance fixture against both confirmed and uncertain delivery."""
import json

import pytest

import test_perf_and_hardening as perf
from kotor_player2 import network_access, sandbox_server


def test_legacy_receipts_preserve_names_and_reject_missing_targets():
    host = perf._CountingFakeHost('tar_m02aa')
    host.clients = [dict(id=1, name='Aria', guest={'id': 100}),
                    dict(id=2, name='1', guest={'id': 200}),
                    dict(id=3, name='Waiting')]

    def receipt(command):
        result = host.cmd('coopsandbox ' + command)
        return json.loads(result['output'][0]) if result['output'] else None

    assert receipt('set_alignment 1 105') == dict(ok=True, player='1', good_evil=100)
    assert receipt('set_alignment aria -3') == dict(ok=True, player='Aria', good_evil=0)
    assert receipt('set_alignment 88 50') is None
    assert receipt('party clear 3') is None
    for invalid in ('party set -1 Aria', 'party set 7', 'party clear', 'party set x Aria',
                    'set_alignment Aria', 'set_alignment Aria 1_0', 'set_alignment Aria 2147483648'):
        assert receipt(invalid) is None
    assert receipt('party clear 2') == dict(ok=True, player='1', party_id=0)
    assert receipt('party set 7 Aria 88 Waiting') == dict(ok=True, members=['Aria'], party_id=7)


@pytest.mark.parametrize('missing', ['set_alignment', 'party'])
@pytest.mark.parametrize('fault', ['empty', 'wrong'])
def test_retry_until_receipt_then_quiet(tmp_path, monkeypatch, missing, fault):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    root = perf.PerfAndHardeningTests()._make_fake_root(tmp_path / 'mod')
    host = perf._CountingFakeHost('tar_m02aa', support_step_bundle=True, support_hud_batch=True)
    host.clients = [dict(id=1, name='Aria', guest=dict(id=201, name='Aria', level=5))]
    cfg = sandbox_server.SandboxServerConfig(zone_id='tar_m02aa', bot_count=0).clean()
    daemon = sandbox_server.SandboxServerDaemon(root, host, tmp_path / 'state', cfg)
    receipt = host._receipt

    def uncertain(op, args):
        if op == missing:
            if fault == 'empty':
                return None
            return dict(ok=True, player='Other', members=['Other'], party_id=0, good_evil=50)
        return receipt(op, args)

    def advance():
        host.all_cmds.clear()
        daemon.step()
        return [c.split()[1] for c in host.all_cmds if c.startswith('coopsandbox ')]

    try:
        with monkeypatch.context() as patch:
            patch.setattr(host, '_receipt', uncertain)
            daemon.initialize_world()
            advance()
            retry = advance()
            assert missing in retry
            assert ('party' if missing == 'set_alignment' else 'set_alignment') not in retry
        assert missing in advance()
        assert not {'set_alignment', 'party'}.intersection(advance())
    finally:
        daemon.shutdown()
