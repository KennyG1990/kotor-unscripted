"""Read and compare vendor listings and market metadata as one snapshot."""
import hashlib
import json


class UnreadableMarket(ValueError):
    """A partial or stale market snapshot must never replace the authoritative ledger."""


_META_KEYS = frozenset((
    'version',
    'next_listing_id',
    'next_vendor_id',
    'shelves',
    'player_vendors',
    'npc_quota',
    'payout_history',
))
_DICT_META_KEYS = ('shelves', 'player_vendors', 'npc_quota')
_INT_META_KEYS = ('version', 'next_listing_id', 'next_vendor_id')


def _unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise UnreadableMarket('Duplicate vendor field.')
    return fields


def _reject_constant(token):
    raise UnreadableMarket(f'Invalid vendor constant: {token}.')


def _decode(raw):
    try:
        return json.loads(raw, object_pairs_hook=_unique, parse_constant=_reject_constant)
    except (TypeError, ValueError, RecursionError):
        raise UnreadableMarket('Unreadable vendor record.') from None


def _text(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _check_id(key, prefix, limit):
    # Only IDs emitted by the allocator can collide. Short legacy keys
    # like L1 are distinct from L0001. The width grows after 9999.
    if not isinstance(key, str) or not key.startswith(prefix):
        return
    digits = key[1:]
    if len(digits) < 4 or not digits.isascii() or not digits.isdecimal():
        return
    if len(digits) > 4 and digits.startswith('0'):
        return
    if (len(digits), digits) >= (len(limit), limit):
        raise UnreadableMarket('Vendor sequence could reuse a saved identifier.')


def _check_allocations(state):
    listing_limit = f"{state.get('next_listing_id', 1):04d}"
    vendor_limit = f"{state.get('next_vendor_id', 1):04d}"

    def check_listing(row):
        if isinstance(row, dict):
            _check_id(row.get('listing_id'), 'L', listing_limit)

    for lid, row in state['listings'].items():
        _check_id(lid, 'L', listing_limit)
        check_listing(row)
        _check_id(row.get('vendor_id'), 'v', vendor_limit)
    for vid, stall in state.get('player_vendors', {}).items():
        _check_id(vid, 'v', vendor_limit)
        if not isinstance(stall, dict):
            continue
        _check_id(stall.get('vendor_id'), 'v', vendor_limit)
        # Terminal listings can age out while returns or sales still refer to them.
        queue = stall.get('claim_items')
        if isinstance(queue, list):
            for item in queue:
                check_listing(item)
        pending = stall.get('pending_claim')
        if isinstance(pending, dict):
            check_listing(pending.get('item'))
    for events in state.get('npc_quota', {}).values():
        if isinstance(events, list):
            for event in events:
                check_listing(event)
    for payout in state.get('payout_history', []):
        _check_id(payout.get('vendor_id'), 'v', vendor_limit)


def revision(state):
    """Validate a complete vendor ledger snapshot and return its canonical SHA-256 digest."""
    if not isinstance(state, dict):
        raise UnreadableMarket('Invalid vendor snapshot.')
    listings = state.get('listings')
    if not isinstance(listings, dict):
        raise UnreadableMarket('Missing vendor listings.')
    for lid, rec in listings.items():
        if not _text(lid) or not isinstance(rec, dict):
            raise UnreadableMarket('Invalid vendor listing.')
        # A contradictory status must not route an interrupted return to sale,
        # expiry, seller settlement or terminal cleanup. Keep raw inspection available.
        if 'pending_reclaim' in rec and rec.get('status') != 'reclaim_pending':
            raise UnreadableMarket('Conflicting market return state.')
    for key in state:
        if key != 'listings' and key not in _META_KEYS:
            raise UnreadableMarket('Unexpected vendor metadata.')
    for key in _DICT_META_KEYS:
        if key in state and not isinstance(state[key], dict):
            raise UnreadableMarket('Invalid vendor ledger.')
    if 'payout_history' in state:
        hist = state['payout_history']
        if not isinstance(hist, list) or not all(isinstance(row, dict) for row in hist):
            raise UnreadableMarket('Invalid payout history.')
    for key in _INT_META_KEYS:
        if key in state:
            val = state[key]
            if type(val) is not int or val < 1:
                raise UnreadableMarket('Invalid vendor sequence.')
    _check_allocations(state)
    try:
        payload = json.dumps(state, sort_keys=True, allow_nan=False, ensure_ascii=True)
    except (TypeError, ValueError, RecursionError):
        raise UnreadableMarket('Unserializable vendor snapshot.') from None
    return hashlib.sha256(payload.encode('ascii')).digest()


def read(conn, *, strict=True):
    """Read both vendor tables in one SQLite snapshot; return `(None, None)` when empty."""
    rows = conn.execute("""
        SELECT 0 AS kind, listing_id AS key, state_json FROM vendor_listings
        UNION ALL
        SELECT 1, key, value_json FROM vendor_meta
        ORDER BY kind, key
    """)
    out = {'listings': {}}
    found = False
    for kind, key, raw in rows:
        found = True
        if kind == 0:
            if strict:
                rec = _decode(raw)
                if not isinstance(rec, dict):
                    raise UnreadableMarket('Unreadable vendor listing.')
                out['listings'][key] = rec
            else:
                try:
                    rec = json.loads(raw)
                except ValueError:
                    rec = None
                if isinstance(rec, dict):
                    out['listings'][key] = rec
        else:
            if strict and key not in _META_KEYS:
                raise UnreadableMarket('Conflicting vendor listing storage.')
            if strict:
                out[key] = _decode(raw)
            else:
                if key == 'listings':
                    continue
                try:
                    out[key] = json.loads(raw)
                except ValueError:
                    pass
    if not found:
        return None, None
    if strict:
        return out, revision(out)
    return out, None


def check_write(conn, state, expected):
    """Ensure saved market state matches `expected` and sequences never regress."""
    old, actual = read(conn, strict=True)
    if actual != expected and not (expected is None and old is None):
        raise UnreadableMarket('Vendor ledger changed. Reload before saving.')
    digest = revision(state)
    if old is not None:
        for key in ('next_listing_id', 'next_vendor_id'):
            if state.get(key, 1) < old.get(key, 1):
                raise UnreadableMarket('Vendor sequence regressed.')
    return digest
