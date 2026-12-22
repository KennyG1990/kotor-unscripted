"""Diegetic Vendor-Based MMO Trade (`MARKET-1` Consignment Shelves & `MARKET-2` Player Vendor NPCs).

Implements:
- `MARKET-1`: Rentable consignment shelf space & persistent owner ledgers on curated vanilla hub equipment vendors
  via per-client `ModMenuScreen` (`interact_register` -> `send_remote_menu`), plus anti-arbitrage NPC buyers.
- `MARKET-2`: Player-owned Vendor NPC deeds deployable in phased Stronghold/Ship Shop Hooks or finite weekly-rent
  City Bazaar Stall pads (with grace-period expiry reaping back into the owner's Vault) + Bazaar Directory.
"""
from __future__ import annotations

import base64
from contextlib import nullcontext
from dataclasses import dataclass
from functools import wraps
import json
import logging
import math
import os
from pathlib import Path
import random
import re
import sqlite3
import threading
import time
import weakref

from . import cluster_store as store_mod
from . import mmo_economy as econ
from . import sandbox as sandbox_mod
from . import settings_page, vendor_claims, vendor_expiry, vendor_purchase
from .society_sim.caravans import clamp_unit_float
from .crafting.rules_attunement import (
    strip_forge_spec_attuned,
    strip_forged_metadata_attuned,
    sync_forged_live_flags,
)
from .crafting_storage import CraftingConflict
from .mmo_server import admission, bank_state

SHELF_RENT_COST = 100
SHELF_LEASE_SEC = 7 * 86400
DEFAULT_SHELF_SLOTS = 6
MAX_SHELF_SLOTS = 8

VENDOR_DEED_COST = 750
MAX_VENDOR_DEEDS_PER_OWNER = 2
MAX_PLAYER_VENDOR_SLOTS = 12

BAZAAR_STALL_RENT_COST = 500
BAZAAR_STALL_LEASE_SEC = 7 * 86400
STALL_GRACE_SEC = vendor_expiry.STALL_GRACE_SEC
MAX_PUBLIC_STALLS_PER_OWNER = 1

MAX_ASKING_PRICE = 1_000_000
NPC_QUOTA_WINDOW_SEC = 86400
TERMINAL_LISTING_RETENTION_SEC = 14 * 86400.0
MAX_TERMINAL_LISTINGS = 500

NPC_BUYER_FLAVOR_NAMES: tuple[str, ...] = (
    'Rodian Spacer (NPC)',
    "Twi'lek Smuggler (NPC)",
    'Duros Navigator (NPC)',
    'Corellian Freighter Pilot (NPC)',
    'Sullustan Tech (NPC)',
    'Bith Cantina Patron (NPC)',
    'Ithorian Botanist (NPC)',
    'Selkath Envoy (NPC)',
)

SHORTAGE_NPC_BUYER_FLAVOR_NAMES: tuple[str, ...] = (
    'Emergency Med-Courier (NPC)',
    'Blockade Runner (NPC)',
    'Frontier Quartermaster (NPC)',
    'Outer Rim Salvage Factor (NPC)',
)


@dataclass(frozen=True)
class CuratedVendorSpec:
    zone_id: str
    vendor_id: str
    role: str
    name: str
    vanilla_hints: tuple[str, ...]
    pad_count: int = 6


CURATED_HUB_VENDORS: dict[str, CuratedVendorSpec] = {
    'tar_m02aa': CuratedVendorSpec(
        zone_id='tar_m02aa',
        vendor_id='hub_tar_m02aa',
        role='vc_tar_m02aa',
        name='Kebla Yurt',
        vanilla_hints=('kebla', 'yurt', 'equipment', 'merchant'),
        pad_count=6,
    ),
    'manm26ad': CuratedVendorSpec(
        zone_id='manm26ad',
        vendor_id='hub_manm26ad',
        role='vc_manm26ad',
        name='Ahto Docking Quartermaster',
        vanilla_hints=('customs', 'docking', 'quartermaster', 'merchant', 'vendor'),
        pad_count=6,
    ),
    'manm26aa': CuratedVendorSpec(
        zone_id='manm26aa',
        vendor_id='hub_manm26aa',
        role='vc_manm26aa',
        name='Ahto Equipment Broker',
        vanilla_hints=('tyvark', 'yortal', 'merchant', 'vendor', 'equip'),
        pad_count=6,
    ),
    'tat_m17ab': CuratedVendorSpec(
        zone_id='tat_m17ab',
        vendor_id='hub_tat_m17ab',
        role='vc_tat_m17ab',
        name='Anchorhead Port Factor',
        vanilla_hints=('docking', 'customs', 'czerka', 'merchant', 'vendor'),
        pad_count=6,
    ),
    'tat_m17aa': CuratedVendorSpec(
        zone_id='tat_m17aa',
        vendor_id='hub_tat_m17aa',
        role='vc_tat_m17aa',
        name='Anchorhead Equipment Factor',
        vanilla_hints=('cz-2', 'czerka', 'merchant', 'adum', 'vendor'),
        pad_count=6,
    ),
    '501ond': CuratedVendorSpec(
        zone_id='501ond',
        vendor_id='hub_501ond',
        role='vc_501ond',
        name='Iziz Spaceport Broker',
        vanilla_hints=('spaceport', 'broker', 'merchant', 'vendor', 'quartermaster'),
        pad_count=6,
    ),
    'danm13': CuratedVendorSpec(
        zone_id='danm13',
        vendor_id='hub_danm13',
        role='vc_danm13',
        name='Enclave Quartermaster',
        vanilla_hints=('crattis', 'yurkal', 'karal', 'quartermaster', 'merchant'),
        pad_count=6,
    ),
    'korr_m33aa': CuratedVendorSpec(
        zone_id='korr_m33aa',
        vendor_id='hub_korr_m33aa',
        role='vc_korr_m33aa',
        name='Mika Dorin',
        vanilla_hints=('mika', 'dorin', 'bindo', 'merchant', 'vendor'),
        pad_count=6,
    ),
    '301nar': CuratedVendorSpec(
        zone_id='301nar',
        vendor_id='hub_301nar',
        role='vc_301nar',
        name='Geeda Exchange Broker',
        vanilla_hints=('geeda', 'oondar', 'merchant', 'vendor', 'shop'),
        pad_count=6,
    ),
    '201tel': CuratedVendorSpec(
        zone_id='201tel',
        vendor_id='hub_201tel',
        role='vc_201tel',
        name='Citadel Equipment Broker',
        vanilla_hints=('dendis', 'dobo', 'samhan', 'merchant', 'vendor'),
        pad_count=6,
    ),
}

VENDOR_ID_TO_SPEC: dict[str, CuratedVendorSpec] = {
    spec.vendor_id: spec for spec in CURATED_HUB_VENDORS.values()
}

# Verified global K1+K2 .utc creature blueprints (replicated cleanly to all clients)
PLAYER_VENDOR_STYLES: dict[str, dict] = {
    'merchant': dict(
        label='Galactic Merchant',
        utc_tpl='n_commm',
        species_key='human',
    ),
    'armorer': dict(
        label='Armory Quartermaster',
        utc_tpl='n_mandalorian',
        species_key='zabrak',
    ),
    'quartermaster': dict(
        label='Enclave Quartermaster',
        utc_tpl='n_jedicounm',
        species_key='miraluka',
    ),
    'smuggler': dict(
        label='Exchange Smuggler',
        utc_tpl='n_smuggler',
        species_key='mirialan',
    ),
    'droid': dict(
        label='Broker Droid',
        utc_tpl='c_drdprot',
        species_key='droid',
    ),
    'twilek': dict(
        label="Twi'lek Purveyor",
        utc_tpl='n_twilekf',
        species_key='twilek_f',
    ),
    'rodian': dict(
        label='Rodian Outfitter',
        utc_tpl='n_rodian',
        species_key='rodian',
    ),
    'sith': dict(
        label='Dreshdae Arms Dealer',
        utc_tpl='n_sithappren',
        species_key='sith',
    ),
}


_ANSI_ESCAPE_RE = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')
_CTRL_CHAR_RE = re.compile(r'[\x00-\x1f\x7f]')


def _strip_control_chars(raw) -> str:
    txt = str(raw or '')
    txt = _ANSI_ESCAPE_RE.sub('', txt)
    return _CTRL_CHAR_RE.sub(' ', txt)


def _clean_int(raw, default: int = 0, *, low: int | None = None, high: int | None = None) -> int:
    if isinstance(raw, bool) or raw is None:
        val = int(default)
    elif isinstance(raw, int):
        val = raw
    elif isinstance(raw, float):
        val = int(raw) if math.isfinite(raw) else int(default)
    elif isinstance(raw, str):
        s = raw.strip()
        if not s:
            val = int(default)
        else:
            try:
                f = float(s)
                val = int(f) if math.isfinite(f) else int(default)
            except (TypeError, ValueError, OverflowError):
                val = int(default)
    else:
        try:
            val = int(raw)
        except (TypeError, ValueError, OverflowError):
            val = int(default)
    if low is not None:
        val = max(low, val)
    if high is not None:
        val = min(high, val)
    return val


def _clean_float(raw, default: float = 0.0) -> float:
    if isinstance(raw, bool) or raw is None:
        return float(default)
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return float(default)
    return val if math.isfinite(val) else float(default)


def _now_epoch(now_ts: float | None = None) -> float:
    if now_ts is not None:
        return _clean_float(now_ts, time.time())
    return time.time()


def _parse_positive_price(raw) -> tuple[int | None, str]:
    if isinstance(raw, bool):
        return None, 'price must be a finite integer between 1 and 1,000,000 cr'
    try:
        if isinstance(raw, str):
            s = raw.strip()
            if not s:
                return None, 'specify a asking price in credits'
            val_f = float(s)
        else:
            val_f = float(raw)
    except (TypeError, ValueError):
        return None, f"invalid price '{raw}'"
    if not math.isfinite(val_f):
        return None, 'price must be finite'
    val = int(val_f)
    if val != val_f or val < 1 or val > MAX_ASKING_PRICE:
        return None, f'price must be a whole number from 1 to {MAX_ASKING_PRICE:,} cr'
    return val, ''


def _cfg_int(daemon, attr: str, default: int, *, low: int = 0, high: int = 1_000_000) -> int:
    raw = getattr(getattr(daemon, 'config', None), attr, default)
    return _clean_int(raw, default, low=low, high=high)


def _zone_game_id(daemon, zone_id: str | None = None) -> str:
    zid = str(zone_id or getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    zspec = sandbox_mod.ZONE_BY_ID.get(zid)
    if zspec is not None:
        return str(zspec.game_id or 'k1').strip().lower()
    return str(getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1').strip().lower()


def commission_for(price: int, pct: int = 5) -> int:
    p = max(0, int(price))
    rate = max(0, min(25, int(pct)))
    if p <= 1 or rate <= 0:
        return 0
    fee = int(round((p * rate) / 100.0))
    return max(0, min(p - 1, fee))


def max_npc_bid(
    resref: str,
    *,
    game_id: str = 'k1',
    price_multiplier: float = 1.0,
    crafted_material_value: int = 0,
) -> int:
    """Upper bound on simulated NPC traveler offers (`max_npc_bid < live_buy_price` and `< craft_cost` across `0.25x..5.0x`)."""
    low = str(resref or '').strip().lower()
    if not low or econ.is_raid_restricted(low):
        return 0
    try:
        mult_raw = float(price_multiplier)
    except (TypeError, ValueError):
        mult_raw = 1.0
    if not math.isfinite(mult_raw):
        mult_raw = 1.0
    m = max(0.25, min(5.0, mult_raw))

    if low in econ.KOLTO_STARTER_CRYSTALS:
        # Medpac <= 96 + crystal <= 90 stays strictly below the 200 cr Kolto Crate cost at all multipliers.
        return max(1, min(90, int(round(90 * min(1.0, m)))))

    spec = next((it for it in econ.catalog_for_epoch(game_id) if it.resref.lower() == low), None)
    if spec is None:
        spec = econ._ITEM_BY_RESREF.get(low)
    spec_cap = None
    if spec is not None:
        live_buy = econ.buy_price_for(spec, price_multiplier=m)
        if live_buy <= 1:
            return 0
        spec_cap = min(int(math.floor(live_buy * 0.80)), live_buy - 1)
        if low in ('g_i_medeqpmnt02', 'g_i_medeqpmnt03', 'g_i_medeqpmnt04'):
            spec_cap = min(spec_cap, 96)

    from . import mmo_crafting as craft_mod
    cons_cap = craft_mod.CONSUMABLE_CAP_BY_RESREF.get(low)
    if cons_cap is not None and not (crafted_material_value and int(crafted_material_value) > 0):
        # Enforce max_qty * npc_unit_cap < craft_cost across all multipliers (0.25x..5.0x).
        scaled_cons = max(1, int(math.floor(int(cons_cap) * min(1.0, m))))
        return min(scaled_cons, spec_cap) if spec_cap is not None else scaled_cons

    if crafted_material_value and int(crafted_material_value) > 0:
        # Never allow crafting a cheap item to sell to NPC travelers above its credit sink across any multiplier
        craft_cap = max(1, min(2500, int(math.floor(int(crafted_material_value) * 0.70 * min(1.0, m)))))
        return min(craft_cap, spec_cap) if spec_cap is not None else craft_cap

    if spec_cap is not None:
        return max(1, spec_cap)

    base_sell = econ.sell_value_for(low, game_id=game_id, price_multiplier=m)
    fallback_bid = max(1, int(round(base_sell * 1.40)))
    if low in ('g_i_medeqpmnt02', 'g_i_medeqpmnt03', 'g_i_medeqpmnt04'):
        return min(96, fallback_bid)
    return fallback_bid


def bounded_shortage_npc_bid_cap(
    resref: str,
    *,
    game_id: str = 'k1',
    price_multiplier: float = 1.0,
    crafted_material_value: int = 0,
    shortage_index: float = 0.0,
) -> int:
    """Single-authority anti-arbitrage NPC offer cap under freight shortage (strictly `<= max_npc_bid`)."""
    # Sanitize extreme/NaN/Inf/negative shortage telemetry, then return exact `max_npc_bid` ceiling.
    _ = clamp_unit_float(shortage_index, 0.0)
    return max_npc_bid(
        resref,
        game_id=game_id,
        price_multiplier=price_multiplier,
        crafted_material_value=crafted_material_value,
    )


def _craft_mgr_for(daemon):
    return getattr(daemon, 'craft_mgr', None)


def _take_marketable_asset(daemon, guest_entry: dict, speaker: str, tref: str, query: str, *, held_lock=None):
    """Take one tradeable item, forged craft (by craftId), sub-component (sc*), essence, or schematic scroll safely."""
    q = str(query or '').strip()
    if q and econ.is_raid_restricted(q):
        return False, '', f"'{q}' is Bind-on-Pickup and cannot be listed or traded", {}
    cmgr = _craft_mgr_for(daemon)
    cmgr_lock_held = cmgr is not None and held_lock is cmgr.lock
    cmgr_guard = nullcontext() if (cmgr is None or cmgr_lock_held) else cmgr.lock
    if cmgr is not None and q:
        qlow = q.lower()
        with cmgr_guard:
            cmgr._load_unlocked()
            rec = cmgr._ensure_crafter_unlocked(speaker)
            sub_idx = next((i for i, s in enumerate(rec['subcomponents']) if str(s.get('sub_id') or '').lower() == qlow), None)
            if sub_idx is not None:
                sub = dict(rec['subcomponents'].pop(sub_idx))
                cmgr._save_unlocked()
                from . import mmo_crafting as craft_mod
                rcp = craft_mod.SUBCOMPONENT_RECIPES.get(sub.get('kind') or '') or {}
                meta = {
                    'craft_kind': 'subcomponent',
                    'subcomponent': sub,
                    'material_value': int(rcp.get('craft_cost') or 55),
                }
                return True, 'g_i_parts01', f"{sub['name']} (Q{sub['quality']})", meta
            if qlow in rec['essences'] and int(rec['essences'].get(qlow) or 0) > 0:
                from . import mmo_crafting as craft_mod
                ess_spec = craft_mod.AUGMENT_ESSENCES.get(qlow)
                if ess_spec and ess_spec.get('bind_on_pickup'):
                    return False, '', f"{ess_spec['name']} is bound to you and cannot be traded", {}
                if ess_spec:
                    rec['essences'][qlow] = int(rec['essences'][qlow]) - 1
                    cmgr._save_unlocked()
                    meta = {
                        'craft_kind': 'essence',
                        'essence_id': qlow,
                        'material_value': int(ess_spec.get('npc_value_cap') or 80),
                    }
                    return True, 'g_i_parts01', ess_spec['name'], meta
            if qlow.startswith('blueprint_'):
                from . import mmo_crafting as craft_mod
                bp_id, slug = cmgr._normalize_schematic_scroll_id(qlow)
                if bp_id and int(rec['schematic_scrolls'].get(bp_id) or 0) > 0:
                    have_sc = int(rec['schematic_scrolls'].get(bp_id) or 0)
                    if have_sc == 1:
                        rec['schematic_scrolls'].pop(bp_id, None)
                    else:
                        rec['schematic_scrolls'][bp_id] = have_sc - 1
                    cmgr._save_unlocked()
                    v_spec = craft_mod.VARIANT_SCHEMATICS[slug]
                    meta = {
                        'craft_kind': 'schematic',
                        'blueprint_id': bp_id,
                        'material_value': 120,
                    }
                    return True, 'g_i_parts01', f"Schematic: {v_spec['name']}", meta

    try:
        _, items = econ.inspect_inventory(daemon, guest_entry, speaker)
    except RuntimeError as rerr:
        return False, '', f'cannot read backpack ({rerr})', {}

    unequipped = [it for it in items if isinstance(it, dict) and not it.get('equipped')]
    match = next(
        (it for it in unequipped if str(it.get('craftId') or '').lower() == q.lower() and q),
        None,
    )
    if match is None:
        plain = [it for it in items if isinstance(it, dict) and not str(it.get('craftId') or '').strip()]
        match, reason = econ.find_backpack_match(plain, q)
        if match is None:
            crafted_by_name = [
                it for it in unequipped
                if str(it.get('craftId') or '').strip()
                and str(it.get('name') or '').strip().lower() == q.lower()
            ]
            if len(crafted_by_name) == 1:
                match = crafted_by_name[0]
            else:
                return False, '', reason, {}

    resref = str(match.get('resref') or '').strip().lower()
    if econ.is_raid_restricted(resref):
        return False, '', f"'{econ.display_name_for(match)}' is Bind-on-Pickup and cannot be traded", {}

    craft_id = str(match.get('craftId') or '').strip()
    meta = dict(match.get('metadata')) if isinstance(match.get('metadata'), dict) else {}
    if craft_id:
        spec = None
        if cmgr is not None:
            with cmgr_guard:
                cmgr._load_unlocked()
                led = cmgr.data['crafted_ledger'].get(craft_id)
                if isinstance(led, dict):
                    bound_to = str(led.get('bound_to') or '').strip()
                    if bound_to:
                        return False, '', f"'{econ.display_name_for(match)}' is bound to {bound_to} and cannot be traded or listed", {}
                    spec = led.get('forge_spec')
                    meta.setdefault('material_value', int(led.get('material_value') or 300))
        if not isinstance(spec, dict):
            spec = {
                'resref': resref,
                'craft_id': craft_id,
                'name': str(match.get('name') or econ.display_name_for(match))[:64],
                'maker_mark': str(match.get('makerMark') or '')[:64],
                'durability': int(match.get('durability') if match.get('durability') is not None else 100),
                'flags': int(match.get('craftFlags') or 0),
                'equip': False,
                'props': [],
            }
            meta.setdefault('material_value', 300)
        spec = strip_forge_spec_attuned(spec)
        if match.get('durability') is not None:
            spec['durability'] = int(match.get('durability'))
        if 'flags' in spec or type(match.get('craftFlags')) is int or spec.get('requires_attunement') is True:
            spec['flags'] = sync_forged_live_flags(spec, match.get('craftFlags'))
        spec['equip'] = False
        meta['craft_kind'] = 'forged'
        meta['craft_id'] = craft_id
        meta['makers_mark'] = str(match.get('makerMark') or spec.get('maker_mark') or '')
        meta['forge_spec'] = spec

    try:
        targs = [tref, resref, 1] + ([craft_id] if craft_id else [])
        tres = daemon._sandbox_op('take_item', *targs)
        removed = int((tres or {}).get('removed') or 0)
        if removed != 1:
            if removed > 0 and not craft_id:
                try:
                    daemon._sandbox_op('grant', tref, 0, 0, ','.join([resref] * removed))
                except RuntimeError:
                    pass
            return False, '', f'could not remove {resref} from backpack', {}
    except RuntimeError as terr:
        return False, '', f'cannot take item ({terr})', {}

    if cmgr is not None and craft_id:
        cmgr.clear_item_attunement(craft_id, reason='listed', lock_held=cmgr_lock_held)

    return True, resref, econ.display_name_for(match), meta


def _deliver_listing_item(
    daemon,
    recipient: str,
    tref: str,
    resref: str,
    metadata: dict | None,
    *,
    held_lock=None,
) -> tuple[bool, str]:
    """Deliver a sold/reclaimed/vaulted vanilla item, forged item, sub-component, or Augment Essence."""
    meta = metadata if isinstance(metadata, dict) else {}
    kind = str(meta.get('craft_kind') or '')
    cmgr = _craft_mgr_for(daemon)
    cmgr_lock_held = cmgr is not None and held_lock is cmgr.lock
    cmgr_guard = nullcontext() if (cmgr is None or cmgr_lock_held) else cmgr.lock

    if kind == 'subcomponent':
        sub = meta.get('subcomponent')
        if cmgr is None or not isinstance(sub, dict):
            return False, 'crafting manager unavailable for sub-component delivery'
        with cmgr_guard:
            cmgr._load_unlocked()
            rec = cmgr._ensure_crafter_unlocked(recipient)
            if len(rec['subcomponents']) >= 36:
                return False, f"{recipient}'s sub-component locker is full"
            rec['subcomponents'].append(dict(sub))
            cmgr._save_unlocked()
        return True, ''

    if kind == 'essence':
        eid = str(meta.get('essence_id') or '')
        if cmgr is None or not eid:
            return False, 'crafting manager unavailable for essence delivery'
        ok, emsg = cmgr.grant_essence(recipient, eid, 1, lock_held=cmgr_lock_held)
        return ok, '' if ok else emsg

    if kind == 'schematic':
        bp_id = str(meta.get('blueprint_id') or '')
        if cmgr is None or not bp_id:
            return False, 'crafting manager unavailable for schematic delivery'
        ok, smsg = cmgr.grant_schematic_scroll(recipient, bp_id, 1, lock_held=cmgr_lock_held)
        return ok, '' if ok else smsg

    if kind == 'forged' and isinstance(meta.get('forge_spec'), dict):
        spec = strip_forge_spec_attuned(meta['forge_spec'])
        b64 = base64.b64encode(json.dumps(spec, separators=(',', ':'), allow_nan=False).encode('utf-8')).decode('ascii')
        try:
            fres = daemon._sandbox_op('forge_item', tref, b64)
            if isinstance(fres, dict) and fres.get('ok'):
                return True, ''
            return False, f"forge_item failed for '{resref}'"
        except RuntimeError as err:
            return False, str(err)

    try:
        gres = daemon._sandbox_op('grant', tref, 0, 0, resref)
        added = list((gres or {}).get('items') or ())
        skipped = list((gres or {}).get('skipped') or ())
        if len(added) == 1 and not skipped:
            return True, ''
        if added:
            try:
                daemon._sandbox_op('take_item', tref, resref, len(added))
            except RuntimeError:
                pass
        return False, f"'{resref}' could not be delivered in this zone"
    except RuntimeError as err:
        return False, str(err)


def _curated_spec_for_daemon(daemon, vendor_id: str | None = None) -> CuratedVendorSpec | None:
    if vendor_id:
        spec = VENDOR_ID_TO_SPEC.get(str(vendor_id).strip().lower())
        if spec is not None:
            return spec
    zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    return CURATED_HUB_VENDORS.get(zid)


def _vendor_item_label(resref: str, name: str | None = None, metadata: dict | None = None) -> str:
    base = str(name or '').strip()
    if not base:
        base = econ.display_name_for({'resref': resref})
    meta = metadata if isinstance(metadata, dict) else {}
    oc = int(meta.get('overclock') or 0)
    maker = str(meta.get('makers_mark') or '').strip()
    suffix = ''
    if oc > 0:
        suffix += f' +{oc}'
    if maker:
        short_maker = (
            maker[10:].split(' - ')[0].strip()
            if maker.lower().startswith('forged by ')
            else maker
        )
        suffix += f' [{short_maker[:12]}]'
    return f'{base}{suffix}'


class VendorManager:
    """Thread/cluster-safe persistent registry for consignment shelves, personal Vendor NPCs, ledgers & NPC buyers."""

    _PAUSED_MSG = '[BAZAAR] Vendor updates paused. Check market storage and retry.'

    def __init__(self, server_dir, *, lock=None, cluster_store=None, daemon=None):
        self.server_dir = Path(server_dir)
        self.lock = lock if lock is not None else threading.RLock()
        self._daemon = weakref.ref(daemon) if daemon is not None else None
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.server_dir, lock=self.lock, keep_open=False)
        )
        self.data: dict = self._empty_state()
        self._revision = None
        self._paused = False
        self._load()

    def _nested(self) -> bool:
        return store_mod.transaction_held(self.lock) or store_mod.transaction_held(self.cluster_store.lock)

    @staticmethod
    def _transit_blocked(daemon, speaker: str) -> tuple[bool, str] | None:
        if admission.service_blocked(daemon, speaker):
            return False, f'{speaker}: hyperspace transit in progress - vendor services unavailable until arrival.'
        return None

    def _pause(self) -> None:
        self._revision = None
        if not self._paused:
            logging.getLogger(__name__).warning(self._PAUSED_MSG)
            self._paused = True

    @staticmethod
    def _same_listing(saved: dict | None, expected: dict) -> bool:
        return (
            isinstance(saved, dict)
            and saved.get('listing_id') == expected.get('listing_id')
            and saved.get('store_kind') == expected.get('store_kind')
            and saved.get('vendor_id') == expected.get('vendor_id')
            and saved.get('owner_lower') == expected.get('owner_lower')
            and saved.get('resref') == expected.get('resref')
            and saved.get('asking_price') == expected.get('asking_price')
            and saved.get('listed_at') == expected.get('listed_at')
        )

    def _vendors_path(self) -> Path:
        return self.server_dir / 'vendors.json'

    @staticmethod
    def _empty_state() -> dict:
        return {
            'version': 1,
            'next_listing_id': 1,
            'next_vendor_id': 1,
            'shelves': {},
            'player_vendors': {},
            'listings': {},
            'npc_quota': {},
            'payout_history': [],
        }

    @staticmethod
    def _atomic_write_json(path: Path, payload: dict) -> None:
        tmp = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            nonce = f'{os.getpid()}.{threading.get_ident()}'
            tmp = path.with_name(f'{path.name}.{nonce}.tmp')
            with tmp.open('w', encoding='utf-8') as f:
                f.write(json.dumps(payload, indent=2, allow_nan=False))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            tmp = None
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _load_unlocked(self, *, recover=True, strict=True) -> dict:
        state = self._empty_state()
        raw, rev = (
            self.cluster_store.load_vendors_unlocked(strict=strict, with_revision=True)
            if (self.cluster_store.lock is self.lock)
            else self.cluster_store.load_vendors(strict=strict, with_revision=True)
        )
        if isinstance(raw, dict):
            for key in ('shelves', 'player_vendors', 'listings', 'npc_quota'):
                if isinstance(raw.get(key), dict):
                    state[key] = raw[key]
            if isinstance(raw.get('payout_history'), list):
                state['payout_history'] = raw['payout_history'][-200:]
            try:
                state['next_listing_id'] = max(1, int(raw.get('next_listing_id') or 1))
            except (TypeError, ValueError):
                pass
            try:
                state['next_vendor_id'] = max(1, int(raw.get('next_vendor_id') or 1))
            except (TypeError, ValueError):
                pass
        self.data = state
        self._revision = rev if strict else None
        self._paused = not strict
        if recover:
            vendor_purchase.settle_deliveries(self)
        return self.data

    def _load_menu_preview_unlocked(self) -> dict:
        try:
            return self._load_unlocked(recover=False, strict=True)
        except store_mod.UnreadableMarket:
            res = self._load_unlocked(recover=False, strict=False)
            self._pause()
            return res
        except (sqlite3.Error, OSError):
            self._pause()
            return self.data

    def _load(self) -> dict:
        if self._nested():
            return self.data
        with self.lock:
            try:
                return self._load_unlocked(recover=True, strict=True)
            except store_mod.UnreadableMarket:
                # Keep the server bootable for targeted recovery. Ordinary
                # operations must not start from a partial view.
                res = self._load_unlocked(recover=False, strict=False)
                self._pause()
                return res
            except (sqlite3.Error, OSError):
                self._pause()
                return self.data

    def _save_unlocked(self) -> None:
        if self._paused:
            raise store_mod.UnreadableMarket(self._PAUSED_MSG)
        expected, self._revision = self._revision, None
        with vendor_purchase._transaction(self):
            vendor_claims.check_revisions(self.cluster_store, self.data)
            self._revision = self.cluster_store.save_vendors_unlocked(self.data, expected=expected)

    def _alloc_listing_id(self) -> str:
        idx = int(self.data.get('next_listing_id') or 1)
        self.data['next_listing_id'] = idx + 1
        return f'L{idx:04d}'

    def _alloc_vendor_id(self) -> str:
        idx = int(self.data.get('next_vendor_id') or 1)
        self.data['next_vendor_id'] = idx + 1
        return f'v{idx:04d}'

    def _active_count_for_vendor_owner(self, vendor_id: str, owner_lower: str) -> int:
        return sum(
            1
            for rec in self.data['listings'].values()
            if isinstance(rec, dict)
            and rec.get('vendor_id') == vendor_id
            and rec.get('owner_lower') == owner_lower
            and rec.get('status') in ('listed', 'purchase_pending', 'delivered')
        )

    def _active_count_for_vendor(self, vendor_id: str) -> int:
        return sum(
            1
            for rec in self.data['listings'].values()
            if isinstance(rec, dict)
            and rec.get('vendor_id') == vendor_id
            and rec.get('status') in ('listed', 'purchase_pending', 'delivered')
        )

    def _get_or_create_shelf(self, vendor_id: str, owner: str) -> dict | None:
        shelves = self.data['shelves'].setdefault(vendor_id, {})
        rec = shelves.get(owner.lower())
        return rec if isinstance(rec, dict) else None

    @staticmethod
    def _npc_quota_used(events: list, now_ts: float) -> tuple[int, int, list]:
        cutoff = _clean_float(now_ts, 0.0) - NPC_QUOTA_WINDOW_SEC
        recent = [
            ev for ev in (events or ())
            if isinstance(ev, dict) and _clean_float(ev.get('ts'), -1e18) >= cutoff
        ]
        used_items = len(recent)
        used_credits = sum(_clean_int(ev.get('credits'), 0, low=0) for ev in recent)
        return used_items, used_credits, recent

    def _store_item_in_player_vault_unlocked(self, daemon, owner: str, resref: str, name: str, metadata: dict | None = None) -> bool:
        """Store an unsold item inside owner's persistent Vault (`bank_items`) if space remains."""
        prec = daemon._ensure_player(owner)
        clean_meta = strip_forged_metadata_attuned(metadata) if metadata else None
        if ('bank_pending' in prec or not bank_state.readable(prec)
                or not bank_state.valid_item(dict(resref=resref, metadata={} if clean_meta is None else clean_meta))):
            return False
        bitems = prec.setdefault('bank_items', [])
        rr = str(resref or '').strip().lower()
        existing = next(
            (b for b in bitems if str(b.get('resref') or '').lower() == rr and not (clean_meta or {}) and not b.get('metadata')),
            None,
        )
        if existing is not None:
            existing['count'] = _clean_int(existing.get('count'), 1, low=1) + 1
        elif len(bitems) < econ.max_bank_slots_for(prec):
            entry = {'resref': rr, 'name': name or rr, 'count': 1}
            if clean_meta:
                entry['metadata'] = clean_meta
            bitems.append(entry)
        else:
            return False
        daemon._dirty_players.add(owner)
        daemon._save_players(names=[owner])
        return True

    def rent_shelf(
        self,
        daemon,
        guest_entry: dict,
        speaker: str,
        vendor_id: str | None = None,
        *,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, speaker)) is not None:
            return blk
        ts = _now_epoch(now_ts)
        spec = _curated_spec_for_daemon(daemon, vendor_id)
        if spec is None:
            return False, f"{speaker}: no consignment equipment vendor in zone '{getattr(getattr(daemon, 'zone', None), 'zone_id', '?')}'."

        if self._nested():
            return False, self._PAUSED_MSG

        tref = econ._target_ref(guest_entry, speaker)
        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            try:
                credits, _ = econ.inspect_inventory(daemon, guest_entry, speaker)
            except RuntimeError as err:
                return False, f'{speaker}: cannot read wallet ({err}).'
            if credits < SHELF_RENT_COST:
                return False, f'{speaker}: renting {spec.name} consignment shelf costs {SHELF_RENT_COST} cr (you have {credits} cr).'

            vshelves = self.data['shelves'].setdefault(spec.vendor_id, {})
            existing = vshelves.get(speaker.lower())
            if (existing or {}).get('pending_payout'):
                return False, f'{speaker}: previous payout needs review before shelf renewal.'
            base_exp = max(ts, _clean_float((existing or {}).get('expires_at'), 0.0))
            slots = _clean_int((existing or {}).get('slots'), DEFAULT_SHELF_SLOTS, low=1, high=MAX_SHELF_SLOTS)

            try:
                daemon._sandbox_op('grant', tref, 0, -SHELF_RENT_COST, '-')
            except RuntimeError as err:
                return False, f'{speaker}: shelf payment failed ({err}).'

            new_rec = {
                'owner': speaker,
                'slots': slots,
                'rented_at': _clean_float((existing or {}).get('rented_at'), 0.0) or ts,
                'expires_at': base_exp + SHELF_LEASE_SEC,
                'accrued_credits': _clean_int((existing or {}).get('accrued_credits'), 0, low=0),
            }
            vshelves[speaker.lower()] = new_rec
            try:
                self._save_unlocked()
            except Exception:
                self._pause()
                if isinstance(existing, dict):
                    vshelves[speaker.lower()] = existing
                else:
                    vshelves.pop(speaker.lower(), None)
                try:
                    daemon._sandbox_op('grant', tref, 0, SHELF_RENT_COST, '-')
                except RuntimeError:
                    pass
                return False, f'{speaker}: could not save shelf lease — refunded {SHELF_RENT_COST} cr; retry.'

        days = int(round((new_rec['expires_at'] - ts) / 86400.0))
        return True, (
            f'[VENDOR] {speaker} rented {slots} consignment slots at {spec.name} '
            f'(-{SHELF_RENT_COST} cr, active ~{max(1, days)}d).'
        )

    def consign_item(
        self,
        daemon,
        guest_entry: dict,
        speaker: str,
        query: str,
        asking_price,
        *,
        vendor_id: str | None = None,
        metadata: dict | None = None,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, speaker)) is not None:
            return blk
        ts = _now_epoch(now_ts)
        spec = _curated_spec_for_daemon(daemon, vendor_id)
        if spec is None:
            return False, f'{speaker}: visit a hub city equipment vendor to consign items.'
        price, err = _parse_positive_price(asking_price)
        if price is None:
            return False, f'{speaker}: {err}.'

        if self._nested():
            return False, self._PAUSED_MSG

        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            shelf = self._get_or_create_shelf(spec.vendor_id, speaker)
            if shelf is None:
                return False, f"{speaker}: rent shelf space at {spec.name} first."
            if _clean_float(shelf.get('expires_at'), 0.0) <= ts:
                return False, f"{speaker}: your {spec.name} shelf lease expired — renew it at the vendor."
            active_n = self._active_count_for_vendor_owner(spec.vendor_id, speaker.lower())
            max_slots = _clean_int(shelf.get('slots'), DEFAULT_SHELF_SLOTS, low=1, high=MAX_SHELF_SLOTS)
            if active_n >= max_slots:
                return False, f'{speaker}: all {max_slots} shelf slots at {spec.name} are occupied.'

            tref = econ._target_ref(guest_entry, speaker)
            ok_take, resref, disp_name, taken_meta = _take_marketable_asset(
                daemon, guest_entry, speaker, tref, query, held_lock=self.lock
            )
            if not ok_take:
                return False, f'{speaker}: {disp_name}.'

            lid = self._alloc_listing_id()
            meta = dict(taken_meta)
            if isinstance(metadata, dict):
                meta.update(metadata)
            label = _vendor_item_label(resref, disp_name, meta)
            new_listing = {
                'listing_id': lid,
                'store_kind': 'consignment',
                'vendor_id': spec.vendor_id,
                'vendor_name': spec.name,
                'zone_id': spec.zone_id,
                'owner': speaker,
                'owner_lower': speaker.lower(),
                'resref': resref,
                'name': label,
                'asking_price': price,
                'listed_at': ts,
                'status': 'listed',
                'buyer_label': '',
                'commission_paid': 0,
                'net_payout': 0,
                'sold_at': 0.0,
                'metadata': meta,
            }
            self.data['listings'][lid] = new_listing
            try:
                vendor_purchase.save_listing(self, daemon, speaker)
            except Exception:
                try:
                    self._load_unlocked(recover=False, strict=True)
                except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                    self._pause()
                if not self._paused and self._same_listing(self.data['listings'].get(lid), new_listing):
                    return False, f'{speaker}: check listing {lid} before retrying.'
                returned, _ = _deliver_listing_item(daemon, speaker, tref, resref, meta, held_lock=self.lock)
                if not returned:
                    return False, f'{speaker}: listing failed. Item return needs review.'
                return False, f'{speaker}: failed saving consignment — item returned; retry.'

        return True, f'[VENDOR] {speaker} consigned {label} at {spec.name} for {price} cr ({lid}).'

    def browse_vendor_stock(self, vendor_id: str) -> list[dict]:
        if self._nested():
            return []
        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return []
            items = [
                dict(rec)
                for rec in self.data['listings'].values()
                if isinstance(rec, dict)
                and rec.get('vendor_id') == vendor_id
                and rec.get('status') == 'listed'
            ]
        items.sort(key=lambda r: (float(r.get('listed_at') or 0.0), str(r.get('listing_id') or '')))
        return items

    def get_owner_ledger(self, owner: str, *, vendor_id: str | None = None) -> dict:
        low = str(owner or '').strip().lower()
        if self._nested():
            return {'listings': [], 'accrued_credits': 0, 'by_vendor': {}, 'claim_items': []}
        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return {'listings': [], 'accrued_credits': 0, 'by_vendor': {}, 'claim_items': []}
            entries = [
                dict(rec)
                for rec in self.data['listings'].values()
                if isinstance(rec, dict)
                and rec.get('owner_lower') == low
                and (vendor_id is None or rec.get('vendor_id') == vendor_id)
            ]
            entries.sort(key=lambda r: float(r.get('listed_at') or 0.0), reverse=True)

            accrued_by_vendor: dict[str, int] = {}
            claim_items: list[dict] = []
            for vid, vshelves in self.data['shelves'].items():
                if vendor_id is not None and vid != vendor_id:
                    continue
                if isinstance(vshelves, dict) and isinstance(vshelves.get(low), dict):
                    amt = int(vshelves[low].get('accrued_credits') or 0)
                    if amt > 0:
                        accrued_by_vendor[vid] = amt

            for vid, pven in self.data['player_vendors'].items():
                if vendor_id is not None and vid != vendor_id:
                    continue
                if isinstance(pven, dict) and str(pven.get('owner_lower') or '') == low:
                    amt = int(pven.get('accrued_credits') or 0)
                    if amt > 0:
                        accrued_by_vendor[vid] = amt
                    for ci in pven.get('claim_items') or ():
                        if isinstance(ci, dict):
                            claim_items.append(dict(ci, vendor_id=vid))

            total_accrued = sum(accrued_by_vendor.values())
        return {
            'listings': entries,
            'accrued_credits': total_accrued,
            'by_vendor': accrued_by_vendor,
            'claim_items': claim_items,
        }

    def buy_from_vendor(
        self,
        daemon,
        guest_entry: dict,
        buyer: str,
        listing_id: str,
        *,
        expected_vendor_id: str | None = None,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, buyer)) is not None:
            return blk
        if self._nested():
            return False, self._PAUSED_MSG
        ts = _now_epoch(now_ts)
        lid = str(listing_id or '').strip()
        comm_pct = _cfg_int(daemon, 'vendor_commission_pct', 5, low=0, high=25)

        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            rec = self.data['listings'].get(lid)
            if not isinstance(rec, dict) or rec.get('status') != 'listed':
                return False, f"{buyer}: listing '{lid}' is no longer available."
            if expected_vendor_id and rec.get('vendor_id') != expected_vendor_id:
                return False, f"{buyer}: '{lid}' does not belong to this vendor."
            if str(rec.get('owner_lower') or '') == buyer.lower():
                return False, f'{buyer}: cannot buy your own listing (use Reclaim instead).'

            vid = str(rec.get('vendor_id') or '')
            if rec.get('store_kind') == 'player_vendor':
                pven_chk = self.data['player_vendors'].get(vid)
                if vendor_expiry.expired(pven_chk, ts):
                    return False, f"{buyer}: this stall has expired."
                if not isinstance(pven_chk, dict) or pven_chk.get('deployment_type') == 'packed':
                    return False, f"{buyer}: vendor '{vid}' is currently packed and not accepting purchases."

            price = _clean_int(rec.get('asking_price'), 0)
            if price < 1:
                return False, f'{buyer}: invalid listing price.'
            tref = econ._target_ref(guest_entry, buyer)
            fee = commission_for(price, comm_pct)

            def _deliver_under_lock(dm, recipient, target_ref, rr, md):
                return _deliver_listing_item(dm, recipient, target_ref, rr, md, held_lock=self.lock)

            return vendor_purchase.purchase(
                self, daemon, rec, buyer, tref, price, fee, comm_pct, ts,
                DEFAULT_SHELF_SLOTS, _deliver_under_lock,
            )

    def reclaim_unsold(
        self,
        daemon,
        guest_entry: dict,
        speaker: str,
        listing_id: str,
        *,
        vendor_id: str | None = None,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, speaker)) is not None:
            return blk
        if self._nested():
            return False, self._PAUSED_MSG
        ts = _now_epoch(now_ts)
        lid = str(listing_id or '').strip()
        tref = econ._target_ref(guest_entry, speaker)

        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            rec = self.data['listings'].get(lid)
            if not isinstance(rec, dict):
                return False, f"{speaker}: listing '{lid}' not found."
            if vendor_id and rec.get('vendor_id') != vendor_id:
                return False, f"{speaker}: listing '{lid}' belongs to another vendor."
            if str(rec.get('owner_lower') or '') != speaker.lower():
                return False, f"{speaker}: only owner {rec.get('owner')} can reclaim '{lid}'."
            prev_status = rec.get('status')
            if prev_status not in ('listed', 'expired'):
                return False, f"{speaker}: '{lid}' cannot be reclaimed (status={prev_status})."

            resref = str(rec.get('resref') or '').strip().lower()
            rec['status'] = 'reclaimed'
            rec['reclaimed_at'] = ts
            try:
                self._save_unlocked()
            except Exception:
                self._pause()
                rec['status'] = prev_status
                rec.pop('reclaimed_at', None)
                return False, self._PAUSED_MSG

            ok_rec, rerr = _deliver_listing_item(
                daemon, speaker, tref, resref, rec.get('metadata'), held_lock=self.lock
            )
            if not ok_rec:
                rec['status'] = prev_status
                rec.pop('reclaimed_at', None)
                try:
                    self._save_unlocked()
                except Exception:
                    self._pause()
                return False, f'{speaker}: reclaim failed ({rerr}) — kept safely on vendor.'

        return True, f"[VENDOR] {speaker} reclaimed {rec.get('name') or resref} ({lid})."

    def collect_earnings(
        self,
        daemon,
        guest_entry: dict,
        speaker: str,
        vendor_id: str | None = None,
        *,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, speaker)) is not None:
            return blk
        ts = _now_epoch(now_ts)
        vid = str(vendor_id or '').strip()
        if not vid:
            spec = _curated_spec_for_daemon(daemon)
            if spec is None:
                return False, f'{speaker}: specify a vendor ID or talk to a hub vendor.'
            vid = spec.vendor_id

        tref = econ._target_ref(guest_entry, speaker)
        low = speaker.lower()
        if (store_mod.transaction_held(self.lock) or store_mod.transaction_held(self.cluster_store.lock)
                or store_mod.transaction_held(getattr(daemon, 'shared_players_lock', None))):
            return False, f'{speaker}: collect after the current save.'

        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            target_kind = 'consignment'
            holder: dict | None = None
            display_vendor = vid

            pv_key = next(
                (k for k in self.data['player_vendors'] if str(k).lower() == vid.lower()),
                None,
            )
            if pv_key is not None:
                target_kind = 'player_vendor'
                vid = pv_key
                pven = self.data['player_vendors'][pv_key]
                if not isinstance(pven, dict) or str(pven.get('owner_lower') or '') != low:
                    return False, f'{speaker}: only {pven.get("owner", "the owner")} can collect from {vid}.'
                holder = pven
                display_vendor = str(pven.get('name') or vid)
            else:
                spec = VENDOR_ID_TO_SPEC.get(vid.lower())
                if spec is not None:
                    vid = spec.vendor_id
                    display_vendor = spec.name
                vshelves = self.data['shelves'].get(vid) or {}
                holder = vshelves.get(low)
                if not isinstance(holder, dict):
                    return False, f'{speaker}: you have no shelf earnings on {display_vendor}.'

            accrued = int(holder.get('accrued_credits') or 0)
            claim_list = holder.get('claim_items', []) if target_kind == 'player_vendor' else []
            if not vendor_claims.ready(holder, speaker):
                return False, f'{speaker}: returned items need review on {display_vendor}.'
            if holder.get('pending_payout'):
                return False, f'{speaker}: previous payout needs review on {display_vendor}.'
            if accrued <= 0 and not claim_list:
                return False, f'{speaker}: 0 cr waiting for collection on {display_vendor}.'
            paid = 0
            if accrued > 0:
                paid, message = vendor_purchase.pay_seller(
                    self, daemon, holder, speaker, tref, accrued, vid, display_vendor, ts)
                if not paid:
                    return False, message
                if target_kind == 'player_vendor':
                    holder = self.data['player_vendors'][vid]
                    claim_list = holder.get('claim_items', [])
                    if not vendor_claims.ready(holder, speaker):
                        return True, f'{speaker}: collected {paid} cr. Returned items need review.'

            delivered_items, warning = (0, '')
            if claim_list:
                delivered_items, warning = vendor_claims.collect(self, daemon, guest_entry, speaker, vid, claim_list)
                if not paid and not delivered_items:
                    return False, f'{speaker}: {warning}'

        item_note = f' + {delivered_items} returned item(s)' if delivered_items else ''
        remaining = f' {accrued - paid} cr still waiting.' if accrued > paid else ''
        message = f'[VENDOR] {speaker} collected +{paid} cr{item_note} from {display_vendor}.{remaining}'
        return True, f'{message} {warning}'.rstrip()

    # ------------------------------------------------------------------
    # MARKET-2: Player-Owned Vendor NPCs, Stronghold Shop Hooks & Bazaar Stalls
    # ------------------------------------------------------------------

    def buy_vendor_deed(
        self,
        daemon,
        guest_entry: dict,
        speaker: str,
        style: str = 'merchant',
        shop_name: str = '',
        *,
        greeting: str = '',
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, speaker)) is not None:
            return blk
        ts = _now_epoch(now_ts)
        skey = str(style or 'merchant').strip().lower()
        if skey not in PLAYER_VENDOR_STYLES:
            valid = ', '.join(sorted(PLAYER_VENDOR_STYLES.keys()))
            return False, f"{speaker}: unknown vendor style '{style}'. Choose: {valid}."

        raw_shop = _strip_control_chars(shop_name) if shop_name else f"{speaker}'s Shop"
        clean_name = ' '.join(raw_shop.split()).strip()[:36]
        if len(clean_name) < 3:
            return False, f'{speaker}: shop name must be 3..36 characters.'
        raw_greet = _strip_control_chars(greeting) if greeting else f'Welcome to {clean_name}! Browse my wares.'
        clean_greeting = ' '.join(raw_greet.split()).strip()[:96]

        if self._nested():
            return False, self._PAUSED_MSG

        tref = econ._target_ref(guest_entry, speaker)
        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            try:
                credits, _ = econ.inspect_inventory(daemon, guest_entry, speaker)
            except RuntimeError as err:
                return False, f'{speaker}: cannot read wallet ({err}).'
            if credits < VENDOR_DEED_COST:
                return False, f'{speaker}: a Vendor Deed costs {VENDOR_DEED_COST} cr (you have {credits} cr).'
            owned = [
                v for v in self.data['player_vendors'].values()
                if isinstance(v, dict) and v.get('owner_lower') == speaker.lower()
            ]
            if len(owned) >= MAX_VENDOR_DEEDS_PER_OWNER:
                return False, f'{speaker}: max {MAX_VENDOR_DEEDS_PER_OWNER} personal Vendor NPC deeds per character.'

            try:
                daemon._sandbox_op('grant', tref, 0, -VENDOR_DEED_COST, '-')
            except RuntimeError as err:
                return False, f'{speaker}: deed purchase failed ({err}).'

            vid = self._alloc_vendor_id()
            st_spec = PLAYER_VENDOR_STYLES[skey]
            self.data['player_vendors'][vid] = {
                'vendor_id': vid,
                'owner': speaker,
                'owner_lower': speaker.lower(),
                'name': clean_name,
                'greeting': clean_greeting,
                'style': skey,
                'species_key': st_spec['species_key'],
                'deployment_type': 'packed',
                'zone_id': '',
                'pad_index': None,
                'phase_id': 0,
                'hook_index': 0,
                'lease_paid_until': 0.0,
                'lease_expires_at': 0.0,
                'max_slots': MAX_PLAYER_VENDOR_SLOTS,
                'accrued_credits': 0,
                'claim_items': [],
                'created_at': ts,
            }
            try:
                self._save_unlocked()
            except Exception:
                self._pause()
                self.data['player_vendors'].pop(vid, None)
                try:
                    daemon._sandbox_op('grant', tref, 0, VENDOR_DEED_COST, '-')
                except RuntimeError:
                    pass
                return False, f'{speaker}: failed saving Vendor Deed — refunded {VENDOR_DEED_COST} cr; retry.'

        return True, (
            f"[BAZAAR] {speaker} acquired Vendor Deed '{vid}' ({clean_name}, {st_spec['label']}, -{VENDOR_DEED_COST} cr)."
        )

    def deploy_vendor(
        self,
        daemon,
        guest_entry: dict,
        speaker: str,
        vendor_id: str,
        target_kind: str,
        *,
        pad_index: int | None = None,
        zone_id: str | None = None,
        phase_id: int = 0,
        hook_index: int = 1,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, speaker)) is not None:
            return blk
        ts = _now_epoch(now_ts)
        vid = str(vendor_id or '').strip().lower()
        tk = str(target_kind or '').strip().lower()
        if self._nested():
            return False, self._PAUSED_MSG
        if tk == 'stall':
            tk = 'bazaar_stall'

        result_msg: str | None = None
        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            pven = self.data['player_vendors'].get(vid)
            if not isinstance(pven, dict):
                return False, f"{speaker}: vendor '{vid}' does not exist."
            if str(pven.get('owner_lower') or '') != speaker.lower():
                return False, f"{speaker}: only {pven.get('owner')} can deploy vendor '{vid}'."

            if tk == 'bazaar_stall':
                spec = _curated_spec_for_daemon(daemon, f'hub_{zone_id}' if zone_id else None)
                if spec is None:
                    return False, f"{speaker}: current zone has no City Bazaar Stall pads (visit a planetary hub or deploy in 'stronghold')."
                try:
                    pad_i = int(pad_index if pad_index is not None else 0)
                except (TypeError, ValueError):
                    pad_i = 0
                if pad_i < 1 or pad_i > spec.pad_count:
                    return False, f'{speaker}: {spec.zone_id} supports Bazaar Stall pads 1..{spec.pad_count}.'

                # Enforce 1 public stall per owner and exclusive occupancy per pad!
                for ovid, other in self.data['player_vendors'].items():
                    if not isinstance(other, dict) or ovid == vid:
                        continue
                    if other.get('deployment_type') != 'bazaar_stall':
                        continue
                    if other.get('owner_lower') == speaker.lower():
                        return False, (
                            f"{speaker}: already operating public stall '{ovid}' on {other.get('zone_id')} Pad #{other.get('pad_index')} "
                            f"(limit {MAX_PUBLIC_STALLS_PER_OWNER} public stall per owner; pack it or use 'stronghold')."
                        )
                    if other.get('zone_id') == spec.zone_id and int(other.get('pad_index') or 0) == pad_i:
                        return False, f"{speaker}: {spec.zone_id} Bazaar Pad #{pad_i} is leased by {other.get('owner')}."

                already_leased_here = (
                    pven.get('deployment_type') == 'bazaar_stall'
                    and pven.get('zone_id') == spec.zone_id
                    and _clean_int(pven.get('pad_index'), 0) == pad_i
                    and _clean_float(pven.get('lease_expires_at'), 0.0) > ts
                )
                if not already_leased_here:
                    tref = econ._target_ref(guest_entry, speaker)
                    try:
                        credits, _ = econ.inspect_inventory(daemon, guest_entry, speaker)
                    except RuntimeError as err:
                        return False, f'{speaker}: cannot read wallet ({err}).'
                    if credits < BAZAAR_STALL_RENT_COST:
                        return False, (
                            f'{speaker}: leasing {spec.zone_id} Bazaar Pad #{pad_i} costs '
                            f'{BAZAAR_STALL_RENT_COST} cr (you have {credits} cr).'
                        )
                    try:
                        daemon._sandbox_op('grant', tref, 0, -BAZAAR_STALL_RENT_COST, '-')
                    except RuntimeError as err:
                        return False, f'{speaker}: stall rental failed ({err}).'

                prev_pven = dict(pven)
                pven['deployment_type'] = 'bazaar_stall'
                pven['zone_id'] = spec.zone_id
                pven['pad_index'] = pad_i
                pven['phase_id'] = 0
                pven['hook_index'] = 0
                if not already_leased_here:
                    pven['lease_expires_at'] = ts + BAZAAR_STALL_LEASE_SEC
                try:
                    self._save_unlocked()
                except Exception:
                    self._pause()
                    self.data['player_vendors'][vid] = prev_pven
                    if not already_leased_here:
                        try:
                            daemon._sandbox_op('grant', econ._target_ref(guest_entry, speaker), 0, BAZAAR_STALL_RENT_COST, '-')
                        except RuntimeError:
                            pass
                    return False, f'{speaker}: failed saving stall assignment; retry.'

                result_msg = (
                    f"[BAZAAR] {speaker} deployed '{pven['name']}' ({vid}) onto {spec.zone_id} "
                    f"Bazaar Pad #{pad_i} (7d lease)."
                )
            elif tk in ('stronghold', 'ship'):
                try:
                    h_idx = int(hook_index)
                except (TypeError, ValueError):
                    h_idx = 0
                if h_idx < 1 or h_idx > 16:
                    return False, f'{speaker}: Stronghold/Ship Shop Hook index must be 1..16.'
                pid = int(phase_id or (2_000_000 if tk == 'stronghold' else 1_000_000))
                prev_pven = dict(pven)
                pven['deployment_type'] = tk
                pven['zone_id'] = str(zone_id or ('stronghold' if tk == 'stronghold' else sandbox_mod.EBON_HAWK_ZONE_ID))
                pven['pad_index'] = None
                pven['phase_id'] = pid
                pven['hook_index'] = h_idx
                pven['lease_expires_at'] = 0.0
                try:
                    self._save_unlocked()
                except Exception:
                    self._pause()
                    self.data['player_vendors'][vid] = prev_pven
                    return False, self._PAUSED_MSG
                result_msg = f"[BAZAAR] {speaker} deployed '{pven['name']}' ({vid}) to {tk} Shop Hook #{h_idx} (phase {pid})."
            else:
                return False, f"{speaker}: invalid deploy target '{target_kind}'. Use 'stall <1..6>', 'stronghold <hook>', or 'ship <hook>'."

        sync_zone_vendors(daemon)
        return True, str(result_msg)

    def renew_bazaar_stall(
        self,
        daemon,
        guest_entry: dict,
        speaker: str,
        vendor_id: str,
        *,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, speaker)) is not None:
            return blk
        if self._nested():
            return False, self._PAUSED_MSG
        ts = _now_epoch(now_ts)
        vid = str(vendor_id or '').strip().lower()
        tref = econ._target_ref(guest_entry, speaker)

        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            pven = self.data['player_vendors'].get(vid)
            if not isinstance(pven, dict):
                return False, f"{speaker}: vendor '{vid}' not found."
            if str(pven.get('owner_lower') or '') != speaker.lower():
                return False, f"{speaker}: only {pven.get('owner')} can renew '{vid}'."
            if pven.get('deployment_type') != 'bazaar_stall':
                return False, f"{speaker}: vendor '{vid}' is not on a City Bazaar Stall pad (Stronghold/Ship hooks are rent-free)."
            try:
                credits, _ = econ.inspect_inventory(daemon, guest_entry, speaker)
            except RuntimeError as err:
                return False, f'{speaker}: cannot read wallet ({err}).'
            if credits < BAZAAR_STALL_RENT_COST:
                return False, f'{speaker}: renewing Bazaar Stall costs {BAZAAR_STALL_RENT_COST} cr (you have {credits} cr).'

            prev_exp = _clean_float(pven.get('lease_expires_at'), 0.0)
            try:
                daemon._sandbox_op('grant', tref, 0, -BAZAAR_STALL_RENT_COST, '-')
            except RuntimeError as err:
                return False, f'{speaker}: renewal payment failed ({err}).'
            pven['lease_expires_at'] = max(ts, prev_exp) + BAZAAR_STALL_LEASE_SEC
            try:
                self._save_unlocked()
            except Exception:
                self._pause()
                pven['lease_expires_at'] = prev_exp
                try:
                    daemon._sandbox_op('grant', tref, 0, BAZAAR_STALL_RENT_COST, '-')
                except RuntimeError:
                    pass
                return False, f'{speaker}: renewal save failed — refunded {BAZAAR_STALL_RENT_COST} cr; retry.'

        return True, f"[BAZAAR] {speaker} renewed '{pven['name']}' Bazaar Pad #{pven['pad_index']} (+7 days)."

    def pack_vendor(self, daemon, speaker: str, vendor_id: str) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, speaker)) is not None:
            return blk
        if self._nested():
            return False, self._PAUSED_MSG
        vid = str(vendor_id or '').strip().lower()
        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            pven = self.data['player_vendors'].get(vid)
            if not isinstance(pven, dict):
                return False, f"{speaker}: vendor '{vid}' not found."
            if str(pven.get('owner_lower') or '') != speaker.lower():
                return False, f"{speaker}: only {pven.get('owner')} can pack '{vid}'."
            prev_pven = dict(pven)
            pven['deployment_type'] = 'packed'
            pven['zone_id'] = ''
            pven['pad_index'] = None
            pven['phase_id'] = 0
            pven['hook_index'] = 0
            pven['lease_expires_at'] = 0.0
            try:
                self._save_unlocked()
            except Exception:
                self._pause()
                self.data['player_vendors'][vid] = prev_pven
                return False, self._PAUSED_MSG
        sync_zone_vendors(daemon)
        return True, f"[BAZAAR] {speaker} packed Vendor NPC '{pven['name']}' ({vid}). Stock ledger & earnings remain safe."

    def stock_vendor_item(
        self,
        daemon,
        guest_entry: dict,
        speaker: str,
        vendor_id: str,
        query: str,
        asking_price,
        *,
        metadata: dict | None = None,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        if (blk := self._transit_blocked(daemon, speaker)) is not None:
            return blk
        if self._nested():
            return False, self._PAUSED_MSG
        ts = _now_epoch(now_ts)
        vid = str(vendor_id or '').strip().lower()
        price, err = _parse_positive_price(asking_price)
        if price is None:
            return False, f'{speaker}: {err}.'

        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return False, self._PAUSED_MSG
            pven = self.data['player_vendors'].get(vid)
            if not isinstance(pven, dict):
                return False, f"{speaker}: vendor '{vid}' not found."
            if str(pven.get('owner_lower') or '') != speaker.lower():
                return False, f"{speaker}: only {pven.get('owner')} can stock '{vid}'."
            if vendor_expiry.expired(pven, ts):
                return False, f"{speaker}: this stall has expired."
            if pven.get('deployment_type') == 'packed':
                return False, f"{speaker}: deploy '{vid}' before stocking items."
            max_slots = int(pven.get('max_slots') or MAX_PLAYER_VENDOR_SLOTS)
            if self._active_count_for_vendor(vid) >= max_slots:
                return False, f"{speaker}: '{pven['name']}' already holds max {max_slots} active items."

            tref = econ._target_ref(guest_entry, speaker)
            ok_take, resref, disp_name, taken_meta = _take_marketable_asset(
                daemon, guest_entry, speaker, tref, query, held_lock=self.lock
            )
            if not ok_take:
                return False, f'{speaker}: {disp_name}.'

            lid = self._alloc_listing_id()
            meta = dict(taken_meta)
            if isinstance(metadata, dict):
                meta.update(metadata)
            label = _vendor_item_label(resref, disp_name, meta)
            new_listing = {
                'listing_id': lid,
                'store_kind': 'player_vendor',
                'vendor_id': vid,
                'vendor_name': pven['name'],
                'zone_id': str(pven.get('zone_id') or ''),
                'owner': speaker,
                'owner_lower': speaker.lower(),
                'resref': resref,
                'name': label,
                'asking_price': price,
                'listed_at': ts,
                'status': 'listed',
                'buyer_label': '',
                'commission_paid': 0,
                'net_payout': 0,
                'sold_at': 0.0,
                'metadata': meta,
            }
            self.data['listings'][lid] = new_listing
            try:
                vendor_purchase.save_listing(self, daemon, speaker)
            except Exception:
                try:
                    self._load_unlocked(recover=False, strict=True)
                except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                    self._pause()
                if not self._paused and self._same_listing(self.data['listings'].get(lid), new_listing):
                    return False, f'{speaker}: check listing {lid} before retrying.'
                returned, _ = _deliver_listing_item(daemon, speaker, tref, resref, meta, held_lock=self.lock)
                if not returned:
                    return False, f'{speaker}: listing failed. Item return needs review.'
                return False, f'{speaker}: failed saving stocked item — returned item; retry.'

        return True, f"[BAZAAR] {speaker} stocked {label} on '{pven['name']}' for {price} cr ({lid})."

    def tick_npc_buyers(self, daemon, *, now_ts: float | None = None, rng=None) -> list[dict]:
        """Simulate passing NPC travelers buying eligible items within strict anti-arbitrage bounds."""
        ts = _now_epoch(now_ts)
        rand = rng or getattr(daemon, 'rng', None) or random.Random(13)
        window_sec = _cfg_int(daemon, 'vendor_npc_buyer_window_sec', 1800, low=0, high=86400)
        cap_items = _cfg_int(daemon, 'vendor_npc_daily_cap_items', 6, low=0, high=50)
        cap_credits = _cfg_int(daemon, 'vendor_npc_daily_cap_credits', 5000, low=0, high=100_000)
        comm_pct = _cfg_int(daemon, 'vendor_commission_pct', 5, low=0, high=25)
        v_mult = econ._daemon_price_multiplier(daemon)
        purchases: list[dict] = []

        if cap_items <= 0 or cap_credits <= 0 or self._nested():
            return purchases

        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return []
            changed = False
            npc_forged_cids: list[str] = []
            listings = sorted(
                (r for r in self.data['listings'].values() if isinstance(r, dict) and r.get('status') == 'listed'),
                key=lambda r: (_clean_float(r.get('listed_at'), 0.0), str(r.get('listing_id') or '')),
            )
            for rec in listings:
                listed_at = _clean_float(rec.get('listed_at'), ts)
                if (ts - listed_at) < window_sec:
                    continue

                vid = str(rec.get('vendor_id') or '')
                if rec.get('store_kind') == 'player_vendor':
                    pven = self.data['player_vendors'].get(vid)
                    if (not isinstance(pven, dict) or pven.get('deployment_type') == 'packed'
                            or vendor_expiry.expired(pven, ts)):
                        continue

                owner_l = str(rec.get('owner_lower') or '')
                meta = rec.get('metadata') if isinstance(rec.get('metadata'), dict) else {}
                mat_val = _clean_int(meta.get('material_value'), 0, low=0)
                gid = _zone_game_id(daemon, rec.get('zone_id'))
                shortage_idx = 0.0
                caravan_sim = getattr(daemon, 'caravan_sim', None)
                if caravan_sim is not None:
                    try:
                        sig = caravan_sim.hub_signal(rec.get('zone_id') or getattr(getattr(daemon, 'zone', None), 'zone_id', ''))
                        shortage_idx = clamp_unit_float((sig or {}).get('shortage_index'), 0.0)
                    except Exception:
                        shortage_idx = 0.0
                bid_cap = bounded_shortage_npc_bid_cap(
                    rec.get('resref') or '',
                    game_id=gid,
                    price_multiplier=v_mult,
                    crafted_material_value=mat_val,
                    shortage_index=shortage_idx,
                )
                asking = _clean_int(rec.get('asking_price'), 0)
                if bid_cap <= 0 or asking <= 0 or asking > bid_cap:
                    continue

                used_n, used_cr, recent_q = self._npc_quota_used(self.data['npc_quota'].get(owner_l) or [], ts)
                fee = commission_for(asking, comm_pct)
                net = asking - fee
                if used_n >= cap_items or (used_cr + net) > cap_credits:
                    self.data['npc_quota'][owner_l] = recent_q
                    continue

                flavor_pool = SHORTAGE_NPC_BUYER_FLAVOR_NAMES if shortage_idx >= 0.35 else NPC_BUYER_FLAVOR_NAMES
                npc_label = str(rand.choice(flavor_pool))
                rec['status'] = 'sold_npc'
                rec['buyer_label'] = npc_label
                rec['commission_paid'] = fee
                rec['net_payout'] = net
                rec['sold_at'] = ts

                if rec.get('store_kind') == 'player_vendor':
                    pven = self.data['player_vendors'].get(vid)
                    if isinstance(pven, dict):
                        pven['accrued_credits'] = int(pven.get('accrued_credits') or 0) + net
                else:
                    vshelves = self.data['shelves'].setdefault(vid, {})
                    shelf = vshelves.setdefault(
                        owner_l,
                        {
                            'owner': rec['owner'],
                            'slots': DEFAULT_SHELF_SLOTS,
                            'rented_at': listed_at,
                            'expires_at': listed_at,
                            'accrued_credits': 0,
                        },
                    )
                    shelf['accrued_credits'] = int(shelf.get('accrued_credits') or 0) + net

                recent_q.append({'ts': ts, 'credits': net, 'listing_id': rec['listing_id']})
                self.data['npc_quota'][owner_l] = recent_q
                if meta.get('craft_kind') == 'forged':
                    fcid = str(meta.get('craft_id') or '').strip()
                    if fcid:
                        npc_forged_cids.append(fcid)
                changed = True
                purchases.append({
                    'listing_id': rec['listing_id'],
                    'vendor_id': vid,
                    'owner': rec['owner'],
                    'name': rec['name'],
                    'price': asking,
                    'net_payout': net,
                    'buyer_label': npc_label,
                })

            if self.prune_terminal_listings_unlocked(ts) > 0:
                changed = True

            if changed:
                try:
                    self._save_unlocked()
                except Exception:
                    self._pause()
                    return []

        if npc_forged_cids:
            cmgr = _craft_mgr_for(daemon)
            if cmgr is not None:
                log = getattr(daemon, '_log_admin', None)
                for fcid in npc_forged_cids:
                    try:
                        cmgr.transfer_forged_ownership(fcid, '')
                    except (OSError, sqlite3.Error, CraftingConflict) as err:
                        if log:
                            log(f'[VENDOR] npc sale forged owner clear {fcid} failed ({type(err).__name__})')

        return purchases

    def prune_terminal_listings_unlocked(
        self,
        now_ts: float | None = None,
        *,
        retention_sec: float = TERMINAL_LISTING_RETENTION_SEC,
        max_terminal: int = MAX_TERMINAL_LISTINGS,
    ) -> int:
        """Remove aged/excess terminal vendor listings while keeping all active `'listed'` items intact."""
        now = _now_epoch(now_ts)
        listings = self.data.get('listings') or {}
        if not isinstance(listings, dict) or not listings:
            return 0
        cutoff = max(0.0, _clean_float(retention_sec, TERMINAL_LISTING_RETENTION_SEC))
        cap = _clean_int(max_terminal, MAX_TERMINAL_LISTINGS, low=0)
        terminal_survivors: list[tuple[float, str]] = []
        removed = 0
        retained = vendor_claims.retained_listings(self.data)
        for lid, rec in list(listings.items()):
            if lid in retained:
                continue
            if not isinstance(rec, dict):
                listings.pop(lid, None)
                removed += 1
                continue
            if rec.get('status') not in vendor_expiry.TERMINAL:
                continue
            ts_val = _clean_float(
                rec.get('sold_at')
                or rec.get('reclaimed_at')
                or rec.get('cancelled_at')
                or rec.get('listed_at'),
                0.0,
            )
            if ts_val > 0.0 and (now - ts_val) >= cutoff:
                listings.pop(lid, None)
                removed += 1
            else:
                terminal_survivors.append((ts_val, str(lid)))
        if len(terminal_survivors) > cap:
            terminal_survivors.sort(key=lambda row: (row[0], row[1]))
            excess = len(terminal_survivors) - cap
            for _ts_val, lid in terminal_survivors[:excess]:
                if listings.pop(lid, None) is not None:
                    removed += 1
        return removed

    def reap_expired_stalls(self, daemon, *, now_ts: float | None = None) -> list[dict]:
        """Commit owner balances, stock and stall state before touching the host."""
        reaped = vendor_expiry.reap(self, daemon, _now_epoch(now_ts))
        if reaped:
            sync_zone_vendors(daemon)
        return reaped

    def list_bazaar_directory(self, zone_id: str | None = None) -> dict:
        zid = str(zone_id or '').strip().lower() or None
        if self._nested():
            return {'zone_id': zid, 'consignment_vendor': None, 'bazaar_stalls': [], 'open_pads': [], 'stronghold_shops': []}
        with self.lock:
            try:
                self._load_unlocked()
            except (store_mod.UnreadableMarket, sqlite3.Error, OSError):
                self._pause()
                return {'zone_id': zid, 'consignment_vendor': None, 'bazaar_stalls': [], 'open_pads': [], 'stronghold_shops': []}
            hub_spec = CURATED_HUB_VENDORS.get(zid) if zid else None
            stalls: list[dict] = []
            strongholds: list[dict] = []
            for vid, pven in sorted(self.data['player_vendors'].items()):
                if not isinstance(pven, dict):
                    continue
                stock = [
                    {
                        'listing_id': r['listing_id'],
                        'name': r['name'],
                        'price': int(r.get('asking_price') or 0),
                    }
                    for r in self.data['listings'].values()
                    if isinstance(r, dict) and r.get('vendor_id') == vid and r.get('status') == 'listed'
                ]
                dep = pven.get('deployment_type')
                entry = {
                    'vendor_id': vid,
                    'name': pven.get('name'),
                    'owner': pven.get('owner'),
                    'style': pven.get('style'),
                    'zone_id': pven.get('zone_id'),
                    'pad_index': pven.get('pad_index'),
                    'phase_id': int(pven.get('phase_id') or 0),
                    'hook_index': int(pven.get('hook_index') or 0),
                    'stock_count': len(stock),
                    'sample_items': stock[:3],
                }
                if dep == 'bazaar_stall':
                    if zid is None or pven.get('zone_id') == zid:
                        stalls.append(entry)
                elif dep in ('stronghold', 'ship'):
                    strongholds.append(entry)

            open_pads = []
            if hub_spec is not None:
                taken = {int(s['pad_index']) for s in stalls if s.get('pad_index')}
                open_pads = [p for p in range(1, hub_spec.pad_count + 1) if p not in taken]

            consignment_count = 0
            if hub_spec is not None:
                consignment_count = self._active_count_for_vendor(hub_spec.vendor_id)

        return {
            'zone_id': zid,
            'consignment_vendor': (
                {
                    'vendor_id': hub_spec.vendor_id,
                    'name': hub_spec.name,
                    'stock_count': consignment_count,
                }
                if hub_spec is not None
                else None
            ),
            'bazaar_stalls': stalls,
            'open_pads': open_pads,
            'stronghold_shops': strongholds,
        }


# ----------------------------------------------------------------------
# Live Zone Spawner / Binding + Reconcile (`interact_register`, `remove_object`)
# ----------------------------------------------------------------------

def _find_matching_vanilla_merchant(nearby: list | tuple | None, spec: CuratedVendorSpec) -> dict | None:
    stores = [
        obj for obj in (nearby or ())
        if isinstance(obj, dict) and obj.get('type') == 'store' and isinstance(obj.get('pos'), (list, tuple))
    ]
    creatures = [
        obj for obj in (nearby or ())
        if isinstance(obj, dict)
        and obj.get('type') == 'creature'
        and not obj.get('dead')
        and not (obj.get('hostile') or obj.get('faction') == 1)
        and int(obj.get('id') or 0) > 0
        and not str(obj.get('tag') or '').lower().startswith('p2legend_')
    ]
    for obj in creatures:
        low_blob = f"{obj.get('name', '')} {obj.get('tag', '')} {obj.get('tpl', '')}".lower()
        if any(h in low_blob for h in spec.vanilla_hints):
            return obj
    if stores and creatures:
        for st in stores:
            spos = st['pos']
            near = min(
                creatures,
                key=lambda c: math.dist(spos[:2], (c.get('pos') or spos)[:2])
                if isinstance(c.get('pos'), (list, tuple)) and len(c.get('pos')) >= 2
                else 999.0,
            )
            npos = near.get('pos')
            if isinstance(npos, (list, tuple)) and len(npos) >= 2 and math.dist(spos[:2], npos[:2]) <= 6.5:
                return near
    return None


def _spawn_vendor_npc(
    daemon,
    *,
    tag: str,
    name: str,
    style_key: str,
    role: str,
    spot: tuple[float, float, float],
) -> dict | None:
    st_spec = PLAYER_VENDOR_STYLES.get(style_key, PLAYER_VENDOR_STYLES['merchant'])
    utc_tpl = str(st_spec.get('utc_tpl') or 'n_commm').strip().lower()
    try:
        res = daemon._sandbox_op(
            'spawn',
            utc_tpl,
            f'{float(spot[0]):.2f}',
            f'{float(spot[1]):.2f}',
            f'{float(spot[2]):.2f}',
            5,
        )
    except RuntimeError:
        return None
    nid = int((res or {}).get('id') or 0)
    if nid <= 0:
        return None
    try:
        daemon._sandbox_op('set_faction', nid, 5)
    except RuntimeError:
        pass
    try:
        daemon._sandbox_op('interact_register', nid, str(role)[:32])
    except RuntimeError:
        pass
    spos = [
        float((res or {}).get('x', spot[0])),
        float((res or {}).get('y', spot[1])),
        float((res or {}).get('z', spot[2])),
    ]
    return {
        'id': nid,
        'tag': str((res or {}).get('tag') or tag),
        'tpl': str((res or {}).get('tpl') or utc_tpl),
        'name': name,
        'role': str(role)[:32],
        'pos': spos,
    }


def _pause_unreadable_market(action):
    @wraps(action)
    def attempt(daemon, *args, **kwargs):
        try:
            return action(daemon, *args, **kwargs)
        except store_mod.UnreadableMarket:
            warning = '[BAZAAR] Saved market data unreadable. Trading paused pending review.'
            if warning not in daemon.events:
                daemon.events.append(warning)
                daemon.events = daemon.events[-20:]
            return {'paused': True}
    return attempt


@_pause_unreadable_market
def sync_zone_vendors(
    daemon,
    *,
    base_pt=None,
    walkable_pts=None,
    occupied_hub=None,
    nearby=None,
) -> dict:
    """Bind curated hub consignment vendor (`0` extra spawns when vanilla merchant exists) & live Bazaar Stall NPCs."""
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None or getattr(daemon, 'host', None) is None:
        return {'consignment': None, 'player_vendors': {}}

    zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    spec = CURATED_HUB_VENDORS.get(zid)
    if base_pt is None:
        base_pt = (getattr(daemon, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
    walk_pts = list(walkable_pts if walkable_pts is not None else getattr(daemon, '_vendor_walkable_pts', ()) or ())
    occ_pts = list(occupied_hub if occupied_hub is not None else getattr(daemon, '_vendor_occupied_hub', ()) or [base_pt])

    # 1. Bind or spawn Hub Consignment Vendor (`vc_<zone_id>`)
    cons_rec = getattr(daemon, 'zone_consignment_vendor', None)
    if spec is not None and (not isinstance(cons_rec, dict) or cons_rec.get('role') != spec.role):
        van = _find_matching_vanilla_merchant(nearby, spec)
        if van is not None:
            vid_num = int(van['id'])
            try:
                daemon._sandbox_op('set_faction', vid_num, 5)
            except RuntimeError:
                pass
            try:
                daemon._sandbox_op('interact_register', vid_num, spec.role)
            except RuntimeError:
                pass
            vpos = list(van.get('pos') or base_pt)[:3]
            cons_rec = {
                'id': vid_num,
                'tag': str(van.get('tag') or spec.role),
                'name': str(van.get('name') or spec.name),
                'role': spec.role,
                'vendor_id': spec.vendor_id,
                'vanilla_bound': True,
                'pos': vpos,
            }
        else:
            spot = daemon._pick_clear_hub_spot(base_pt, walk_pts, occ_pts, min_base=2.8, max_base=11.0, min_sep=2.2)
            spawned = _spawn_vendor_npc(
                daemon,
                tag=f'p2legend_{spec.role}',
                name=spec.name,
                style_key='merchant',
                role=spec.role,
                spot=spot,
            )
            if spawned:
                spawned['vendor_id'] = spec.vendor_id
                spawned['vanilla_bound'] = False
                cons_rec = spawned
        daemon.zone_consignment_vendor = cons_rec

    # 2. Reconcile deployed Bazaar Stall NPCs in this hub zone
    live_map: dict[str, dict] = dict(getattr(daemon, 'zone_player_vendors', None) or {})
    with mgr.lock:
        mgr._load_unlocked()
        desired_stalls = {
            vid: dict(vrec)
            for vid, vrec in mgr.data.get('player_vendors', {}).items()
            if isinstance(vrec, dict)
            and vrec.get('deployment_type') == 'bazaar_stall'
            and vrec.get('zone_id') == zid
        }

    # Remove stalls that were packed or reaped
    for stale_vid in list(live_map.keys()):
        if stale_vid not in desired_stalls:
            stale = live_map.pop(stale_vid)
            try:
                daemon._sandbox_op('remove_object', int(stale['id']))
            except RuntimeError:
                pass

    # Spawn newly deployed stalls on walkable bazaar pad offsets
    for vid, vrec in sorted(desired_stalls.items()):
        if vid in live_map:
            continue
        pad_i = max(1, int(vrec.get('pad_index') or 1))
        ang = ((pad_i - 1) / float(max(6, spec.pad_count if spec else 6))) * 2.0 * math.pi + 0.55
        cand_spot = daemon._safe_point(
            (base_pt[0] + 4.4 * math.cos(ang), base_pt[1] + 4.4 * math.sin(ang), base_pt[2]),
            clearance=0.85,
        )
        if walk_pts:
            # Prefer pre-verified walkable anchor closest to the radial pad slot, clear of occupied spots
            for wpt in walk_pts:
                d_base = math.hypot(wpt[0] - base_pt[0], wpt[1] - base_pt[1])
                if 2.6 <= d_base <= 13.0 and all(math.hypot(wpt[0] - ox, wpt[1] - oy) >= 2.0 for ox, oy, *_ in occ_pts):
                    cand_spot = (float(wpt[0]), float(wpt[1]), float(wpt[2] if len(wpt) >= 3 else base_pt[2]))
                    break
        occ_pts.append(cand_spot)
        role = f'pv_{vid}'
        spawned = _spawn_vendor_npc(
            daemon,
            tag=f'p2legend_pv_{vid}',
            name=str(vrec.get('name') or vid),
            style_key=str(vrec.get('style') or 'merchant'),
            role=role,
            spot=cand_spot,
        )
        if spawned:
            spawned['vendor_id'] = vid
            spawned['pad_index'] = pad_i
            spawned['owner'] = vrec.get('owner')
            live_map[vid] = spawned

    daemon.zone_player_vendors = live_map
    daemon._vendor_occupied_hub = occ_pts
    return {'consignment': getattr(daemon, 'zone_consignment_vendor', None), 'player_vendors': live_map}


@_pause_unreadable_market
def step_vendors(daemon, now_mono: float | None = None) -> dict:
    """Periodic dedicated-server vendor maintenance: reap expired stalls, tick anti-arbitrage NPC buyers, sync."""
    _ = now_mono
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None:
        return {'reaped': [], 'npc_buys': []}
    now_wall = time.time()
    reaped = mgr.reap_expired_stalls(daemon, now_ts=now_wall)
    for rp in reaped:
        daemon._say(
            f"[BAZAAR] {rp['owner']}'s stall '{rp['vendor_name']}' expired. "
            f"{rp['items_returned'] - rp['claims']} item(s) and {rp['credits_returned']} cr returned to Vault."
            + (f" {rp['claims']} item(s) waiting for collection." if rp['claims'] else '')
        )
    npc_buys = mgr.tick_npc_buyers(daemon, now_ts=now_wall)
    sync_zone_vendors(daemon)
    return {'reaped': reaped, 'npc_buys': npc_buys}


# ----------------------------------------------------------------------
# Per-Client `ModMenuScreen` UIs (Never Broadcasts `--dedicated` Dialog)
# ----------------------------------------------------------------------

def open_consignment_vendor_menu(
    daemon,
    cid: int,
    pname: str,
    guest_entry: dict,
    *,
    vendor_id: str | None = None,
) -> bool:
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None:
        return False
    spec = _curated_spec_for_daemon(daemon, vendor_id)
    if spec is None:
        return False
    stock = mgr.browse_vendor_stock(spec.vendor_id)
    ledger = mgr.get_owner_ledger(pname, vendor_id=spec.vendor_id)
    accrued = int(ledger['accrued_credits'])
    with mgr.lock:
        mgr._load_menu_preview_unlocked()
        raw_shelf = (mgr.data.get('shelves', {}).get(spec.vendor_id) or {}).get(pname.lower())
        shelf = dict(raw_shelf) if isinstance(raw_shelf, dict) else None
    lease_ok = isinstance(shelf, dict) and _clean_float(shelf.get('expires_at'), 0.0) > time.time()
    shelf_txt = f"Shelf: Active ({_clean_int(shelf.get('slots'), DEFAULT_SHELF_SLOTS, low=1, high=MAX_SHELF_SLOTS)} slots)" if lease_ok else f'Shelf: Unrented ({SHELF_RENT_COST}cr/7d)'
    body_text = settings_page._clip_utf8(
        f'Player Consignment Shelf ({len(stock)} listed)\n'
        f'{shelf_txt}\n'
        f'Waiting Earnings: {accrued} cr',
        2000,
    )
    caravan_sim = getattr(daemon, 'caravan_sim', None)
    if caravan_sim is not None:
        try:
            freight_hint = str(caravan_sim.vendor_display_hint(spec.zone_id) or '').strip()
        except Exception:
            freight_hint = ''
        if freight_hint:
            wrapped_hint = settings_page._wrap_desc([freight_hint], 44)
            if wrapped_hint:
                body_text = settings_page._clip_utf8(f'{body_text}\n{wrapped_hint}', 2000)
    menu_spec = {
        'button': settings_page._clip_utf8(spec.name, 24) or 'Vendor',
        'title': settings_page._clip_utf8(f'VENDOR: {spec.name.upper()}'.replace('—', '-'), 40),
        'text': body_text,
        'rows': [
            settings_page._clip_utf8(f'1. Browse Consigned Stock ({len(stock)})', 64),
            settings_page._clip_utf8(f'2. {"Renew" if lease_ok else "Rent"} Shelf Space ({SHELF_RENT_COST} cr)', 64),
            '3. Consign Backpack Item (Quick List)',
            settings_page._clip_utf8(f'4. View Ledger & Collect ({accrued} cr)', 64),
            '5. Bazaar Stall Directory',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        menu_spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry, v=spec.vendor_id: open_vendor_browse_menu(daemon, c, p, g, vendor_id=v, page=0),
            lambda c=int(cid), p=pname, g=guest_entry, v=spec.vendor_id: (
                daemon._say_to_player(p, g, mgr.rent_shelf(daemon, g, p, vendor_id=v)[1]),
                open_consignment_vendor_menu(daemon, c, p, g, vendor_id=v),
            ),
            lambda c=int(cid), p=pname, g=guest_entry, v=spec.vendor_id: open_vendor_consign_picker_menu(daemon, c, p, g, vendor_id=v, page=0),
            lambda c=int(cid), p=pname, g=guest_entry, v=spec.vendor_id: open_vendor_ledger_menu(daemon, c, p, g, vendor_id=v),
            lambda c=int(cid), p=pname, g=guest_entry: open_bazaar_directory_menu(daemon, c, p, g),
        ],
    )


def open_vendor_browse_menu(
    daemon,
    cid: int,
    pname: str,
    guest_entry: dict,
    *,
    vendor_id: str,
    page: int = 0,
    is_player_vendor: bool = False,
) -> bool:
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None:
        return False
    stock = mgr.browse_vendor_stock(vendor_id)
    if is_player_vendor:
        with mgr.lock:
            mgr._load_menu_preview_unlocked()
            vname = (mgr.data.get('player_vendors', {}).get(vendor_id) or {}).get('name') or vendor_id
    else:
        vname = (VENDOR_ID_TO_SPEC.get(vendor_id) and VENDOR_ID_TO_SPEC[vendor_id].name) or vendor_id

    if not stock:
        spec = {
            'button': 'Vendor Stock',
            'title': settings_page._clip_utf8(f'STOCK: {str(vname).replace("—", "-").upper()}', 40),
            'text': 'No items are currently stocked for sale here.',
            'rows': ['1. < Back to Vendor'],
            'back': 'Close',
        }
        return daemon.send_remote_menu(
            int(cid),
            spec,
            [
                lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor: (
                    open_player_vendor_menu(daemon, c, p, g, vendor_id=v) if pv else open_consignment_vendor_menu(daemon, c, p, g, vendor_id=v)
                ),
            ],
        )

    max_page = max(0, (len(stock) - 1) // 4)
    pg = min(max(0, int(page)), max_page)
    chunk = stock[pg * 4:pg * 4 + 4]
    rows = []
    actions = []
    for idx, rec in enumerate(chunk, 1):
        lid = rec['listing_id']
        rname = settings_page._clip_utf8(str(rec.get('name') or rec.get('resref') or lid).replace('—', '-'), 34)
        rows.append(settings_page._clip_utf8(f"{idx}. {rname} ({int(rec['asking_price'])}cr)", 64))
        actions.append(
            lambda l=lid, pno=pg, c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor: (
                daemon._say_to_player(p, g, mgr.buy_from_vendor(daemon, g, p, l, expected_vendor_id=v)[1]),
                open_vendor_browse_menu(daemon, c, p, g, vendor_id=v, page=pno, is_player_vendor=pv),
            )
        )
    if (pg + 1) * 4 < len(stock):
        rows.append(settings_page._clip_utf8(f'5. Next Page ({pg + 2}/{max_page + 1}) >', 64))
        actions.append(
            lambda pno=pg + 1, c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor: (
                open_vendor_browse_menu(daemon, c, p, g, vendor_id=v, page=pno, is_player_vendor=pv)
            )
        )
    else:
        rows.append(settings_page._clip_utf8(f'{len(rows) + 1}. < Back to Vendor', 64))
        actions.append(
            lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor: (
                open_player_vendor_menu(daemon, c, p, g, vendor_id=v) if pv else open_consignment_vendor_menu(daemon, c, p, g, vendor_id=v)
            )
        )

    spec = {
        'button': 'Vendor Stock',
        'title': settings_page._clip_utf8(f'BUY: {str(vname).replace("—", "-").upper()} ({pg + 1}/{max_page + 1})', 40),
        'text': settings_page._clip_utf8(f'{len(stock)} item(s) stocked. Select an entry to purchase:', 2000),
        'rows': rows,
        'back': 'Close',
    }
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_vendor_consign_picker_menu(
    daemon,
    cid: int,
    pname: str,
    guest_entry: dict,
    *,
    vendor_id: str,
    page: int = 0,
    is_player_vendor: bool = False,
) -> bool:
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None:
        return False
    try:
        credits, items = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError as err:
        daemon._say_to_player(pname, guest_entry, f'{pname}: cannot read backpack ({err}).')
        return False
    cmgr = _craft_mgr_for(daemon)
    crafted_ledger: dict = {}
    if cmgr is not None:
        with cmgr.lock:
            cmgr._load_unlocked()
            raw_led = (cmgr.data or {}).get('crafted_ledger')
            if isinstance(raw_led, dict):
                crafted_ledger = dict(raw_led)
    backpack = []
    for it in items:
        if not isinstance(it, dict) or it.get('equipped'):
            continue
        if econ.is_raid_restricted(str(it.get('resref') or '')):
            continue
        cid_f = str(it.get('craftId') or '').strip()
        if cid_f:
            led = crafted_ledger.get(cid_f)
            if isinstance(led, dict) and str(led.get('bound_to') or '').strip():
                continue
        backpack.append(it)
    gid = _zone_game_id(daemon)
    v_mult = econ._daemon_price_multiplier(daemon)
    if not backpack:
        spec = {
            'button': 'List Item',
            'title': 'LIST BACKPACK ITEM',
            'text': settings_page._clip_utf8(f'Wallet: {credits} cr\nNo unequipped tradeable items in backpack.', 2000),
            'rows': ['1. < Back to Vendor'],
            'back': 'Close',
        }
        return daemon.send_remote_menu(
            int(cid),
            spec,
            [
                lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor: (
                    open_player_vendor_menu(daemon, c, p, g, vendor_id=v) if pv else open_consignment_vendor_menu(daemon, c, p, g, vendor_id=v)
                ),
            ],
        )

    max_page = max(0, (len(backpack) - 1) // 4)
    pg = min(max(0, int(page)), max_page)
    chunk = backpack[pg * 4:pg * 4 + 4]
    rows = []
    actions = []
    for idx, it in enumerate(chunk, 1):
        rr = str(it.get('resref') or '').lower()
        cid_f = str(it.get('craftId') or '').strip()
        it_meta = it.get('metadata') if isinstance(it.get('metadata'), dict) else {}
        led = crafted_ledger.get(cid_f) if cid_f else None
        mat_val = _clean_int(
            (led.get('material_value') if isinstance(led, dict) else None)
            or it_meta.get('material_value')
            or (300 if cid_f else 0),
            0,
            low=0,
        )
        lbl = econ.display_name_for(it)
        suggested = max(
            1,
            min(
                MAX_ASKING_PRICE,
                max_npc_bid(rr, game_id=gid, price_multiplier=v_mult, crafted_material_value=mat_val) or 50,
            ),
        )
        short_lbl = settings_page._clip_utf8(lbl.replace('—', '-'), 30)
        rows.append(settings_page._clip_utf8(f'{idx}. List {short_lbl} ({suggested}cr)', 64))
        q_arg = cid_f or rr

        def _do_list(q=q_arg, pr=suggested, pno=pg, c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor):
            if pv:
                _ok, msg = mgr.stock_vendor_item(daemon, g, p, v, q, pr)
            else:
                _ok, msg = mgr.consign_item(daemon, g, p, q, pr, vendor_id=v)
            daemon._say_to_player(p, g, msg)
            open_vendor_consign_picker_menu(daemon, c, p, g, vendor_id=v, page=pno, is_player_vendor=pv)

        actions.append(_do_list)

    if (pg + 1) * 4 < len(backpack):
        rows.append(settings_page._clip_utf8(f'5. Next Bag Page ({pg + 2}/{max_page + 1}) >', 64))
        actions.append(
            lambda pno=pg + 1, c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor: (
                open_vendor_consign_picker_menu(daemon, c, p, g, vendor_id=v, page=pno, is_player_vendor=pv)
            )
        )
    else:
        rows.append(settings_page._clip_utf8(f'{len(rows) + 1}. < Back to Vendor', 64))
        actions.append(
            lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor: (
                open_player_vendor_menu(daemon, c, p, g, vendor_id=v) if pv else open_consignment_vendor_menu(daemon, c, p, g, vendor_id=v)
            )
        )

    spec = {
        'button': 'List Item',
        'title': settings_page._clip_utf8(f'LIST ITEM ({pg + 1}/{max_page + 1})', 40),
        'text': settings_page._clip_utf8('Quick-list at the suggested FMV price.', 2000),
        'rows': rows,
        'back': 'Close',
    }
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_vendor_ledger_menu(
    daemon,
    cid: int,
    pname: str,
    guest_entry: dict,
    *,
    vendor_id: str,
    is_player_vendor: bool = False,
) -> bool:
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None:
        return False
    ledger = mgr.get_owner_ledger(pname, vendor_id=vendor_id)
    accrued = int(ledger['accrued_credits'])
    entries = ledger['listings']
    lines = [f'Waiting Payout: {accrued} cr']
    for rec in entries[:4]:
        st = rec.get('status')
        nm = str(rec.get('name') or rec.get('resref') or '').replace('—', '-')
        if st in ('sold_player', 'sold_npc'):
            lines.append(f"SOLD {nm[:16]} +{rec['net_payout']}cr -> {str(rec.get('buyer_label', '')).replace('—', '-')[:16]}")
        elif st == 'listed':
            lines.append(f"OPEN {rec['listing_id']} {nm[:18]} ({rec['asking_price']}cr)")
        else:
            lines.append(f"{str(st).upper()} {rec['listing_id']} {nm[:18]}")
    if not entries:
        lines.append('No ledger activity recorded yet.')

    first_open = next((r for r in entries if r.get('status') == 'listed'), None)
    rows = [
        settings_page._clip_utf8(f'1. Collect Earnings (+{accrued} cr)', 64),
        (
            settings_page._clip_utf8(
                f"2. Reclaim {first_open['listing_id']} ({str(first_open.get('name') or '').replace('—', '-')[:18]})",
                64,
            )
            if first_open else '2. Reclaim Unsold Item (None)'
        ),
        '3. < Back to Vendor',
    ]
    return daemon.send_remote_menu(
        int(cid),
        {
            'button': 'Vendor Ledger',
            'title': 'OWNER VENDOR LEDGER',
            'text': settings_page._clip_utf8('\n'.join(lines), 2000),
            'rows': rows,
            'back': 'Close',
        },
        [
            lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor: (
                daemon._say_to_player(p, g, mgr.collect_earnings(daemon, g, p, vendor_id=v)[1]),
                open_vendor_ledger_menu(daemon, c, p, g, vendor_id=v, is_player_vendor=pv),
            ),
            lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id, fo=first_open, pv=is_player_vendor: (
                daemon._say_to_player(
                    p, g,
                    mgr.reclaim_unsold(daemon, g, p, fo['listing_id'], vendor_id=v)[1]
                    if fo else f'{p}: no active listed item to reclaim.',
                ),
                open_vendor_ledger_menu(daemon, c, p, g, vendor_id=v, is_player_vendor=pv),
            ),
            lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id, pv=is_player_vendor: (
                open_player_vendor_menu(daemon, c, p, g, vendor_id=v) if pv else open_consignment_vendor_menu(daemon, c, p, g, vendor_id=v)
            ),
        ],
    )


def open_player_vendor_menu(daemon, cid: int, pname: str, guest_entry: dict, *, vendor_id: str) -> bool:
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None:
        return False
    with mgr.lock:
        mgr._load_menu_preview_unlocked()
        raw_pven = mgr.data.get('player_vendors', {}).get(vendor_id)
        pven = dict(raw_pven) if isinstance(raw_pven, dict) else None
    if not isinstance(pven, dict):
        daemon._say_to_player(pname, guest_entry, f"{pname}: vendor '{vendor_id}' is no longer open.")
        return False
    is_owner = str(pven.get('owner_lower') or '') == pname.lower()
    if not is_owner:
        return open_vendor_browse_menu(daemon, cid, pname, guest_entry, vendor_id=vendor_id, page=0, is_player_vendor=True)

    stock = mgr.browse_vendor_stock(vendor_id)
    accrued = _clean_int(pven.get('accrued_credits'), 0, low=0)
    dep = str(pven.get('deployment_type') or 'packed')
    pad_txt = f"Pad #{pven.get('pad_index')} ({pven.get('zone_id')})" if dep == 'bazaar_stall' else f'{dep} Hook #{pven.get("hook_index")}'
    vname = str(pven.get('name') or vendor_id).replace('—', '-')
    spec = {
        'button': settings_page._clip_utf8(vname, 24) or 'Vendor',
        'title': settings_page._clip_utf8(f'MY VENDOR: {vname.upper()}', 40),
        'text': settings_page._clip_utf8(
            f"{str(pven.get('greeting') or '').replace('—', '-')}\n"
            f'Location: {pad_txt} | Stock: {len(stock)}/{pven.get("max_slots", MAX_PLAYER_VENDOR_SLOTS)}\n'
            f'Waiting Earnings: {accrued} cr',
            2000,
        ),
        'rows': [
            settings_page._clip_utf8(f'1. Browse Storefront ({len(stock)} items)', 64),
            '2. Stock Backpack Item (Quick List)',
            settings_page._clip_utf8(f'3. View Ledger & Collect ({accrued} cr)', 64),
            (
                settings_page._clip_utf8(f'4. Renew Bazaar Stall ({BAZAAR_STALL_RENT_COST} cr)', 64)
                if dep == 'bazaar_stall' else '4. Refresh Vendor Status'
            ),
            '5. Pack Vendor Deed into Storage',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id: open_vendor_browse_menu(daemon, c, p, g, vendor_id=v, page=0, is_player_vendor=True),
            lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id: open_vendor_consign_picker_menu(daemon, c, p, g, vendor_id=v, page=0, is_player_vendor=True),
            lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id: open_vendor_ledger_menu(daemon, c, p, g, vendor_id=v, is_player_vendor=True),
            lambda c=int(cid), p=pname, g=guest_entry, v=vendor_id, d=dep, vn=vname, hk=pven.get('hook_index'): (
                daemon._say_to_player(
                    p, g,
                    mgr.renew_bazaar_stall(daemon, g, p, v)[1]
                    if d == 'bazaar_stall'
                    else f"[BAZAAR] '{vn}' active at {d} Hook #{hk}.",
                ),
                open_player_vendor_menu(daemon, c, p, g, vendor_id=v),
            ),
            lambda p=pname, g=guest_entry, v=vendor_id: daemon._say_to_player(p, g, mgr.pack_vendor(daemon, p, v)[1]),
        ],
    )


def open_bazaar_directory_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None:
        return False
    zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    info = mgr.list_bazaar_directory(zid)
    stalls = info['bazaar_stalls']
    lines = []
    if info['consignment_vendor']:
        cv = info['consignment_vendor']
        lines.append(f"Hub Consignment: {cv['name']} ({cv['stock_count']} listed)")
    lines.append(f"Open Bazaar Pads: {info['open_pads'] or 'None'} ({BAZAAR_STALL_RENT_COST}cr/7d)")
    if not stalls:
        lines.append('No player stalls rented in this hub yet.')
    for st in stalls[:3]:
        lines.append(f"Pad #{st['pad_index']}: {str(st['name']).replace('—', '-')} by {str(st['owner']).replace('—', '-')} ({st['stock_count']} items)")

    rows = []
    actions = []
    if info['consignment_vendor']:
        cv_id = info['consignment_vendor']['vendor_id']
        cv_name = settings_page._clip_utf8(str(info['consignment_vendor']['name']).replace('—', '-'), 32)
        rows.append(settings_page._clip_utf8(f'1. Visit {cv_name}', 64))
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, v=cv_id: open_consignment_vendor_menu(daemon, c, p, g, vendor_id=v))
    for st in stalls[:3]:
        idx = len(rows) + 1
        sname = settings_page._clip_utf8(str(st['name']).replace('—', '-'), 28)
        rows.append(settings_page._clip_utf8(f"{idx}. Visit Pad #{st['pad_index']} {sname}", 64))
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, v=st['vendor_id']: open_player_vendor_menu(daemon, c, p, g, vendor_id=v))
    if not rows:
        rows.append('1. < Close Directory')
        actions.append(lambda p=pname, g=guest_entry: daemon._say_to_player(p, g, '[BAZAAR] Directory closed.'))

    return daemon.send_remote_menu(
        int(cid),
        {
            'button': 'Bazaar Kiosk',
            'title': settings_page._clip_utf8(f'BAZAAR DIRECTORY // {zid.upper()}', 40),
            'text': settings_page._clip_utf8('\n'.join(lines), 2000),
            'rows': rows[:5],
            'back': 'Close',
        },
        actions[:5],
    )


# ----------------------------------------------------------------------
# Chat Dispatchers (`!vendor`, `!bazaar`)
# ----------------------------------------------------------------------

def handle_vendor_command(daemon, speaker: str, guest_entry: dict, arg: str, clients=None) -> tuple[bool, str]:
    _ = clients
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None:
        return False, f'{speaker}: vendor system is not initialized.'
    parts = str(arg or '').strip().split()
    sub = parts[0].lower() if parts else 'help'
    cid = guest_entry.get('id')

    if sub in ('help', ''):
        msg = (
            "[VENDOR] !vendor rent | !vendor consign <item|#> <cr> | !vendor browse | "
            "!vendor buy <listing_id> | !vendor ledger | !vendor collect | "
            "!vendor buydeed <style> <name> | !vendor deploy <vid> <stall|stronghold|ship> <pad|hook> | "
            "!vendor stock <vid> <item|#> <cr> | !vendor reclaim <lid> | !vendor pack <vid>"
        )
        daemon._say_to_player(speaker, guest_entry, msg)
        return True, msg

    if sub == 'menu':
        if cid is None:
            return False, f'{speaker}: UI requires an active client.'
        ok = open_consignment_vendor_menu(daemon, int(cid), speaker, guest_entry)
        return ok, f'[VENDOR] {speaker} opened consignment menu.'

    if sub == 'rent':
        ok, msg = mgr.rent_shelf(daemon, guest_entry, speaker)
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    if sub == 'consign' and len(parts) >= 3:
        price_tok = parts[-1]
        query = ' '.join(parts[1:-1])
        ok, msg = mgr.consign_item(daemon, guest_entry, speaker, query, price_tok)
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    if sub == 'browse':
        vid = parts[1] if len(parts) >= 2 else (
            CURATED_HUB_VENDORS[daemon.zone.zone_id].vendor_id
            if getattr(daemon, 'zone', None) and daemon.zone.zone_id in CURATED_HUB_VENDORS
            else ''
        )
        stock = mgr.browse_vendor_stock(vid) if vid else []
        if not stock:
            msg = f"[VENDOR] No active stock on '{vid or 'this zone'}'."
        else:
            preview = ' | '.join(f"{r['listing_id']}:{r['name']}({r['asking_price']}cr by {r['owner']})" for r in stock[:5])
            msg = f'[VENDOR {vid}] {preview}'
        daemon._say_to_player(speaker, guest_entry, msg)
        return True, msg

    if sub == 'buy' and len(parts) >= 2:
        lid = parts[1]
        ok, msg = mgr.buy_from_vendor(daemon, guest_entry, speaker, lid)
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    if sub == 'ledger':
        vid = parts[1] if len(parts) >= 2 else None
        ledger = mgr.get_owner_ledger(speaker, vendor_id=vid)
        summary = ', '.join(
            f"{r['listing_id']}:{r['name']}={r['status']}({r.get('net_payout') or r['asking_price']}cr)"
            for r in ledger['listings'][:4]
        ) or 'empty'
        msg = f"[LEDGER] {speaker}: Waiting {ledger['accrued_credits']} cr | Recent: {summary}"
        daemon._say_to_player(speaker, guest_entry, msg)
        return True, msg

    if sub == 'collect':
        vid = parts[1] if len(parts) >= 2 else None
        ok, msg = mgr.collect_earnings(daemon, guest_entry, speaker, vendor_id=vid)
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    if sub == 'reclaim' and len(parts) >= 2:
        lid = parts[1]
        ok, msg = mgr.reclaim_unsold(daemon, guest_entry, speaker, lid)
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    if sub in ('buydeed', 'deed') and len(parts) >= 2:
        style = parts[1]
        shop_name = ' '.join(parts[2:]) if len(parts) >= 3 else f"{speaker}'s Shop"
        ok, msg = mgr.buy_vendor_deed(daemon, guest_entry, speaker, style=style, shop_name=shop_name)
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    if sub == 'deploy' and len(parts) >= 3:
        vid = parts[1]
        tk = parts[2].lower()
        idx_val = int(parts[3]) if len(parts) >= 4 and parts[3].lstrip('-').isdigit() else 1
        if tk in ('stall', 'bazaar_stall'):
            ok, msg = mgr.deploy_vendor(daemon, guest_entry, speaker, vid, tk, pad_index=idx_val)
        else:
            ok, msg = mgr.deploy_vendor(daemon, guest_entry, speaker, vid, tk, hook_index=idx_val)
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    if sub == 'renew' and len(parts) >= 2:
        ok, msg = mgr.renew_bazaar_stall(daemon, guest_entry, speaker, parts[1])
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    if sub == 'pack' and len(parts) >= 2:
        ok, msg = mgr.pack_vendor(daemon, speaker, parts[1])
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    if sub == 'stock' and len(parts) >= 4:
        vid = parts[1]
        price_tok = parts[-1]
        query = ' '.join(parts[2:-1])
        ok, msg = mgr.stock_vendor_item(daemon, guest_entry, speaker, vid, query, price_tok)
        daemon._say_to_player(speaker, guest_entry, msg)
        return ok, msg

    msg = f"{speaker}: invalid !vendor syntax. Type '!vendor' for usage."
    daemon._say_to_player(speaker, guest_entry, msg)
    return False, msg


def handle_bazaar_command(daemon, speaker: str, guest_entry: dict, arg: str, clients=None) -> tuple[bool, str]:
    _ = clients
    mgr = getattr(daemon, 'vendor_mgr', None)
    if mgr is None:
        return False, f'{speaker}: bazaar unavailable.'
    sub = str(arg or '').strip().lower()
    cid = guest_entry.get('id')
    if sub == 'menu' and cid is not None:
        ok = open_bazaar_directory_menu(daemon, int(cid), speaker, guest_entry)
        return ok, '[BAZAAR] Opened directory.'
    zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    info = mgr.list_bazaar_directory(zid)
    stalls_txt = ', '.join(
        f"Pad#{s['pad_index']}:{s['name']}({s['vendor_id']},{s['stock_count']})"
        for s in info['bazaar_stalls']
    ) or 'none'
    sh_txt = ', '.join(
        f"{s['name']}({s['vendor_id']})"
        for s in info['stronghold_shops'][:4]
    ) or 'none'
    msg = (
        f"[BAZAAR {zid}] Stalls: {stalls_txt} | Open Pads: {info['open_pads'] or 'none'} | "
        f"Stronghold Shops: {sh_txt}"
    )
    daemon._say_to_player(speaker, guest_entry, msg)
    return True, msg
