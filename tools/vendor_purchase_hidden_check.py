"""STAB-2. Exercise a purchase and interrupted settlement on two disposable hidden clients."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
from contextlib import closing
import subprocess
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hidden_clients import _launch_client
import mmo_systematic_overhaul_harness as harness
from kotor_player2 import engine, mmo_economy, mmo_vendors, sandbox_cluster, sandbox_server

ITEM = 'g_i_medeqpmnt01'


def snapshot(shop, recovery):
    # Capture only the durable state, before normal disconnect can save either character.
    recovery.mkdir()
    with closing(sqlite3.connect(shop.cluster_store.db_path)) as src, closing(sqlite3.connect(recovery / 'cluster.db')) as dst:
        src.backup(dst)


def interrupt_purchase(phase, daemon, seller, buyer, listing, check):
    """Stop at a known boundary without letting the purchase code attempt compensation."""
    class Interrupted(BaseException):
        pass

    shop = daemon.vendor_mgr
    original = daemon._sandbox_op

    def operation(op, *args):
        if op != 'grant':
            return original(op, *args)
        credits = args[2]
        if phase == 'reserve' and credits == -400:
            raise Interrupted
        result = original(op, *args)
        if credits == {'debit': -400, 'grant': 0, 'collect': 380}.get(phase):
            raise Interrupted
        return result

    with patch.object(daemon, '_sandbox_op', operation):
        try:
            check('sale confirmed before collection', shop.buy_from_vendor(daemon, buyer, 'Lyra', listing)[0])
            shop.collect_earnings(daemon, seller, 'Vex', vendor_id='hub_manm26aa')
        except Interrupted:
            return
        raise RuntimeError('Did not reach the requested interruption')


def trade(daemon, check, recovery, phase):
    clients = {c['guest']['name']: c for c in daemon.host.state('netstatus')['clients']}
    seller, buyer = clients['Vex'], clients['Lyra']
    shop = daemon.vendor_mgr

    def wallet(entry):
        credits, items = mmo_economy.inspect_inventory(daemon, entry, entry['guest']['name'])
        return credits, sum(i.get('stack', 1) for i in items if i.get('resref') == ITEM)

    daemon._sandbox_op('grant', seller['id'], 0, 0, ITEM)
    check('rent', shop.rent_shelf(daemon, seller, 'Vex')[0])
    seller_start = wallet(seller)
    check('consign', shop.consign_item(daemon, seller, 'Vex', ITEM, 400)[0])
    listing = shop.browse_vendor_stock('hub_manm26aa')[0]['listing_id']
    original = shop._save_unlocked

    def blocked_ledger():
        if shop.data['listings'][listing]['status'] == 'sold_player':
            raise OSError('simulated settlement outage')
        original()

    initial, qty = wallet(buyer)
    if phase:
        interrupt_purchase(phase, daemon, seller, buyer, listing, check)
        snapshot(shop, recovery)
        paid = phase != 'reserve'
        delivered = phase in ('grant', 'collect')
        collected = phase == 'collect'
        seller_state = (seller_start[0], seller_start[1] - 1)
        check('buyer at interruption', wallet(buyer) == (initial - 400 * paid, qty + int(delivered)), wallet(buyer))
        check('seller at interruption', wallet(seller) == (seller_state[0] + 380 * collected, seller_state[1]), wallet(seller))
        # Only collection follows a durable delivery receipt. Other cuts precede it.
        return ((initial - 400, qty + 1) if collected else (initial, qty)), seller_state, listing

    with patch.object(shop, '_save_unlocked', blocked_ledger):
        ok, message = shop.buy_from_vendor(daemon, buyer, 'Lyra', listing)
    check('settlement interrupted after delivery', not ok and
          shop.data['listings'][listing]['status'] == 'delivered', message)
    check('one debit and one item', wallet(buyer) == (initial - 400, qty + 1), wallet(buyer))
    snapshot(shop, recovery)
    for attempt in (1, 2):
        reopened = mmo_vendors.VendorManager(shop.server_dir)
        ledger = reopened.get_owner_ledger('Vex')
        check(f'open {attempt} has one payout', ledger['accrued_credits'] == 380
              and ledger['listings'][0]['commission_paid'] == 20)
        check(f'open {attempt} saved the buyer', bool(reopened.cluster_store.load_player_vault('Lyra')[1]))
    check('repeat purchase refused', not shop.buy_from_vendor(daemon, buyer, 'Lyra', listing)[0])
    check('buyer unchanged', wallet(buyer) == (initial - 400, qty + 1))
    return (initial - 400, qty + 1), (seller_start[0], seller_start[1] - 1), listing


def verify_restart(daemon, check, phase, buyer_state, seller_state, listing):
    clients = {c['guest']['name']: c for c in daemon.host.state('netstatus')['clients']}
    seller, buyer = clients['Vex'], clients['Lyra']
    shop = daemon.vendor_mgr

    def wallet(entry):
        credits, items = mmo_economy.inspect_inventory(daemon, entry, entry['guest']['name'])
        return credits, sum(i.get('stack', 1) for i in items if i.get('resref') == ITEM)

    check('buyer restored after restart', wallet(buyer) == buyer_state, wallet(buyer))
    check('seller restored without consigned item', wallet(seller) == seller_state, wallet(seller))
    if phase:
        collecting = phase == 'collect'
        row = shop.data['listings'][listing]
        check('durable receipt state', row['status'] == ('sold_player' if collecting else 'purchase_pending'))
        check('reservation retained', bool(row['purchase']['id']))
        check('unavailable for resale', not shop.browse_vendor_stock('hub_manm26aa'))
        check('repeat purchase refused after restart', not shop.buy_from_vendor(daemon, buyer, 'Lyra', listing)[0])
        check('no unconfirmed payout', not shop.collect_earnings(daemon, seller, 'Vex', vendor_id='hub_manm26aa')[0])
        if collecting:
            hold = shop.data['shelves']['hub_manm26aa']['vex']['pending_payout']
            check('payout retained for review', hold['amount'] == 380 and bool(hold['id']))
        check('no second debit or grant', wallet(buyer) == buyer_state)
        check('no repeated collection', wallet(seller) == seller_state)
        return
    check('one payout after restart', shop.get_owner_ledger('Vex')['accrued_credits'] == 380)
    check('collect', shop.collect_earnings(daemon, seller, 'Vex', vendor_id='hub_manm26aa')[0])
    check('seller net', wallet(seller) == (seller_state[0] + 380, seller_state[1]), wallet(seller))
    check('nothing remains to collect', shop.get_owner_ledger('Vex')['accrued_credits'] == 0)


def main(lab, phase=None):
    os.environ.update(REONE_COOP_LOOPBACK='1', NO_PROXY='127.0.0.1,localhost')
    runs = ROOT / 'local' / 'player2-engine-runs'
    run = runs / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-vendor-purchase')
    run.mkdir(parents=True)
    procs, logs, channels, results = [], [], [], []
    cluster = None
    engines = engine.engine_set(lab)

    def check(label, passed, detail=None):
        results.append(dict(check=label, passed=bool(passed), detail=detail))
        print(label, bool(passed), detail, flush=True)
        if not passed:
            raise RuntimeError(label)

    try:
        game = harness._build_isolated_game_dir(lab / 'test-install', run / 'isolated')
        port = engine.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = engine.available_port(socket.SOCK_DGRAM)
        config = sandbox_server.SandboxServerConfig(
            zone_id='manm26aa', galaxy_mode='k1', port=port, bot_count=0, max_players=2,
            starting_credits=4000, single_port_mux=False, authoritative_vault=True,
            max_llm_calls_per_hour=0, council_enabled=False, council_max_llm_calls_per_hour=0).clean()

        # Cluster shutdown discards registered engine copies. These clients need to
        # outlive the first server, so register them only for final cleanup.
        with patch.dict(os.environ, KOTOR_KEEP_TEST_ENGINES='1'):
            for name in ('Vex', 'Lyra'):
                engine.copy_runtime(engines['join'], run / name)

        def start(folder):
            nonlocal cluster
            cluster = sandbox_cluster.SandboxClusterCoordinator(
                lab, folder, config, loopback_only=True, isolated_runtime=True, game_dir=game)
            daemon = cluster.boot_gateway()['daemon']
            for name in ('Vex', 'Lyra'):
                spec = dict(tag=name, dir=run / name, name=name, gender='female', class_name='soldier')
                _launch_client(cluster, engines, game, port, spec, run, procs, logs, channels, galaxy_mode='k1')
            harness._pump_cluster(cluster, 1.5)
            return daemon

        recovery = run / 'recovery'
        expected = trade(start(run / 'cluster'), check, recovery, phase)
        for channel in channels:
            try:
                channel.cmd('quit')
            except (RuntimeError, OSError):
                pass
        for proc in procs:
            proc.wait(timeout=20)
        channels.clear()
        cluster.shutdown()
        cluster = None
        check('client profiles survived shutdown',
              all((run / name / 'coop_rejoin.json').is_file() for name in ('Vex', 'Lyra')))
        verify_restart(start(recovery), check, phase, *expected)
    finally:
        for name in ('Vex', 'Lyra'):
            engine.discard_engine_copy_at_exit(run / name)
        report = dict(engine=engines['sha256'], interruption=phase, results=results)
        (run / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        print(run.name, len(results), 'checks')
        for channel in channels:
            try:
                channel.cmd('quit')
            except (RuntimeError, OSError):
                pass
        try:
            if cluster:
                cluster.shutdown()
        finally:
            for proc in procs:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)
            for log in logs:
                log.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--lab', type=Path, required=True)
    parser.add_argument('--interrupt', choices=('reserve', 'debit', 'grant', 'collect'))
    args = parser.parse_args()
    main(args.lab, args.interrupt)
