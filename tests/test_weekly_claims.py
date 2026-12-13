"""Weekly claims must survive process exit independently of profile snapshots."""
import base64
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys

import pytest

from kotor_player2 import mmo_comlink, sandbox_server
from test_weekly_bounties_and_titles import _BountyFakeHost
import test_travel_handoff

route = test_travel_handoff.route
NAME = 'Vader'


@contextmanager
def server(root, host):
    config = sandbox_server.SandboxServerConfig(zone_id='tar_m03aa')
    daemon = sandbox_server.SandboxServerDaemon(root, host, root / 'srv', config, seed=21)
    daemon.report_reward_error = [].append
    daemon._say = lambda msg: None
    try:
        yield daemon
    finally:
        daemon.ai_router.shutdown(wait=True)
        daemon.cluster_store.close()


def ready(daemon, name=NAME, ts=None):
    for slot in ('cull', 'elite', 'contract'):
        daemon.bounty_mgr.record_progress(daemon, name, slot, 20, ts=ts)
    daemon._save_players(names=[name])


def claim(daemon, slot='cull', *, offline=False, name=NAME, ts=None):
    guest = None if offline else daemon.host.clients[0]
    return daemon.bounty_mgr.claim_completed(daemon, guest, name, slot, ts=ts)


def grants(host):
    return sum(cmd.startswith('coopsandbox grant ') for cmd in host.commands)


def menu(daemon):
    mmo_comlink.open_bounties_and_titles_menu(daemon, 1, NAME, daemon.host.clients[0])
    cmd = next(c for c in reversed(daemon.host.commands) if c.startswith('coopsandbox send_menu '))
    return json.loads(base64.b64decode(cmd.split()[-1]))['text']


def test_failed_profile_save_cannot_repay_on_reopen(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        ready(d)
        with d.cluster_store.transaction() as db:
            db.execute("""CREATE TRIGGER refuse_profile BEFORE UPDATE ON players
                          BEGIN SELECT RAISE(ABORT, 'private failure'); END""")
        ok, message = claim(d)
        assert not ok and 'review' in message.lower()
        errors = d.report_reward_error.__self__
        assert len(errors) == 1 and 'private' not in str(errors) and NAME not in str(errors)
        assert grants(host) == 1
        balance = d.craft_mgr.salvage_balance(NAME)
        with d.cluster_store.transaction() as db:
            db.execute('DROP TRIGGER refuse_profile')
    with server(tmp_path, host) as d:
        assert 'REVIEW' in menu(d)
        for name in (NAME, NAME.swapcase()):
            d.bounty_mgr.record_progress(d, name, 'cull', 20)
            assert not claim(d, offline=True, name=name)[0]
        assert not claim(d)[0] and grants(host) == 1
        assert d.craft_mgr.salvage_balance(NAME) == balance
        assert claim(d, '')[0] and grants(host) == 2
        assert 'REVIEW' in menu(d)
        assert not claim(d, '')[0] and grants(host) == 2


def test_process_exit_between_grant_and_profile_save(tmp_path):
    script = """
import os, sys
from pathlib import Path
sys.path.insert(0, 'tests')
from test_weekly_claims import server, ready, claim, _BountyFakeHost
root = Path(sys.argv[1])
host = _BountyFakeHost()
send = host.cmd
def stop_after_delivery(cmd):
    result = send(cmd)
    if cmd.startswith('coopsandbox grant '):
        os._exit(27)
    return result
host.cmd = stop_after_delivery
with server(root, host) as daemon:
    ready(daemon)
    claim(daemon)
"""
    child = subprocess.run([sys.executable, '-B', '-c', script, str(tmp_path)],
                           cwd=Path(__file__).resolve().parents[1], timeout=45)
    assert child.returncode == 27
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        assert not claim(d)[0] and grants(host) == 0
        assert 'REVIEW' in menu(d)


def test_outer_rollback_never_dispatches(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        ready(d)
        with pytest.raises(RuntimeError, match='rollback'):
            with d.cluster_store.transaction():
                assert not claim(d)[0]
                raise RuntimeError('rollback')
        assert grants(host) == 0 and claim(d)[0] and grants(host) == 1


def test_two_shards_must_refresh_before_paying_a_different_slot(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as a:
        ready(a)
        with server(tmp_path, host) as b:
            b._ensure_player(NAME)
            assert claim(a)[0]
            assert not claim(b, 'elite')[0]
            assert not claim(b)[0] and grants(host) == 1
            menu(b)
            assert claim(b, '')[0] and grants(host) == 2
            profile = a.cluster_store.load_player(NAME)
            assert set(profile['weekly_bounties']['claimed']) == {'cull', 'elite', 'contract'}
            assert profile['weekly_bounties']['bounty_streak'] == 1
            assert profile['credits_granted'] == host.clients[0]['guest']['credits'] - 1000


@pytest.mark.parametrize('before, craft_error', [(True, False), (False, False), (False, True)])
def test_unrelated_save_while_granting_survives(tmp_path, monkeypatch, before, craft_error):
    host = _BountyFakeHost()
    with server(tmp_path, host) as a, server(tmp_path, host) as b:
        ready(a)
        send = host.cmd

        def competing_write(cmd):
            if cmd.startswith('coopsandbox grant '):
                row = b.cluster_store.load_player(NAME)
                row['district'] = 'other-area'
                b.cluster_store.save_players({NAME: row})
            return send(cmd)

        a._active_guest_names.add(NAME)
        if before:
            row = b.cluster_store.load_player(NAME)
            row['district'] = 'other-area'
            b.cluster_store.save_players({NAME: row})
        else:
            monkeypatch.setattr(host, 'cmd', competing_write)
        if craft_error:
            monkeypatch.setattr(a.craft_mgr, 'grant_salvage_core', lambda *args: (False, 'error'))
        assert not claim(a)[0]
        a._save_players()
        assert a.cluster_store.load_player(NAME)['district'] == 'other-area'
        if before:
            assert grants(host) == 0 and claim(a)[0]
        assert not claim(b)[0] and grants(host) == 1


def test_reservation_write_failure_can_retry(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        ready(d)
        with d.cluster_store.transaction() as db:
            db.execute("""CREATE TRIGGER refuse_claim BEFORE INSERT ON weekly_claims
                          BEGIN SELECT RAISE(ABORT, 'private failure'); END""")
        assert not claim(d)[0] and grants(host) == 0
        assert not d._ensure_player(NAME)['weekly_bounties']['claimed']
        with d.cluster_store.transaction() as db:
            db.execute('DROP TRIGGER refuse_claim')
        assert claim(d)[0] and grants(host) == 1


def test_replaced_snapshot_does_not_repay_and_weeks_are_independent(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        first = 1700000000
        ready(d, ts=first)
        snapshot = d.cluster_store.load_player(NAME)
        assert claim(d, ts=first)[0]
        d.cluster_store.save_players({NAME: snapshot})
        d._ensure_player(NAME, refresh_from_disk=True)
        assert not claim(d, ts=first)[0]
        ready(d, 'Other', first)
        assert claim(d, offline=True, name='Other', ts=first)[0]
        later = first + 7 * 86400
        ready(d, ts=later)
        assert claim(d, ts=later)[0] and grants(host) == 2


def test_legacy_claim_never_repays_under_variant_spelling(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        ready(d)
        d.players[NAME]['weekly_bounties']['claimed'] = ['cull']
        d._save_players(names=[NAME])
        alias = NAME.swapcase()
        ready(d, alias)
        assert not claim(d, offline=True, name=alias)[0]
        assert d.players[alias]['credits_granted'] == 0
        assert claim(d, 'elite')[0]


def test_silent_profile_refusal_needs_review(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        ready(d)
        with d.cluster_store.transaction() as db:
            db.execute("""CREATE TRIGGER ignore_save BEFORE UPDATE ON players
                          BEGIN SELECT RAISE(IGNORE); END""")
        assert not claim(d)[0]
        assert 'REVIEW' in menu(d) and not claim(d)[0]
        assert grants(host) == 1


def test_failed_history_read_never_shows_ready_or_dispatches(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        ready(d)
        with d.cluster_store.transaction() as db:
            db.execute('ALTER TABLE weekly_claims RENAME TO unavailable')
        text = menu(d)
        assert 'REVIEW' in text and '[READY]' not in text
        assert not claim(d)[0] and grants(host) == 0


def test_bad_native_receipt_stays_under_review_after_reopen(tmp_path, monkeypatch):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        ready(d)
        send = host.cmd

        def missing_receipt(cmd):
            result = send(cmd)
            return dict(ok=True, output=[]) if cmd.startswith('coopsandbox grant ') else result

        with monkeypatch.context() as patch:
            patch.setattr(host, 'cmd', missing_receipt)
            assert 'unconfirmed' in claim(d)[1]
    with server(tmp_path, host) as d:
        assert 'REVIEW' in menu(d)
        assert not claim(d)[0] and grants(host) == 1
        assert claim(d, 'elite')[0]
        assert 'REVIEW' in menu(d) and grants(host) == 2


def test_implicit_empty_claim_list_in_older_profile(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        ready(d)
        del d.players[NAME]['weekly_bounties']['claimed']
        d._save_players(names=[NAME])
    with server(tmp_path, host) as d:
        assert claim(d)[0] and grants(host) == 1


def test_failed_conflict_reload_blocks_stale_autosave_until_refresh(tmp_path, monkeypatch):
    host = _BountyFakeHost()
    with server(tmp_path, host) as a, server(tmp_path, host) as b:
        ready(a)
        a._active_guest_names.add(NAME)
        send = host.cmd

        def competing_write(cmd):
            if cmd.startswith('coopsandbox grant '):
                row = b.cluster_store.load_player(NAME)
                row['district'] = 'other-area'
                b.cluster_store.save_players({NAME: row})
            return send(cmd)

        def read_error(*args, **kwargs):
            raise OSError('private cause')

        a._ensure_player('Other', mark_dirty=True)['district'] = 'other'
        with monkeypatch.context() as patch:
            patch.setattr(host, 'cmd', competing_write)
            patch.setattr(a.cluster_store, 'load_player_unlocked', read_error)
            ok, message = claim(a)
            assert not ok and 'review' in message.lower()
            assert 'private' not in message
            with pytest.raises(RuntimeError, match='refresh'):
                a._save_players()
            assert b.cluster_store.load_player(NAME)['district'] == 'other-area'
            assert b.cluster_store.load_player('Other')['district'] == 'other'
        assert 'REVIEW' in menu(a)
        a._save_players()
        assert b.cluster_store.load_player(NAME)['district'] == 'other-area'
        assert not claim(a)[0] and grants(host) == 1


def test_unreadable_first_profile_is_not_an_absent_row(tmp_path, monkeypatch):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        d.bounty_mgr.record_progress(d, NAME, 'cull', 20)
        send = host.cmd

        def interrupted_other_writer(cmd):
            if cmd.startswith('coopsandbox grant '):
                with d.cluster_store.transaction() as db:
                    db.execute('INSERT INTO players (name, profile_json, updated_at) VALUES (?, ?, 1)',
                               (NAME, '{'))
            return send(cmd)

        monkeypatch.setattr(host, 'cmd', interrupted_other_writer)
        assert not claim(d)[0]
        with pytest.raises(RuntimeError, match='refresh'):
            d._save_players()
        with d.cluster_store.transaction() as db:
            assert db.execute('SELECT profile_json FROM players WHERE name = ?', (NAME,)).fetchone() == ('{',)


def pending(d):
    ready(d)
    p = d.players[NAME]
    p.update(xp_granted=85, active_faction_quest={'progress': 7})
    return p


@pytest.mark.parametrize('fault', ['stale', 'already_blocked', 'after', 'craft', 'offline', 'local', 'replace'])
def test_claim_never_discards_prior_progress(tmp_path, monkeypatch, fault):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        p = pending(d)
        send = host.cmd
        seen = []

        def other_write():
            disk = d.cluster_store.load_player(NAME)
            disk['district'] = 'other'
            d.cluster_store.save_players({NAME: disk})

        def intercept(cmd):
            if cmd.startswith('coopsandbox grant '):
                seen.append((p['weekly_bounties']['claimed'].copy(), p['xp_granted']))
                if fault == 'after':
                    p['active_faction_quest']['progress'] = 9
                    other_write()
                if fault == 'local':
                    p['xp_granted'] = 99
                if fault == 'replace':
                    d.players[NAME] = dict(p, xp_granted=100)
            return send(cmd)

        if fault == 'stale':
            other_write()
        elif fault == 'already_blocked':
            d._weekly_refresh_required.add(NAME)
        elif fault in ('craft', 'offline'):
            monkeypatch.setattr(d.craft_mgr, 'grant_salvage_core', lambda *a: (False, 'interrupted'))
        monkeypatch.setattr(host, 'cmd', intercept)
        assert not claim(d, offline=fault == 'offline')[0]
        expected = 0 if fault in ('stale', 'already_blocked', 'offline') else 1
        assert grants(host) == expected
        live = d.players[NAME]
        assert live['xp_granted'] == {'local': 99, 'replace': 100}.get(fault, 85)
        assert live['active_faction_quest']['progress'] == (9 if fault == 'after' else 7)
        assert not live['weekly_bounties']['claimed']
        assert seen == [([], 85)] * expected
        assert not claim(d, offline=fault == 'offline')[0] and grants(host) == expected
        disk = d.cluster_store.load_player(NAME)
        if fault in ('stale', 'after'):
            assert disk['district'] == 'other'
            assert NAME in d._weekly_refresh_required
            assert d.shutdown().saved == 1
            copy, = (tmp_path/'srv').glob('held-progress-*/*.json')
            assert json.loads(copy.read_bytes())['profile']['active_faction_quest'] == live['active_faction_quest']
        elif fault == 'already_blocked':
            assert NAME in d._weekly_refresh_required
        else:
            assert disk['xp_granted'] == (99 if fault == 'local' else 85)
            assert not disk['weekly_bounties']['claimed']


def test_forced_exit_after_grant_keeps_earlier_quest_without_replaying(tmp_path):
    script = """
import os, sys
from pathlib import Path
sys.path.insert(0, 'tests')
from test_weekly_claims import server, pending, claim, _BountyFakeHost
host = _BountyFakeHost()
send = host.cmd
def exit_after(cmd):
    reply = send(cmd)
    if cmd.startswith('coopsandbox grant '):
        os._exit(51)
    return reply
host.cmd = exit_after
with server(Path(sys.argv[1]), host) as d:
    pending(d)
    claim(d)
"""
    child = subprocess.run([sys.executable, '-B', '-c', script, str(tmp_path)], timeout=45)
    assert child.returncode == 51
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        assert d.players[NAME]['xp_granted'] == 85
        assert d.players[NAME]['active_faction_quest']['progress'] == 7
        assert 'REVIEW' in menu(d)
        assert not claim(d)[0] and grants(host) == 0


def test_checkpoint_refusal_rolls_back_reservation_and_prevents_grant(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        p = pending(d)
        rev = d._profile_versions.copy()
        with d.cluster_store.transaction() as db:
            db.execute("""CREATE TRIGGER ignore_pre BEFORE UPDATE ON players
                          BEGIN SELECT RAISE(IGNORE); END""")
        assert not claim(d)[0] and grants(host) == 0
        assert d._profile_versions == rev and p['xp_granted'] == 85
        with d.cluster_store.transaction() as db:
            assert not db.execute('SELECT * FROM weekly_claims').fetchall()
            db.execute('DROP TRIGGER ignore_pre')
        assert claim(d)[0] and grants(host) == 1
        assert d.players[NAME] is p and p['xp_granted'] > 85
        assert d.cluster_store.load_player(NAME)['xp_granted'] == p['xp_granted']


def test_disconnect_and_return_cannot_replace_weekly_hold(tmp_path):
    from kotor_player2.mmo_server import admission

    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        p = pending(d)
        d._active_guest_names.add(NAME)
        d.cluster_store.save_players({NAME: dict(d.cluster_store.load_player(NAME), district='other')})
        assert not claim(d)[0] and NAME in d._weekly_refresh_required
        d._provision_new_guests(admission.select(d, []))
        assert d.players[NAME] is p and p['xp_granted'] == 85
        assert admission.select(d, host.clients) == []
        assert d.cluster_store.load_player(NAME)['district'] == 'other'
        assert d.shutdown().saved == 1


def test_weekly_success_keeps_other_quest_references(tmp_path):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        p = pending(d)
        quest = p['active_faction_quest']
        assert claim(d)[0] and grants(host) == 1
        assert p['active_faction_quest'] is quest
        quest['progress'] = 9
        d._save_players(names=[NAME])
        assert d.cluster_store.load_player(NAME)['active_faction_quest']['progress'] == 9


def test_first_profile_failed_delivery_never_marks_speculative_progress(tmp_path, monkeypatch):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        d.bounty_mgr.record_progress(d, NAME, 'cull', 20)
        p = d.players[NAME]
        p['xp_granted'] = 85
        monkeypatch.setattr(d.craft_mgr, 'grant_salvage_core', lambda *a: (False, 'interrupted'))
        assert not claim(d)[0] and grants(host) == 1
        assert not p['weekly_bounties']['claimed'] and p['xp_granted'] == 85
        d.shutdown()
    with server(tmp_path, host) as d:
        assert 'REVIEW' in menu(d)
        assert not claim(d)[0] and grants(host) == 1
        assert d.players[NAME]['xp_granted'] == 85


def test_offline_weekly_conflict_cannot_be_replaced_on_arrival(tmp_path):
    from kotor_player2.mmo_server import admission

    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        p = pending(d)
        d.cluster_store.save_players({NAME: dict(d.cluster_store.load_player(NAME), district='other')})
        assert not claim(d, offline=True)[0] and NAME in d._weekly_refresh_required
        assert admission.select(d, host.clients) == []
        assert p['xp_granted'] == 85 and d.shutdown().saved == 1


@pytest.mark.parametrize('change', ['edit', 'ignored', 'replace'])
def test_immediate_shutdown_after_concurrent_local_change(tmp_path, monkeypatch, change):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        p = pending(d)
        send = host.cmd

        def interrupt(cmd):
            if cmd.startswith('coopsandbox grant '):
                if change == 'replace':
                    d.players[NAME] = dict(p, xp_granted=99)
                else:
                    p['xp_granted'] = 99
                if change == 'ignored':
                    with d.cluster_store.transaction() as db:
                        db.execute("""CREATE TRIGGER ignore_recovery BEFORE UPDATE ON players
                                      BEGIN SELECT RAISE(IGNORE); END""")
            return send(cmd)

        monkeypatch.setattr(host, 'cmd', interrupt)
        assert not claim(d)[0] and grants(host) == 1
        assert d.players[NAME]['xp_granted'] == 99
        result = d.shutdown()
        if change != 'edit':
            assert result.saved == 1
            copy, = (tmp_path/'srv').glob('held-progress-*/*.json')
            assert json.loads(copy.read_bytes())['profile']['xp_granted'] == 99
    with server(tmp_path, host) as d:
        assert d.players[NAME]['xp_granted'] == (99 if change == 'edit' else 85)
        assert not claim(d)[0] and grants(host) == 1


def test_weekly_hold_keeps_an_idle_area_until_shutdown(route, monkeypatch):
    import time
    from kotor_player2 import network_access

    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    cluster, _, ship, _ = route
    p = pending(ship)
    ship._dirty_players.discard(NAME)
    ship.cluster_store.save_players({NAME: dict(ship.cluster_store.load_player(NAME), district='other')})
    assert not claim(ship, offline=True)[0] and NAME in ship._weekly_refresh_required
    cluster.config.idle_shard_ttl_sec = 30
    now = time.monotonic()
    cluster.shards['ebo_m12aa'].update(last_occupied_at=now-70, booted_at=now-80)
    cluster.step_all(now=now+31)
    assert 'ebo_m12aa' in cluster.shards
    assert ship.players[NAME] is p and p['xp_granted'] == 85
    assert cluster.shutdown().saved == 1


def test_first_claim_interrupted_before_first_save_can_be_reviewed(tmp_path):
    script = """
import os, sys
from pathlib import Path
sys.path.insert(0, 'tests')
from test_weekly_claims import server, claim, NAME, _BountyFakeHost
host = _BountyFakeHost()
send = host.cmd
def crash(cmd):
    result = send(cmd)
    if cmd.startswith('coopsandbox grant '):
        os._exit(53)
    return result
host.cmd = crash
with server(Path(sys.argv[1]), host) as d:
    d.bounty_mgr.record_progress(d, NAME, 'cull', 20)
    d.players[NAME].update(xp_granted=85, active_faction_quest={'progress': 7, 'session': 'PRIVATE'})
    claim(d)
"""
    child = subprocess.run([sys.executable, '-B', '-c', script, str(tmp_path)], timeout=45)
    assert child.returncode == 53
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        assert NAME not in d.players
        with d.cluster_store.lock, d.cluster_store._use_conn_unlocked() as db:
            assert db.execute('SELECT confirmed FROM weekly_claims').fetchall() == [(0,)]
            raw, = db.execute('SELECT record FROM weekly_first_progress').fetchone()
            assert 'PRIVATE' not in raw and 'owner_token' not in raw
            p = json.loads(raw)['profile']
            assert p['xp_granted'] == 85 and p['active_faction_quest'] == {'progress': 7}
            assert not p['weekly_bounties']['claimed']
        d.bounty_mgr.record_progress(d, NAME, 'cull', 20)
        assert not claim(d)[0] and grants(host) == 0
        assert d.players[NAME]['xp_granted'] == 0
    from test_held_comparison import fingerprint
    root = tmp_path/'srv'
    before = fingerprint(root)
    report = subprocess.run([sys.executable, 'tools/compare_held_progress.py', str(root)],
                            check=True, capture_output=True, text=True, timeout=30)
    assert NAME not in report.stdout and 'PRIVATE' not in report.stdout
    row, = json.loads(report.stdout)['records']
    assert row['source'] == 'weekly' and row['paused']['xp_granted'] == 85
    assert row['current']['xp_granted'] is None and row['base_revision'] == 'never observed'
    assert fingerprint(root) == before


@pytest.mark.parametrize('fault', ['none', 'ignore', 'damaged', 'cleanup', 'other'])
def test_first_claim_copy_tracks_only_its_own_publication(tmp_path, monkeypatch, fault):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        d.bounty_mgr.record_progress(d, NAME, 'cull', 20)
        d.players[NAME]['xp_granted'] = 85
        store = d.cluster_store
        send = host.cmd

        def intercept(cmd):
            if cmd.startswith('coopsandbox grant '):
                with store.lock, store._use_conn_unlocked() as db:
                    assert db.execute('SELECT COUNT(*) FROM weekly_first_progress').fetchone() == (1,)
                    assert db.execute('SELECT COUNT(*) FROM players').fetchone() == (0,)
                if fault == 'other':
                    store.save_players({NAME: dict(name=NAME, xp_granted=500, district='other')})
            return send(cmd)

        monkeypatch.setattr(host, 'cmd', intercept)
        with store.transaction() as db:
            if fault == 'ignore':
                db.execute("""CREATE TRIGGER ignore_snapshot BEFORE INSERT ON weekly_first_progress
                              BEGIN SELECT RAISE(IGNORE); END""")
            elif fault == 'damaged':
                db.execute("""CREATE TRIGGER change_snapshot AFTER INSERT ON weekly_first_progress
                              BEGIN UPDATE weekly_first_progress SET record='{}'; END""")
            elif fault == 'cleanup':
                db.execute("""CREATE TRIGGER refuse_cleanup BEFORE DELETE ON weekly_first_progress
                              BEGIN SELECT RAISE(IGNORE); END""")
        assert claim(d)[0] == (fault == 'none')
        with store.lock, store._use_conn_unlocked() as db:
            copies = db.execute('SELECT record FROM weekly_first_progress').fetchall()
            slots = db.execute('SELECT confirmed FROM weekly_claims').fetchall()
        if fault in ('ignore', 'damaged'):
            assert not copies and not slots and grants(host) == 0
        elif fault == 'none':
            assert not copies and slots == [(1,)] and grants(host) == 1
            assert store.load_player(NAME)['xp_granted'] > 85
        else:
            assert slots == [(0,)] and len(copies) == 1 and grants(host) == 1
            assert json.loads(copies[0][0])['profile']['xp_granted'] == 85
            assert store.load_player(NAME)['xp_granted'] == (500 if fault == 'other' else 85)


def test_later_claim_does_not_retire_first_interrupted_copy(tmp_path, monkeypatch):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        for slot in ['cull', 'contract', 'elite']:
            d.bounty_mgr.record_progress(d, NAME, slot, 20)
        d.players[NAME]['xp_granted'] = 85
        with monkeypatch.context() as patch:
            patch.setattr(d.craft_mgr, 'grant_salvage_core', lambda *a: (False, 'interrupted'))
            assert not claim(d)[0]
        with d.cluster_store.lock, d.cluster_store._use_conn_unlocked() as db:
            earlier, = db.execute('SELECT * FROM weekly_first_progress').fetchall()
        assert claim(d, '')[0] and grants(host) == 2
        with d.cluster_store.lock, d.cluster_store._use_conn_unlocked() as db:
            assert db.execute('SELECT * FROM weekly_first_progress').fetchall() == [earlier]
            assert dict(db.execute('SELECT slot, confirmed FROM weekly_claims')) == dict(cull=0, contract=1, elite=1)


@pytest.mark.parametrize('phase, trigger', [
    ('reserve', 'AFTER INSERT ON weekly_claims BEGIN DELETE FROM weekly_first_progress; END'),
    ('cleanup', 'AFTER DELETE ON weekly_first_progress BEGIN DELETE FROM players; END'),
    ('confirm', 'AFTER UPDATE ON weekly_claims BEGIN DELETE FROM players; END'),
    ('slot', 'AFTER UPDATE ON weekly_claims BEGIN UPDATE weekly_claims SET confirmed=0; END'),
])
def test_final_transaction_readback_catches_late_changes(tmp_path, phase, trigger):
    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        for slot in ('cull', 'elite'):
            d.bounty_mgr.record_progress(d, NAME, slot, 20)
        d.players[NAME]['xp_granted'] = 85
        with d.cluster_store.transaction() as db:
            db.execute('CREATE TRIGGER late_change ' + trigger)
        assert not claim(d, '')[0]
        with d.cluster_store.lock, d.cluster_store._use_conn_unlocked() as db:
            slots = db.execute('SELECT confirmed FROM weekly_claims').fetchall()
            copies = db.execute('SELECT record FROM weekly_first_progress').fetchall()
        if phase == 'reserve':
            assert not slots and not copies and grants(host) == 0
        else:
            assert slots == [(0,), (0,)] and grants(host) == 1
            assert len(copies) == 1 and json.loads(copies[0][0])['profile']['xp_granted'] == 85
            assert d.cluster_store.load_player(NAME)['xp_granted'] == 85
            assert not claim(d, '')[0] and grants(host) == 1


def test_checkpoint_and_menu_retry_preserve_first_reservation(tmp_path):
    from kotor_player2.mmo_server import weekly_claims

    host = _BountyFakeHost()
    with server(tmp_path, host) as d:
        d.bounty_mgr.record_progress(d, NAME, 'cull', 20)
        d.players[NAME]['xp_granted'] = 85
        with d.cluster_store.transaction() as db:
            db.execute('CREATE TRIGGER lose_hold AFTER INSERT ON players BEGIN '
                       'DELETE FROM weekly_claims; DELETE FROM weekly_first_progress; END')
        assert not claim(d)[0]
        for _ in range(2):
            assert NAME in d._weekly_refresh_required
            with d.cluster_store.transaction() as db:
                assert db.execute('SELECT confirmed FROM weekly_claims').fetchall() == [(0,)]
                assert db.execute('SELECT COUNT(*) FROM weekly_first_progress').fetchone() == (1,)
                assert not db.execute('SELECT 1 FROM players').fetchone()
            weekly_claims.retry_menu_reload(d, NAME)
            assert not claim(d)[0] and grants(host) == 1
        with d.cluster_store.transaction() as db:
            db.execute('DROP TRIGGER lose_hold')
        assert 'REVIEW' in menu(d)
        assert d.cluster_store.load_player(NAME)['xp_granted'] == 85
    with server(tmp_path, host) as reopened:
        assert 'REVIEW' in menu(reopened)
        assert not claim(reopened)[0] and grants(host) == 1
