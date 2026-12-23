"""Operator checkpoints. The engine acknowledges a request before writing the world."""
import json
import time

from . import admission, travel_profiles, vaults


def _capture(daemon, roster):
    snapshots = {}
    for name, session in roster.items():
        if admission.recently_evicted(daemon, name):
            raise ValueError('Transfer in progress')
        record = vaults.capture(daemon, {name: session}, filtered=True)
        snapshots.update(record)
    if len({vaults.token_id(token) for _, token, _ in snapshots.values()}) != len(snapshots):
        raise ValueError('Ambiguous owner')
    return snapshots


def _scan_shards(shards):
    rosters, conflicts, owners = {}, set(), {}
    connections = {}
    for key, shard in shards:
        try:
            roster = vaults.active(shard['host'])
        except Exception:
            continue  # The caller reports this shard as unconfirmed.
        rosters[key] = roster
        for name, session in roster.items():
            for index, value in ((owners, name), (connections, session.key)):
                previous = index.setdefault(value.casefold(), key)
                if previous != key:
                    conflicts.update((previous, key))
    if len(rosters) != len(shards):
        # Missing ownership information makes even an idle shard unsafe to flush.
        conflicts.update(rosters)
    return rosters, conflicts, owners


def _confirm_world_save(host, reply, expected_slot, deadline):
    """Poll on the original control connection. An unrelated autosave cannot confirm this request."""
    request, slot = reply.get('requestId'), reply.get('slot')
    if type(request) is not int or request <= 0 or type(slot) is not int or slot != expected_slot:
        raise ValueError('Missing save identity')
    while time.monotonic() < deadline:
        state = host.state('dedicated status')
        receipt = state.get('manualSave') or {}
        if (state.get('state') != 'running' or type(state.get('saveSlot')) is not int
                or state['saveSlot'] != slot or type(receipt.get('id')) is not int or receipt['id'] != request):
            raise ValueError('Mismatched save result')
        left = deadline - time.monotonic()
        if left <= 0:
            break
        if receipt.get('result') == 'durable':
            return
        if receipt.get('result') != 'pending':
            raise ValueError('Unconfirmed save')
        time.sleep(min(0.1, left))
    raise TimeoutError('World save not confirmed')


def request_saves(cluster, source, *, deadline=None):
    # The operator waits for the whole cluster. A later area never gets a
    # fresh window, and late replies cannot authorize a restart.
    if deadline is None:
        deadline = time.monotonic() + 20
    accepted, failed = [], {}
    written = {}
    shards = list(cluster.shards.items())
    if cluster.config.authoritative_vault:
        rosters, conflicts, owners = _scan_shards(shards)
    for key, shard in shards:
        stage = 'checkpoint deadline'
        try:
            if time.monotonic() >= deadline:
                raise TimeoutError('Checkpoint expired')
            stage = 'roster'
            host, daemon = shard['host'], shard['daemon']
            if (getattr(cluster, '_incomplete_roster', False) is True
                    or getattr(daemon, '_held_profiles', None)
                    or getattr(daemon, '_stale_gateway_vault_sessions', None)
                    or getattr(daemon, '_stale_gateway_vault_blocked', None)):
                raise ValueError('Character ownership unresolved')
            candidates = daemon._dirty_players | daemon._active_guest_names
            roster = {}
            snapshots = {}
            if cluster.config.authoritative_vault:
                if key not in rosters or key in conflicts:
                    raise ValueError('Unconfirmed or conflicting roster')
                roster = rosters[key]
                stage = 'conflicting profile'
                # A shard may retain a dirty profile after the traveller has moved on.
                # Never let that stale row overwrite another shard's active character.
                if any(owners.get(name.casefold(), key) != key for name in candidates):
                    raise ValueError('Profile is active elsewhere')
            names = candidates | set(roster)
            stage = 'character storage' if roster else 'profile storage'
            travel_profiles.check_batch(daemon, names, refresh=True)
            if cluster.config.authoritative_vault:
                stage = 'character export'
                try:
                    snapshots = _capture(daemon, roster)
                    if vaults.active(host) != roster:
                        raise ValueError('Roster changed')
                finally:
                    # Even a failed host call can overlap changes on another area.
                    if names:
                        stage = 'character storage' if roster else 'profile storage'
                        with daemon.cluster_store.lock:
                            travel_profiles.check_batch(daemon, names, refresh=False)
                        stage = 'character export'
            # No database lock across host calls. A profile written by the
            # vault batch must never be overwritten by a second blind flush.
            stage = 'profile storage'
            others = candidates - set(snapshots)
            if others:
                travel_profiles.save(daemon, others)
            elif not snapshots:
                daemon._save_players(names=[])
            if snapshots:
                stage = 'character storage'
                vaults.persist(daemon, snapshots, check_revision=True)
                written[key] = snapshots
            daemon._dirty_players.difference_update(candidates | set(snapshots))
            stage = 'world save request'
            if time.monotonic() >= deadline:
                raise TimeoutError('Checkpoint expired')
            response = host.cmd('dedicated save')
            reply = json.loads(''.join(response.get('output') or []))
            if response.get('ok') is not True or reply.get('ok') is not True or reply.get('saving') is not True:
                raise ValueError('Save not accepted')
            stage = 'world save completion'
            _confirm_world_save(host, reply, shard['save_slot'], deadline)
            accepted.append(key)
        except Exception as exc:
            # Never include command text, exports, names or database contents in diagnostics.
            failed[key] = stage
            cluster._record_error(key, source, f'{stage} failed ({type(exc).__name__})')
    # Check the final state, after every shard has flushed its profiles.
    for key, snapshots in written.items():
        if key in failed:
            continue
        try:
            with cluster.cluster_store.transaction() as conn:
                eligible = vaults.unique_owners(vaults.stored_owners(conn))
                confirmed = all(eligible.get(name) == snapshot[:2]
                                and cluster.cluster_store.load_vault_record_unlocked(name) == snapshot
                                for name, snapshot in snapshots.items())
            if not confirmed:
                raise ValueError('Character save not confirmed')
        except Exception as exc:
            accepted.remove(key)
            failed[key] = 'character storage'
            cluster._record_error(key, source, f'character storage failed ({type(exc).__name__})')
    if not accepted and not failed:
        failed['cluster'] = 'no active shards'
        cluster._record_error('cluster', source, 'No active shards')
    return dict(accepted=accepted, failed=failed)


def describe(checkpoint):
    message = f"World save confirmed on {len(checkpoint['accepted'])} shard(s)."
    if checkpoint['failed']:
        details = ', '.join(f'{key} ({stage})' for key, stage in checkpoint['failed'].items())
        message += f' Save failed on {details}. Retry before restarting.'
    return message
