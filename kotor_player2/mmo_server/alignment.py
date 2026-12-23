"""Keep saved alignment authoritative until the current guest confirms it."""
import base64
import sqlite3

from . import admission, guest_delivery


def discover(daemon, packet):
    # A missing or malformed flag must never downgrade an exact host.
    if getattr(daemon, '_alignment_client_ids', None) is not True:
        value = packet.get('alignmentClientIds', False)
        daemon._alignment_client_ids = value if type(value) is bool else None


def forget(daemon, name):
    daemon._synced_align.pop(name, None)
    daemon._alignment_bindings.pop(name, None)
    daemon._alignment_unsaved.pop(name, None)
    daemon._alignment_unconfirmed.discard(name)
    synced_boons = getattr(daemon, '_synced_align_boons', None)
    if isinstance(synced_boons, dict):
        synced_boons.pop(name, None)


def _binding(daemon, row):
    exact = daemon._alignment_client_ids
    if exact is not False:
        character = (row.get('guest') or {}).get('name')
        if (exact is not True or not isinstance(character, str) or not character
                or not guest_delivery.positive(row.get('generation'))):
            return None
    client, actor = row.get('id'), (row.get('guest') or {}).get('id')
    connection, visit = row.get('name'), row.get('generation')
    if (guest_delivery.positive(client) and guest_delivery.positive(actor)
            and isinstance(connection, str) and connection
            and (visit is None or guest_delivery.positive(visit))):
        return client, actor, connection, visit, row.get('address'), exact


def _encoded(name):
    return base64.b64encode(name.encode('utf8')).decode('ascii')


def _send(daemon, row, value):
    try:
        expected = dict(good_evil=value)
        if daemon._alignment_client_ids is True:
            actor, visit = row['guest']['id'], row['generation']
            character = row['guest']['name']
            receipt = daemon._sandbox_op('set_alignment_id', row['id'], actor, visit, _encoded(row['name']),
                                         _encoded(character), value, require_receipt=True)
            if receipt.get('character') != character:
                return False
            expected.update(clientId=row['id'], guestId=actor, generation=visit)
        elif daemon._alignment_client_ids is False and guest_delivery.current(daemon, row):
            receipt = daemon._sandbox_op('set_alignment', row['id'], value, require_receipt=True)
        else:
            return False
        return (receipt.get('ok') is True and receipt.get('player') == row['name']
                and all(type(receipt.get(k)) is int and receipt[k] == v for k, v in expected.items()))
    except (KeyError, TypeError, AttributeError, RuntimeError, ValueError, OSError):
        return False


def _pause(daemon, name, row):
    daemon._dirty_players.add(name)
    daemon._held_profiles.add(admission.folded(name))
    if row and admission.character(row) == name:
        daemon._held_senders.add(row.get('id'))
        daemon._clear_pending_menus_for(name, cid=row.get('id'), invoke_dismiss=True)
    daemon.events.append('[ALIGNMENT] Save paused. Keeping this character for recovery.')
    daemon.events = daemon.events[-20:]


def commit(daemon, name, row, profile):
    """Keep the completed action for recovery before publishing its alignment."""
    forget(daemon, name)
    try:
        daemon._save_players(names=[name])
    except (ValueError, TypeError, RuntimeError, OSError, sqlite3.Error):
        _pause(daemon, name, row)
        raise
    sync(daemon, name, row, profile, force=True)


def _observe(daemon, name, row, profile, key, saved):
    # Admission releases a hold only after comparing and committing the pending profile.
    pending = daemon._alignment_unsaved.pop(name, None)
    if pending == (key, saved) and daemon._alignment_bindings.get(name) == key:
        daemon._synced_align[name] = saved
    if not key or daemon._alignment_bindings.get(name) != key or daemon._synced_align.get(name) != saved:
        return
    guest = row['guest']
    observed = guest.get('alignment')
    align_dirty = type(observed) is int and 0 <= observed <= 100 and observed != saved
    boon_updates = {}
    if bool(getattr(getattr(daemon, 'config', None), 'alignment_boons', False)):
        obs_lb = guest.get('lightBoon')
        if type(obs_lb) is int and obs_lb in (1, 2, 3) and not int(profile.get('align_light_boon', 0) or 0):
            boon_updates['align_light_boon'] = obs_lb
        obs_db = guest.get('darkBoon')
        if type(obs_db) is int and obs_db in (1, 2, 3, 4, 5) and not int(profile.get('align_dark_boon', 0) or 0):
            boon_updates['align_dark_boon'] = obs_db
        eff_db = boon_updates.get('align_dark_boon', int(profile.get('align_dark_boon', 0) or 0))
        obs_ms = guest.get('masterySpell')
        if (
            eff_db == 5
            and type(obs_ms) is int
            and obs_ms > 0
            and not int(profile.get('align_mastery_spell', 0) or 0)
        ):
            boon_updates['align_mastery_spell'] = obs_ms
    if not align_dirty and not boon_updates:
        return
    if align_dirty:
        profile['alignment'] = observed
    if boon_updates:
        profile.update(boon_updates)
    daemon._dirty_players.add(name)
    try:
        daemon._save_players(names=[name])
    except (ValueError, TypeError, RuntimeError, OSError, sqlite3.Error):
        if align_dirty:
            daemon._alignment_unsaved[name] = key, observed
        _pause(daemon, name, row)
        return
    if align_dirty:
        daemon._synced_align[name] = observed


def observe_poll(daemon, clients):
    """Consume the sole pre-write observation before any provisioning commands."""
    for row in clients:
        name = admission.character(row)
        if (name in daemon._active_guest_names and not admission.paused(daemon, name)
                and name in daemon.players):
            profile = daemon.players[name]
            _observe(daemon, name, row, profile, _binding(daemon, row), profile.get('alignment', 50))
    return [row for row in clients if not admission.held(daemon, admission.character(row))]


def sync_tier5_boons(daemon, name, row, profile, *, key=None, force=False, pre_enable=False):
    if not pre_enable and not bool(getattr(getattr(daemon, 'config', None), 'alignment_boons', False)):
        return False
    if daemon is None or not hasattr(daemon, '_sandbox_op') or not row or admission.character(row) != name:
        return False
    lb = int(profile.get('align_light_boon', 0) or 0)
    db = int(profile.get('align_dark_boon', 0) or 0)
    ms = int(profile.get('align_mastery_spell', 0) or 0) if db == 5 else 0
    if lb not in (0, 1, 2, 3) or db not in (0, 1, 2, 3, 4, 5):
        return False
    if lb == 0 and db == 0:
        return False
    if key is None:
        key = _binding(daemon, row)
    if not key:
        return False
    state = (lb, db, ms)
    synced = getattr(daemon, '_synced_align_boons', None)
    if not isinstance(synced, dict):
        synced = {}
        daemon._synced_align_boons = synced
    if not force and synced.get(name) == (key, state):
        return True
    cid = row.get('id')
    tref = str(int(cid)) if isinstance(cid, int) and cid > 0 else name
    try:
        res = daemon._sandbox_op('align_boons', 'set_boon', tref, lb, db, ms)
    except RuntimeError:
        return False
    if isinstance(res, dict) and res.get('ok') is True:
        synced[name] = (key, state)
        return True
    return False


def sync(daemon, name, row, profile, *, force=False):
    if (admission.paused(daemon, name) or not row or admission.character(row) != name):
        return
    key = _binding(daemon, row)
    saved = max(0, min(100, int(profile.get('alignment', 50))))
    if not force and not daemon._alignment_poll:
        _observe(daemon, name, row, profile, key, saved)
        if admission.held(daemon, name):
            return
        saved = max(0, min(100, int(profile.get('alignment', 50))))
    if (not force and key and daemon._alignment_bindings.get(name) == key
            and daemon._synced_align.get(name) == saved):
        sync_tier5_boons(daemon, name, row, profile, key=key, force=False)
        return

    has_saved_boon = (
        int(profile.get('align_light_boon', 0) or 0) > 0
        or int(profile.get('align_dark_boon', 0) or 0) > 0
    )
    if (bool(getattr(getattr(daemon, 'config', None), 'alignment_boons', False))
            and has_saved_boon
            and not sync_tier5_boons(daemon, name, row, profile, key=key, force=force)):
        daemon._alignment_bindings.pop(name, None)
        daemon._synced_align.pop(name, None)
        return
    daemon._alignment_bindings.pop(name, None)
    daemon._synced_align.pop(name, None)
    if key and _send(daemon, row, saved):
        daemon._alignment_bindings[name] = key
        daemon._synced_align[name] = saved
        daemon._alignment_unconfirmed.discard(name)
    elif name not in daemon._alignment_unconfirmed:
        daemon._alignment_unconfirmed.add(name)
        daemon.events.append('[ALIGNMENT] Guest update unconfirmed. Keeping saved progress and retrying.')
        daemon.events = daemon.events[-20:]
