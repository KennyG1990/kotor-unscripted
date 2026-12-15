"""Transfer one live character without seeding it from the destination cache."""
import base64
import json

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


def guarded_import(destination, name, key, token, payload, clients):
    """An advertised native operation must confirm the exact import or cancel the trip."""
    try:
        roster = [[row['id'], row.get('name') or '', (row.get('guest') or {}).get('name')]
                  for row in clients]
        raw = json.dumps([name, roster], ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        expected = base64.b64encode(raw).decode('ascii')
        reply = destination._sandbox_op('vault_arrive', key, token, payload, expected, require_receipt=True)
        if (reply.get('ok') is True and reply.get('arrived') is True and reply.get('name') == key
                and reply.get('character') == name and reply.get('token') == token):
            return
    except Exception as exc:
        raise HandoffRefused('Destination arrival unavailable') from exc
    raise HandoffRefused('Destination did not confirm arrival')


def seed_optional(source, destination, entry, check_destination):
    """Only a fresh snapshot may seed a client-owned trip. A lost session cancels it."""
    def check_transfer():
        try:
            clients = require_connected(source, entry)
            return clients, check_destination()
        except HandoffRefused:
            raise
        except Exception as exc:
            raise HandoffRefused('Could not confirm transfer session') from exc

    name = entry['guest']['name']
    captured = {}
    if source.sync_vault_snapshots(filter_name=name, check_transfer=check_transfer, captured=captured):
        check_transfer()
        record = captured.get(name)
        if not record or record[0] != (entry.get('name') or name):
            raise HandoffRefused('Traveller snapshot changed')
        if getattr(destination, '_vault_arrival', False) is True:
            # No second storage read or cache refresh is needed for a native arrival.
            _, clients = check_transfer()
            guarded_import(destination, name, *record, clients)
            check_transfer()
            update_cached_vault(destination, name, *record)
        else:
            destination.import_player_vault(name, expected=record[:2], check_transfer=check_transfer)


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
    vaults.persist(source, {name: (key, token, payload)}, check_revision=True)
    require_connected(source, entry)
    clients = check_destination() if check_destination else None
    if getattr(destination, '_vault_arrival', False) is True:
        guarded_import(destination, name, key, token, payload, clients)
    else:
        reply = destination._sandbox_op('vault_import', key, token, payload)
        if (reply.get('ok') is not True or reply.get('name') != key
                or str(reply.get('token')) != token):
            raise HandoffRefused('Destination did not confirm the exported character')

    require_connected(source, entry)
    if check_destination:
        check_destination()
    update_cached_vault(destination, name, key, token, payload)


def prepare_stored_character(source, destination, entry, *, check_destination=None):
    """Verify the source connection token, then forward the authoritative stored vault."""
    require_connected(source, entry)
    name = entry['guest']['name']
    key = entry.get('name') or name
    response = source._sandbox_op('vault_export', key)
    require_connected(source, entry)
    records = response.get('players') or ()
    if response.get('ok') is not True or len(records) != 1 or records[0].get('name') != key:
        raise HandoffRefused('Missing or ambiguous character export')
    live_tok = str(records[0].get('token') or '')
    live_b64 = records[0].get('b64')
    if not vaults.valid(key, live_tok, live_b64):
        raise HandoffRefused('Incomplete character export')

    store = getattr(source, 'cluster_store', None)
    if store is None:
        return prepare_character(source, destination, entry, check_destination=check_destination)
    stored_key, stored_tok, stored_b64 = source._call_store(
        store.load_vault_record_unlocked,
        store.load_vault_record,
        name,
    )
    if not vaults.valid(stored_key, stored_tok, stored_b64):
        return prepare_character(source, destination, entry, check_destination=check_destination)
    if stored_key != key or vaults.token_id(stored_tok) != vaults.token_id(live_tok):
        raise HandoffRefused('Stored character ownership mismatch')

    token, payload = str(stored_tok), stored_b64
    require_connected(source, entry)
    clients = check_destination() if check_destination else None
    if getattr(destination, '_vault_arrival', False) is True:
        guarded_import(destination, name, key, token, payload, clients)
    else:
        reply = destination._sandbox_op('vault_import', key, token, payload)
        if (reply.get('ok') is not True or reply.get('name') != key
                or str(reply.get('token')) != token):
            raise HandoffRefused('Destination did not confirm the stored character')

    require_connected(source, entry)
    if check_destination:
        check_destination()
    update_cached_vault(destination, name, key, token, payload)


def update_cached_vault(destination, name, key, token, payload):
    # An ordinary arrival profile save can write its cached vault before the next export.
    cached = destination.players.get(name)
    if cached is not None:
        cached.update(owner_token=token, vault_b64=payload, vault_connection=key)
