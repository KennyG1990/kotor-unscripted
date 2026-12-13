"""Reserve physical bank items before moving them across the host boundary."""
import base64
from copy import deepcopy
from dataclasses import dataclass
import json
import re
from uuid import uuid4

from . import admission, bank_credits, vaults


@dataclass
class _Bag:
    daemon: object
    row: dict
    name: str
    connection: str
    template: str
    craft: str
    spec: dict

    def command(self, op, *args):
        if bank_credits._connection(self.daemon, self.row, self.name) != self.connection:
            raise ValueError('Bank participant changed')
        tail = ('bank',) if op == 'inventory' else ('bank', self.connection)
        if op == 'take_item' and self.craft:
            tail += (self.recipe(),)
        result = self.daemon._sandbox_op(op, str(self.row['id']), *args, *tail, require_receipt=True)
        if result.get('ok') is not True or result.get('guest') != self.connection:
            raise ValueError('Unconfirmed bank recipient')
        return result

    def count(self):
        view = self.command('inventory')
        if view.get('bankItems') is not True or view.get('clientId') != self.row['id']:
            raise ValueError('Host does not support safe bank transfers')
        items = view['items']
        if not isinstance(items, list):
            raise ValueError('Inventory unavailable')
        total = 0
        for item in items:
            if (item.get('craftId') or '') != self.craft:
                continue
            if item['resref'].lower() != self.template:
                if self.craft:
                    raise ValueError('Conflicting forged identity')
                continue
            if self.craft:
                if (item['durability'] != self.spec['durability']
                        or (item['craftFlags'] & 7) != (self.spec.get('flags', 0) & 7)
                        or item.get('makerMark', '') != self.spec.get('maker_mark', '')
                        or len(item.get('customProps', item.get('props', []))) != len(self.spec.get('props', []))):
                    raise ValueError('Forged details changed')
            size = item['stack']
            if type(size) is not int or size < 1:
                raise ValueError('Invalid stack')
            total += size
        return total

    def take(self, qty):
        result = self.command('take_item', self.template, qty, self.craft or '-')
        removed = result['removed']
        if (result['resref'] != self.template or result.get('craftId', '') != self.craft
                or type(removed) is not int or not 0 <= removed <= qty):
            raise ValueError('Unconfirmed removal')
        return -removed

    def recipe(self):
        payload = json.dumps(self.spec, separators=(',', ':'), allow_nan=False).encode()
        return base64.b64encode(payload).decode('ascii')

    def give(self, qty):
        if self.craft:
            result = self.command('forge_item', self.recipe())
            if result['craftId'] != self.craft or result['resref'] != self.template:
                raise ValueError('Unconfirmed forged item')
            if result.get('noSpace') is True:
                return 0
            if result['durability'] != self.spec['durability']:
                raise ValueError('Forged durability mismatch')
            return 1
        result = self.command('grant', 0, 0, ','.join([self.template] * qty))
        added, skipped = result['items'], result['skipped']
        if added + skipped != [self.template] * qty:
            raise ValueError('Incomplete grant receipt')
        return len(added)

    def move(self, before, delta):
        actual = self.give(delta) if delta > 0 else self.take(-delta)
        if self.count() != before + actual:
            raise ValueError('Inventory disagrees with receipt')
        if actual == delta:
            return True
        if actual:
            # Only reverse a proven partial movement. Never repeat either command.
            inverse = self.take(actual) if actual > 0 else self.give(-actual)
            if inverse != -actual or self.count() != before:
                raise ValueError('Unconfirmed partial reversal')
        return False


def _persist(daemon, name, snapshot):
    daemon._dirty_players.add(name)
    if snapshot:
        vaults.persist(daemon, snapshot, check_revision=True)
    else:
        daemon._save_players(names=[name])


def _prepare(daemon, row, name, item):
    template = item['resref'].lower()
    if not re.fullmatch(r'[a-z0-9_]{1,16}', template):
        raise ValueError('Invalid inventory template')
    meta = item.get('metadata') or {}
    craft = meta.get('craft_id', '')
    spec = meta.get('forge_spec', {})
    if meta and (meta.get('craft_kind') != 'forged' or item['count'] != 1
                 or not craft or any(c.isspace() for c in craft)
                 or spec.get('craft_id') != craft or spec['resref'].lower() != template):
        raise ValueError('Invalid forged item')
    if craft and ('durability' not in spec or not re.fullmatch(r'[a-zA-Z0-9_-]{1,24}', craft)):
        raise ValueError('Incomplete forged identity')
    row = deepcopy(row)
    return _Bag(daemon, row, name, bank_credits._connection(daemon, row, name), template, craft, spec)


def transfer(daemon, row, name, player, item, *, index=None):
    """An unresolved withdrawal stays out of circulation. Keep its full description on disk."""
    if 'bank_pending' in player:
        return bank_credits._review(daemon)
    withdraw = index is not None
    original = player['bank_items']
    qty = item['count']
    delta = qty if withdraw else -qty
    capture = daemon.config.authoritative_vault
    try:
        bag = _prepare(daemon, row, name, item)
        if any(c.isspace() for c in bag.connection):
            raise ValueError('Unsupported guest name')
        before = bag.count()
        if before + delta < 0 or (bag.craft and before != int(not withdraw)):
            raise ValueError('Unexpected bag quantity')
        snapshot = None
        if capture:
            snapshot = bank_credits._capture(daemon, bag.row, name, bag.connection, player.get('owner_token'))
            _, owner, payload = snapshot[name]
    except Exception:
        return False, f'{name}: bank item or participant unavailable.'

    reserved = deepcopy(original)
    if withdraw:
        remaining = int(reserved[index].get('count') or 1) - qty
        if remaining:
            reserved[index]['count'] = remaining
        else:
            reserved.pop(index)
    ticket = dict(id=uuid4().hex, item=deepcopy(item), delta=delta, bag=before, index=index)
    player.update(bank_pending=ticket, bank_items=reserved)
    try:
        _persist(daemon, name, snapshot)
    except Exception:
        player.pop('bank_pending', None)
        player['bank_items'] = original
        return bank_credits._review(daemon)

    try:
        applied = bag.move(before, delta)
        if applied and bag.craft and not withdraw:
            manager = getattr(daemon, 'craft_mgr', None)
            if manager is not None:
                manager.clear_item_attunement(bag.craft, reason='vaulted')
        if capture:
            snapshot = bank_credits._capture(daemon, bag.row, name, bag.connection, owner)
            if applied and snapshot[name][2] == payload:
                raise ValueError('Inventory snapshot did not advance')
        if (player.get('bank_pending') != ticket
                or bank_credits._connection(daemon, bag.row, name) != bag.connection):
            raise ValueError('Reservation changed')
        if not applied:
            player['bank_items'] = original
        elif not withdraw:
            settled = deepcopy(reserved)
            existing = next((entry for entry in settled if not entry.get('metadata')
                             and entry['resref'].lower() == bag.template), None)
            if existing and not bag.craft:
                existing['count'] = int(existing.get('count') or 1) + qty
            else:
                settled.append(item)
            player['bank_items'] = settled
        del player['bank_pending']
        if capture:
            player['bank_snapshot'] = bank_credits._digest(snapshot[name][2])
        _persist(daemon, name, snapshot)
    except Exception:
        player.update(bank_pending=ticket, bank_items=reserved)
        if capture:
            player['bank_snapshot'] = bank_credits._digest(payload)
        daemon._held_profiles.add(admission.folded(name))
        daemon._dirty_players.add(name)
        return bank_credits._review(daemon)

    if not applied:
        status = 'kept safely in your Vault' if withdraw else 'backpack quantity unchanged'
        return False, f'{name}: item transfer rolled back, {status}.'
    verb = 'withdrew' if withdraw else 'vaulted'
    suffix = f' ({bag.craft})' if bag.craft else ''
    return True, f"[BANK] {name} {verb} {qty}x {item.get('name') or bag.template}{suffix}."
