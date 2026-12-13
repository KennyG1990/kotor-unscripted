"""#513. Diagnostic party fixture, followed by real client chat on two Taris hosts."""
from __future__ import annotations

import secrets
import time

UPPER, LOWER = 'tar_m02aa', 'tar_m03aa'
LEAD, MEMBER, OTHER = NAMES = ('Aria', 'Bryn', 'Dax')

# Lower City receives Dax first and Bryn second. Verify the actual numeric
# collision on that host instead of assuming the allocation order held.
ALIASES = {LEAD: 'PilotA', MEMBER: 'PilotB', OTHER: '2'}
SAME_NAMES = {name: name for name in NAMES}


def roster(shard, labels):
    net = shard['host'].state('netstatus')
    guests = {}
    for row in net['clients']:
        name = row['guest']['name']
        if (not row['welcomed'] or row['name'] != labels.get(name) or name in guests
                or not row['guest']['id'] or row['generation'] != net['generation']):
            raise RuntimeError('Unsettled host roster')
        guests[name] = row
    return guests


def require_addressing(shard):
    daemon = shard['daemon']
    if (getattr(daemon, '_party_chat_ids', None) is not True
            or getattr(daemon, '_party_member_ids', None) is not True):
        raise RuntimeError('Party addressing unavailable')


def check_split(cluster, clients, pid, labels, *, departed):
    if set(clients) != set(NAMES) or set(cluster.shards) != {UPPER, LOWER}:
        raise RuntimeError('Expected exactly two hosts and three guests')
    observed = {}
    for zone, expected in ((UPPER, {LEAD: pid}), (LOWER, {MEMBER: 0 if departed else pid, OTHER: 0})):
        shard = cluster.shards[zone]
        require_addressing(shard)
        entries = roster(shard, labels)
        status = shard['host'].state('coopsandbox pvp status')
        native = {r['name']: (r['client_id'], r['id'], r['party_id']) for r in status['guests']}
        if (set(entries) != set(expected) or len(status['guests']) != len(expected)
                or set(native) != {labels[n] for n in expected} or status['ok'] is not True):
            raise RuntimeError('Wrong host population')
        if zone == LOWER and labels == ALIASES:
            member, other = entries[MEMBER], entries[OTHER]
            if (str(member['id']) != other['name'] or member['id'] == other['id']
                    or member['guest']['id'] == other['guest']['id']):
                raise RuntimeError('Numeric bystander collision not established')
        for name, party in expected.items():
            row = entries[name]
            state = clients[name].state()
            scene = clients[name].state('dumpstate')
            if (native[labels[name]] != (row['id'], row['guest']['id'], party)
                    or state['state'] != 'joined' or not state['loaded'] or not state['sheet']['valid']
                    or state['clientId'] != row['id'] or state['generation'] != row['generation']
                    or state['slot']['status'] != 'guest' or state['slot']['id'] != row['guest']['id']
                    or scene['module'].lower() != zone or scene['screen'] != 'in_game'):
                raise RuntimeError(f'Wrong area, guest or party for {name}')
            client_id, actor_id, party_id = native[row['name']]
            observed[name] = dict(area=zone, connection=row['name'], client_id=client_id,
                                  actor_id=actor_id, generation=row['generation'], party_id=party_id)
    return observed


def history(channel):
    lines = channel.cmd('coopchat 200')['output']
    if not isinstance(lines, list) or len(lines) >= 200 or any(not isinstance(s, str) for s in lines):
        raise RuntimeError('Missing or truncated history')
    return lines


def deliveries(peers, messages):
    """Return false while waiting. Reject a wrong recipient or duplicate immediately."""
    complete = True
    for name, peer in peers.items():
        for _ in range(3):
            lines = history(peer)
            hud = peer.state('coopchatui status') if name in NAMES else None
            if name not in NAMES:
                break
            if (not isinstance(hud, dict) or hud.get('hidden') is not False or hud.get('pinned') is not True
                    or not isinstance(hud.get('visible'), list) or type(hud.get('totalLines')) is not int):
                raise RuntimeError('HUD observation unavailable')
            if hud['totalLines'] == len(lines):
                break
        else:
            raise RuntimeError('Could not obtain a stable HUD observation')
        for sender, channel, token, recipients in messages:
            expected = int(name in recipients)
            found = [s for s in lines if token in s]
            if len(found) > expected or any(s != f'{sender}: {token}' for s in found):
                raise RuntimeError(f'Unexpected delivery of {token} to {name}')
            complete &= len(found) == expected
            if hud is not None:
                shown = [r for r in hud['visible'] if token in r['text']]
                if len(shown) > expected or any((r['name'], r['channel'], r['text']) !=
                                                (sender, channel, token) for r in shown):
                    raise RuntimeError(f'Unexpected HUD entry for {name}')
                if token == messages[-1][2]:
                    complete &= len(shown) == expected
    return complete


def command(shard, name, action, labels):
    require_addressing(shard)
    rows = roster(shard, labels)
    return shard['daemon']._handle_party_command(name, rows[name], action, list(rows.values()))


def scenario(cluster, clients, pump, ready, record, *, split_names=False):
    labels = ALIASES if split_names else SAME_NAMES
    gateway = cluster.shards[UPPER]
    pid = command(gateway, LEAD, 'create', labels)['id']
    if type(pid) is not int or not 1 <= pid <= 10000:
        raise RuntimeError('No strike party')
    command(gateway, LEAD, f'invite {MEMBER}', labels)
    command(gateway, MEMBER, 'accept', labels)
    pump(cluster, 1.5)
    if set(gateway['daemon']._party_of(MEMBER)['members']) != {LEAD, MEMBER}:
        raise RuntimeError('Invite failed')
    cluster.ensure_shard(LOWER)
    for name in (OTHER, MEMBER):
        if not cluster.request_player_transfer(gateway['daemon'], roster(gateway, labels)[name], LOWER):
            raise RuntimeError(f'Transfer refused for {name}')
        ready(cluster, [clients[name]], LOWER, timeout=60)
        pump(cluster, 1.5)
    check_split(cluster, clients, pid, labels, departed=False)
    peers = {**clients, **{zone: area['host'] for zone, area in cluster.shards.items()}}
    for guest in clients.values():
        for op in ('clear', 'filter all', 'hide 0', 'pin 1'):
            guest.state('coopchatui ' + op)
    messages = []
    prefix = 'Relay' + secrets.token_hex(5)

    def send(sender, channel, recipients, *, departed=False):
        before = check_split(cluster, clients, pid, labels, departed=departed)
        token = prefix + chr(65 + len(messages))
        messages.append((labels[sender], channel, token, recipients))
        clients[sender].cmd(f'coopchatsay {channel} {token}')
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            pump(cluster, 0.4)
            if deliveries(peers, messages):
                break
        else:
            raise TimeoutError(f'Missing {channel} delivery from {sender}')
        for _ in range(4):
            pump(cluster, 0.75)
            if not deliveries(peers, messages):
                raise RuntimeError('Incomplete observation during settling')
        after = check_split(cluster, clients, pid, labels, departed=departed)
        if before != after:
            raise RuntimeError('Party roster changed during delivery')
        record(dict(sender=sender, connection=labels[sender], channel=channel, marker=token,
                    roster=after, seen_once=sorted(recipients),
                    excluded=sorted(set(peers) - recipients), departed=departed))

    party = {LEAD, MEMBER, UPPER, LOWER}
    send(LEAD, 'global', set(peers))
    send(LEAD, 'party', party)
    send(MEMBER, 'party', party)
    if command(cluster.shards[LOWER], MEMBER, 'leave', labels) != pid:
        raise RuntimeError('Nonleader did not leave the original party')
    pump(cluster, 2)
    send(LEAD, 'party', {LEAD, UPPER}, departed=True)
    send(LEAD, 'global', set(peers), departed=True)


if __name__ == '__main__':
    from party_relay_lab import main
    main(scenario, NAMES, UPPER, ALIASES)
