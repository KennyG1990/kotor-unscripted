"""Area creation uses a single world sequence. Unrelated groups never share a ship."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest

from kotor_player2 import network_access, sandbox_server
from kotor_player2.sandbox_cluster import SandboxClusterCoordinator
from kotor_player2.mmo_server import group_chat
from test_mmo_economy_and_comlink import _EconomyFakeHost


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')
    daemons = []

    def area(zone, *names, shared=None):
        host = _EconomyFakeHost()
        for i, name in enumerate(names, 1):
            host.register_player(name, i)
        config = sandbox_server.SandboxServerConfig(zone_id=zone, bot_count=0).clean()
        d = sandbox_server.SandboxServerDaemon(tmp_path, host, tmp_path/'world', config, cluster_store=shared)
        daemons.append(d)
        d._say = host.say_log.append
        d._supports_poll_events = True
        d._party_chat_ids = group_chat.capability({})  # Simulated legacy event poll.
        d.consume_relay_messages = lambda: []
        return d

    yield area
    for d in daemons:
        d.ai_router.shutdown(wait=True)
        d.cluster_store.close()


def command(d, message='create', index=0):
    guest = d.host.clients[index]
    return d._handle_party_command(guest['name'], guest, message, d.host.clients)


def test_two_areas_have_separate_chat_and_ships(world):
    a = world('tar_m02aa', 'Aria')
    b = world('manm26aa', 'Kira', 'Dax')
    a._ensure_player('Aria')['xp_granted'] = 85
    assert command(a)['id'] == 1
    party = command(b, 'invite Dax')
    assert command(b, 'accept', 1) is party
    assert a._ship_instance_for('Aria')['phase_id'] != b._ship_instance_for('Kira')['phase_id']
    assert b._ship_instance_for('Dax')['phase_id'] == party['id']
    assert b.cluster_store.load_player('Aria')['xp_granted'] == 85
    shards = {d.zone.zone_id: dict(daemon=d, host=d.host, last_clients=d.host.clients) for d in (a, b)}
    cluster = SimpleNamespace(shards=shards, _incomplete_roster=False, _chat_seen_seqs=OrderedDict())
    a.consume_relay_messages = lambda: [dict(seq=1, channel='party', name='Aria', text='Hi')]
    SandboxClusterCoordinator._relay_cross_shard_chat(cluster)
    assert not any('chat_inject party' in c for c in b.host.commands)


def test_simultaneous_creation_and_restart(world):
    areas = [world('tar_m02aa', 'Aria'), world('manm26aa', 'Kira')]
    gate = Barrier(2, timeout=10)

    def form(d):
        gate.wait()
        return command(d)['id']

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(form, areas)) == [1, 2]
    for d in areas:
        command(d, 'leave')
        d.cluster_store.close()
    assert command(world('danm13', 'Dax'))['id'] == 3


def test_seed_above_legacy_and_never_reuse_an_invitation(world):
    d = world('tar_m02aa', 'Aria', 'Kira', 'Dax')
    row = d._ensure_player('Offline')
    row.update(party_id='41', party_leader='Offline')
    d._save_players(names=['Offline'])
    assert command(d, 'invite Dax')['id'] == 42
    command(d, 'leave')
    assert command(d, 'create', 1)['id'] == 43
    assert command(d, 'accept', 2) is None
    assert d._party_of('Dax') is None
    assert d.cluster_store.load_player('Offline')['party_id'] == '41'


@pytest.mark.parametrize('failure', [
    'exhausted', 'bad-counter', 'ignore-counter', 'ignore-save', 'undo-counter',
    'stale', 'held', 'weekly', 'already-grouped', 'nested',
])
def test_refusal_leaves_no_group_invite_or_native_membership(world, failure):
    d = world('tar_m02aa', 'Aria', 'Kira')
    row = d._ensure_player('Aria')
    d._save_players(names=['Aria'])
    if failure == 'stale':
        d.cluster_store.save_players({'Aria': dict(row, xp_granted=99)})
    elif failure == 'weekly':
        d._weekly_refresh_required.add('Aria')
    elif failure == 'held':
        d._held_profiles.add('aria')
    elif failure == 'already-grouped':
        row.update(party_id=7, party_leader='Dax')
        d._save_players(names=['Aria'])
    elif failure in ('exhausted', 'bad-counter'):
        with d.cluster_store.transaction() as db:
            db.execute("INSERT INTO schema_meta VALUES('last_party_id',?)",
                       ('10000' if failure == 'exhausted' else 'bad',))
    elif failure != 'nested':
        with d.cluster_store.transaction() as db:
            sql = {
                'ignore-counter': "BEFORE INSERT ON schema_meta WHEN NEW.key='last_party_id' BEGIN SELECT RAISE(IGNORE); END",
                'ignore-save': 'BEFORE INSERT ON players BEGIN SELECT RAISE(IGNORE); END',
                'undo-counter': "AFTER UPDATE ON players BEGIN DELETE FROM schema_meta WHERE key='last_party_id'; END",
            }[failure]
            db.execute('CREATE TRIGGER fault ' + sql)
    before = d.cluster_store.load_player('Aria')
    if failure == 'nested':
        with d.cluster_store.transaction():
            assert command(d, 'invite Kira') is None
    else:
        assert command(d, 'invite Kira') is None
    assert not d.parties and not d.party_invites and not d._synced_party
    assert not any('party set' in c for c in d.host.commands)
    assert row['party_id'] == before['party_id']
    assert d.cluster_store.load_player('Aria') == before
    assert d.host.say_log and 'party' in d.host.say_log[-1].lower()


@pytest.mark.parametrize('evict', [False, True])
def test_old_party_disappears_before_first_allocation(world, evict):
    old = world('tar_m02aa', 'Aria')
    row = old._ensure_player('Aria')
    row.update(party_id=1, party_leader='Aria', starter_kit_granted=True)
    old._save_players(names=['Aria'])
    old.cluster_store.close()

    a = world('tar_m02aa', 'Aria', 'Dax')
    b = world('manm26aa', 'Kira')
    # The economy fixture implements only single-character vault exports.
    a.sync_vault_snapshots = lambda **kwargs: None
    a._provision_new_guests(a.host.clients[:1])
    assert command(a, 'invite Dax')['id'] == 1
    assert a.party_invites == {'Dax': 1}
    a._leave_party_by_name('Aria', clients=a.host.clients, evicting=evict)
    new = command(b)
    assert new['id'] == 2
    assert not a.party_invites
    assert command(a, 'accept', 1) is None
    assert a.cluster_store.load_player('Aria')['party_id'] == int(evict)
