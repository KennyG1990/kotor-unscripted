"""Transfer a single live character without consulting the destination cache."""


from . import admission, transit, vaults


class HandoffRefused(RuntimeError):
    """Only fixed, operator-safe reasons belong here."""


def destination_roster(destination, entry):
    """Check both namespaces on the same live snapshot used to count seats."""
    folded = admission.folded
    name = folded(entry['guest']['name'])
    key = folded(entry.get('name') or name)
    try:
        clients = admission.checked_roster(destination.host.state('netstatus'))['clients']
    except ValueError as exc:
        raise HandoffRefused('Could not confirm destination roster') from exc
    for row in clients:
        character = (row.get('guest') or {}).get('name')
        # A connection can already own its native key while its actor loads.
        if folded(character) == name or folded(row.get('name') or character) == key:
            raise HandoffRefused('Traveller already present at destination')

    held = getattr(destination, '_held_profiles', set())
    if held:
        if name in held:
            raise HandoffRefused('Destination profile on hold')
        for records, field in ((destination.players, 'vault_connection'),
                               (getattr(destination, '_guest_sessions', {}), 'name')):
            for owner, record in records.items():
                if folded(owner) in held and folded(record.get(field) or owner) == key:
                    raise HandoffRefused('Destination connection on hold')
    return clients


def require_connected(source, entry):
    clients = transit.live_roster(source, entry)
    if clients is None or admission.held(source, entry['guest']['name']):
        raise HandoffRefused('Traveller no longer connected on the source shard')
    return clients


def seed_optional(source, destination, entry, check_destination):
    """Only a fresh snapshot may seed a client-owned trip. A lost session cancels it."""
    def check_transfer():
        try:
            clients = require_connected(source, entry)
            check_destination()
            return clients
        except HandoffRefused:
            raise
        except Exception as exc:
            raise HandoffRefused('Could not confirm transfer session') from exc

    name = entry['guest']['name']
    if source.sync_vault_snapshots(filter_name=name, check_transfer=check_transfer):
        check_transfer()
        expected = (entry.get('name') or name, source.players[name]['owner_token'])
        destination.import_player_vault(name, expected=expected, check_transfer=check_transfer)


def prepare_character(source, destination, entry, *, check_destination=None):
    """Use the native connection key for vault commands and the character for profiles."""
    require_connected(source, entry)
    name = entry['guest']['name']
    key = entry.get('name') or name
    response = source._sandbox_op('vault_export', key)
    require_connected(source, entry)
    records = response.get('players') or ()
    if response.get('ok') is not True or len(records) != 1 or records[0].get('name') != key:
        raise HandoffRefused('Missing or ambiguous character export')
    token = str(records[0].get('token') or '')
    payload = records[0].get('b64')
    if not vaults.valid(key, token, payload):
        raise HandoffRefused('Incomplete character export')

    if check_destination:
        check_destination()
    vaults.persist(source, {name: (key, token, payload)})
    require_connected(source, entry)
    if check_destination:
        check_destination()
    reply = destination._sandbox_op('vault_import', key, token, payload)
    if (reply.get('ok') is not True or reply.get('name') != key
            or str(reply.get('token')) != token):
        raise HandoffRefused('Destination did not confirm the exported character')

    require_connected(source, entry)
    if check_destination:
        check_destination()
    # An ordinary arrival profile save can write its cached vault before the next export.
    cached = destination.players.get(name)
    if cached is not None:
        cached.update(owner_token=token, vault_b64=payload, vault_connection=key)
