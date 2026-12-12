"""Prepare a rolling restart without leaving guests armed after a refused attempt."""
from uuid import uuid4


def _confirmed(daemon, attempt, pending, *args):
    op = 'stage_restart' if pending else 'cancel_restart'
    reply = daemon._sandbox_op(op, attempt, *args)
    # The command transport may return {"ok": True} for an empty reply.
    return (reply.get('ok') is True and reply.get('attempt') == attempt
            and reply.get('restartPending') is pending)


def _cancel(contacted, attempt):
    unknown = []
    for zone, daemon in contacted:
        try:
            if _confirmed(daemon, attempt, False):
                continue
        except Exception:
            pass
        unknown.append(zone)
    return unknown


def prepare(shards, reason, deadline, clock):
    """Return None only at the dispatch boundary. No shutdown on incomplete staging."""
    attempt = uuid4().hex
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
            contacted.append((zone, daemon))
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
