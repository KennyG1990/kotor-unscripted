"""An offline comparison must not change the world it inspects."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from kotor_player2 import server_guard
from kotor_player2.cluster_store import ClusterStore
from tools import compare_held_progress as report
import test_held_recovery
import test_travel_handoff

route = test_travel_handoff.route


def fingerprint(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob('*') if p.is_file()}


@pytest.fixture
def world(route):
    cluster = test_held_recovery.conflict(route)
    route[1].players['Aria']['active_quest'] = {'detail': 'PRIVATE'}
    assert cluster.shutdown().saved == 1
    root = cluster.state_dir
    record, = test_held_recovery.files(root)
    return root, record


def test_fresh_process_compares_real_shutdown_without_writes(world):
    root, record = world
    before = fingerprint(root)
    result = subprocess.run([sys.executable, str(Path(report.__file__)), str(root)],
                            capture_output=True, text=True, check=True, timeout=25)
    assert 'Aria' not in result.stdout and 'PRIVATE' not in result.stdout
    assert 'owner_token' not in result.stdout and str(root) not in result.stdout
    row, = json.loads(result.stdout)['records']
    assert row['record'] == record.stem
    assert row['base_revision'] == 'changed'
    assert row['current']['bank_credits'] == 444
    assert row['paused']['bank_credits'] == 891
    assert row['changed_fields'] >= 2
    assert report.compare(root, names=True) == [dict(row, character='Aria')]
    assert fingerprint(root) == before


def test_multiple_versions_missing_and_unobserved_profiles(world):
    root, record = world
    original = json.loads(record.read_bytes())
    for i, (name, base) in enumerate([('Aria', original['base_revision']), ('Missing', 'a'*64), ('New', None)]):
        copy = dict(original, captured_ns=original['captured_ns']+i+1,
                    profile={'name': name, 'bank_credits': 0}, base_revision=base)
        record.with_name(f'{i:032x}.json').write_text(json.dumps(copy))
    before = fingerprint(root)
    rows = report.compare(root)
    assert [r['character'] for r in rows] == ['Character 1', 'Character 1', 'Character 2', 'Character 3']
    assert [r['base_revision'] for r in rows] == ['changed', 'changed', 'missing', 'never observed']
    assert rows[-1]['paused'] == {'last_level': None, 'bank_credits': 0}
    assert rows[-1]['current']['bank_credits'] is None
    assert fingerprint(root) == before


def test_unchanged_base_does_not_imply_profiles_match(route):
    cluster, src, ship, entry = route
    cluster.step_all()
    src._ensure_player('Aria', mark_dirty=True)['bank_credits'] = 891
    ship.host.clients = [dict(id=8, name='Extra', guest=dict(id=12, name='Aria'))]
    cluster.step_all()
    assert cluster.shutdown().saved == 1
    row, = report.compare(cluster.state_dir)
    assert row['base_revision'] == 'same' and row['changed_fields'] > 0


def test_empty_world_is_read_only(tmp_path):
    with ClusterStore(tmp_path):
        pass
    before = fingerprint(tmp_path)
    assert report.compare(tmp_path) == []
    assert fingerprint(tmp_path) == before


@pytest.mark.parametrize('issue', [
    'other_world', 'other_record', 'missing_db', 'missing_marker', 'broken_json', 'duplicate_field',
    'invalid_name', 'bad_base', 'boolean_bank', 'string_level', 'wrong_version', 'incomplete', 'float',
    'cluster.db-wal', 'cluster.db-journal', 'cluster.db-shm', 'rcon.json', 'launcher-session',
])
def test_bad_or_busy_world_fails_closed_without_private_output(world, tmp_path, capsys, issue):
    root, path = world
    data = json.loads(path.read_bytes())
    if issue == 'other_world':
        other = tmp_path / 'replacement'
        with ClusterStore(other):
            pass
        (root / 'cluster.db').write_bytes((other / 'cluster.db').read_bytes())
    elif issue == 'missing_db':
        (root / 'cluster.db').rename(root / 'missing')
    elif issue == 'missing_marker':
        (root / 'cluster.db.world').rename(root / 'missing')
    elif issue == 'broken_json':
        path.write_bytes(b'PRIVATE')
    elif issue == 'duplicate_field':
        path.write_text('{"world":"PRIVATE",' + json.dumps(data)[1:])
    elif issue == 'incomplete':
        path.with_suffix('.pending').write_text('partial')
    elif issue in ('cluster.db-wal', 'cluster.db-journal', 'cluster.db-shm', 'rcon.json', 'launcher-session'):
        (root / issue).write_bytes(b'PRIVATE')
    else:
        if issue == 'other_record':
            data['world'] = '0'*32
        if issue == 'invalid_name':
            data['profile']['name'] = ''
        if issue == 'wrong_version':
            data['format'] = True
        if issue == 'bad_base':
            data['base_revision'] = 'PRIVATE'
        if issue == 'boolean_bank':
            data['profile']['bank_credits'] = True
        if issue == 'string_level':
            data['profile']['last_level'] = '7'
        if issue == 'float':
            data['profile']['other'] = float('nan')
        path.write_text(json.dumps(data))
    before = fingerprint(root)
    assert report.main([str(root)]) == 1
    output = capsys.readouterr()
    assert not output.out and 'unavailable' in output.err
    assert not any(value in output.err for value in ('PRIVATE', 'Aria', str(root)))
    assert fingerprint(root) == before


def test_change_during_read_refuses_entire_result(world, monkeypatch):
    root, path = world
    original = report._difference
    def changed(db, row):
        result = original(db, row)
        path.write_bytes(path.read_bytes() + b' ')
        return result
    monkeypatch.setattr(report, '_difference', changed)
    with pytest.raises(report.Unavailable):
        report.compare(root)


def test_busy_installation_exclusion_is_retained(world, tmp_path):
    root, _ = world
    install = tmp_path / 'install'
    install.mkdir()
    with server_guard.reserve(install):
        with pytest.raises(server_guard.Unavailable):
            report.compare(root, install=install)
    assert len(report.compare(root, install=install)) == 1


@pytest.mark.parametrize('case', ['alias_only', 'duplicate', 'two_records', 'foreign', 'schema', 'players'])
def test_ambiguous_or_wrong_world_is_not_a_missing_character(world, case):
    root, path = world
    if case == 'foreign':
        path.parent.rename(root / ('held-progress-' + 'f'*32))
    elif case == 'two_records':
        row = json.loads(path.read_bytes())
        row['profile']['name'] = 'ARIA'
        path.with_name('b'*32 + '.json').write_text(json.dumps(row))
    else:
        db = sqlite3.connect(root / 'cluster.db')
        try:
            if case == 'alias_only':
                db.execute("UPDATE players SET name='ARIA'")
            elif case == 'duplicate':
                db.execute("INSERT INTO players SELECT ' Aria ',profile_json,updated_at FROM players")
            elif case == 'schema':
                db.execute("UPDATE schema_meta SET value='2' WHERE key='schema_version'")
            else:
                db.execute('DROP TABLE players')
                path.unlink()
            db.commit()
        finally:
            db.close()
    before = fingerprint(root)
    assert report.main([str(root)]) == 1
    assert fingerprint(root) == before


def test_no_base_is_not_a_changed_revision(world):
    root, path = world
    row = json.loads(path.read_bytes())
    row['base_revision'] = None
    path.write_text(json.dumps(row))
    result, = report.compare(root)
    assert result['base_revision'] == 'never observed'
    assert result['current']['bank_credits'] == 444


def test_explicit_missing_install_never_creates_a_guard(world, tmp_path):
    root, _ = world
    install = tmp_path / 'unknown'
    assert report.main([str(root), '--install', str(install)]) == 1
    assert not install.exists()


def test_implicit_launcher_guard_blocks_inspection(tmp_path):
    root = tmp_path / 'local' / 'sandbox-server'
    with ClusterStore(root):
        pass
    with server_guard.reserve(tmp_path):
        if sys.platform == 'win32':
            root = tmp_path / 'LOCAL' / 'SANDBOX-SERVER'
        assert report.main([str(root)]) == 1


def _bank_profile(root, **update):
    db = sqlite3.connect(root / 'cluster.db')
    try:
        raw, = db.execute("SELECT profile_json FROM players WHERE name='Aria'").fetchone()
        db.execute("UPDATE players SET profile_json=? WHERE name='Aria'",
                   (json.dumps(dict(json.loads(raw), **update)),))
        db.commit()
    finally:
        db.close()


def test_bank_review_in_fresh_process_without_any_paused_copy(world):
    root, path = world
    path.unlink()
    ticket = dict(id='a'*32, wallet=50, bank=0, proposed=40, delta=-40, previous='PRIVATE')
    _bank_profile(root, bank_pending=ticket)
    before = fingerprint(root)
    result = subprocess.run([sys.executable, str(Path(report.__file__)), str(root), '--bank'],
                            capture_output=True, text=True, timeout=25)
    assert result.returncode == 0
    for value in ('Aria', 'PRIVATE', 'a'*32, str(root), 'owner_token'):
        assert value not in result.stdout + result.stderr
    data = json.loads(result.stdout)
    assert data['current'] == [dict(character='Character 1', kind='credits', direction='deposit', amount=40)]
    assert data['paused'] == []
    assert fingerprint(root) == before


def test_bank_review_keeps_snapshots_separate_from_current(world, capsys):
    root, path = world
    ticket = dict(id='b'*32, item=dict(resref='PRIVATE', count=2), delta=2, bag=0, index=0)
    copy = json.loads(path.read_bytes())
    copy['profile']['bank_pending'] = ticket
    path.write_text(json.dumps(copy))
    _bank_profile(root, bank_pending=ticket)
    before = fingerprint(root)
    assert report.main([str(root), '--bank']) == 0
    output = capsys.readouterr().out
    assert all(v not in output for v in ('PRIVATE', 'Aria', 'b'*32))
    data = json.loads(output)
    row = dict(character='Character 1', kind='item', direction='withdrawal', amount=2)
    assert data['current'] == [row]
    assert data['paused'] == [dict(row, record=path.stem)]
    assert fingerprint(root) == before
    _bank_profile(root, bank_pending=None)
    assert report.main([str(root), '--bank', '--names']) == 0
    data = json.loads(capsys.readouterr().out)
    assert data['current'] == [dict(character='Aria', kind='unreadable')]
    assert data['paused'][0]['character'] == 'Aria'


@pytest.mark.parametrize('problem', ['malformed', 'owner', 'case', 'duplicate', 'guard', 'journal'])
def test_bank_review_refuses_incomplete_world_without_partial_output(world, problem, tmp_path, capsys):
    root, path = world
    path.unlink()
    with sqlite3.connect(root / 'cluster.db') as db:
        if problem == 'malformed':
            db.execute("UPDATE players SET profile_json='PRIVATE'")
        if problem == 'owner':
            db.execute("""UPDATE players SET profile_json='{"name":"PRIVATE"}'""")
        if problem == 'case':
            db.execute("INSERT INTO players SELECT 'ARIA', '{}',updated_at FROM players WHERE name='Aria'")
        if problem == 'duplicate':
            db.execute("""UPDATE players SET profile_json='{"bank_pending":{}, "bank_pending":null}'""")
    db.close()
    if problem == 'journal':
        (root / 'cluster.db-wal').write_bytes(b'PRIVATE')
    before = fingerprint(root)
    with server_guard.reserve(tmp_path):
        args = ['--install', str(tmp_path)] if problem == 'guard' else []
        assert report.main([str(root), '--bank', *args]) == 1
    output = capsys.readouterr()
    assert not output.out and 'unavailable' in output.err
    assert 'PRIVATE' not in output.err and 'Aria' not in output.err
    assert fingerprint(root) == before


@pytest.mark.parametrize('kind,delta', [('item', -2), ('item', 2), ('credits', -50), ('credits', 50)])
def test_bank_review_reads_actual_interrupted_transfers(tmp_path, monkeypatch, kind, delta):
    from kotor_player2 import mmo_economy as bank, sandbox_server, network_access
    from test_mmo_economy_and_comlink import _EconomyFakeHost

    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    host = _EconomyFakeHost()
    host.register_player('Aria', 7, credits=1000, items=[dict(resref='medpac', name='Medpac', stack=3)])
    cfg = sandbox_server.SandboxServerConfig(zone_id='tar_m02aa', bot_count=0, authoritative_vault=True).clean()
    root = tmp_path / 'state'
    daemon = sandbox_server.SandboxServerDaemon(tmp_path, host, root, cfg)
    action = bank.bank_withdraw if delta > 0 else bank.bank_deposit
    target = ('#1', 2) if kind == 'item' else ('50', 1)
    args = (daemon, host.clients[0], 'Aria', *target)
    try:
        if delta > 0:
            assert bank.bank_deposit(*args)[0]
        send = daemon._sandbox_op

        def interrupted(op, *a, **kw):
            result = send(op, *a, **kw)
            if op in ('take_item', 'grant', 'vendor_credits'):
                raise KeyboardInterrupt()
            return result

        monkeypatch.setattr(daemon, '_sandbox_op', interrupted)
        with pytest.raises(KeyboardInterrupt):
            action(*args)
    finally:
        daemon.cluster_store.close()
    before = fingerprint(root)
    result = report.compare(root, bank=True)
    direction = 'withdrawal' if delta > 0 else 'deposit'
    assert result['current'] == [dict(character='Character 1', kind=kind, direction=direction, amount=abs(delta))]
    assert result['paused'] == []
    assert fingerprint(root) == before


def _market(root, *, stalls=None, shelves=None, listings=None):
    db = sqlite3.connect(root / 'cluster.db')
    try:
        for key, data in [('player_vendors', stalls or {}), ('shelves', shelves or {})]:
            db.execute('INSERT OR REPLACE INTO vendor_meta VALUES (?,?)',
                       (key, data if isinstance(data, str) else json.dumps(data)))
        for lid, data in (listings or {}).items():
            db.execute('INSERT OR REPLACE INTO vendor_listings VALUES (?,?,123)',
                       (lid, data if isinstance(data, str) else json.dumps(data)))
        db.commit()
    finally:
        db.close()


def test_private_market_report_never_settles_delivered_rows(world):
    root, _ = world
    ticket = dict(id='a'*32, buyer='Carth', price=300, fee=20)
    stall = dict(owner='Aria', owner_lower='aria', accrued_credits=0,
                 pending_payout=dict(id='b'*32, amount=400),
                 claim_items=[dict(resref='PRIVATE', listing_id='L9')])
    listing = dict(owner='Aria', owner_lower='aria', vendor_id='v1', resref='PRIVATE',
                   store_kind='player_vendor')
    listings = dict(
        L1=dict(listing, listing_id='L1', status='delivered', purchase=dict(ticket, outcome='delivered')),
        L2=dict(listing, listing_id='L2', status='listed', purchase=dict(ticket, outcome='rolled_back')),
        L3=dict(listing, listing_id='L3', status='sold_player', purchase=ticket),
        L4=dict(listing, listing_id='L4', status='purchase_pending', purchase=ticket),
        L9=dict(listing, listing_id='L9', status='reclaimed'))
    shelf = dict(owner='Carth', pending_payout=dict(id='d'*32, amount=20))
    _market(root, listings=listings, stalls=dict(v1=stall), shelves=dict(hub=dict(carth=shelf)))
    before = fingerprint(root)
    run = subprocess.run([sys.executable, str(Path(report.__file__)), str(root), '--market'],
                         text=True, capture_output=True, timeout=25)
    assert run.returncode == 0
    for secret in ['PRIVATE', 'Aria', 'Carth', 'a'*32, 'b'*32, 'L9', str(root)]:
        assert secret not in run.stdout + run.stderr
    entries = json.loads(run.stdout)['entries']
    assert sorted(e['kind'] for e in entries) == sorted([
        'seller credit pending', 'unconfirmed purchase', 'unconfirmed payout', 'unconfirmed payout', 'queued return'])
    assert entries[-1]['listing'] == 'matched'
    explicit = report.compare(root, market=True, names=True)
    assert explicit['entries'][0]['character'] == 'Aria'
    assert explicit['entries'][1]['character'] == 'Carth'
    assert fingerprint(root) == before


@pytest.mark.parametrize('link', ['duplicate', 'missing', 'sold', 'other'])
def test_unresolved_returns_distinct_from_queue(world, link):
    root, _ = world
    item = dict(resref='medpac', listing_id='L1')
    pending = dict(item=item, id='f'*32, bag=2)
    stall = dict(owner='Aria', owner_lower='aria', pending_claim=pending)
    listing = dict(item, owner='Aria', owner_lower='aria', vendor_id='v1', store_kind='player_vendor',
                   status='sold_player' if link == 'sold' else 'reclaimed')
    if link == 'other':
        listing['vendor_id'] = 'v2'
    if link == 'duplicate':
        stall['claim_items'] = [item]
    _market(root, stalls=dict(v1=stall), listings={} if link in ('missing', 'duplicate') else dict(L1=listing))
    before = fingerprint(root)
    rows = report.compare(root, market=True)['entries']
    assert rows[0]['kind'] == 'unconfirmed return'
    if link == 'duplicate':
        assert rows[1]['kind'] == 'queued return'
    assert all(row['listing'] == ('unverified' if link == 'missing' else 'conflict') for row in rows)
    assert fingerprint(root) == before


@pytest.mark.parametrize('bad', ['{"owner": "PRIVATE", "owner": 2}', 'not JSON', '[]', '{"v1":NaN}'])
def test_market_damage_is_visible_without_raw_text(world, bad):
    root, _ = world
    _market(root, stalls=bad, listings={'L': bad})
    before = fingerprint(root)
    output = report.compare(root, market=True)
    assert len(output['entries']) == 2 and 'PRIVATE' not in json.dumps(output)
    assert all('unreadable' in e['kind'] for e in output['entries'])
    assert fingerprint(root) == before


def test_market_report_never_creates_tables_or_inspects_active_storage(tmp_path):
    root = tmp_path / 'local' / 'sandbox-server'
    with ClusterStore(root):
        pass
    assert not report.compare(root, market=True)['entries']
    with server_guard.reserve(tmp_path):
        assert report.main([str(root), '--market']) == 1
    journal = root / 'cluster.db-journal'
    journal.write_bytes(b'private')
    assert report.main([str(root), '--market']) == 1
    assert journal.read_bytes() == b'private'
    journal.unlink()
    db = sqlite3.connect(root / 'cluster.db')
    try:
        db.execute('DROP TABLE vendor_listings')
        db.commit()
    finally:
        db.close()
    before = fingerprint(root)
    assert report.main([str(root), '--market']) == 1
    with pytest.raises(report.Unavailable):
        report.compare(root, bank=True, market=True)
    assert fingerprint(root) == before


def test_market_report_after_lost_grant(tmp_path, monkeypatch):
    import test_vendor_claims as claims
    from kotor_player2 import network_access

    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    _, d = claims.fixtures.EconomyAndComlinkTests()._make_daemon(tmp_path)
    d.vendor_mgr.data['player_vendors']['v1'] = dict(owner='Revan', owner_lower='revan', vendor_id='v1',
                                                    claim_items=[claims.ITEM], accrued_credits=0)
    d.vendor_mgr._save_unlocked()
    send = d.host.cmd

    def interrupt(command):
        reply = send(command)
        if command.split()[1] == 'grant':
            raise KeyboardInterrupt()
        return reply

    monkeypatch.setattr(d.host, 'cmd', interrupt)
    try:
        with pytest.raises(KeyboardInterrupt):
            claims.collect(d)
    finally:
        d.cluster_store.close()
    assert claims.stock(d) == 1
    before = fingerprint(tmp_path)
    assert report.compare(tmp_path, market=True)['entries'] == [
        dict(kind='unconfirmed return', character='Character 1', listing='unverified')]
    assert fingerprint(tmp_path) == before


@pytest.mark.parametrize('case', ['queue', 'pending'])
def test_invalid_claim_still_conflicts_with_healthy_reference(world, case):
    root, _ = world
    good = dict(listing_id='L1', resref='medpac')
    bad = dict(good, count=-1)
    stall = dict(owner='Aria', owner_lower='aria', claim_items=[good])
    other = dict(owner='Carth', owner_lower='carth')
    if case == 'queue':
        other['claim_items'] = [bad]
    else:
        other['pending_claim'] = dict(item=bad)
    listing = dict(good, owner='Aria', owner_lower='aria', vendor_id='v1',
                   status='reclaimed', store_kind='player_vendor')
    _market(root, listings=dict(L1=listing), stalls=dict(v1=stall, v2=other))
    entries = report.compare(root, market=True)['entries']
    assert len(entries) == 2 and entries[-1]['listing'] == 'conflict'


@pytest.mark.parametrize('key,raw', [('listings', '{}'), ('next_listing_id', 'true'),
                                     ('version', '-1'), ('npc_quota', '[]'),
                                     ('payout_history', '{}'), ('unknown', 'PRIVATE')])
def test_invalid_metadata_cannot_look_like_an_empty_market(world, key, raw):
    root, _ = world
    _market(root)
    db = sqlite3.connect(root / 'cluster.db')
    try:
        db.execute('INSERT OR REPLACE INTO vendor_meta VALUES (?,?)', (key, raw))
        db.commit()
    finally:
        db.close()
    before = fingerprint(root)
    output = report.compare(root, market=True)
    assert output['entries'] == [dict(kind='unreadable market metadata', character='Unknown')]
    assert fingerprint(root) == before


def test_older_world_comparison_does_not_create_weekly_storage(tmp_path):
    with ClusterStore(tmp_path) as store:
        with store.transaction() as db:
            db.execute('DROP TABLE weekly_first_progress')
    before = fingerprint(tmp_path)
    assert report.compare(tmp_path) == []
    assert fingerprint(tmp_path) == before


@pytest.mark.parametrize('case', ['orphan', 'newer', 'wrong-world', 'private', 'blank-slots', 'duplicate'])
def test_weekly_copy_is_historical_and_must_be_identifiable(tmp_path, case):
    from kotor_player2.mmo_server.held_recovery import _payload

    with ClusterStore(tmp_path) as store:
        world_id = store._world_id
        row = json.loads(_payload('tar_m02aa', world_id, 'Aria', None, dict(name='Aria', xp_granted=85)))
        slots = ['cull', 'elite']
        if case == 'wrong-world':
            row['world'] = 'elsewhere'
        if case == 'private':
            row['profile']['active_quest'] = dict(session='PRIVATE')
        if case == 'blank-slots':
            slots = []
        if case == 'duplicate':
            slots = ['cull', 'cull']
        if case == 'newer':
            store.save_players({'Aria': dict(name='Aria', xp_granted=99)})
        with store.transaction() as db:
            db.execute('INSERT INTO weekly_first_progress VALUES(?,?,?,?,?)',
                       ('a'*32, 'aria', '2026-W50', json.dumps(slots), json.dumps(row)))
            db.execute("INSERT INTO weekly_claims VALUES('aria','2026-W50','cull',0)")
            if case != 'orphan':
                db.execute("INSERT INTO weekly_claims VALUES('aria','2026-W50','elite',0)")
    before = fingerprint(tmp_path)
    if case in ('newer', 'orphan'):
        current, = report.compare(tmp_path)
        assert current['reservation'] == ('pending' if case == 'newer' else 'unmatched')
        assert current['current_exists'] == (case == 'newer')
        assert current['current']['xp_granted'] == (99 if case == 'newer' else None)
        assert current['paused']['xp_granted'] == 85
        assert 'Aria' not in json.dumps(current)
    else:
        with pytest.raises(ValueError):
            report.compare(tmp_path)
    assert fingerprint(tmp_path) == before


@pytest.mark.parametrize('bad', [False, True])
def test_offline_reclaim_review(world, bad):
    root, _ = world
    item = dict(listing_id='L2', resref='private', metadata={})
    ticket = dict(id='b'*32, item=dict(item, listing_id='L3') if bad else item, bag=0)
    row = dict(item, owner='Revan', owner_lower='revan', vendor_id='v1',
               status='reclaim_pending', pending_reclaim=ticket)
    _market(root, listings=dict(L2=row))
    before = fingerprint(root)
    assert report.compare(root, market=True)['entries'] == [
        dict(character='Character 1', kind='unreadable reclaim' if bad else 'unconfirmed reclaim')]
    assert fingerprint(root) == before


def test_market_report_shows_outstanding_fee_without_exposing_details(world):
    root, _ = world
    _market(root)
    with sqlite3.connect(root / 'cluster.db') as db:
        db.execute("INSERT INTO vendor_fees(name, operation, kind, reference, amount, wallet) "
                   "VALUES('Private', ?, 'shelf', 'hidden', 100, 5000)", ('f'*32,))
    db.close()
    before = fingerprint(root)
    assert report.compare(root, market=True)['entries'] == [
        dict(character='Character 1', kind='unconfirmed market fee')]
    assert fingerprint(root) == before
