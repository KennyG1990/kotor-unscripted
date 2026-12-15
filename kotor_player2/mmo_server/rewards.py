"""Single-attempt online quest and combat grants. Never retry an uncertain response."""
from dataclasses import dataclass

from .. import factions
from ..vendor_purchase import MAX_GUEST_CREDITS
from . import admission
from .item_receipt import recipient

MAX_XP = 2**31 - 1


@dataclass(frozen=True)
class Reward:
    xp: int = 0
    credits: int = 0
    confirmed: bool = True
    capped: bool = False

    @property
    def summary(self):
        if not self.confirmed:
            return 'XP and credit delivery unconfirmed'
        suffix = ' (limit reached)' if self.capped else ''
        return f'+{self.xp} XP, +{self.credits} cr{suffix}'


def _failed(daemon, reason):
    daemon.last_give_error = reason
    report = getattr(daemon, 'report_reward_error', None)
    if report is not None:
        report(reason)
    return Reward(confirmed=False)


def _balance(value, limit):
    return type(value) is int and 0 <= value <= limit


def claimant(daemon, entry, requested):
    """Bind a delayed claim to a live session. Keep the actual character spelling."""
    if admission.held(daemon, requested) or admission.service_blocked(daemon, requested):
        return None
    try:
        guest = entry['guest']
        name = guest['name']
        if admission.held(daemon, name) or admission.service_blocked(daemon, name):
            return None
        if guest.get('id') and name and name.casefold() == requested.casefold():
            match = recipient(daemon.host, str(entry['id']), name, session=entry)
            if match and match[0]:
                return name
    except Exception:
        pass
    return None


def grant(daemon, entry, xp, credits, *, expected=None, pending=None):
    """Account only for observed changes from fresh pre-grant balances."""
    guest = entry.get('guest') or {}
    name = guest.get('name') or entry.get('name')
    if not name or (expected is not None and name != expected):
        return _failed(daemon, 'Reward recipient mismatch')
    if admission.held(daemon, name) or admission.service_blocked(daemon, name):
        return _failed(daemon, 'Character paused or in gateway transit')
    if pending is None:
        player = daemon._ensure_player(name, mark_dirty=True)
    elif expected is not None and pending.get('name') == name:
        player = pending
    else:
        return _failed(daemon, 'Reward profile mismatch')
    bonuses = factions.passive_bonuses_for_player(player)
    want_xp = round(max(0, xp) * daemon.config.xp_multiplier * bonuses['xp_mult'])
    want_cr = round(max(0, credits) * getattr(daemon.config, 'credit_multiplier', 1.0) * bonuses['credit_mult'])
    if not (want_xp or want_cr):
        return Reward()

    cid = entry.get('id')
    target = str(cid) if cid is not None else name
    if not target or any(c.isspace() for c in target):
        return _failed(daemon, 'Invalid reward target')
    try:
        connection, current = recipient(daemon.host, target, name, session=entry)
        before_xp, before_cr = current['xp'], current['credits']
    except Exception:
        return _failed(daemon, 'Reward recipient or balance unavailable')
    if (not connection or not guest.get('id') or current.get('id') != guest['id']
            or not _balance(before_xp, MAX_XP) or not _balance(before_cr, MAX_GUEST_CREDITS)):
        return _failed(daemon, 'Reward session or balance changed')

    # Live Creature::giveXP adds signed ints. Enforce room before sending.
    add_xp = min(want_xp, MAX_XP - before_xp)
    add_cr = min(want_cr, MAX_GUEST_CREDITS - before_cr)
    capped = (add_xp, add_cr) != (want_xp, want_cr)
    if not (add_xp or add_cr):
        return Reward(capped=capped)
    # Older profiles can omit one counter. Validate before the irreversible send.
    earned_xp = player.get('xp_granted', 0)
    earned_cr = player.get('credits_granted', 0)
    if any(type(total) is not int or total < 0 for total in (earned_xp, earned_cr)):
        return _failed(daemon, 'Invalid reward history')
    try:
        result = daemon._sandbox_op('grant', target, add_xp, add_cr, '-', require_receipt=True)
    except Exception:
        return _failed(daemon, 'Reward delivery unconfirmed')
    if (not isinstance(result, dict) or result.get('ok') is not True or result.get('guest') != connection
            or result.get('items') != [] or result.get('skipped') != []
            or not _balance(result.get('xp'), MAX_XP) or result['xp'] != before_xp + add_xp
            or not _balance(result.get('credits'), MAX_GUEST_CREDITS) or result['credits'] != before_cr + add_cr):
        return _failed(daemon, 'Reward receipt mismatch')
    player['xp_granted'] = earned_xp + add_xp
    player['credits_granted'] = earned_cr + add_cr
    player['server_credits'] = result['credits']
    return Reward(add_xp, add_cr, capped=capped)
