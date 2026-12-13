"""Preserve guilds and pending invitations across concurrent area writes."""
import threading

import pytest

from kotor_player2.cluster_store import ClusterStore
from kotor_player2.mmo_social import GuildManager


def snapshot(store):
    with store.transaction() as db:
        return (db.execute('SELECT * FROM guilds ORDER BY tag').fetchall(),
                db.execute('SELECT * FROM guild_invites ORDER BY rowid').fetchall())


@pytest.fixture
def registry(tmp_path):
    with ClusterStore(tmp_path, lock=threading.Lock()) as store:
        m = GuildManager(tmp_path, cluster_store=store, lock=store.lock)
        assert m.create('Ann', 'AA', 'Alpha')[0]
        assert m.invite('Ann', 'First')[0]
        assert m.create('Bob', 'BB', 'Beta')[0]
        yield m, store


@pytest.mark.parametrize('payload', [
    'private text', 'null', '[]', '{}', '{"tag":"AA","tag":"BB"}',
    '{"tag":"BB","members":["Ann"],"leader":"Ann"}',
    '{"tag":"AA","members":"Ann","leader":"Ann"}',
    '{"tag":"AA","members":["Ann"],"leader":"Ann","extra":NaN}',
])
def test_partial_registry_pauses_until_repaired(registry, tmp_path, payload, caplog):
    m, store = registry
    with store.transaction() as db:
        good = db.execute("SELECT state_json FROM guilds WHERE tag='AA'").fetchone()[0]
        db.execute("UPDATE guilds SET state_json=? WHERE tag='AA'", (payload,))
    before = snapshot(store)
    with ClusterStore(tmp_path, keep_open=False) as other:
        second = GuildManager(tmp_path, cluster_store=other)
        for manager in (m, second):
            assert manager.guild_of('Bob') is None
            for action in (lambda: manager.create('New', 'CC', 'Gamma'),
                           lambda: manager.invite('Bob', 'Last'),
                           lambda: manager.accept('First'),
                           lambda: manager.leave('Bob'),
                           lambda: manager.kick('Ann', 'Other')):
                ok, msg = action()
                assert not ok and 'paused' in msg.lower() and 'private' not in msg
            assert not manager.guild_chat(None, 'Ann', {}, 'test', [])[0]
    assert 'private' not in caplog.text
    assert 1 <= caplog.text.lower().count('guild updates paused') <= 2
    assert snapshot(store) == before
    with store.transaction() as db:
        db.execute("UPDATE guilds SET state_json=? WHERE tag='AA'", (good,))
    assert m.accept('First')[0]
    assert m.guild_of('First')['tag'] == 'AA'


@pytest.mark.parametrize('change', ['invite', 'guild', 'disband'])
def test_conflict_preserves_other_area(registry, tmp_path, monkeypatch, change):
    m, store = registry
    save = m._save_unlocked

    def between():
        with ClusterStore(tmp_path) as other:
            writer = GuildManager(tmp_path, cluster_store=other)
            if change == 'invite':
                assert writer.invite('Ann', 'Later')[0]
            elif change == 'guild':
                assert writer.accept('First')[0]
            else:
                assert writer.leave('Ann')[0]
        save()

    with monkeypatch.context() as patch:
        patch.setattr(m, '_save_unlocked', between)
        ok, msg = m.invite('Bob', 'Last')
    assert not ok and 'retry' in msg.lower()
    guilds, invites = store.load_guilds()
    assert 'last' not in invites
    if change == 'invite':
        assert invites == {'first': 'AA', 'later': 'AA'}
    elif change == 'guild':
        assert guilds['AA']['members'] == ['Ann', 'First']
    else:
        assert 'AA' not in guilds and not invites
    assert m.invite('Bob', 'Last')[0]
    assert m.accept('Last')[0]
    assert m.leave('Bob')[0]
    assert m.guild_of('Last')['leader'] == 'Last'


def test_failure_after_guild_write_preserves_invite_and_allows_retry(registry):
    m, store = registry
    with store.transaction() as db:
        db.execute("""CREATE TRIGGER stop_guild BEFORE INSERT ON guild_invites
                   BEGIN SELECT RAISE(ABORT, 'private'); END""")
    before = snapshot(store)
    ok, msg = m.invite('Bob', 'Last')
    assert not ok and 'private' not in msg and 'paused' in msg.lower()
    assert snapshot(store) == before
    with store.transaction() as db:
        db.execute('DROP TRIGGER stop_guild')
    assert m.invite('Bob', 'Last')[0]
    assert m.accept('Last')[0]
    assert m.kick('Bob', 'Last')[0]


def test_ambiguous_invites_refuse_full_rewrite(registry):
    m, store = registry
    with store.transaction() as db:
        db.execute("INSERT INTO guild_invites VALUES ('First', 'BB')")
    before = snapshot(store)
    assert not m.accept('First')[0]
    with pytest.raises(ValueError):
        store.save_guilds({}, {})
    assert snapshot(store) == before


def test_nested_action_refuses_without_reentering_plain_lock(registry):
    m, store = registry
    with store.transaction():
        assert not m.invite('Ann', 'Other')[0]
        assert m.guild_of('Ann') is None
    assert store.load_guilds()[1] == {'first': 'AA'}


def test_invitation_expiry_respects_order(registry, monkeypatch):
    from kotor_player2 import mmo_social
    m, store = registry
    monkeypatch.setattr(mmo_social, 'MAX_GUILD_INVITES', 2)
    assert m.invite('Ann', 'Zed')[0]
    assert m.invite('Ann', 'Amy')[0]
    assert list(store.load_guilds()[1]) == ['zed', 'amy']
    assert m.invite('Bob', 'Last')[0]
    assert list(store.load_guilds()[1]) == ['amy', 'last']


def test_leadership_change_rolls_back_on_storage_failure(registry):
    m, store = registry
    assert m.accept('First')[0]
    before = snapshot(store)
    with store.transaction() as db:
        db.execute("""CREATE TRIGGER stop_leader BEFORE INSERT ON guilds
                   BEGIN SELECT RAISE(ABORT, 'private'); END""")
    assert not m.leave('Ann')[0]
    assert snapshot(store) == before
    assert m.guild_of('First')['leader'] == 'Ann'


def test_ambiguous_membership_does_not_choose_first_guild(registry):
    m, store = registry
    with store.transaction() as db:
        db.execute("""UPDATE guilds SET state_json='{"tag":"BB","name":"Beta","leader":"Bob",
                    "members":["Bob","ANN"]}' WHERE tag='BB'""")
    before = snapshot(store)
    assert m.guild_of('Ann') is None
    assert not m.leave('Ann')[0]
    assert snapshot(store) == before


@pytest.mark.parametrize('command', ['create CC Gamma', 'accept'])
def test_failed_followup_does_not_clear_profile_tag(registry, command, monkeypatch):
    from types import SimpleNamespace
    from kotor_player2.mmo_chat.trade_guild import TradeAndGuildMixin

    m, store = registry
    profile = {'guild_tag': 'prior'}
    messages = []
    class Host(TradeAndGuildMixin, SimpleNamespace):
        pass

    daemon = Host(guild_mgr=m, _dirty_players=set(), _say=messages.append,
                             _ensure_player=lambda *args, **kwargs: profile,
                             _say_private=lambda *args: messages.append(args[-1]),
                             _save_players=lambda: pytest.fail('unconfirmed profile save'))
    monkeypatch.setattr(m, 'guild_of', lambda player: None)
    daemon._handle_guild_command('First', None, command, [])
    assert profile['guild_tag'] == 'prior' and not daemon._dirty_players
    assert 'profile' in messages[-1].lower()
    assert 'First' in store.load_guilds()[0]['CC' if command.startswith('create') else 'AA']['members']
