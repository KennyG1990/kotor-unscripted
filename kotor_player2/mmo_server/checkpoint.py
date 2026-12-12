"""Operator checkpoints. The engine acknowledges a request before writing the world."""
import json
import time


def _active(host):
    clients = host.state('netstatus')['clients']
    if not isinstance(clients, list):
        raise ValueError('Invalid roster')
    roster = {}
    for client in clients:
        guest = client.get('guest') or {}
        name = guest.get('name')
        if not name or name in roster or client.get('id') is None:
            raise ValueError('Unstable roster')
        roster[name] = client['id']
    return roster


def _capture(daemon, roster):
    snapshots = {}
    for name in roster:
        if daemon._recently_evicted.get(name, 0) > time.monotonic():
            raise ValueError('Transfer in progress')
        result = daemon._sandbox_op('vault_export', name)
        rows = result.get('players') or ()
        if result.get('ok') is not True or len(rows) != 1 or rows[0].get('name') != name:
            raise ValueError('Missing or ambiguous export')
        token, payload = str(rows[0]['token']), rows[0]['b64']
        if not token.isdecimal() or not 0 < int(token) < 2**64 or not isinstance(payload, str) or not payload.strip():
            raise ValueError('Incomplete export')
        snapshots[name] = token, payload
    return snapshots


def _scan_shards(shards):
    rosters, conflicts, owners = {}, set(), {}
    for key, shard in shards:
        try:
            roster = _active(shard['host'])
        except Exception:
            continue  # The caller reports this shard as unconfirmed.
        rosters[key] = roster
        for name in roster:
            previous = owners.setdefault(name.casefold(), key)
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
            if cluster.config.authoritative_vault:
                if key not in rosters or key in conflicts:
                    raise ValueError('Unconfirmed or conflicting roster')
                roster = rosters[key]
                stage = 'conflicting profile'
                # A shard may retain a dirty profile after the traveller has moved on.
                # Never let that stale row overwrite another shard's active character.
                candidates = daemon._dirty_players | daemon._active_guest_names
                if any(owners.get(name.casefold(), key) != key for name in candidates):
                    raise ValueError('Profile is active elsewhere')
                stage = 'character export'
                snapshots = _capture(daemon, roster)
                if _active(host) != roster:
                    raise ValueError('Roster changed')
                stage = 'character storage'
                for name, (token, payload) in snapshots.items():
                    player = daemon._ensure_player(name, mark_dirty=True)
                    player.update(owner_token=token, vault_b64=payload)
                if snapshots:
                    daemon._save_players(names=list(snapshots), write_vaults=True)
                    written[key] = snapshots
            stage = 'profile storage'
            daemon._save_players()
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
            if any(cluster.cluster_store.load_player_vault(name) != snapshot for name, snapshot in snapshots.items()):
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
