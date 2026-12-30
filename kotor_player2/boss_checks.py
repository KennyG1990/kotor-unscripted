"""GEARCHECK-1 (#270): boss checks keyed on crafted stats.

Decisions (2026-12-11), recorded in docs/specs/gearcheck-1-boss-gear-checks-keyed-on-crafted-stats.md:

1. A failed check kills. It is always telegraphed about 3 s ahead.
2. Only crafted gear passes. The engine's `aoe_resolve check:<kind>` counts a crafted ward (one of the two
   active crafted kinds) or a non-item source such as a Force power; a retail, vendor or dropped item never passes.
3. Players learn what a fight needs from the world's voice, never a command.
4. Each tier's wards drop from the tier below.
5. The Player2 companion follows the same rules: it is a guest, so a check reads it like any player.

A check is one `aoe_resolve` over the fight area with `check:<immunity>` (plus `damage` when protected players
should feel it). This module reads the answer and kills the unprotected through the `kill` op.

A Void check reads Force resistance instead of an immunity: `check:force_resistance:<dc>` passes players whose
Force resistance from crafted gear or a non-item source reaches the DC.

An Element check reads resistance to one damage type: `check:resist:<type>:<n>` passes players whose resistance
to that type from crafted gear or a non-item source reaches n. The Lightning check (electrical) and the Flame check
(fire) are built.

Resolve checks come in a later slice. World bosses run theirs through `world_director/boss_gear_checks.py`.
"""
from __future__ import annotations

from dataclasses import dataclass

TELEGRAPH_MS = 3000  # decision 1: about three seconds of warning


@dataclass(frozen=True)
class CheckKind:
    key: str        # the check's name in boss tables
    immunity: str   # the engine's gearCheckImmunities word
    ward: str       # the crafting essence that answers it
    ward_name: str  # how players hear the ward named
    threat: str     # how the world names the threat, in plain words
    dc: int = 0     # a threshold check (Void: Force resistance; Element: resistance) passes at this value or more;
                    # 0 for an immunity
    prop: str = ''  # for a threshold check, the ward's property kind when it differs from `immunity`


CHECK_KINDS: dict[str, CheckKind] = {
    'mind': CheckKind('mind', 'mind', 'mind_ward', 'a mind ward', 'a will that breaks minds'),
    'toxin': CheckKind('toxin', 'poison', 'antitoxin_filter', 'an antitoxin filter', 'venom'),
    'terror': CheckKind('terror', 'fear', 'steadfast_core', 'a steadfast core', 'terror'),
    'stasis': CheckKind('stasis', 'paralysis', 'stasis_dampener', 'a stasis dampener', 'a stasis field'),
    'precision': CheckKind('precision', 'crit', 'crit_plating', 'crit plating', 'an execution strike'),
    'void': CheckKind('void', 'force_resistance', 'void_weave', 'a void-warded weave', 'a hunger for the Force',
                      dc=22),
    # Element checks: resistance 10 to one damage type (the forge's damage_resistance tops out at 10).
    'lightning': CheckKind('lightning', 'resist:electrical', 'insulated_weave', 'an insulated weave',
                           'a lightning storm', dc=10, prop='damage_resistance'),
    'flame': CheckKind('flame', 'resist:fire', 'heat_sink_weave', 'a heat-sink weave', 'searing plasma', dc=10,
                       prop='damage_resistance'),
}

# Which checks each boss runs (the ladder is data, not code). Tier III: the krayt, Darth Traya (Trayus).
BOSS_CHECKS: dict[str, dict] = {
    'krayt': dict(tier=3, checks=('terror', 'toxin')),
    'traya': dict(tier=3, checks=('mind',)),
    'nihilus': dict(tier=3, checks=('void',)),
    'sion': dict(tier=3, checks=('void',)),
    'malak': dict(tier=2, checks=('stasis', 'flame')),
    'zakkeg': dict(tier=2, checks=('precision', 'stasis')),   # world boss: the Elder Dxun Zakkeg (401dxn, level 38)
    'storm_sovereign': dict(tier=2, checks=('lightning', 'flame')),   # world boss: Malachor (901mal, level 42)
}

# Decision 4: a ward drops from the bosses one tier below the first boss that checks it. World bosses at level 30
# and up are tier II, below the krayt (tier III), so they drop its wards. GEARCHECK-2 (#271) reshapes this ladder
# into 10-level bands once its open picks are settled.
WARD_DROP_MIN_BOSS_LEVEL: dict[str, int] = {
    'antitoxin_filter': 30,
    'steadfast_core': 30,
    'mind_ward': 30,        # Darth Traya (tier III) checks minds
    'void_weave': 30,       # Darth Nihilus (tier III) checks the Force
    # Tier II wards drop from tier I bosses (world bosses below level 30). Bosses under 10 are left out until
    # GEARCHECK-2 (#271) settles what the first band checks.
    'stasis_dampener': 10,  # Star Forge Malak (tier II) checks stasis
    'crit_plating': 10,     # the Elder Dxun Zakkeg (tier II world boss) checks precision
    'insulated_weave': 10,  # the Shattered Storm Sovereign (tier II world boss) checks lightning
    'heat_sink_weave': 10,  # Star Forge Malak (tier II) checks flame
}
WARD_DROP_CHANCE = 0.35


def enabled(daemon) -> bool:
    """The server's switch (`boss_gear_checks`, on by default); off restores each boss's old saves."""
    return bool(getattr(getattr(daemon, 'config', None), 'boss_gear_checks', True))


def check_kind(key: str) -> CheckKind:
    kind = CHECK_KINDS.get(str(key or '').strip().lower())
    if kind is None:
        raise KeyError(f'unknown boss check {key!r}')
    return kind


def check_effect(key: str, *, damage_protected: bool = False) -> str:
    """The `aoe_resolve` effect for a check: `check:<immunity>` (or `check:<stat>:<dc>` for a threshold check), with
    `damage+` when protected players take a hit."""
    kind = check_kind(key)
    word = f'{kind.immunity}:{kind.dc}' if kind.dc else kind.immunity
    return f'damage+check:{word}' if damage_protected else f'check:{word}'


def wards_dropped_by(boss_level: int) -> tuple[str, ...]:
    """The ward essences a world boss of this level can drop (decision 4)."""
    return tuple(w for w, lvl in WARD_DROP_MIN_BOSS_LEVEL.items() if int(boss_level or 0) >= lvl)


def settle(sandbox_op, key: str, res: dict | None, gid_by_name: dict) -> dict:
    """After a check's `aoe_resolve`: kill every unprotected player (decision 1) and report who was what.

    `sandbox_op` is the daemon's op call (raises RuntimeError on refusal); `gid_by_name` maps player names to guest
    object ids. `uncrafted` names players whose only immunity came from an uncrafted item (decision 2).
    """
    res = res or {}
    protected = [str(n) for n in (res.get('protected') or ())]
    unprotected = [str(n) for n in (res.get('unprotected') or ())]
    uncrafted = [str(n) for n in (res.get('uncrafted') or ())]
    killed = []
    for name in unprotected:
        gid = gid_by_name.get(name)
        if not gid:
            continue
        try:
            out = sandbox_op('kill', int(gid)) or {}
        except RuntimeError:
            continue
        if out.get('dead', True):
            killed.append(name)
    return dict(kind=check_kind(key).key, protected=protected, unprotected=unprotected, uncrafted=uncrafted,
                killed=killed)


def names(items) -> str:
    """'Ann', 'Ann and Bo', 'Ann, Bo and Cy'."""
    items = [str(x) for x in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + ' and ' + items[-1]


def gid_by_name(clients) -> dict:
    """Player name -> guest object id, from netstatus clients."""
    out = {}
    for c in clients or ():
        g = c.get('guest') or {}
        name = str(g.get('name') or c.get('name') or '').strip()
        try:
            gid = int(g.get('id') or 0)
        except (TypeError, ValueError):
            gid = 0
        if name:
            out[name] = gid
    return out


def outcome_line(label: str, result: dict, killed_phrase: str = '') -> str:
    """What players hear when a check lands, in plain words (decision 3)."""
    seen = []
    if result['killed']:
        seen.append(f"{killed_phrase or f'The {label.lower()} kills'} {names(result['killed'])}.")
    if result['protected']:
        seen.append(f"{names(result['protected'])} {'holds' if len(result['protected']) == 1 else 'hold'} firm.")
    if result['uncrafted']:
        seen.append(f"Store-bought protection did not hold for {names(result['uncrafted'])}.")
    return ' '.join(seen)


def start_check(telegraphs, *, key: str, boss: str, label: str, pos, radius: float, warning: str, now: float,
                sandbox_op, clients_fn, callout, amount: int = 0, killed_phrase: str = '', on_result=None,
                tag: str = ''):
    """Run one lethal check (decisions 1-3): say the warning now, mark the ground for TELEGRAPH_MS, then kill everyone
    inside it the check leaves unprotected and say who fell and who held.

    `telegraphs` is a flashpoint RaidTelegraphEngine; `callout(seen, raw)` says a plain line to players and the raw
    line to admins; `clients_fn()` gives the current netstatus clients when the check lands."""
    callout(warning, f'[CHECK] {boss} begins {label} ({key}).')
    kind = check_kind(key)

    def resolved(res, _hits):
        result = settle(sandbox_op, key, res, gid_by_name(clients_fn()))
        if on_result is not None:
            on_result(result)
        seen = outcome_line(label, result, killed_phrase)
        if seen:
            callout(seen, outcome_admin_line(boss, label, result))

    return telegraphs.spawn(
        telegraphs.next_id(tag or f'check_{kind.key}'), 'circle', pos, radius, dur_ms=TELEGRAPH_MS,
        color_kind='danger', effect_kind=check_effect(key, damage_protected=amount > 0), amount=int(amount),
        on_resolve=resolved, label=label, now=now,
    )


def outcome_admin_line(boss: str, label: str, result: dict) -> str:
    """The raw admin line for a resolved check, with who passed and who did not."""
    line = (f"[CHECK] {boss} {label} ({result['kind']}): protected {result['protected'] or '-'}; "
            f"killed {result['killed'] or '-'}")
    if result.get('uncrafted'):
        line += f"; uncrafted immunity only {result['uncrafted']}"
    return line
