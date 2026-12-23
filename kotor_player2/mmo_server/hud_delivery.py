"""Send per-player HUD updates and cache only acknowledged messages."""
from collections import Counter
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


def _legacy_routes(items, roster):
    """Old hosts prefer connection names to IDs. Include waiting and held clients."""
    slots = Counter(row.get('id') for row in roster)
    counts = Counter((row.get('name') or '').strip().casefold() for row in roster)
    names = {row.get('id'): row.get('name') or '' for row in roster}
    routes = {}
    for cid, _, _ in items:
        if slots[cid] > 1:
            continue
        name = names.get(cid)
        if not counts[str(cid)] or (counts[str(cid)] == 1 and name == str(cid)):
            routes[cid] = str(cid)
            continue
        # A numeric alias can fall through to a different ID on disconnect.
        # A whitespace-delimited alias cannot survive single-command fallback.
        if (name and not name.isdecimal() and not any(c.isspace() for c in name)
                and counts[name.casefold()] == 1 and len(name.encode('utf-8')) <= 64):
            routes[cid] = name
    return routes


def _batches(items, routes=None):
    routes = routes or {}
    chunk = []
    encoded = None
    for item in items:
        candidate = chunk + [item]
        packet = _encode([[routes.get(cid, str(cid)), data] for cid, data, _ in candidate])
        if chunk and (len(candidate) > 32 or len(packet) > 42000):
            yield chunk, encoded if len(encoded) <= 42000 else None
            candidate = [item]
            packet = _encode([[routes.get(item[0], str(item[0])), item[1]]])
        chunk, encoded = candidate, packet
    if chunk:
        yield chunk, encoded if len(encoded) <= 42000 else None


def _singles(daemon, items, now, routes, by_id):
    verb = 'mmo_hud_to_id' if by_id else 'mmo_hud_to'
    for cid, data, digest in items:
        try:
            reply = daemon._sandbox_op(verb, routes.get(cid, cid), data, require_receipt=True)
        except RuntimeError:
            continue
        if by_id and (type(reply.get('clientId')) is not int or reply['clientId'] != cid):
            continue
        if reply.get('ok') is True:
            daemon._last_hud_sent[cid] = digest, now


def send(daemon, items, now, *, roster=()):
    if not items:
        return
    # A receiver can apply a new objective even if its acknowledgement is
    # lost. Invalidate old digests before sending, including A -> B -> A.
    for cid, _, _ in items:
        daemon._last_hud_sent.pop(cid, None)
    by_id = getattr(daemon, '_hud_client_ids', False) is True
    routes = {} if by_id else _legacy_routes(items, roster)
    if not by_id:
        items = [item for item in items if item[0] in routes]
    verb = 'mmo_hud_batch_ids' if by_id else 'mmo_hud_batch'
    supported = getattr(daemon, '_supports_hud_batch', None)
    if supported is False or (len(items) == 1 and supported is None):
        _singles(daemon, items, now, routes, by_id)
        return
    for chunk, packet in _batches(items, routes):
        if supported is False or packet is None:
            _singles(daemon, chunk, now, routes, by_id)
            continue
        try:
            reply = daemon._sandbox_op(verb, packet, require_receipt=True)
        except RuntimeError as error:
            if any(s in str(error).lower() for s in ('unknown', 'usage:', 'unsupported')):
                supported = daemon._supports_hud_batch = False
                _singles(daemon, chunk, now, routes, by_id)
            continue
        if 'sent' not in reply and reply.get('ok') is True:
            # Older hosts may answer an unknown operation with a bare acknowledgement.
            supported = daemon._supports_hud_batch = False
            _singles(daemon, chunk, now, routes, by_id)
            continue
        # Only counts are returned. A partial acknowledgement cannot identify
        # which players to suppress on the next tick.
        sent, skipped = reply.get('sent'), reply.get('skipped', None if by_id else 0)
        if (reply.get('ok') is True and type(sent) is int and sent == len(chunk)
                and type(skipped) is int and skipped == 0):
            supported = daemon._supports_hud_batch = True
            for cid, _, digest in chunk:
                daemon._last_hud_sent[cid] = digest, now
