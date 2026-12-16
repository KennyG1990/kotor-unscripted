"""STAB-2. Exercise market IDs, fees and owner returns on a disposable K1 lab.

Run from this checkout with the build lock. Inspect normal.png, held.png and
reopened.png in the new local run. The backup precedes disconnect and save.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

import vendor_purchase_hidden_check as h
import hidden_clients
import mmo_fullscale_load_benchmark as bench
from kotor_player2 import mmo_vendors as market
from kotor_player2 import network_access

root = h.ROOT
zone = 'hub_manm26aa'
clients = {}


def offline(event, args):
    if event in ('http.client.connect', 'urllib.Request'):
        raise RuntimeError('HTTP disabled')
    if (
        event in ('socket.connect', 'socket.sendto')
        and isinstance(args[-1], tuple)
        and args[-1][0] not in ('localhost', '127.0.0.1', '::1')
    ):
        raise RuntimeError('loopback only')


def validate(lab, pin):
    if not __debug__:
        raise RuntimeError('Assertions required')
    local = (root / 'local').resolve()
    if local.parent != root or lab.parent != local or not lab.name.startswith('market-check-'):
        raise ValueError('Use a private local/market-check-* lab')
    for game in (lab / 'test-install', lab / 'games/k2'):
        if (
            not (game / 'chitin.key').is_file()
            or not game.resolve().is_relative_to(lab)
            or (game / 'saves').exists()
        ):
            raise ValueError('Expected isolated test data without saves')
    for side in ('host', 'join'):
        path = (lab / 'play/fork' / side / 'engine.exe').resolve()
        if not path.is_relative_to(lab) or hashlib.sha256(path.read_bytes()).hexdigest() != pin:
            raise ValueError('Wrong test engine')
    if h.engine.engine_set(lab)['sha256'] != pin or bench.evidence.engine_ids():
        raise RuntimeError('Engine already active or lab manifest mismatch')


start = time.monotonic()
last = 0


def guard(force=False):
    global last
    now = time.monotonic()
    if now - start > 270:
        raise TimeoutError('validation time limit')
    if force or now - last > 0.55:
        gpu = bench._sample_nvidia_gpu()
        ram = bench.psutil.virtual_memory()
        print('reserve', int(ram.available / 2**20), gpu.get('vram_free_mib'), flush=True)
        bench._require_reserve((3072, 1280), ram, gpu)
        last = now


build_args = hidden_clients.build_client_args


def modest(*a, **kw):
    kw['enhanced'] = False
    return build_args(*a, **kw) + ['--texquality', '2', '--shadowres', '0']


original_launch = h._launch_client


def launch(cluster, engines, game, port, spec, run, procs, logs, channels, **kw):
    guard(True)
    if spec['name'] == 'Vex':
        launch.startgpu = bench._sample_nvidia_gpu()['vram_free_mib']
    else:
        now = bench._sample_nvidia_gpu()['vram_free_mib']
        if now < 1280 + max(0, launch.startgpu - now):
            raise RuntimeError('second client reserve')
    ch = original_launch(cluster, engines, game, port, spec, run, procs, logs, channels, **kw)
    clients[spec['name']] = (ch, cluster, run)
    guard(True)
    return ch


step = h.sandbox_cluster.SandboxClusterCoordinator.step_all


def guarded(self, *a, **kw):
    guard()
    return step(self, *a, **kw)


def live(d):
    return {c['guest']['name']: c for c in d.host.state('netstatus')['clients']}


def wallet(d, c):
    credits, items = h.mmo_economy.inspect_inventory(d, c, c['guest']['name'])
    return credits, sum(i.get('stack', 1) for i in items if i['resref'] == h.ITEM)


def ledger(d, c, check, label, click=False):
    name = c['guest']['name']
    ch, cluster, run = clients[name]
    check(label + ' ledger sent', market.open_vendor_ledger_menu(d, int(c['id']), name, c, vendor_id=zone))
    h.harness._pump_cluster(cluster, 1.0)
    check(label + ' menu open', ch.state('dumpstate').get('screen') == 'in_game_menu')
    info = h.harness._capture_png(ch, run / name, label, run / (label + '.png'))
    check(label + ' rendered', info['width'] == 1280 and info['height'] == 720)
    if click:
        ch.cmd('guiclick BTN_FEEDBACK')
        h.harness._pump_cluster(cluster, 1.5)


def trade(d, check, recovery, *_):
    v = d.vendor_mgr
    s = v.cluster_store
    expected = recovery.parent / 'cluster' / 'cluster.db'
    if Path(s.db_path).resolve() != expected or not expected.is_relative_to(
        root / 'local' / 'player2-engine-runs'
    ):
        raise ValueError('Expected an isolated market database')
    a, b = [live(d)[name] for name in ('Vex', 'Lyra')]
    for c in (a, b):
        name = c['guest']['name']
        d._sandbox_op('grant', c['id'], 0, 0, h.ITEM)
        check(name + ' shelf', v.rent_shelf(d, c, name)[0])
    original = d._sandbox_op
    charges = []

    def lose_debit(op, *args, **kw):
        reply = original(op, *args, **kw)
        if op == 'vendor_credits':
            charges.append(args[-1])
            raise RuntimeError('injected fee reply loss')
        return reply

    with patch.object(d, '_sandbox_op', lose_debit):
        check('first deed', v.buy_vendor_deed(d, a, 'Vex')[0])
    check('only one debit after lost reply', charges == [-750] and wallet(d, a)[0] == 3150)
    before_refund = wallet(d, b)
    moves = []

    def observe_refund(op, *args, **kw):
        reply = original(op, *args, **kw)
        if op == 'vendor_credits':
            moves.append((args[-1], wallet(d, b)[0]))
        return reply

    with (
        patch.object(d, '_sandbox_op', observe_refund),
        patch.object(v, '_save_unlocked', side_effect=OSError('injected save failure')) as failure,
    ):
        ok, msg = v.buy_vendor_deed(d, b, 'Lyra')
    check(
        'fee refund proven after failed save',
        not ok
        and 'refunded' in msg
        and failure.call_count == 1
        and moves == [(-750, before_refund[0] - 750), (750, before_refund[0])]
        and wallet(d, b) == before_refund,
        moves,
    )
    with s.transaction() as db:
        held = db.execute('SELECT COUNT(*) FROM vendor_fees').fetchone()[0]
    check('no outstanding payment after confirmed refund', held == 0)
    check('first consignment', v.consign_item(d, a, 'Vex', h.ITEM, 400)[0])
    initial = wallet(d, b)
    seller = wallet(d, a)
    before = s.load_vendors(strict=True)
    for key, op in [
        ('next_listing_id', lambda: v.consign_item(d, b, 'Lyra', h.ITEM, 400)),
        ('next_vendor_id', lambda: v.buy_vendor_deed(d, b, 'Lyra')),
    ]:
        with s.transaction() as db:
            removed = db.execute('DELETE FROM vendor_meta WHERE key=?', (key,)).rowcount
            if removed != 1:
                raise ValueError('Expected exactly one market counter')
        with patch.object(d, '_sandbox_op', wraps=d._sandbox_op) as spy:
            refused = not op()[0]
            check(key + ' no wallet or item command', not spy.called)
        check(
            key + ' refused before spending', refused and wallet(d, b) == initial and wallet(d, a) == seller
        )
        with s.transaction() as db:
            db.execute('INSERT INTO vendor_meta VALUES(?,?)', (key, json.dumps(before[key])))
        check(key + ' original ledger intact', s.load_vendors(strict=True) == before)
    check('second deed', v.buy_vendor_deed(d, b, 'Lyra')[0])
    check('second consignment', v.consign_item(d, b, 'Lyra', h.ITEM, 400)[0])
    check('one charge and item', wallet(d, b) == (initial[0] - 750, initial[1] - 1))
    ledger(d, a, check, 'normal', True)
    check('one returned via menu', wallet(d, a) == (seller[0], seller[1] + 1), wallet(d, a))
    check('repeat refused', not v.reclaim_unsold(d, a, 'Vex', 'L0001')[0])
    original = d._sandbox_op
    delivered = []

    def drop(op, *args, **kwargs):
        reply = original(op, *args, **kwargs)
        if op == 'grant':
            delivered.append(wallet(d, b))
            raise RuntimeError('injected reply loss after native delivery')
        return reply

    with patch.object(d, '_sandbox_op', drop):
        ok, msg = v.reclaim_unsold(d, b, 'Lyra', 'L0002')
    check(
        'native grant then lost reply',
        not ok and 'review' in msg.lower() and delivered == [(initial[0] - 750, initial[1])],
        delivered,
    )
    check('no second claim', not v.reclaim_unsold(d, b, 'Lyra', 'L0002')[0] and wallet(d, b) == delivered[0])
    check('buyer blocked', not v.buy_from_vendor(d, a, 'Vex', 'L0002')[0] and not v.browse_vendor_stock(zone))
    h.snapshot(v, recovery)
    ledger(d, b, check, 'held')
    return (wallet(d, a), (initial[0] - 750, initial[1] - 1))


def restart(d, check, phase, w1, w2, **_):
    v = d.vendor_mgr
    a, b = [live(d)[name] for name in ('Vex', 'Lyra')]
    state = v.cluster_store.load_vendors(strict=True)
    for table in ('listings', 'player_vendors'):
        check(
            'cold owners ' + table, [r['owner'] for _, r in sorted(state[table].items())] == ['Vex', 'Lyra']
        )
    check(
        'successful return saved once',
        wallet(d, a) == w1 and state['listings']['L0001']['status'] == 'reclaimed',
        wallet(d, a),
    )
    check(
        'prior inventory plus durable hold',
        wallet(d, b) == w2 and state['listings']['L0002']['status'] == 'reclaim_pending',
        wallet(d, b),
    )
    check('buyer still blocked', not v.buy_from_vendor(d, a, 'Vex', 'L0002')[0])
    check(
        'no retry across restart',
        not v.reclaim_unsold(d, b, 'Lyra', 'L0002')[0]
        and not v.reclaim_unsold(d, a, 'Vex', 'L0001')[0]
        and wallet(d, a) == w1
        and wallet(d, b) == w2,
    )
    ledger(d, b, check, 'reopened')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, required=True)
    parser.add_argument('--engine-sha256', required=True)
    args = parser.parse_args()
    lab = args.lab.resolve()
    validate(lab, args.engine_sha256)
    os.environ.update(REONE_COOP_LOOPBACK='1', NO_PROXY='127.0.0.1,localhost')
    sys.addaudithook(offline)
    bench._require_reserve((6000, 3500))
    try:
        with (
            patch.object(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1'),
            patch.object(hidden_clients, 'build_client_args', modest),
            patch.object(h, '_launch_client', launch),
            patch.object(h, 'trade', trade),
            patch.object(h, 'verify_restart', restart),
            patch.object(h.sandbox_cluster.SandboxClusterCoordinator, 'step_all', guarded),
        ):
            h.main(lab)
    finally:
        print('remaining engines', len(bench.evidence.engine_ids()), flush=True)
    assert not bench.evidence.engine_ids()


if __name__ == '__main__':
    main()
