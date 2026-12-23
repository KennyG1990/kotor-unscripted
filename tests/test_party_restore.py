"""A number from a prior world build is not proof of common membership."""
from collections import OrderedDict
from types import SimpleNamespace

import pytest

from kotor_player2 import sandbox
from kotor_player2.sandbox_cluster import SandboxClusterCoordinator
import test_party_identity

command = test_party_identity.command
world = test_party_identity.world


def seed(area, leaders):
    for name, leader in leaders.items():
        area._ensure_player(name).update(
            party_id=12, party_leader=leader, xp_granted=85, starter_kit_granted=True)
    area._save_players(names=list(leaders))


def arrive(area):
    area.sync_vault_snapshots = lambda **kwargs: None  # Fixture has single-player export only.
    area._provision_new_guests(area.host.clients)
    return area


@pytest.mark.parametrize('reverse', [True, False])
@pytest.mark.parametrize('late', [True, False])
def test_saved_collision_isolated_in_both_orders(world, reverse, late):
    first = world('tar_m02aa')
    names = ['Aria', 'Kira']
    if reverse:
        names.reverse()
    ship = world('ebo_m12aa', *names, 'Dax') if late else None
    seed(first, {'Aria': 'Aria', 'Kira': 'Kira'})
    ship = arrive(ship or world('ebo_m12aa', *names, 'Dax'))
    assert not ship.parties
    for i, name in enumerate(names):
        assert ship._synced_party[name] == 0
        assert ship._synced_phase[name] == sandbox.ebon_hawk_phase_id(player_name=name)
        row = ship.players[name]
        row['visiting_ship_owner'] = 'Dax'
        assert ship._ship_instance_for(name, refresh_owner=True)['owner'] == name
        assert row['visiting_ship_owner'] == 'Dax'
        assert command(ship, 'leave', i) is None
        assert command(ship, 'create', i) is None
    other = command(ship, 'create', 2)
    assert other['id'] == 13
    assert command(ship, 'invite Aria', 2) is None
    ship.party_invites['Aria'] = other['id']
    assert command(ship, 'accept', names.index('Aria')) is None
    assert other['members'] == ['Dax']
    ship._save_players()
    again = arrive(world('manm26aa', *names))
    for name in names:
        saved = again.cluster_store.load_player(name)
        assert (saved['party_id'], saved['party_leader'], saved['xp_granted']) == (12, name, 85)
        assert not again._party_of(name)
    assert any('party' in msg.lower() and 'review' in msg.lower() for msg in again.events)


@pytest.mark.parametrize('leaders,allowed', [
    (('Aria', 'Kira'), False), (('Aria', 'Aria'), True), (('', ''), True),
])
def test_split_relay_across_areas(world, leaders, allowed):
    seed(world('ebo_m12aa'), dict(zip(('Aria', 'Kira'), leaders)))
    a = arrive(world('tar_m02aa', 'Aria'))
    b = arrive(world('manm26aa', 'Kira'))
    shards = {d.zone.zone_id: dict(daemon=d, host=d.host, last_clients=d.host.clients) for d in (a, b)}
    cluster = SimpleNamespace(shards=shards, _incomplete_roster=False, _chat_seen_seqs=OrderedDict())
    a.consume_relay_messages = lambda: [dict(seq=1, sender=1, channel='party', name='Aria', text='Hi')]
    SandboxClusterCoordinator._relay_cross_shard_chat(cluster)
    assert any('chat_inject party' in cmd for cmd in b.host.commands) is allowed
    assert (a._ship_instance_for('Aria')['phase_id'] == b._ship_instance_for('Kira')['phase_id']) is allowed


@pytest.mark.parametrize('split', [True, False])
def test_succession_only_with_complete_party(world, split):
    seed(world('manm26aa'), dict.fromkeys(['Aria', 'Bryn', 'Dax'], 'Aria'))
    names = ['Aria', 'Bryn'] if split else ['Aria', 'Bryn', 'Dax']
    d = arrive(world('tar_m02aa', *names))
    assert command(d, 'leave') == (None if split else 12)
    expected = 'Aria' if split else 'Bryn'
    assert d._party_of('Bryn')['leader'] == expected
    assert d._synced_party['Aria'] == (12 if split else 0)
    again = arrive(world('ebo_m12aa', 'Bryn', 'Dax'))
    for name in ('Bryn', 'Dax'):
        assert again._party_of(name)['leader'] == expected
        assert again.cluster_store.load_player(name)['party_leader'] == expected


def test_overfull_party_cannot_share_phase(world):
    names = ['Aria', 'Bryn', 'Dax', 'Kira', 'Mira']
    seed(world('manm26aa'), dict.fromkeys(names, 'Aria'))
    d = arrive(world('ebo_m12aa', *names))
    assert not d.parties
    assert len(set(d._synced_phase.values())) == len(names)


@pytest.mark.parametrize('action', ['join', 'leave', 'kick'])
@pytest.mark.parametrize('failure', ['ignored', 'stale'])
def test_rejected_save_keeps_members_and_live_party(world, action, failure):
    seed(world('manm26aa'), dict.fromkeys(['Aria', 'Bryn'], 'Aria'))
    d = arrive(world('tar_m02aa', 'Aria', 'Bryn', 'Dax'))
    party = command(d, 'invite Dax')
    assert party['members'] == ['Aria', 'Bryn']
    who = 'Dax' if action == 'join' else 'Bryn'
    if failure == 'ignored':
        with d.cluster_store.transaction() as db:
            db.execute(f"CREATE TRIGGER missing BEFORE INSERT ON players WHEN NEW.name='{who}' "
                       "BEGIN SELECT RAISE(IGNORE); END")
    else:
        d.cluster_store.save_players({who: dict(d.players[who], xp_granted=123)})
    before = d.cluster_store.load_all_players()
    synced = dict(d._synced_party)
    d.host.commands.clear()
    if action == 'join':
        assert command(d, 'accept', 2) is None
    elif action == 'leave':
        assert command(d, 'leave') is None
    else:
        assert command(d, 'kick Bryn') is None
    assert d._synced_party == synced and party['leader'] == 'Aria'
    assert not any('coopsandbox party' in cmd for cmd in d.host.commands)
    assert d.party_invites == {'Dax': 12}
    assert party['members'] == ['Aria', 'Bryn']
    assert d.cluster_store.load_all_players() == before
    assert d.players['Bryn']['party_leader'] == 'Aria'
    assert d.players['Aria']['party_id'] == 12 and d.players['Dax']['party_id'] == 0


def test_full_split_roster_rejects_fifth_member(world):
    seed(world('manm26aa'), dict.fromkeys(['Aria', 'Bryn', 'Kira', 'Dax'], 'Aria'))
    d = arrive(world('tar_m02aa', 'Aria', 'Mira'))
    command(d, 'invite Mira')
    assert command(d, 'accept', 1) is None
    assert d.players['Mira']['party_id'] == 0
    assert d._party_of('Aria')['members'] == ['Aria']


def test_legacy_roster_gains_one_explicit_leader_on_join(world):
    seed(world('manm26aa'), {'Aria': '', 'Bryn': ''})
    d = arrive(world('tar_m02aa', 'Aria', 'Bryn', 'Dax'))
    command(d, 'invite Dax')
    assert command(d, 'accept', 2)['leader'] == 'Aria'
    again = arrive(world('ebo_m12aa', 'Bryn', 'Dax', 'Aria'))
    assert again._party_of('Bryn')['leader'] == 'Aria'
    assert set(again._synced_phase.values()) == {12}


def test_unrestored_leader_cannot_clear_only_their_own_membership(world):
    seed(world('manm26aa'), dict.fromkeys(['Aria', 'Bryn'], 'Aria'))
    d = world('tar_m02aa', 'Aria')
    assert command(d, 'leave') is None
    assert d.cluster_store.load_player('Aria')['party_id'] == 12
    assert d.players['Aria']['party_id'] == 12


def test_late_collision_unlinks_first_arrival_without_reassigning_owner(world):
    seed(world('manm26aa'), {'Aria': 'Aria'})
    d = world('ebo_m12aa', 'Aria', 'Bryn')
    clients = d.host.clients
    d.host.clients = clients[:1]
    arrive(d)
    assert d._synced_phase['Aria'] == 12
    seed(world('tar_m02aa'), {'Bryn': 'Bryn'})
    d.host.clients = clients
    arrive(d)
    assert not d.parties
    assert all(d._synced_party[name] == 0 for name in ('Aria', 'Bryn'))
    assert d._synced_phase['Bryn'] != d._synced_phase['Aria']
    for name in ('Aria', 'Bryn'):
        assert d.cluster_store.load_player(name)['party_leader'] == name



def test_old_captain_now_belongs_to_another_party(world):
    old = world('manm26aa')
    seed(old, {'Aria': 'Aria', 'Bryn': 'Aria', 'Dax': 'Aria'})
    old.players['Aria']['party_id'] = 13
    old._save_players(names=['Aria'])
    d = arrive(world('ebo_m12aa', 'Aria', 'Bryn', 'Dax'))
    assert d._party_of('Aria')['id'] == 13
    for name in ('Bryn', 'Dax'):
        assert d._party_of(name) is None
        assert d._ship_instance_for(name)['owner'] == name


def test_late_conflict_pauses_active_peers_on_the_shared_store(world):
    from kotor_player2.mmo_server import party_relay

    seed(world('manm26aa'), {'Aria': 'Aria', 'Bryn': 'Aria'})
    a = arrive(world('ebo_m12aa', 'Aria'))
    b = world('tar_m02aa', 'Bryn', shared=a.cluster_store)
    arrive(b)
    assert party_relay.party_id(b, 'Bryn') == 12
    seed(world('danm13'), {'Kira': 'Kira'})
    a.host.register_player('Kira', 2)
    arrive(a)
    assert party_relay.party_id(b, 'Bryn') == 0
    assert b._party_of('Bryn') is None
    b._sync_guest_party_and_pvp(b.host.clients, 50)
    assert b._synced_party['Bryn'] == 0
    assert b._ship_instance_for('Bryn')['owner'] == 'Bryn'
