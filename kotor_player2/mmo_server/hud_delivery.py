"""Send per-player HUD updates and cache only acknowledged messages."""
import base64
import hashlib
import json


def _encode(value):
    raw = json.dumps(value, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
    return base64.b64encode(raw).decode('ascii')


def pending(cache, cid, payload, now):
    raw = json.dumps(payload, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
    digest = hashlib.sha1(raw).hexdigest()
    previous = cache.get(cid)
    if previous and previous[0] == digest and now - previous[1] < 1.5:
        return None
    return cid, base64.b64encode(raw).decode('ascii'), digest


def _batches(items):
    chunk = []
    encoded = None
    for item in items:
        candidate = chunk + [item]
        packet = _encode([[str(cid), data] for cid, data, _ in candidate])
        if chunk and (len(candidate) > 32 or len(packet) > 42000):
            yield chunk, encoded if len(encoded) <= 42000 else None
            candidate = [item]
            packet = _encode([[str(item[0]), item[1]]])
        chunk, encoded = candidate, packet
    if chunk:
        yield chunk, encoded if len(encoded) <= 42000 else None


def _singles(daemon, items, now):
    for cid, data, digest in items:
        try:
            reply = daemon._sandbox_op('mmo_hud_to', cid, data, require_receipt=True)
        except RuntimeError:
            continue
        if reply.get('ok') is True:
            daemon._last_hud_sent[cid] = digest, now


def send(daemon, items, now):
    if not items:
        return
    # A receiver can apply a new objective even if its acknowledgement is
    # lost. Invalidate old digests before sending, including A -> B -> A.
    for cid, _, _ in items:
        daemon._last_hud_sent.pop(cid, None)
    supported = getattr(daemon, '_supports_hud_batch', None)
    if supported is False or (len(items) == 1 and supported is None):
        _singles(daemon, items, now)
        return
    for chunk, packet in _batches(items):
        if supported is False or packet is None:
            _singles(daemon, chunk, now)
            continue
        try:
            reply = daemon._sandbox_op('mmo_hud_batch', packet, require_receipt=True)
        except RuntimeError as error:
            if any(s in str(error).lower() for s in ('unknown', 'usage:', 'unsupported')):
                supported = daemon._supports_hud_batch = False
                _singles(daemon, chunk, now)
            continue
        if 'sent' not in reply and reply.get('ok') is True:
            # Older hosts may answer an unknown operation with a bare acknowledgement.
            supported = daemon._supports_hud_batch = False
            _singles(daemon, chunk, now)
            continue
        # Only counts are returned. A partial acknowledgement cannot identify
        # which players to suppress on the next tick.
        sent, skipped = reply.get('sent'), reply.get('skipped', 0)
        if (reply.get('ok') is True and type(sent) is int and sent == len(chunk)
                and type(skipped) is int and skipped == 0):
            supported = daemon._supports_hud_batch = True
            for cid, _, digest in chunk:
                daemon._last_hud_sent[cid] = digest, now
