"""Counterexamples for the #513 diagnostic. All clients and native hosts here are simulated."""
import hashlib
from types import SimpleNamespace

import pytest

from tools import party_relay_hidden_check as relay, party_relay_lab as lab

A, B, C = relay.NAMES
UP, DOWN = relay.UPPER, relay.LOWER


class Peer:
    def __init__(self, world, name):
        self.world, self.name = world, name
        self.lines = []

    def cmd(self, command):
        if command == 'coopchat 200':
            return {'output': [f"{r['name']}: {r['text']}" for r in self.lines]}
        op, channel, token = command.split()
        assert op == 'coopchatsay'
        for name, peer in self.world.peers.items():
            if channel == 'global' or self.world.parties.get(name) == 7 or name in (UP, DOWN):
                if channel == 'party' and name == DOWN and not self.world.parties[B]:
                    continue
                peer.lines.append(dict(name=self.name, channel=channel, text=token))
        self.world.on_send(self.world, channel)

    def state(self, command='netstatus'):
        if command.startswith('coopchatui'):
            return dict(visible=self.lines[-8:], totalLines=len(self.lines), hidden=False, pinned=True)
        if self.name in (UP, DOWN):
            names = [n for n, z in self.world.areas.items() if z == self.name]
            if command == 'coopsandbox pvp status':
                return dict(ok=True, guests=[dict(client_id=ord(n[0]), id=ord(n[0])+1, name=n,
                                                  party_id=self.world.parties[n]) for n in names])
            assert command == 'netstatus'
            return dict(generation=1, clients=[dict(id=ord(n[0]), name=n, generation=1, welcomed=True,
                                                   guest=dict(name=n, id=ord(n[0])+1)) for n in names])
        if command == 'dumpstate':
            return dict(module=self.world.areas[self.name], screen='in_game')
        return dict(state='joined', loaded=True, generation=1, clientId=ord(self.name[0]), sheet=dict(valid=True),
                    slot=dict(status='guest', id=ord(self.name[0])+1))


class World:
    _party_chat_ids = True
    _party_member_ids = True

    def __init__(self, on_send=lambda *_: None):
        self.on_send = on_send
        self.peers = {n: Peer(self, n) for n in (*relay.NAMES, UP, DOWN)}
        self.areas = dict.fromkeys(relay.NAMES, UP)
        self.parties = dict.fromkeys(relay.NAMES, 0)
        self.shards = {UP: dict(host=self.peers[UP], daemon=self)}
        self.records = []

    def ensure_shard(self, zone):
        self.shards[zone] = dict(host=self.peers[zone], daemon=self)

    def request_player_transfer(self, source, entry, zone):
        self.areas[entry['name']] = zone
        return True

    def _handle_party_command(self, name, row, action, rows):
        assert name == row['name'] and row in rows
        if action == 'leave':
            assert name == B
            self.parties[name] = 0
            return 7
        assert action in ('create', f'invite {B}', 'accept')
        self.parties[name] = 7
        return dict(id=7)

    def _party_of(self, name):
        return dict(members=[n for n, p in self.parties.items() if p])

    def play(self):
        clients = {n: self.peers[n] for n in relay.NAMES}
        relay.scenario(self, clients, lambda *_: None, lambda *_, **kw: None, self.records.append)


@pytest.mark.parametrize('flag', [False, None, 1])
def test_refuse_legacy_host_before_creating_a_party(flag):
    w = World()
    w._party_member_ids = flag
    with pytest.raises(RuntimeError, match='Party addressing'):
        w.play()
    assert not any(w.parties.values())


def test_bidirectional_with_early_and_late_controls():
    w = World()
    w.play()
    assert [(r['sender'], r['channel'], r['excluded']) for r in w.records] == [
        (A, 'global', []), (A, 'party', [C]), (B, 'party', [C]),
        (A, 'party', sorted([B, C, DOWN])), (A, 'global', [])]
    assert len({r['marker'] for r in w.records}) == 5


@pytest.mark.parametrize('fault', ['duplicate', 'bystander', 'after_leave', 'wrong_sender', 'wrong_channel',
                                   'lost_control', 'legacy', 'legacy_membership', 'wrong_area',
                                   'late_duplicate', 'overflow'])
def test_no_credit_for_bad_relay(fault, monkeypatch):
    ticks = iter(range(0, 2000, 4))
    monkeypatch.setattr(relay, 'time', SimpleNamespace(monotonic=lambda: next(ticks)))

    def inject(w, channel):
        left = not w.parties[B]
        sent = dict(w.peers[A].lines[-1])
        if fault == 'late_duplicate' and left and channel == 'global':
            w.peers[B].lines.append(w.peers[B].lines[1])
        if fault == 'lost_control' and left and channel == 'global':
            w.peers[C].lines.pop()
        if channel != 'party':
            return
        if fault == 'duplicate':
            w.peers[B].lines.append(sent)
        elif fault == 'bystander':
            w.peers[C].lines.append(sent)
        elif fault == 'after_leave' and left:
            w.peers[B].lines.append(sent)
        elif fault == 'wrong_sender':
            w.peers[B].lines[-1]['name'] = C
        elif fault == 'wrong_channel':
            w.peers[B].lines[-1]['channel'] = 'global'
        elif fault == 'legacy_membership':
            w._party_member_ids = False
        elif fault == 'legacy':
            w._party_chat_ids = False
        elif fault == 'wrong_area':
            w.areas[B] = UP
        elif fault == 'overflow':
            w.peers[DOWN].lines.extend([dict(name='NPC', channel='local', text='x')] * 200)

    with pytest.raises((RuntimeError, TimeoutError)):
        World(inject).play()


@pytest.mark.parametrize('fault', ['saves', 'join', 'host', 'build', 'manifest', 'outside', 'missing', None])
def test_only_matching_scratch_fixture(tmp_path, fault):
    sha = hashlib.sha256(b'test').hexdigest()
    root = tmp_path / 'local' / ('lab286-' + sha[:10])
    game = root / 'test-install'
    game.mkdir(parents=True)
    (game / 'chitin.key').touch()
    fork = root / 'play/fork'
    seats = dict(host=fork / 'host', join=fork / 'join', sha256='old' if fault == 'manifest' else sha)
    for name, path in [('host', seats['host']), ('join', seats['join']), ('build', tmp_path / 'local/b/bin')]:
        path.mkdir(parents=True)
        (path / 'engine.exe').write_bytes(b'wrong' if fault == name else b'test')
    (fork / 'engine.json').touch()
    if fault == 'saves':
        (game / 'saves').mkdir()
    if fault == 'outside':
        root = tmp_path
    if fault == 'missing':
        (seats['join'] / 'engine.exe').unlink()
    if fault is None:
        assert lab.check_fixture(tmp_path, root, sha, lambda _: seats) is seats
    else:
        with pytest.raises((RuntimeError, FileNotFoundError)):
            lab.check_fixture(tmp_path, root, sha, lambda _: seats)


@pytest.mark.parametrize('ram,gpu,busy,running', [(20000, 7000, ['engine'], False), (512, 128, ['engine'], True)])
def test_reserve(ram, gpu, busy, running):
    with pytest.raises(RuntimeError):
        lab.require_reserve(ram, gpu, busy, running=running)


@pytest.mark.parametrize('ram,gpu,busy,running', [(0, 0, [], False), (512, 128, [], True)])
def test_reserve_allows_low_memory_when_idle(ram, gpu, busy, running):
    lab.require_reserve(ram, gpu, busy, running=running)


def test_offline():
    lab.offline('socket.connect', (None, ('127.0.0.1', 55000)))
    with pytest.raises(RuntimeError):
        lab.offline('socket.sendto', (None, ('192.0.2.1', 55000)))
    with pytest.raises(RuntimeError):
        lab.offline('http.client.connect', ())

@pytest.mark.parametrize('fault', ['reply', 'stuck', 'shutdown', 'progress', 'exit', 'close', None])
def test_cleanup_visits_every_process_and_channel(fault):
    calls = []

    class Child:
        def __init__(self, name):
            self.name = name
            self.returncode = int(name == 'first' and fault == 'exit')

        def cmd(self, command):
            calls.append((self.name, command))
            if self.name == 'first' and fault == 'reply':
                raise ValueError('partial reply')

        def close(self):
            calls.append((self.name, 'close'))
            if self.name == 'first' and fault == 'close':
                raise OSError('close failed')

        def wait(self, timeout):
            calls.append((self.name, 'wait'))
            if self.name == 'first' and fault == 'stuck':
                raise lab.subprocess.TimeoutExpired('guest', timeout)

        def terminate(self):
            calls.append((self.name, 'terminate'))

        def kill(self):
            calls.append((self.name, 'kill'))

    def shutdown():
        calls.append(('cluster', 'shutdown'))
        if fault == 'shutdown':
            raise RuntimeError('host error')
        return SimpleNamespace(code=int(fault == 'progress'))

    cluster = SimpleNamespace(shards={UP: dict(proc=Child('host'))}, shutdown=shutdown)
    guests = [Child('first'), Child('second')]
    args = (cluster, guests, guests, [Child('log')])
    if fault:
        with pytest.raises(RuntimeError):
            lab.stop(*args)
    else:
        lab.stop(*args)
    for event in [('cluster', 'shutdown'), ('second', 'quit'), ('second', 'close'),
                  ('second', 'wait'), ('host', 'wait'), ('log', 'close')]:
        assert event in calls
    if fault == 'stuck':
        assert ('first', 'kill') in calls


def test_unrelated_line_between_hud_and_history():
    peer = World().peers[A]
    peer.lines.append(dict(name=A, channel='party', text='marker'))
    cmd = peer.cmd

    def racing_read(command):
        result = cmd(command)
        if len(peer.lines) == 1:
            peer.lines.append(dict(name='Server', channel='server', text='notice'))
        return result

    peer.cmd = racing_read
    assert relay.deliveries({A: peer}, [(A, 'party', 'marker', {A})])

@pytest.mark.parametrize('missing', [None, {}, [], dict(hidden=False, pinned=True, totalLines=1, visible=None)])
def test_guest_hud_is_required(missing):
    peer = World().peers[A]
    peer.lines.append(dict(name=A, channel='party', text='marker'))
    peer.state = lambda _: missing
    with pytest.raises(RuntimeError, match='HUD observation'):
        relay.deliveries({A: peer}, [(A, 'party', 'marker', {A})])


class SplitWorld(World):
    """Use independent wire names, actor IDs and area-local client IDs."""

    def __init__(self, fault=None):
        super().__init__()
        self.fault = fault
        self.labels = {A: 'PilotA', B: 'PilotB', C: '2'}
        self.ids = {A: 1, B: 2, C: 3}
        for name, peer in self.peers.items():
            peer.state = self.state_for(name, peer.state)
            peer.cmd = self.send_as(name, peer.cmd)

    def send_as(self, name, send):
        def command(line):
            result = send(line)
            if line.startswith('coopchatsay '):
                for peer in self.peers.values():
                    if peer.lines and peer.lines[-1]['text'] == line.split()[-1]:
                        if self.fault != 'sender':
                            peer.lines[-1]['name'] = self.labels[name]
                if self.fault == 'leak' and ' party ' in line:
                    self.peers[C].lines.append(self.peers[A].lines[-1])
            return result
        return command

    def state_for(self, name, read):
        def state(command='netstatus'):
            data = read(command)
            if name in self.labels:
                if command == 'netstatus':
                    data['clientId'] = self.ids[name]
                return data
            for row in data.get('clients', ()):
                character = row['guest']['name']
                row['name'] = self.labels[character]
                row['id'] = self.ids[character]
            for row in data.get('guests', ()):
                character = row['name']
                if self.fault != 'native':
                    row['name'] = self.labels[character]
                row['client_id'] = self.ids[character]
            return data
        return state

    def request_player_transfer(self, source, entry, zone):
        character = entry['guest']['name']
        self.areas[character] = zone
        self.ids[character] = 1 if character == C else (4 if self.fault == 'collision' else 2)
        return True

    def _handle_party_command(self, name, row, action, rows):
        assert name == row['guest']['name'] and self.labels[name] == row['name']
        return super()._handle_party_command(name, dict(row, name=name), action, [dict(row, name=name)])

    def play_variant(self):
        clients = {n: self.peers[n] for n in relay.NAMES}
        relay.scenario(self, clients, lambda *_: None, lambda *_, **kw: None, self.records.append,
                       split_names=True)


def test_distinct_labels_and_numeric_bystander():
    world = SplitWorld()
    world.play_variant()
    assert [row['connection'] for row in world.records] == ['PilotA', 'PilotA', 'PilotB', 'PilotA', 'PilotA']
    assert [r['excluded'] for r in world.records] == [[], [C], [C], sorted([B, C, DOWN]), []]
    for row in world.records:
        roster = row['roster']
        assert roster[B] == dict(area=DOWN, connection='PilotB', client_id=2, actor_id=67,
                                 generation=1, party_id=0 if row['departed'] else 7)
        assert roster[C] == dict(area=DOWN, connection='2', client_id=1, actor_id=69,
                                 generation=1, party_id=0)


def test_matching_rosters_must_remain_stable_during_delivery():
    world = SplitWorld()
    world.on_send = lambda w, _: w.ids.update({A: 8})
    with pytest.raises(RuntimeError, match='roster changed'):
        world.play_variant()
    assert not world.records


@pytest.mark.parametrize('fault', ['collision', 'sender', 'native', 'leak'])
def test_distinct_names_require_actual_collision_and_correct_delivery(fault):
    with pytest.raises(RuntimeError):
        SplitWorld(fault).play_variant()


def test_default_remains_strict_about_matching_names():
    with pytest.raises(RuntimeError, match='roster'):
        SplitWorld().play()
