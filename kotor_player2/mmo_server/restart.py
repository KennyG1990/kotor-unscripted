"""Prepare a rolling restart without leaving guests armed after a refused attempt."""
import json
from uuid import uuid4


def _confirmed(daemon, attempt, pending, *args):
    op = 'stage_restart' if pending else 'cancel_restart'
    reply = daemon._sandbox_op(op, attempt, *args)
    # The command transport may return {"ok": True} for an empty reply.
    return (reply.get('ok') is True and reply.get('attempt') == attempt
            and reply.get('restartPending') is pending)


def _cancel(contacted, attempt):
    unknown = []
    for zone, shard in contacted:
        try:
            if _confirmed(shard['daemon'], attempt, False):
                shard.pop('pending_cancel', None)
                continue
        except Exception:
            pass
        # A new attempt cannot supersede the engine's existing warning.
        shard['pending_cancel'] = attempt
        unknown.append(zone)
    return unknown


def prepare(shards, reason, deadline, clock, *, attempt=None):
    """Return None only at the dispatch boundary. No shutdown on incomplete staging."""
    attempt = attempt or uuid4().hex
    contacted = []
    failure = 'Restart preparation failed.'
    accepted = False
    try:
        for zone, shard in list(shards.items()):
            if clock.monotonic() >= deadline:
                failure = 'Restart expired.'
                break
            daemon = shard['daemon']
            # A timeout can mean the warning was sent but its reply was lost.
            contacted.append((zone, shard))
            if not _confirmed(daemon, attempt, True, reason):
                break
        else:
            failure = 'Restart expired.'
            if contacted and clock.monotonic() + 0.75 < deadline:
                clock.sleep(0.75)
                if clock.monotonic() < deadline:
                    accepted = True
                    return None
    except Exception:
        failure = 'Restart preparation failed.'
    finally:
        if not accepted:
            unknown = _cancel(contacted, attempt)
    message = failure + ' Server left running.'
    if unknown:
        message += ' Cancellation unconfirmed on ' + ', '.join(unknown) + '. Check status before retrying.'
    return dict(error=message, unconfirmed=unknown)


def _shutdown_requested(host):
    if host is None:
        return False
    try:
        reply = host.cmd('dedicated shutdown')
        lines = reply['output']
        if not isinstance(lines, list) or len(lines) != 1:
            return False
        body = json.loads(lines[0])
        return (reply.get('ok') is True and body.get('ok') is True
                and body.get('shuttingDown') is True)
    except Exception:
        # A lost response is ambiguous. Never assume a command succeeded.
        return False


def _exited(proc, *, wait):
    try:
        # The dedicated host can wait for an existing save, then a final
        # save, for up to 30 seconds each. Never force exit during this wait.
        return proc.wait(timeout=65) if wait else proc.poll()
    except Exception:
        return None


def retire(cluster, zone, shard):
    """Release handles only after an observed exit, never a pending shutdown."""
    with cluster._boot_lock:
        if cluster.shards.get(zone) is not shard:
            return False
        del cluster.shards[zone]
        cluster._shard_tick_state.pop(zone, None)
        cluster._shard_cached_npcs.pop(zone, None)
    # Only release handles. Never re-enter the general process termination path.
    cluster._close_shard(dict(shard, proc=None), shutdown_sent=True)
    return True


def _state(shard):
    try:
        return shard['host'].state('dedicated status')['state']
    except Exception:
        return None


def unresolved(shards):
    """On operator retry, reconcile a lost reply before staging another warning."""
    blocked = False
    for zone, shard in list(shards.items()):
        attempt = shard.get('pending_cancel')
        if shard.get('restart_uncertain'):
            attempt = shard.get('unknown_attempt')
            if not attempt or _state(shard) != 'running':
                blocked = True
                continue
        if attempt:
            if _cancel([(zone, shard)], attempt):
                blocked = True
                continue
            shard.pop('restart_uncertain', None)
            shard.pop('unknown_attempt', None)
    return blocked


def _stop_area(cluster, zone, shard, attempt):
    proc = shard.get('proc')
    if proc is None and cluster.shard_spawner is None:
        return False, False  # Cannot witness native exit. Do not send shutdown.
    requested = _shutdown_requested(shard.get('host'))
    if proc is None:  # Test adapters have no separate native process.
        return requested and retire(cluster, zone, shard), requested
    code = _exited(proc, wait=requested)
    if code is None:
        # An unacknowledged command may have reached the engine. Only a
        # fresh running state permits normal use after a refusal.
        state = 'shutting_down' if requested else _state(shard)
        if state != 'running':
            shard['restart_uncertain'] = True
            if state not in ('shutting_down', 'done'):
                shard['unknown_attempt'] = attempt
        return False, requested
    closed = retire(cluster, zone, shard)
    return closed, requested and code == 0


def dispatch(cluster, reason, deadline, clock):
    """Keep the gateway until every secondary has acknowledged and exited."""
    attempt = uuid4().hex
    areas = sorted(cluster.shards.items(), key=lambda pair: pair[0] == cluster.gateway_zone)
    if not areas or areas[-1][0] != cluster.gateway_zone:
        return dict(error='Restart blocked. No active gateway.', unconfirmed=[])
    refusal = prepare(cluster.shards, reason, deadline, clock, attempt=attempt)
    if refusal:
        return refusal
    stopped = []
    for i, (zone, shard) in enumerate(areas):
        remaining = areas[i:]
        expired = clock.monotonic() >= deadline
        if expired or cluster._closing or cluster.shards.get(zone) is not shard:
            failure = 'Restart expired.' if expired else 'Server state changed during restart.'
        else:
            retired, accepted = _stop_area(cluster, zone, shard, attempt)
            if retired:
                stopped.append(zone)
            if clock.monotonic() >= deadline:
                failure = 'Restart expired during shutdown.'
            elif retired and accepted:
                continue
            else:
                failure = f'Shutdown not confirmed on {zone}.'
            if retired or shard.get('restart_uncertain'):
                # Never cancel a shutdown that may already be in progress.
                remaining = areas[i+1:]
        unknown = _cancel(remaining, attempt)
        if shard.get('unknown_attempt') == attempt:
            unknown.insert(0, zone)
        if cluster.gateway_zone in stopped:
            message = failure + ' Gateway stopped. Start the server manually.'
        else:
            message = failure + (' Some areas stopped.' if stopped else '')
        if unknown:
            message += ' Cancellation unconfirmed on ' + ', '.join(unknown) + '.'
        return dict(error=message + ' Check status before retrying.', unconfirmed=unknown,
                    stopped=stopped, blocked_area=zone)
    return None
