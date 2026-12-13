"""Playable MMO economy: verified 5-tier K1/K2 vendor shops, persistent cross-epoch bank, atomic 2P trade, and credit-funded respec."""
from __future__ import annotations

from _thread import LockType
import base64
from dataclasses import dataclass
from functools import wraps
import json
import math
import threading
from weakref import WeakKeyDictionary

from . import (
    conquest as conquest_mod,
    factions as factions_mod,
    origins as origins_mod,
)
from .cluster_store import transaction_held
from .mmo_server import travel_profiles, vaults


RAID_ONLY_UNIQUES = frozenset({
    'g_a_mstrrobe01', 'g_a_mstrrobe02', 'g_a_mstrrobe03',
    'g_a_kghtrobe03', 'g_a_class8005',
    'g_w_dblsbr001', 'g_w_lghtsbr05', 'g_w_lghtsbr06',
    'g_w_sbrcrstl14', 'g_w_sbrcrstl15', 'g_w_sbrcrstl18', 'g_w_sbrcrstl19',
    'a_robe_15', 'a_robe_16', 'u_l_crys_18', 'u_l_crys_19',
})
KOLTO_STARTER_CRYSTALS = frozenset({'g_w_sbrcrstl01', 'u_l_crys_01'})
BOP_CATALYST_IDS = frozenset({
    'star_forge_alloy', 'nihilus_void_essence', 'malachor_conduit',
    'krayt_dragon_pearl', 'elder_krayt_scale', 'krayt_venom_sac',
})
BANNED_STATIC_PREFIXES = (
    'g_a_mstrrobe',
    'g_w_sbrcrstl14', 'g_w_sbrcrstl15', 'g_w_sbrcrstl18', 'g_w_sbrcrstl19',
)
MAX_BANK_SLOTS = 40
MAX_TRADE_QTY = 20
DEFAULT_SELL_PRICE = 35
CRAFT_FLAG_ATTUNED = 1 << 4


@dataclass(frozen=True)
class ShopItem:
    tier: int
    tier_name: str
    code: str
    resref: str
    name: str
    price: int
    sell_price: int
    min_level: int
    category: str


TIER_NAMES = {
    1: 'Starter Supplies',
    2: 'Field Armory',
    3: 'Heavy Arsenal',
    4: 'Jedi Enclave',
    5: 'Master Quartermaster',
}


K1_CATALOG: tuple[ShopItem, ...] = (
    # Tier 1: Starter Supplies (Lv 1+)
    ShopItem(1, TIER_NAMES[1], 'medpac', 'g_i_medeqpmnt01', 'Medpac', 40, 20, 1, 'consumable'),
    ShopItem(1, TIER_NAMES[1], 'vibro', 'g_w_vbroswrd01', 'Vibroblade', 150, 75, 1, 'melee'),
    ShopItem(1, TIER_NAMES[1], 'blaster', 'g_w_blstrpstl001', 'Blaster Pistol', 160, 80, 1, 'ranged'),
    ShopItem(1, TIER_NAMES[1], 'lightarmor', 'g_a_class4001', 'Combat Suit', 200, 100, 1, 'armor'),
    ShopItem(1, TIER_NAMES[1], 'belt1', 'g_i_belt001', 'Adrenaline Stim Belt', 120, 60, 1, 'gear'),
    # Tier 2: Field Armory (Lv 4+)
    ShopItem(2, TIER_NAMES[2], 'advmed', 'g_i_medeqpmnt02', 'Advanced Medpac', 120, 60, 4, 'consumable'),
    ShopItem(2, TIER_NAMES[2], 'rifle', 'g_w_blstrrfl001', 'Blaster Rifle', 420, 210, 4, 'ranged'),
    ShopItem(2, TIER_NAMES[2], 'heavyblaster', 'g_w_hvyblstr01', 'Heavy Blaster', 480, 240, 4, 'ranged'),
    ShopItem(2, TIER_NAMES[2], 'medarmor', 'g_a_class5001', 'Republic Armor', 550, 275, 4, 'armor'),
    ShopItem(2, TIER_NAMES[2], 'gloves1', 'g_i_gauntlet01', 'Stabilizer Gauntlets', 360, 180, 4, 'gear'),
    # Tier 3: Heavy Arsenal (Lv 8+)
    ShopItem(3, TIER_NAMES[3], 'rptblaster', 'g_w_rptnblstr01', 'Light Repeating Blaster', 950, 475, 8, 'ranged'),
    ShopItem(3, TIER_NAMES[3], 'disruptor', 'g_w_dsrptpstl001', 'Disruptor Pistol', 1100, 550, 8, 'ranged'),
    ShopItem(3, TIER_NAMES[3], 'heavyarmor', 'g_a_class6001', 'Light Battle Armor', 1350, 675, 8, 'armor'),
    ShopItem(3, TIER_NAMES[3], 'implant1', 'g_i_implant101', 'Cardio Package', 850, 425, 8, 'gear'),
    ShopItem(3, TIER_NAMES[3], 'shieldband', 'g_i_frarmbnds01', 'Energy Shield', 650, 325, 8, 'gear'),
    # Tier 4: Jedi Enclave (Lv 10+)
    ShopItem(4, TIER_NAMES[4], 'jedirobe', 'g_a_jedirobe01', 'Jedi Padawan Robe', 1400, 700, 10, 'armor'),
    ShopItem(4, TIER_NAMES[4], 'lightsaber', 'g_w_lghtsbr01', 'Lightsaber', 2400, 1200, 10, 'melee'),
    ShopItem(4, TIER_NAMES[4], 'bluecrystal', 'g_w_sbrcrstl02', 'Damind Saber Crystal', 1800, 900, 10, 'crystal'),
    ShopItem(4, TIER_NAMES[4], 'implant2', 'g_i_implant201', 'Memory Package', 1650, 825, 10, 'gear'),
    ShopItem(4, TIER_NAMES[4], 'wararmor', 'g_a_class7001', 'Heavy Combat Suit', 1900, 950, 10, 'armor'),
    # Tier 5: Master Quartermaster (Lv 15+)
    ShopItem(5, TIER_NAMES[5], 'knightrobe', 'g_a_kghtrobe01', 'Jedi Knight Robe', 3200, 1600, 15, 'armor'),
    ShopItem(5, TIER_NAMES[5], 'mastersaber', 'g_w_lghtsbr04', 'Blue Master Saber', 4200, 2100, 15, 'melee'),
    ShopItem(5, TIER_NAMES[5], 'silvercrystal', 'g_w_sbrcrstl16', 'Velmorite Crystal', 3500, 1750, 15, 'crystal'),
    ShopItem(5, TIER_NAMES[5], 'implant3', 'g_i_implant301', 'Bavakar Strength Chip', 3000, 1500, 15, 'gear'),
    ShopItem(5, TIER_NAMES[5], 'battleplate', 'g_a_class8001', 'Battle Armor Plate', 3800, 1900, 15, 'armor'),
)


K2_CATALOG: tuple[ShopItem, ...] = (
    # Tier 1: Starter Supplies (Lv 1+)
    ShopItem(1, TIER_NAMES[1], 'medpac', 'g_i_medeqpmnt01', 'Medpac', 40, 20, 1, 'consumable'),
    ShopItem(1, TIER_NAMES[1], 'vibro', 'w_melee_01', 'Vibroblade', 150, 75, 1, 'melee'),
    ShopItem(1, TIER_NAMES[1], 'blaster', 'w_blaste_01', 'Blaster Pistol', 160, 80, 1, 'ranged'),
    ShopItem(1, TIER_NAMES[1], 'lightarmor', 'a_light_01', 'Light Flight Suit', 200, 100, 1, 'armor'),
    ShopItem(1, TIER_NAMES[1], 'belt1', 'a_belt_01', 'Tech Specialist Belt', 120, 60, 1, 'gear'),
    # Tier 2: Field Armory (Lv 4+)
    ShopItem(2, TIER_NAMES[2], 'advmed', 'g_i_medeqpmnt02', 'Advanced Medpac', 120, 60, 4, 'consumable'),
    ShopItem(2, TIER_NAMES[2], 'heavyvibro', 'w_melee_05', 'Zabrak Vibroblade', 440, 220, 4, 'melee'),
    ShopItem(2, TIER_NAMES[2], 'heavyblaster', 'w_blaste_05', 'Repeating Blaster', 480, 240, 4, 'ranged'),
    ShopItem(2, TIER_NAMES[2], 'medarmor', 'a_medium_01', 'Cinnagar War Suit', 550, 275, 4, 'armor'),
    ShopItem(2, TIER_NAMES[2], 'gloves1', 'a_gloves_01', 'Targeter Gloves', 360, 180, 4, 'gear'),
    # Tier 3: Heavy Arsenal (Lv 8+)
    ShopItem(3, TIER_NAMES[3], 'elitesword', 'w_melee_10', 'Echani Vibrosword', 980, 490, 8, 'melee'),
    ShopItem(3, TIER_NAMES[3], 'disruptor', 'w_blaste_10', 'Mandalorian Disintegrator', 1100, 550, 8, 'ranged'),
    ShopItem(3, TIER_NAMES[3], 'heavyarmor', 'a_heavy_01', 'Heavy Durasteel Armor', 1350, 675, 8, 'armor'),
    ShopItem(3, TIER_NAMES[3], 'implant1', 'e_imp1_01', 'Reflex Package', 850, 425, 8, 'gear'),
    ShopItem(3, TIER_NAMES[3], 'belt2', 'a_belt_08', 'Inertial Inhibitor Belt', 650, 325, 8, 'gear'),
    # Tier 4: Jedi Enclave (Lv 10+)
    ShopItem(4, TIER_NAMES[4], 'jedirobe', 'a_robe_02', 'Padawan Robe', 1400, 700, 10, 'armor'),
    ShopItem(4, TIER_NAMES[4], 'lightsaber', 'g_w_lghtsbr01', 'Lightsaber', 2400, 1200, 10, 'melee'),
    ShopItem(4, TIER_NAMES[4], 'crystal1', 'u_l_crys_02', 'Damind Focusing Crystal', 1800, 900, 10, 'crystal'),
    ShopItem(4, TIER_NAMES[4], 'implant2', 'e_imp2_01', 'Pheromone Package', 1650, 825, 10, 'gear'),
    ShopItem(4, TIER_NAMES[4], 'wararmor', 'a_heavy_06', 'Mandalorian Battle Armor', 1900, 950, 10, 'armor'),
    # Tier 5: Master Quartermaster (Lv 15+)
    ShopItem(5, TIER_NAMES[5], 'knightrobe', 'a_robe_05', 'Jedi Master Tunic', 3200, 1600, 15, 'armor'),
    ShopItem(5, TIER_NAMES[5], 'mastersaber', 'g_w_lghtsbr04', 'Blue Master Saber', 4200, 2100, 15, 'melee'),
    ShopItem(5, TIER_NAMES[5], 'crystal2', 'u_l_crys_10', 'Upari Saber Crystal', 3500, 1750, 15, 'crystal'),
    ShopItem(5, TIER_NAMES[5], 'implant3', 'e_imp3_01', 'Immunity D-Package', 3000, 1500, 15, 'gear'),
    ShopItem(5, TIER_NAMES[5], 'battleplate', 'a_heavy_10', 'Matrix Battle Armor', 3800, 1900, 15, 'armor'),
)


def is_raid_restricted(resref: str) -> bool:
    low = str(resref or '').strip().lower()
    if not low:
        return True
    if low.startswith('blueprint_'):
        return False
    if low in RAID_ONLY_UNIQUES or low in BOP_CATALYST_IDS or low.startswith('catalyst_'):
        return True
    return any(low.startswith(pref) for pref in BANNED_STATIC_PREFIXES)


def catalog_for_epoch(game_id: str) -> tuple[ShopItem, ...]:
    gid = str(game_id or 'k1').strip().lower()
    items = K2_CATALOG if gid == 'k2' else K1_CATALOG
    return tuple(it for it in items if not is_raid_restricted(it.resref))


def catalog_index_by_resref() -> dict[str, ShopItem]:
    out: dict[str, ShopItem] = {}
    for item in K1_CATALOG + K2_CATALOG:
        out.setdefault(item.resref.lower(), item)
    return out


_ITEM_BY_RESREF = catalog_index_by_resref()


def resolve_shop_item(query: str, *, game_id: str = 'k1') -> ShopItem | None:
    q = str(query or '').strip().lower()
    if not q:
        return None
    items = catalog_for_epoch(game_id)
    for it in items:
        if it.code == q or it.resref.lower() == q:
            return it
    for it in items:
        if it.name.lower() == q or q in it.name.lower() or q in it.code:
            return it
    return None


def tier_items(tier: int, *, game_id: str = 'k1') -> list[ShopItem]:
    return [it for it in catalog_for_epoch(game_id) if it.tier == int(tier)]


def _clamp_price_multiplier(raw: float | int | str | None = 1.0) -> float:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(val):
        return 1.0
    return max(0.25, min(5.0, val))


def _daemon_price_multiplier(daemon) -> float:
    return _clamp_price_multiplier(
        getattr(getattr(daemon, 'config', None), 'vendor_price_multiplier', 1.0)
    )


def buy_price_for(spec: ShopItem, *, price_multiplier: float = 1.0) -> int:
    m = _clamp_price_multiplier(price_multiplier)
    return int(spec.price) if abs(m - 1.0) < 1e-6 else max(1, int(round(int(spec.price) * m)))


def live_buy_price(resref: str, *, game_id: str = 'k1', price_multiplier: float = 1.0) -> int:
    low = str(resref or '').strip().lower()
    cat_spec = next((it for it in catalog_for_epoch(game_id) if it.resref.lower() == low), None)
    if cat_spec is not None:
        return buy_price_for(cat_spec, price_multiplier=price_multiplier)
    spec = _ITEM_BY_RESREF.get(low)
    if spec is not None and not is_raid_restricted(low):
        return buy_price_for(spec, price_multiplier=price_multiplier)
    return 0


def sell_value_for(resref: str, *, game_id: str = 'k1', price_multiplier: float = 1.0) -> int:
    low = str(resref or '').strip().lower()
    m = max(0.05, min(1.0, float(price_multiplier)))
    cat_spec = next((it for it in catalog_for_epoch(game_id) if it.resref.lower() == low), None)
    if low in KOLTO_STARTER_CRYSTALS:
        base = 90
    elif cat_spec is not None:
        base = max(10, int(cat_spec.sell_price))
    else:
        spec = _ITEM_BY_RESREF.get(low)
        if spec is not None:
            base = max(10, int(spec.sell_price))
        elif low.startswith(('g_w_lghtsbr', 'g_a_kghtrobe', 'g_a_class8', 'a_heavy_1', 'a_robe_')):
            base = 450
        elif low.startswith(('g_w_', 'g_a_', 'w_', 'a_')):
            base = 95
        elif low.startswith(('g_i_implant', 'e_imp')):
            base = 250
        else:
            base = DEFAULT_SELL_PRICE
    scaled = int(base) if abs(m - 1.0) < 1e-6 else max(1, int(round(base * m)))
    if cat_spec is not None:
        live_buy = buy_price_for(cat_spec, price_multiplier=price_multiplier)
        scaled = max(1, min(scaled, max(1, live_buy // 2)))
    return scaled


def display_name_for(item_dict: dict) -> str:
    resref = str(item_dict.get('resref') or '').strip().lower()
    spec = _ITEM_BY_RESREF.get(resref)
    raw = str(item_dict.get('name') or '').strip()
    if raw and raw.lower() != resref:
        return raw
    if spec is not None:
        return spec.name
    return resref


def _player_epoch(daemon) -> str:
    z = getattr(daemon, 'zone', None)
    gid = getattr(z, 'game_id', 'k1')
    return str(gid or 'k1').strip().lower()


def _target_ref(guest_entry: dict, speaker: str) -> str:
    cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
    return str(int(cid)) if cid is not None else str(speaker)


def _speaker_name(guest_entry: dict, fallback: str = '') -> str:
    g = guest_entry.get('guest') if isinstance(guest_entry, dict) else None
    return str((g or {}).get('name') or guest_entry.get('name') or fallback or '').strip()


def _parse_int(tok: str, default: int | None = None) -> int | None:
    try:
        return int(str(tok).strip())
    except (TypeError, ValueError):
        return default


def inspect_inventory(daemon, guest_entry: dict, speaker: str) -> tuple[int, list[dict]]:
    """Query live guest wallet + items via `coopsandbox inventory`."""
    tref = _target_ref(guest_entry, speaker)
    res = daemon._sandbox_op('inventory', tref)
    credits = int(res.get('credits') or 0)
    items = [x for x in (res.get('items') or ()) if isinstance(x, dict)]
    return credits, items


def find_backpack_match(items: list[dict], query: str) -> tuple[dict | None, str]:
    """Match an unequipped backpack item by 1-based bag index, resref, code, or name.

    Returns `(item_dict, '')` on success, `(None, error_reason)` on failure.
    Never selects equipped slots for removal.
    """
    q = str(query or '').strip().lower()
    if not q:
        return None, 'specify an item index or name'
    backpack = [it for it in items if not it.get('equipped')]
    equipped = [it for it in items if it.get('equipped')]

    idx = _parse_int(q)
    if idx is not None:
        if 1 <= idx <= len(backpack):
            return backpack[idx - 1], ''
        return None, f'no backpack item at slot #{idx} (bag has {len(backpack)} items)'

    spec_match = resolve_shop_item(q, game_id='k1') or resolve_shop_item(q, game_id='k2')
    want_resref = spec_match.resref.lower() if spec_match else q

    for it in backpack:
        rr = str(it.get('resref') or '').lower()
        name = display_name_for(it).lower()
        tag = str(it.get('tag') or '').lower()
        if rr == q or rr == want_resref or name == q or tag == q:
            return it, ''
    for it in backpack:
        rr = str(it.get('resref') or '').lower()
        name = display_name_for(it).lower()
        if q in rr or q in name:
            return it, ''

    for eq in equipped:
        rr = str(eq.get('resref') or '').lower()
        name = display_name_for(eq).lower()
        if rr == q or rr == want_resref or q in name or q in rr:
            return None, f"cannot use equipped '{display_name_for(eq)}' — unequip it in KotOR Inventory first"
    return None, f"no unequipped item matching '{query}' in your backpack"


def format_shop_summary(daemon, tier: int | None = None, *, game_id: str | None = None) -> str:
    gid = game_id or _player_epoch(daemon)
    if tier is None:
        tiers = ' | '.join(f"{t}:{TIER_NAMES[t]}(Lv{min(it.min_level for it in tier_items(t, game_id=gid))}+)" for t in range(1, 6))
        return f"[SHOP {gid.upper()}] Tiers {tiers}"
    items = tier_items(tier, game_id=gid)
    if not items:
        return f"[SHOP] Tier {tier} has no items."
    v_mult = _daemon_price_multiplier(daemon)
    bits = [f"{it.code}:{it.name}({buy_price_for(it, price_multiplier=v_mult)}cr/Lv{it.min_level})" for it in items]
    return f"[SHOP T{tier} {TIER_NAMES.get(tier, '')}] {' | '.join(bits)}"


def buy_item(daemon, guest_entry: dict, speaker: str, query: str, count: int = 1) -> tuple[bool, str]:
    """Purchase `count` units of `query` cleanly with fail-closed rollback on grant error."""
    if count < 1 or count > MAX_TRADE_QTY:
        return False, f"{speaker}: quantity must be between 1 and {MAX_TRADE_QTY}."
    gid = _player_epoch(daemon)
    spec = resolve_shop_item(query, game_id=gid)
    if spec is None:
        return False, f"{speaker}: unknown vendor item '{query}'."
    if is_raid_restricted(spec.resref):
        return False, f"{speaker}: '{spec.name}' is raid-restricted and cannot be purchased."
    lvl = daemon._effective_level(guest_entry)
    if lvl < spec.min_level:
        return False, f"{speaker}: {spec.name} requires Level {spec.min_level} (you are Level {lvl})."

    tref = _target_ref(guest_entry, speaker)
    v_mult = _daemon_price_multiplier(daemon)
    unit_price = buy_price_for(spec, price_multiplier=v_mult)
    total_cost = unit_price * int(count)
    try:
        credits, _ = inspect_inventory(daemon, guest_entry, speaker)
    except RuntimeError as err:
        return False, f"{speaker}: vendor link unavailable ({err})."
    if credits < total_cost:
        return False, f"{speaker}: need {total_cost} cr for {count}x {spec.name} (you have {credits} cr)."

    try:
        daemon._sandbox_op('grant', tref, 0, -total_cost, '-')
    except RuntimeError as err:
        return False, f"{speaker}: payment failed ({err})."

    csv_items = ','.join([spec.resref] * int(count))
    try:
        gres = daemon._sandbox_op('grant', tref, 0, 0, csv_items)
        added = list((gres or {}).get('items') or ())
        skipped = list((gres or {}).get('skipped') or ())
        if len(added) != int(count) or skipped:
            if added:
                try:
                    daemon._sandbox_op('take_item', tref, spec.resref, len(added))
                except RuntimeError:
                    pass
            try:
                daemon._sandbox_op('grant', tref, 0, total_cost, '-')
            except RuntimeError:
                pass
            return False, f"{speaker}: vendor could not deliver {spec.resref} in this zone — refunded {total_cost} cr."
    except RuntimeError:
        try:
            daemon._sandbox_op('grant', tref, 0, total_cost, '-')
        except RuntimeError:
            pass
        return False, f"{speaker}: item delivery failed — refunded {total_cost} cr."

    return True, f"[SHOP] {speaker} bought {count}x {spec.name} for {total_cost} cr ({credits - total_cost} cr left)."


def council_tariff_for(daemon, zone_id: str, player_faction: str) -> float:
    """Return active Council tariff surcharge (`0.0..0.25`) targeting `player_faction` in `zone_id`."""
    cmgr_coun = getattr(daemon, 'council_mgr', None)
    fn = getattr(cmgr_coun, 'get_tariff_modifier', None) if cmgr_coun is not None else None
    if not callable(fn) or not player_faction:
        return 0.0
    return max(0.0, min(0.25, float(fn(zone_id, player_faction) or 0.0)))


def field_quartermaster_price(
    spec: ShopItem,
    *,
    zone_owner: str,
    player_faction: str,
    on_probation: bool = False,
    is_safe_or_hq: bool = False,
    game_id: str = 'k1',
    price_multiplier: float = 1.0,
    council_tariff_delta: float = 0.0,
) -> tuple[int | None, str, str]:
    """Compute arbitrage-safe Field Quartermaster buy price (-15% owner, +10% neutral + Council tariff, rival refusal)."""
    base = buy_price_for(spec, price_multiplier=price_multiplier)
    sell_floor = sell_value_for(spec.resref, game_id=game_id, price_multiplier=price_multiplier)
    floor_p = max(1, int(sell_floor) * 2 + 1)
    owner = str(zone_owner or '').strip().lower()
    pfid = str(player_faction or '').strip().lower()
    if is_safe_or_hq or not owner:
        return max(floor_p, base), 'standard', 'Standard hub pricing (0% tariff)'
    if pfid and factions_mod.are_factions_rival(pfid, owner):
        msg = (
            f"{conquest_mod.faction_short_name(owner)} Field Quartermaster refuses trade "
            f"with rival {conquest_mod.faction_short_name(pfid)}."
        )
        return None, 'rival_refused', msg
    if pfid == owner and not on_probation:
        disc = int(round(base * 0.85))
        return max(floor_p, disc), 'owner_discount', f"{conquest_mod.faction_short_name(owner)} Banner (-15% Discount)"
    c_delta = max(0.0, min(0.25, float(council_tariff_delta or 0.0)))
    markup = int(round(base * (1.10 + c_delta)))
    reason = 'Probation Tariff (+10%)' if (pfid == owner and on_probation) else 'Neutral Field Tariff (+10%)'
    if c_delta > 0.0:
        reason = f"{reason} +Council +{int(round(c_delta * 100))}%"
    return max(floor_p, markup), 'neutral_tariff', reason


def buy_field_quartermaster_item(daemon, guest_entry: dict, speaker: str, query: str, count: int = 1) -> tuple[bool, str]:
    """Purchase `count` of `query` from a Warfront Field Quartermaster at Conquest tariff rates."""
    if count < 1 or count > MAX_TRADE_QTY:
        return False, f"{speaker}: quantity must be between 1 and {MAX_TRADE_QTY}."
    gid = _player_epoch(daemon)
    spec = resolve_shop_item(query, game_id=gid)
    if spec is None or is_raid_restricted(spec.resref):
        return False, f"{speaker}: item '{query}' unavailable at Field Quartermaster."
    lvl = daemon._effective_level(guest_entry)
    if lvl < spec.min_level:
        return False, f"{speaker}: {spec.name} requires Level {spec.min_level} (you are Level {lvl})."

    cmgr = getattr(daemon, 'conquest_mgr', None)
    snap = cmgr.get_territory(daemon.zone.zone_id) if cmgr is not None else None
    zone_owner = str((snap or {}).get('owner') or '').strip().lower()
    prec = daemon._ensure_player(speaker, refresh_from_disk=True)
    pfid = conquest_mod.player_primary_faction(prec)
    cen = factions_mod.censure_record(prec, pfid) if pfid else {'status': 'good_standing'}
    on_prob = cen.get('status') in ('probation', 'excommunicated')
    is_safe = bool(daemon._zone_is_safe()) if hasattr(daemon, '_zone_is_safe') else False

    unit_price, stance, note = field_quartermaster_price(
        spec,
        zone_owner=zone_owner,
        player_faction=pfid,
        on_probation=on_prob,
        is_safe_or_hq=is_safe,
        game_id=gid,
        price_multiplier=_daemon_price_multiplier(daemon),
        council_tariff_delta=council_tariff_for(daemon, daemon.zone.zone_id, pfid),
    )
    if unit_price is None:
        return False, f"[QUARTERMASTER] {speaker}: {note}"

    tref = _target_ref(guest_entry, speaker)
    total_cost = int(unit_price) * int(count)
    try:
        credits, _ = inspect_inventory(daemon, guest_entry, speaker)
    except RuntimeError as err:
        return False, f"{speaker}: vendor link unavailable ({err})."
    if credits < total_cost:
        return False, f"{speaker}: need {total_cost} cr for {count}x {spec.name} ({note}; have {credits} cr)."

    try:
        daemon._sandbox_op('grant', tref, 0, -total_cost, '-')
    except RuntimeError as err:
        return False, f"{speaker}: payment failed ({err})."

    csv_items = ','.join([spec.resref] * int(count))
    try:
        gres = daemon._sandbox_op('grant', tref, 0, 0, csv_items)
        added = list((gres or {}).get('items') or ())
        skipped = list((gres or {}).get('skipped') or ())
        if len(added) != int(count) or skipped:
            if added:
                try:
                    daemon._sandbox_op('take_item', tref, spec.resref, len(added))
                except RuntimeError:
                    pass
            try:
                daemon._sandbox_op('grant', tref, 0, total_cost, '-')
            except RuntimeError:
                pass
            return False, f"{speaker}: delivery failed in this zone - refunded {total_cost} cr."
    except RuntimeError:
        try:
            daemon._sandbox_op('grant', tref, 0, total_cost, '-')
        except RuntimeError:
            pass
        return False, f"{speaker}: delivery error - refunded {total_cost} cr."

    return True, f"[FIELD QM - {note}] {speaker} bought {count}x {spec.name} for {total_cost} cr ({credits - total_cost} cr left)."


def sell_item(daemon, guest_entry: dict, speaker: str, query: str, count: int = 1) -> tuple[bool, str]:
    """Sell `count` units of unequipped backpack item `query`, failing closed on equipped or missing stacks."""
    if count < 1 or count > MAX_TRADE_QTY:
        return False, f"{speaker}: quantity must be between 1 and {MAX_TRADE_QTY}."
    tref = _target_ref(guest_entry, speaker)
    try:
        _, items = inspect_inventory(daemon, guest_entry, speaker)
    except RuntimeError as err:
        return False, f"{speaker}: cannot read inventory ({err})."

    match, reason = find_backpack_match(items, query)
    if match is None:
        return False, f"{speaker}: {reason}."
    resref = str(match.get('resref') or '').lower()
    if is_raid_restricted(resref):
        return False, f"{speaker}: '{display_name_for(match)}' is Bind-on-Pickup and cannot be sold."
    available = sum(int(it.get('stack') or 1) for it in items if not it.get('equipped') and str(it.get('resref') or '').lower() == resref)
    if available < count:
        return False, f"{speaker}: only {available}x unequipped {display_name_for(match)} in backpack."

    unit_price = sell_value_for(resref, game_id=_player_epoch(daemon), price_multiplier=_daemon_price_multiplier(daemon))
    payout = unit_price * int(count)
    try:
        tres = daemon._sandbox_op('take_item', tref, resref, int(count))
        removed = int((tres or {}).get('removed') or 0)
        if removed != int(count):
            if removed > 0:
                try:
                    daemon._sandbox_op('grant', tref, 0, 0, ','.join([resref] * removed))
                except RuntimeError:
                    pass
            return False, f"{speaker}: sell failed (could only remove {removed}/{count}x {resref}; rolled back)."
    except RuntimeError as err:
        return False, f"{speaker}: cannot sell item ({err})."

    try:
        daemon._sandbox_op('grant', tref, 0, payout, '-')
    except RuntimeError:
        try:
            daemon._sandbox_op('grant', tref, 0, 0, ','.join([resref] * int(count)))
        except RuntimeError:
            pass
        return False, f"{speaker}: credit payout failed — item returned."

    return True, f"[SHOP] {speaker} sold {count}x {display_name_for(match)} for +{payout} cr."


def _bank_items_list(prec: dict) -> list[dict]:
    items = prec.setdefault('bank_items', [])
    if not isinstance(items, list):
        items = []
        prec['bank_items'] = items
    return items


def max_bank_slots_for(prec: dict | None) -> int:
    if not isinstance(prec, dict):
        return MAX_BANK_SLOTS
    from . import mmo_ship_fleet as fleet_mod
    return MAX_BANK_SLOTS + fleet_mod.ship_vault_slot_bonus(prec)


def _bank_in_transaction(daemon):
    store = getattr(daemon, 'cluster_store', None)
    return transaction_held(getattr(store, 'lock', None)) or transaction_held(
        getattr(daemon, 'shared_players_lock', None))


def bank_summary(daemon, guest_entry: dict, speaker: str) -> str:
    if _bank_in_transaction(daemon):
        return f"[BANK] {speaker}: balance unavailable during a save."
    try:
        prec = travel_profiles.read(daemon, speaker)
    except (travel_profiles.Paused, vaults.OwnerConflict):
        return f"[BANK] {speaker}: balance unavailable pending review."
    credits = int(prec.get('bank_credits') or 0)
    bitems = _bank_items_list(prec)
    max_slots = max_bank_slots_for(prec)
    preview = ', '.join(f"#{i + 1}:{it.get('name') or it.get('resref')}x{int(it.get('count') or 1)}" for i, it in enumerate(bitems[:6]))
    more = f' (+{len(bitems) - 6} more)' if len(bitems) > 6 else ''
    return (
        f"[BANK] {speaker}: Vault {credits} cr | {len(bitems)}/{max_slots} items"
        f"{' [' + preview + more + ']' if preview else ''}"
    )


_bank_guards = WeakKeyDictionary()
_bank_guard_lock = threading.Lock()


def _bank_lock(daemon):
    shared = getattr(daemon, 'shared_players_lock', None)
    if shared is not None and not isinstance(shared, LockType):
        return shared
    # A plain Lock is already taken by each store operation. Serialize the
    # complete bank action separately, including across daemons sharing it.
    with _bank_guard_lock:
        if shared is not None:
            if shared not in _bank_guards:
                _bank_guards[shared] = threading.RLock()
            return _bank_guards[shared]
        guard = getattr(daemon, '_bank_rlock', None)
        if guard is None:
            guard = daemon._bank_rlock = threading.RLock()
        return guard


def _find_deposit_or_trade_match(items: list[dict], query: str):
    """Resolve unequipped backpack item by exact craftId, #slot, plain item, or unique forged name."""
    unequipped = [it for it in items if isinstance(it, dict) and not it.get('equipped')]
    q = str(query or '').strip()
    qlow = q.lower()
    if qlow:
        by_cid = next(
            (it for it in unequipped if str(it.get('craftId') or '').strip().lower() == qlow),
            None,
        )
        if by_cid is not None:
            return by_cid, ''
    if _parse_int(q) is not None:
        return find_backpack_match(items, q)
    plain = [it for it in items if isinstance(it, dict) and not str(it.get('craftId') or '').strip()]
    match, reason = find_backpack_match(plain, q)
    if match is not None:
        return match, reason
    forged_only = [it for it in items if isinstance(it, dict) and str(it.get('craftId') or '').strip()]
    f_match, f_reason = find_backpack_match(forged_only, q)
    if f_match is not None:
        return f_match, f_reason
    return None, reason


def _resolve_forged_item_metadata(daemon, match: dict, label: str) -> tuple[bool, str, dict]:
    """Build portable forged-item metadata from CraftingManager ledger and enforce Bind-on-Pickup."""
    craft_id = str(match.get('craftId') or '').strip()
    resref = str(match.get('resref') or '').strip().lower()
    meta = dict(match.get('metadata')) if isinstance(match.get('metadata'), dict) else {}
    if not craft_id:
        return True, '', meta
    cmgr = getattr(daemon, 'craft_mgr', None)
    spec = meta.get('forge_spec') if isinstance(meta.get('forge_spec'), dict) else None
    if cmgr is not None:
        with cmgr.lock:
            cmgr._load_unlocked()
            led = cmgr.data.get('crafted_ledger', {}).get(craft_id)
            if isinstance(led, dict):
                bound_to = str(led.get('bound_to') or '').strip()
                if bound_to:
                    return False, f"'{label}' is bound to {bound_to} and cannot be deposited or traded", {}
                if isinstance(led.get('forge_spec'), dict):
                    spec = led['forge_spec']
                meta.setdefault('material_value', int(led.get('material_value') or 300))
    if not isinstance(spec, dict):
        spec = {
            'resref': resref,
            'craft_id': craft_id,
            'name': str(match.get('name') or label)[:64],
            'maker_mark': str(match.get('makerMark') or '')[:64],
            'durability': int(match.get('durability') if match.get('durability') is not None else 100),
            'flags': int(match.get('craftFlags') or 0),
            'equip': False,
            'props': [],
        }
        meta.setdefault('material_value', 300)
    meta['craft_kind'] = 'forged'
    meta['craft_id'] = craft_id
    meta['makers_mark'] = str(match.get('makerMark') or spec.get('maker_mark') or '')
    meta['forge_spec'] = dict(spec)
    return True, '', meta


def _parse_positive_qty(val, max_qty: int = MAX_TRADE_QTY) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        n = val
    elif isinstance(val, float):
        if not math.isfinite(val) or not val.is_integer():
            return None
        n = int(val)
    elif isinstance(val, str):
        try:
            n = int(val.strip())
        except ValueError:
            return None
    else:
        return None
    if n < 1 or n > max_qty:
        return None
    return n


def _bank_save(daemon, speaker, *, undo_debit=None):
    try:
        daemon._save_players(names=[speaker])
    except Exception as exc:
        if undo_debit is not None:
            # No grant was sent. A later flush must not charge for this attempt.
            undo_debit()
            raise travel_profiles.Paused from exc
        # A deposit or a refund may already have affected the live inventory.
        travel_profiles._pause(daemon, speaker)


def _bank_action(action):
    @wraps(action)
    def guarded(daemon, guest_entry, speaker, target, count=1):
        if _bank_in_transaction(daemon):
            return False, f"{speaker}: bank action requires a separate transaction."
        try:
            return action(daemon, guest_entry, speaker, target, count)
        except (travel_profiles.Paused, vaults.OwnerConflict):
            return False, f"{speaker}: bank save conflict. Request review before retrying."
    return guarded


@_bank_action
def bank_deposit(daemon, guest_entry: dict, speaker: str, target: str, count: int = 1) -> tuple[bool, str]:
    with _bank_lock(daemon):
        prec = travel_profiles.read(daemon, speaker)
        tref = _target_ref(guest_entry, speaker)
        amt = _parse_int(target)
        if amt is not None and not target.startswith('#'):
            # Numeric input without '#' deposits credits!
            if amt <= 0:
                return False, f"{speaker}: credit deposit must be positive."
            try:
                credits, _ = inspect_inventory(daemon, guest_entry, speaker)
            except RuntimeError as err:
                return False, f"{speaker}: cannot read wallet ({err})."
            if credits < amt:
                return False, f"{speaker}: wallet has only {credits} cr."
            try:
                daemon._sandbox_op('grant', tref, 0, -amt, '-')
            except RuntimeError as err:
                return False, f"{speaker}: deposit failed ({err})."
            prec['bank_credits'] = int(prec.get('bank_credits') or 0) + amt
            daemon._dirty_players.add(speaker)
            _bank_save(daemon, speaker)
            return True, f"[BANK] {speaker} deposited {amt} cr (Vault balance: {prec['bank_credits']} cr)."

        # Item deposit (use #idx if numeric with # prefix or string name/resref/craftId)
        qty = _parse_positive_qty(count, MAX_TRADE_QTY)
        if qty is None:
            return False, f"{speaker}: item deposit quantity must be 1..{MAX_TRADE_QTY}."
        q = target[1:] if target.startswith('#') else target
        try:
            _, items = inspect_inventory(daemon, guest_entry, speaker)
        except RuntimeError as err:
            return False, f"{speaker}: cannot read backpack ({err})."
        match, reason = _find_deposit_or_trade_match(items, q)
        if match is None:
            return False, f"{speaker}: {reason}."
        resref = str(match.get('resref') or '').lower()
        label = display_name_for(match)
        if is_raid_restricted(resref):
            return False, f"{speaker}: '{label}' is Bind-on-Pickup and cannot be vaulted."

        craft_id = str(match.get('craftId') or '').strip()
        bitems = _bank_items_list(prec)
        if craft_id:
            if qty != 1:
                return False, f"{speaker}: forged item '{label}' ({craft_id}) must be deposited one at a time."
            ok_meta, ferr, meta = _resolve_forged_item_metadata(daemon, match, label)
            if not ok_meta:
                return False, f"{speaker}: {ferr}."
            max_slots = max_bank_slots_for(prec)
            if len(bitems) >= max_slots:
                return False, f"{speaker}: Galactic Bank is full ({max_slots} stacks max)."
            if isinstance(meta.get('forge_spec'), dict):
                fspec_bank = dict(meta['forge_spec'])
                fspec_bank['flags'] = int(fspec_bank.get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                meta['forge_spec'] = fspec_bank
            try:
                tres = daemon._sandbox_op('take_item', tref, resref, 1, craft_id)
                removed = int((tres or {}).get('removed') or 0)
                if removed != 1:
                    return False, f"{speaker}: could not deposit forged '{label}' ({craft_id})."
            except RuntimeError as err:
                return False, f"{speaker}: item deposit failed ({err})."
            cmgr = getattr(daemon, 'craft_mgr', None)
            if cmgr is not None and hasattr(cmgr, 'clear_item_attunement'):
                cmgr.clear_item_attunement(craft_id, reason='vaulted')
            bitems.append({'resref': resref, 'name': label, 'count': 1, 'metadata': meta})
            daemon._dirty_players.add(speaker)
            _bank_save(daemon, speaker)
            return True, f"[BANK] {speaker} vaulted 1x {label} ({craft_id})."

        available = sum(
            int(it.get('stack') or 1)
            for it in items
            if not it.get('equipped')
            and not str(it.get('craftId') or '').strip()
            and str(it.get('resref') or '').lower() == resref
        )
        if available < qty:
            return False, f"{speaker}: only {available}x unequipped {label} available."

        existing = next(
            (b for b in bitems if str(b.get('resref') or '').lower() == resref and not b.get('metadata')),
            None,
        )
        max_slots = max_bank_slots_for(prec)
        if existing is None and len(bitems) >= max_slots:
            return False, f"{speaker}: Galactic Bank is full ({max_slots} stacks max)."

        try:
            tres = daemon._sandbox_op('take_item', tref, resref, qty)
            removed = int((tres or {}).get('removed') or 0)
            if removed != qty:
                if removed > 0:
                    try:
                        daemon._sandbox_op('grant', tref, 0, 0, ','.join([resref] * removed))
                    except RuntimeError:
                        pass
                return False, f"{speaker}: item deposit failed (could only remove {removed}/{qty}x {resref}; rolled back)."
        except RuntimeError as err:
            return False, f"{speaker}: item deposit failed ({err})."

        if existing is not None:
            existing['count'] = int(existing.get('count') or 1) + qty
        else:
            bitems.append({'resref': resref, 'name': label, 'count': qty})
        daemon._dirty_players.add(speaker)
        _bank_save(daemon, speaker)
        return True, f"[BANK] {speaker} vaulted {qty}x {label}."


@_bank_action
def bank_withdraw(daemon, guest_entry: dict, speaker: str, target: str, count: int = 1) -> tuple[bool, str]:
    with _bank_lock(daemon):
        prec = travel_profiles.read(daemon, speaker)
        tref = _target_ref(guest_entry, speaker)
        bitems = _bank_items_list(prec)
        amt = _parse_int(target)
        if amt is not None and not target.startswith('#'):
            bank_cr = int(prec.get('bank_credits') or 0)
            if amt <= 0:
                return False, f"{speaker}: withdrawal amount must be positive."
            if amt > bank_cr:
                return False, f"{speaker}: Vault holds only {bank_cr} cr."
            # Debit & save BEFORE issuing grant so concurrent threads/shards never double-spend.
            prec['bank_credits'] = bank_cr - amt
            daemon._dirty_players.add(speaker)
            _bank_save(daemon, speaker, undo_debit=lambda: prec.update(bank_credits=bank_cr))
            try:
                daemon._sandbox_op('grant', tref, 0, amt, '-')
            except RuntimeError as err:
                prec['bank_credits'] = bank_cr
                daemon._dirty_players.add(speaker)
                _bank_save(daemon, speaker)
                return False, f"{speaker}: withdrawal failed ({err})."
            return True, f"[BANK] {speaker} withdrew {amt} cr (Vault balance: {prec['bank_credits']} cr)."

        qty = _parse_positive_qty(count, MAX_TRADE_QTY)
        if qty is None:
            return False, f"{speaker}: withdrawal quantity must be 1..{MAX_TRADE_QTY}."
        q = target[1:] if target.startswith('#') else target
        entry = None
        entry_idx = -1
        idx = _parse_int(q)
        if idx is not None:
            if 1 <= idx <= len(bitems):
                entry_idx = idx - 1
                entry = bitems[entry_idx]
        else:
            ql = q.strip().lower()
            for b_i, b in enumerate(bitems):
                meta_cid = str(((b.get('metadata') or {}).get('craft_id')) or '').lower()
                if (meta_cid and meta_cid == ql) or str(b.get('resref') or '').lower() == ql or ql in str(b.get('name') or '').lower():
                    entry_idx = b_i
                    entry = b
                    break
        if entry is None:
            return False, f"{speaker}: no vaulted item matching '{target}'."

        have = int(entry.get('count') or 1)
        if qty > have:
            return False, f"{speaker}: Vault only holds {have}x {entry.get('name') or entry.get('resref')}."
        meta = entry.get('metadata') if isinstance(entry.get('metadata'), dict) and entry.get('metadata') else None
        if meta and qty != 1:
            return False, f"{speaker}: special/forged vaulted items must be withdrawn one at a time."

        resref = str(entry.get('resref') or '').lower()
        item_label = entry.get('name') or resref
        removed_entry = qty >= have
        if removed_entry:
            bitems.pop(entry_idx)
        else:
            entry['count'] = have - qty
        daemon._dirty_players.add(speaker)

        def _undo_item_debit():
            if removed_entry:
                bitems.insert(min(entry_idx, len(bitems)), entry)
            else:
                entry['count'] = have

        _bank_save(daemon, speaker, undo_debit=_undo_item_debit)

        def _restore_vault_item():
            _undo_item_debit()
            daemon._dirty_players.add(speaker)
            _bank_save(daemon, speaker)

        if meta:
            from . import mmo_vendors as vendors_mod
            ok_del, err_del = vendors_mod._deliver_listing_item(daemon, speaker, tref, resref, meta)
            if not ok_del:
                _restore_vault_item()
                return False, f"{speaker}: withdrawal failed ({err_del}) — kept safely in your Vault."
            return True, f"[BANK] {speaker} withdrew 1x {item_label} from Vault."

        try:
            gres = daemon._sandbox_op('grant', tref, 0, 0, ','.join([resref] * qty))
            added = list((gres or {}).get('items') or ())
            skipped = list((gres or {}).get('skipped') or ())
            if len(added) != qty or skipped:
                if added:
                    try:
                        daemon._sandbox_op('take_item', tref, resref, len(added))
                    except RuntimeError:
                        pass
                _restore_vault_item()
                return False, f"{speaker}: '{resref}' is unavailable in this game epoch — kept safely in your Vault."
        except travel_profiles.Paused:
            raise
        except RuntimeError as err:
            _restore_vault_item()
            return False, f"{speaker}: withdrawal failed ({err})."

        return True, f"[BANK] {speaker} withdrew {qty}x {item_label} from Vault."


class TradeManager:
    """Atomic 2-player direct trade coordinator with offer lock invalidation and inverse rollback."""

    def __init__(self):
        self.sessions: dict[frozenset[str], dict] = {}
        self.by_player: dict[str, frozenset[str]] = {}

    def get_session(self, player_name: str) -> dict | None:
        key = self.by_player.get(str(player_name or '').strip().lower())
        return self.sessions.get(key) if key else None

    def clear_player(self, player_name: str) -> str | None:
        low = str(player_name or '').strip().lower()
        key = self.by_player.get(low)
        if key is None:
            return None
        sess = self.sessions.pop(key, None)
        if sess:
            for p in sess.get('players', ()):
                self.by_player.pop(p.lower(), None)
            other = [p for p in sess.get('players', ()) if p.lower() != low]
            return other[0] if other else None
        self.by_player.pop(low, None)
        return None

    def open_trade(self, p1: str, p2: str) -> tuple[bool, str]:
        p1_l, p2_l = p1.lower(), p2.lower()
        if p1_l == p2_l:
            return False, f"{p1}: cannot trade with yourself."
        if p1_l in self.by_player:
            existing = self.sessions[self.by_player[p1_l]]
            return False, f"{p1}: already trading with {self._partner(existing, p1)} (cancel that first)."
        if p2_l in self.by_player:
            return False, f"{p1}: {p2} is already in another trade."
        key = frozenset((p1_l, p2_l))
        self.sessions[key] = {
            'players': (p1, p2),
            'offers': {
                p1_l: {'name': p1, 'credits': 0, 'items': {}, 'forged': {}, 'schematics': {}, 'confirmed': False},
                p2_l: {'name': p2, 'credits': 0, 'items': {}, 'forged': {}, 'schematics': {}, 'confirmed': False},
            },
        }
        self.by_player[p1_l] = key
        self.by_player[p2_l] = key
        return True, f"[TRADE] {p1} opened trade with {p2}."

    @staticmethod
    def _partner(sess: dict, player_name: str) -> str:
        low = player_name.lower()
        for p in sess['players']:
            if p.lower() != low:
                return p
        return ''

    @staticmethod
    def _reset_confirms(sess: dict) -> None:
        for side in sess['offers'].values():
            side['confirmed'] = False

    def set_credits(self, daemon, guest_entry: dict, speaker: str, amount: int) -> tuple[bool, str]:
        sess = self.get_session(speaker)
        if sess is None:
            return False, f"{speaker}: no active trade."
        if amount < 0:
            return False, f"{speaker}: offered credits cannot be negative."
        try:
            credits, _ = inspect_inventory(daemon, guest_entry, speaker)
        except RuntimeError as err:
            return False, f"{speaker}: cannot verify credits ({err})."
        if credits < amount:
            return False, f"{speaker}: cannot offer {amount} cr (only {credits} cr in wallet)."
        side = sess['offers'][speaker.lower()]
        side['credits'] = int(amount)
        self._reset_confirms(sess)
        return True, f"[TRADE] {speaker} offered {amount} cr (both confirms reset)."

    def add_item(self, daemon, guest_entry: dict, speaker: str, query: str, count: int = 1) -> tuple[bool, str]:
        sess = self.get_session(speaker)
        if sess is None:
            return False, f"{speaker}: no active trade."
        if count < 1 or count > MAX_TRADE_QTY:
            return False, f"{speaker}: trade item quantity must be 1..{MAX_TRADE_QTY}."
        qlow = str(query or '').strip().lower()
        if qlow and is_raid_restricted(qlow):
            return False, f"{speaker}: '{query}' is Bind-on-Pickup and cannot be traded."
        cmgr = getattr(daemon, 'craft_mgr', None)
        if cmgr is not None and qlow.startswith('blueprint_'):
            bp_id, slug = cmgr._normalize_schematic_scroll_id(qlow)
            if not bp_id:
                return False, f"{speaker}: unknown schematic '{query}'."
            side = sess['offers'][speaker.lower()]
            sc_map = side.setdefault('schematics', {})
            new_qty = int(sc_map.get(bp_id) or 0) + int(count)
            if new_qty > MAX_TRADE_QTY:
                return False, f"{speaker}: cannot offer more than {MAX_TRADE_QTY}x of '{bp_id}' in one trade."
            with cmgr.lock:
                cmgr._load_unlocked()
                have = int(cmgr._ensure_crafter_unlocked(speaker)['schematic_scrolls'].get(bp_id) or 0)
            if have < new_qty:
                return False, f"{speaker}: only {have}x '{bp_id}' scroll available."
            sc_map[bp_id] = new_qty
            self._reset_confirms(sess)
            return True, f"[TRADE] {speaker} added {count}x Schematic '{bp_id}' (total {new_qty}; confirms reset)."
        try:
            _, items = inspect_inventory(daemon, guest_entry, speaker)
        except RuntimeError as err:
            return False, f"{speaker}: cannot read backpack ({err})."
        match, reason = _find_deposit_or_trade_match(items, query)
        if match is None:
            return False, f"{speaker}: {reason}."
        label = display_name_for(match)
        resref = str(match.get('resref') or '').lower()
        if is_raid_restricted(resref):
            return False, f"{speaker}: '{label}' is bound and cannot be traded."
        side = sess['offers'][speaker.lower()]
        forged_map = side.setdefault('forged', {})
        craft_id = str(match.get('craftId') or '').strip()
        if craft_id:
            if int(count) != 1:
                return False, f"{speaker}: forged item '{label}' ({craft_id}) must be offered one at a time."
            if craft_id in forged_map:
                return False, f"{speaker}: '{label}' ({craft_id}) is already in your trade offer."
            ok_meta, ferr, meta = _resolve_forged_item_metadata(daemon, match, label)
            if not ok_meta:
                return False, f"{speaker}: {ferr}."
            total_offered = sum(int(v) for v in side['items'].values()) + len(forged_map) + 1
            if total_offered > MAX_TRADE_QTY * 4:
                return False, f"{speaker}: total offered items cannot exceed {MAX_TRADE_QTY * 4} per trade."
            forged_map[craft_id] = {
                'resref': resref,
                'name': label,
                'craft_id': craft_id,
                'metadata': meta,
            }
            self._reset_confirms(sess)
            return True, f"[TRADE] {speaker} added 1x {label} ({craft_id}; confirms reset)."

        new_qty = int(side['items'].get(resref) or 0) + int(count)
        if new_qty > MAX_TRADE_QTY:
            return False, f"{speaker}: cannot offer more than {MAX_TRADE_QTY}x of a single item in one trade."
        total_offered = sum(int(v) for v in side['items'].values()) + len(forged_map) + int(count)
        if total_offered > MAX_TRADE_QTY * 4:
            return False, f"{speaker}: total offered items cannot exceed {MAX_TRADE_QTY * 4} per trade."
        available = sum(
            int(it.get('stack') or 1)
            for it in items
            if not it.get('equipped')
            and not str(it.get('craftId') or '').strip()
            and str(it.get('resref') or '').lower() == resref
        )
        if available < new_qty:
            return False, f"{speaker}: only {available}x unequipped {label} available."
        side['items'][resref] = new_qty
        self._reset_confirms(sess)
        return True, f"[TRADE] {speaker} added {count}x {label} (total {new_qty}; confirms reset)."

    def confirm(self, daemon, speaker: str, online_by_name: dict[str, dict]) -> tuple[bool, str]:
        sess = self.get_session(speaker)
        if sess is None:
            return False, f"{speaker}: no active trade."
        low = speaker.lower()
        side = sess['offers'][low]
        side['confirmed'] = True
        p1, p2 = sess['players']
        s1 = sess['offers'][p1.lower()]
        s2 = sess['offers'][p2.lower()]
        if not (s1['confirmed'] and s2['confirmed']):
            partner = self._partner(sess, speaker)
            return True, f"[TRADE] {speaker} locked offer. Waiting for {partner} to confirm."

        g1 = online_by_name.get(p1.lower())
        g2 = online_by_name.get(p2.lower())
        if g1 is None or g2 is None:
            self._reset_confirms(sess)
            return False, "[TRADE] Cannot finalize — both players must be online."

        t1 = _target_ref(g1, p1)
        t2 = _target_ref(g2, p2)

        # Pre-flight snapshot check before mutating either party.
        cmgr = getattr(daemon, 'craft_mgr', None)
        for pname, g_entry, offer in ((p1, g1, s1), (p2, g2, s2)):
            sc_offers = offer.get('schematics') or {}
            if sc_offers:
                if cmgr is None:
                    self._reset_confirms(sess)
                    return False, f"[TRADE ABORTED] Crafting vault unavailable for schematic transfer."
                with cmgr.lock:
                    cmgr._load_unlocked()
                    scrolls = cmgr._ensure_crafter_unlocked(pname)['schematic_scrolls']
                    for bp_id, qty in sc_offers.items():
                        if int(scrolls.get(bp_id) or 0) < int(qty):
                            self._reset_confirms(sess)
                            return False, f"[TRADE ABORTED] {pname} no longer holds {qty}x {bp_id}."
            try:
                cr, inv = inspect_inventory(daemon, g_entry, pname)
            except RuntimeError as err:
                self._reset_confirms(sess)
                return False, f"[TRADE ABORTED] Could not verify {pname} inventory ({err})."
            if cr < int(offer['credits']):
                self._reset_confirms(sess)
                return False, f"[TRADE ABORTED] {pname} no longer has {offer['credits']} cr."
            for rr, qty in offer['items'].items():
                have = sum(
                    int(it.get('stack') or 1)
                    for it in inv
                    if not it.get('equipped')
                    and not str(it.get('craftId') or '').strip()
                    and str(it.get('resref') or '').lower() == rr
                )
                if have < int(qty):
                    self._reset_confirms(sess)
                    return False, f"[TRADE ABORTED] {pname} no longer has {qty}x unequipped {rr}."
            for cid_f, frec in (offer.get('forged') or {}).items():
                cur_it = next(
                    (it for it in inv if not it.get('equipped') and str(it.get('craftId') or '').strip() == cid_f),
                    None,
                )
                if cur_it is None:
                    self._reset_confirms(sess)
                    return False, f"[TRADE ABORTED] {pname} no longer has unequipped {frec.get('name') or cid_f}."
                ok_meta, ferr, _ = _resolve_forged_item_metadata(daemon, cur_it, frec.get('name') or cid_f)
                if not ok_meta:
                    self._reset_confirms(sess)
                    return False, f"[TRADE ABORTED] {ferr}."

        # Execute debits & item removals first, recording inverse ops for atomic rollback.
        undo_ops: list[tuple] = []
        try:
            for pname, tref, offer in ((p1, t1, s1), (p2, t2, s2)):
                cr_off = int(offer['credits'])
                if cr_off > 0:
                    daemon._sandbox_op('grant', tref, 0, -cr_off, '-')
                    undo_ops.append(('grant', tref, cr_off, '-'))
                for rr, qty in offer['items'].items():
                    q = int(qty)
                    if q > 0:
                        tres = daemon._sandbox_op('take_item', tref, rr, q)
                        removed = int((tres or {}).get('removed') or 0)
                        if removed > 0:
                            undo_ops.append(('grant', tref, 0, ','.join([rr] * removed)))
                        if removed != q:
                            raise RuntimeError(f'take_item {pname} {rr} short ({removed}/{q})')
                for cid_f, frec in (offer.get('forged') or {}).items():
                    rr_f = str(frec.get('resref') or '').lower()
                    fspec = dict((frec.get('metadata') or {}).get('forge_spec') or {'resref': rr_f, 'craft_id': cid_f})
                    f_b64 = base64.b64encode(json.dumps(fspec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                    tres = daemon._sandbox_op('take_item', tref, rr_f, 1, cid_f)
                    removed = int((tres or {}).get('removed') or 0)
                    if removed != 1:
                        raise RuntimeError(f'take_item {pname} {cid_f} short ({removed}/1)')
                    undo_ops.append(('forge_item', tref, f_b64, cid_f))
                for bp_id, qty in (offer.get('schematics') or {}).items():
                    q = int(qty)
                    if q > 0:
                        if not cmgr.take_schematic_scroll(pname, bp_id, q):
                            raise RuntimeError(f'take_schematic {pname} {bp_id} failed')
                        undo_ops.append(('grant_scroll', pname, q, bp_id))

            # Deliver swapped credits & items to opposite sides.
            for recv_tref, recv_name, give_offer in ((t2, p2, s1), (t1, p1, s2)):
                cr_gain = int(give_offer['credits'])
                if cr_gain > 0:
                    daemon._sandbox_op('grant', recv_tref, 0, cr_gain, '-')
                    undo_ops.append(('grant', recv_tref, -cr_gain, '-'))
                for rr, qty in give_offer['items'].items():
                    q = int(qty)
                    if q > 0:
                        gres = daemon._sandbox_op('grant', recv_tref, 0, 0, ','.join([rr] * q))
                        added = list((gres or {}).get('items') or ())
                        if added:
                            undo_ops.append(('take_item', recv_tref, len(added), rr))
                        if len(added) != q or (gres or {}).get('skipped'):
                            raise RuntimeError(f'grant {recv_name} {rr} failed')
                for cid_f, frec in (give_offer.get('forged') or {}).items():
                    rr_f = str(frec.get('resref') or '').lower()
                    fspec = dict((frec.get('metadata') or {}).get('forge_spec') or {'resref': rr_f, 'craft_id': cid_f})
                    fspec['flags'] = int(fspec.get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                    f_b64 = base64.b64encode(json.dumps(fspec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                    fres = daemon._sandbox_op('forge_item', recv_tref, f_b64)
                    if not isinstance(fres, dict) or not fres.get('ok'):
                        raise RuntimeError(f'forge_item {recv_name} {cid_f} failed')
                    undo_ops.append(('take_forged', recv_tref, cid_f, rr_f))
                    if cmgr is not None:
                        with cmgr.lock:
                            cmgr._load_unlocked()
                            led = cmgr.data.get('crafted_ledger', {}).get(cid_f)
                            if isinstance(led, dict):
                                prev_state = (
                                    led.get('owner'),
                                    int(led.get('flags') or 0),
                                    bool(led.get('attuned')),
                                    str(led.get('attuned_by') or ''),
                                    float(led.get('attuned_at') or 0.0),
                                    str(led.get('pending_attune_by') or ''),
                                )
                                led['owner'] = recv_name
                                led['attuned'] = False
                                led['attuned_by'] = ''
                                led['attuned_at'] = 0.0
                                led['pending_attune_by'] = ''
                                led['flags'] = int(led.get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                                if isinstance(led.get('forge_spec'), dict):
                                    led['forge_spec']['flags'] = int(led['forge_spec'].get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                                cmgr._save_unlocked()
                                undo_ops.append(('ledger_owner', cid_f, prev_state, ''))
                for bp_id, qty in (give_offer.get('schematics') or {}).items():
                    q = int(qty)
                    if q > 0:
                        ok_s, err_s = cmgr.grant_schematic_scroll(recv_name, bp_id, q)
                        if not ok_s:
                            raise RuntimeError(err_s)
                        undo_ops.append(('take_scroll', recv_name, q, bp_id))
        except Exception as err:
            for kind, u_tref, u_n, u_arg in reversed(undo_ops):
                try:
                    if kind == 'grant':
                        daemon._sandbox_op('grant', u_tref, 0, u_n, u_arg)
                    elif kind == 'take_item':
                        daemon._sandbox_op('take_item', u_tref, u_arg, u_n)
                    elif kind == 'forge_item':
                        daemon._sandbox_op('forge_item', u_tref, u_n)
                    elif kind == 'take_forged':
                        daemon._sandbox_op('take_item', u_tref, u_arg, 1, u_n)
                    elif kind == 'ledger_owner' and cmgr is not None:
                        with cmgr.lock:
                            cmgr._load_unlocked()
                            led = cmgr.data.get('crafted_ledger', {}).get(u_tref)
                            if isinstance(led, dict):
                                if isinstance(u_n, tuple) and len(u_n) == 6:
                                    led['owner'] = u_n[0]
                                    led['flags'] = int(u_n[1])
                                    led['attuned'] = bool(u_n[2])
                                    led['attuned_by'] = str(u_n[3])
                                    led['attuned_at'] = float(u_n[4])
                                    led['pending_attune_by'] = str(u_n[5])
                                    if isinstance(led.get('forge_spec'), dict):
                                        led['forge_spec']['flags'] = int(u_n[1])
                                else:
                                    led['owner'] = u_n
                                cmgr._save_unlocked()
                    elif kind == 'grant_scroll' and cmgr is not None:
                        cmgr.grant_schematic_scroll(u_tref, u_arg, u_n)
                    elif kind == 'take_scroll' and cmgr is not None:
                        cmgr.take_schematic_scroll(u_tref, u_arg, u_n)
                except RuntimeError:
                    pass
            self._reset_confirms(sess)
            return False, f"[TRADE ROLLED BACK] {err}"

        self.clear_player(p1)
        return True, f"[TRADE COMPLETE] {p1} <-> {p2} exchange finalized cleanly!"


def respec_cost_for_level(level: int) -> int:
    lvl = max(1, int(level or 1))
    return max(250, min(5000, lvl * 250))


def respec_player(daemon, guest_entry: dict, speaker: str, *, confirm: bool = False) -> tuple[bool, str]:
    lvl = daemon._effective_level(guest_entry)
    cost = respec_cost_for_level(lvl)
    if not confirm:
        return True, (
            f"[RESPEC] {speaker}: Respec resets attributes/feats/powers to Level 1 while preserving XP & gear for {cost} cr. "
            "Confirm in the Comlink."
        )
    tref = _target_ref(guest_entry, speaker)
    try:
        credits, _ = inspect_inventory(daemon, guest_entry, speaker)
    except RuntimeError as err:
        return False, f"{speaker}: cannot verify credits ({err})."
    if credits < cost:
        return False, f"{speaker}: respec costs {cost} cr (you have {credits} cr)."

    try:
        daemon._sandbox_op('grant', tref, 0, -cost, '-')
    except RuntimeError as err:
        return False, f"{speaker}: payment failed ({err})."

    try:
        rres = daemon._sandbox_op('respec', tref)
        if not (rres or {}).get('ok'):
            raise RuntimeError('respec returned not ok')
    except RuntimeError as err:
        try:
            daemon._sandbox_op('grant', tref, 0, cost, '-')
        except RuntimeError:
            pass
        return False, f"{speaker}: respec failed ({err}) — refunded {cost} cr."

    prec = daemon._ensure_player(speaker, mark_dirty=True)
    prec['last_level'] = 1
    origins_mod.allow_background_respec(prec)
    unkeyed_note = ''
    cmgr = getattr(daemon, 'craft_mgr', None)
    if (
        cmgr is not None
        and getattr(getattr(daemon, 'config', None), 'gear_attunement_enabled', False)
        and hasattr(cmgr, 'enforce_level_cap_after_respec')
    ):
        unkeyed = cmgr.enforce_level_cap_after_respec(daemon, guest_entry, speaker, new_level=1)
        if unkeyed:
            unkeyed_note = f' [unkeyed {len(unkeyed)} items for Lv1 cap]'
    daemon._dirty_players.add(speaker)
    daemon._save_players()
    return True, f"[RESPEC] {speaker} paid {cost} cr and reset to Level 1 ({rres.get('base_class', 'Soldier')}) — XP & gear preserved!{unkeyed_note} Open Level Up to rebuild."
