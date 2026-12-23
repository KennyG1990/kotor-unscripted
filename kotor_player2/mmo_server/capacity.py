"""Pure destination selection. The coordinator owns the lock and all host I/O."""


def raid_members(source, name, spec):
    members = set()
    if getattr(spec, 'kind', '') != 'raid' or not hasattr(source, 'ops_mgr'):
        return members
    ops = source.ops_mgr.ops_of(name)
    if ops:
        members.update(m.lower() for m in source.ops_mgr.members_of(ops))
    party = source._party_of(name) if hasattr(source, '_party_of') else None
    if party:
        members.update(m.lower() for m in party.get('members', ()))
    return members


def occupants(clients):
    return {str((c.get('guest') or {}).get('name') or c.get('name') or '').lower() for c in clients}


def seats_used(queue, key, clients, *, departing=None):
    """Count physical seats individually and each pending traveller once."""
    promised = {name for name, trip in queue.active.items() if trip.destination == key}
    for _, _, name in queue.booting.get(key, {}).get('waiters', ()):
        promised.add(name.lower())
    for batch in (queue.pending, queue.draining):
        for item in batch:
            if item['dest_key'] == key:
                promised.add(item['gname'].lower())
    for name, target in queue.arrivals.items():
        if target == key:
            if any(queue.matches_arrival(name, client) for client in clients):
                promised.discard(name)
            else:
                promised.add(name)
    promised.discard(departing)
    return len(clients) + len(promised)


def choose(queue, shards, base, label, teammates, limit, span, parse, format_key):
    """Choose a ready instance, an already starting one, or one unused overflow key."""
    known = set(shards) | set(queue.booting) | {trip.destination for trip in queue.active.values()}
    matching = sorted((parse(k)[1], k) for k in known if parse(k)[0] == base)
    available = []
    for _, key in matching:
        shard = shards.get(key, {})
        if shard.get('restart_uncertain'):
            continue
        clients = shard.get('last_clients') or ()
        if seats_used(queue, key, clients) >= limit:
            continue
        if teammates and occupants(clients) & teammates:
            return key, ''
        available.append(key)
    if available:
        return available[0], ''
    if matching and all(shards.get(k, {}).get('restart_uncertain') for _, k in matching):
        return None, f'[TRANSIT] {label} is restarting. Try again shortly.'
    if len(known) >= span:
        return None, f'[SHARD FULL] {label} has no free destination. Try again shortly.'
    return format_key(base, matching[-1][0] + 1 if matching else 1), ''
