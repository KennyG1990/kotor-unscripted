"""Transfer a single live character without consulting the destination cache."""


from . import transit


class HandoffRefused(RuntimeError):
    """Only fixed, operator-safe reasons belong here."""


def require_connected(source, entry):
    if not transit.connected(source, entry):
        raise HandoffRefused('Traveller no longer connected on the source shard')


def prepare_character(source, destination, entry):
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
    if not token.isdecimal() or not 0 < int(token) < 2**64 or not isinstance(payload, str) or not payload.strip():
        raise HandoffRefused('Incomplete character export')

    player = source._ensure_player(name, mark_dirty=True)
    player.update(owner_token=token, vault_b64=payload)
    source._save_players(names=[name], write_vaults=True)
    require_connected(source, entry)
    reply = destination._sandbox_op('vault_import', key, token, payload)
    if (reply.get('ok') is not True or reply.get('name') != key
            or str(reply.get('token')) != token):
        raise HandoffRefused('Destination did not confirm the exported character')

    # An ordinary arrival profile save can write its cached vault before the next export.
    cached = destination.players.get(name)
    if cached is not None:
        cached.update(owner_token=token, vault_b64=payload)
