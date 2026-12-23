"""Unified In-Game Galactic Comlink (`ModMenuScreen`) navigator for KotOR: Unscripted MMO systems."""
from __future__ import annotations

import math
import time

from .mmo_server import admission, bank_credits, bank_state, item_receipt, rewards, transit, travel_profiles, weekly_claims

from . import (
    conquest as conquest_mod,
    destiny as destiny_mod,
    dynamic_quests as dq_mod,
    factions as factions_mod,
    leads as leads_mod,
    mmo_bounties as bounties_mod,
    mmo_crafting as craft_mod,
    mmo_economy as econ,
    mmo_mercenaries as merc_mod,
    mmo_raids as raids_mod,
    mmo_ship_fleet as fleet_mod,
    sandbox as sandbox_mod,
    settings_page,
    story_director as story_mod,
)


def _clip(text, limit: int) -> str:
    return settings_page._clip_utf8(str(text or '').replace('—', '-'), limit)


def _clip_words(text: str, limit: int = 64) -> str:
    clean = ' '.join(str(text or '').split()).strip()
    cap = max(8, int(limit or 64))
    if len(clean) <= cap:
        return clean
    cut = clean[: max(1, cap - 3)].rstrip()
    if ' ' in cut:
        cut = cut.rsplit(' ', 1)[0].rstrip(' ,;:-')
    return f'{cut}...' if cut else clean[:cap]


def _tier_range_label(tier: int, game_id: str) -> str:
    items = econ.tier_items(tier, game_id=game_id)
    min_lv = min((it.min_level for it in items), default=1)
    return f'{tier}. {econ.TIER_NAMES.get(tier, f"Tier {tier}")} (Lv{min_lv}+)'[:64]


def open_main_comlink(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
        return False
    prec = daemon._ensure_player(pname)
    lvl = daemon._effective_level(guest_entry)
    party = daemon._party_of(pname)
    p_txt = f"Party #{party['id']} ({len(party['members'])}p)" if party else 'Solo'
    bank_label = 'REVIEW' if 'bank_pending' in prec or not bank_state.readable(prec) else f"{prec.get('bank_credits', 0)} cr"
    spec = {
        'button': 'Galactic Comlink',
        'title': _clip(f'COMLINK // {daemon.zone.label}', 40),
        'text': _clip(
            f'{pname} Lv{lvl} | {p_txt} | Bank: {bank_label}\n'
            f'Select a system module below:',
            2000,
        ),
        'rows': [
            '1. Vendor & Armory (>Buy/Sell)',
            '2. Galactic Vault Bank (>Vault)',
            '3. Character Services (>Respec/Class)',
            '4. World, Travel & Combat (>Nav/Taunt)',
            '5. Party, Jobs & Factions (>Group)',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_bank_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_character_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_world_combat_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_social_menu(daemon, c, p, g),
        ],
    )


def open_shop_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    gid = getattr(daemon.zone, 'game_id', 'k1') or 'k1'
    try:
        credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError:
        credits = int((guest_entry.get('guest') or {}).get('credits') or 0)
    spec = {
        'button': 'Galactic Comlink',
        'title': _clip(f'VENDOR TIERS ({gid.upper()})', 40),
        'text': _clip(f'Wallet: {credits} cr\nChoose an equipment tier or sell backpack items.\nPlayer stalls in the hub sell more', 2000),
        'rows': [
            '1. Tier 1-2 Supply & Field Armory',
            '2. Tier 3 Heavy Arsenal (Lv8+)',
            '3. Tier 4 Jedi Enclave (Lv10+)',
            '4. Tier 5 Master Quartermaster (Lv15+)',
            '5. Sell Backpack Item >',
        ],
        'back': 'Back',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 1),
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 3),
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 4),
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 5),
            lambda c=int(cid), p=pname, g=guest_entry: open_sell_menu(daemon, c, p, g, page=0),
        ],
    )


def open_shop_tier_menu(daemon, cid: int, pname: str, guest_entry: dict, tier: int, page: int = 0) -> bool:
    gid = getattr(daemon.zone, 'game_id', 'k1') or 'k1'
    all_items = econ.tier_items(tier, game_id=gid)
    if not all_items:
        return open_shop_menu(daemon, cid, pname, guest_entry)
    max_page = max(0, (len(all_items) - 1) // 4)
    pg = min(max(0, int(page)), max_page)
    items = all_items[pg * 4:pg * 4 + 4]
    try:
        credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError:
        credits = int((guest_entry.get('guest') or {}).get('credits') or 0)

    v_mult = econ._daemon_price_multiplier(daemon)
    rows = [_clip(f'{i + 1}. {it.name} ({econ.buy_price_for(it, price_multiplier=v_mult)}cr Lv{it.min_level})', 64) for i, it in enumerate(items)]
    actions = [
        (lambda code=it.code, t=tier, pno=pg, c=int(cid), p=pname, g=guest_entry: (
            daemon._say_to_player(p, g, econ.buy_item(daemon, g, p, code, 1)[1]),
            open_shop_tier_menu(daemon, c, p, g, t, page=pno),
        ))
        for it in items
    ]
    if (pg + 1) * 4 < len(all_items):
        rows.append(_clip(f'5. More Items ({pg + 2}/{max_page + 1}) >', 64))
        actions.append(lambda pno=pg + 1, t=tier, c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, t, page=pno))
    elif tier == 1:
        rows.append('5. Open Tier 2 Field Armory >')
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 2, page=0))
    else:
        rows.append('5. < Back to Comlink Hub')
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_main_comlink(daemon, c, p, g))
    page_tag = f' ({pg + 1}/{max_page + 1})' if max_page > 0 else ''
    spec = {
        'button': 'Galactic Comlink',
        'title': _clip(f'T{tier}: {econ.TIER_NAMES.get(tier, "Vendor")}{page_tag}', 40),
        'text': _clip(f'Wallet: {credits} cr\nClick an item to buy 1 unit immediately.', 2000),
        'rows': rows,
        'back': 'Close',
    }
    return daemon.send_remote_menu(int(cid), spec, actions)



def open_sell_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    try:
        credits, items = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError as err:
        daemon._say_to_player(pname, guest_entry, f'{pname}: unable to read backpack ({err}).')
        return open_main_comlink(daemon, cid, pname, guest_entry)
    backpack = [it for it in items if not it.get('equipped')]
    gid = getattr(daemon.zone, 'game_id', 'k1') or 'k1'
    max_page = max(0, (len(backpack) - 1) // 4) if backpack else 0
    page = min(max(0, int(page)), max_page)
    chunk = backpack[page * 4:page * 4 + 4]
    if not chunk:
        spec = {
            'button': 'Galactic Comlink',
            'title': 'SELL BACKPACK ITEMS',
            'text': _clip(f'Wallet: {credits} cr\nNo unequipped items in backpack to sell.', 2000),
            'rows': ['1. < Back to Vendor Menu'],
            'back': 'Close',
        }
        return daemon.send_remote_menu(
            int(cid),
            spec,
            [lambda c=int(cid), p=pname, g=guest_entry: open_shop_menu(daemon, c, p, g)],
        )
    rows = []
    actions = []
    v_mult = econ._daemon_price_multiplier(daemon)
    for idx, it in enumerate(chunk):
        rr = str(it.get('resref') or '').lower()
        val = econ.sell_value_for(rr, game_id=gid, price_multiplier=v_mult)
        label = econ.display_name_for(it)
        rows.append(_clip(f'{idx + 1}. Sell {label} (+{val}cr)', 64))
        actions.append(
            lambda r=rr, pg=page, c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.sell_item(daemon, g, p, r, 1)[1]),
                open_sell_menu(daemon, c, p, g, page=pg),
            )
        )
    if (page + 1) * 4 < len(backpack):
        rows.append('5. Next Page >')
        actions.append(lambda pg=page + 1, c=int(cid), p=pname, g=guest_entry: open_sell_menu(daemon, c, p, g, page=pg))
    else:
        rows.append('5. < Back to Vendor Menu')
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_shop_menu(daemon, c, p, g))
    spec = {
        'button': 'Galactic Comlink',
        'title': 'SELL BACKPACK ITEMS',
        'text': _clip(f'Wallet: {credits} cr | {len(backpack)} unequipped stacks\nEquipped gear is hidden & protected.', 2000),
        'rows': rows,
        'back': 'Close',
    }
    return daemon.send_remote_menu(int(cid), spec, actions)



@travel_profiles.guarded
def open_bank_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    prec = bank_credits.read(daemon, pname)
    if 'bank_pending' in prec or not bank_state.readable(prec):
        message = ('A bank transfer needs review. Do not repeat it. Contact the host.'
                   if 'bank_pending' in prec else 'Saved vault data needs review. Contact the host.')
        spec = dict(button='Galactic Comlink', title='GALACTIC VAULT BANK',
                    text=message,
                    rows=['1. < Back to Comlink Hub'], back='Close')
        return daemon.send_remote_menu(int(cid), spec, [
            lambda: open_main_comlink(daemon, cid, pname, guest_entry)])
    bank_cr = int(prec.get('bank_credits') or 0)
    bitems = list(prec.get('bank_items') or ())
    try:
        wallet_cr, items = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError:
        wallet_cr, items = 0, []
    first_bag = next((it for it in items if not it.get('equipped')), None)
    first_bag_query = (
        (str(first_bag.get('craftId') or '').strip() or str(first_bag.get('resref') or '').strip())
        if first_bag else ''
    )
    bag_lbl = _clip(f"Vault {econ.display_name_for(first_bag)}", 38) if first_bag else 'Vault First Bag Item'
    first_bank = bitems[0] if bitems else None
    w_lbl = _clip(f"Withdraw {first_bank.get('name') or first_bank.get('resref')}", 40) if first_bank else 'Withdraw Vault Item #1'
    max_slots = econ.max_bank_slots_for(prec)
    spec = {
        'button': 'Galactic Comlink',
        'title': 'GALACTIC VAULT BANK',
        'text': _clip(
            f'Wallet: {wallet_cr} cr | Vault: {bank_cr} cr\n'
            f'Vaulted Stacks: {len(bitems)}/{max_slots}\n'
            f'Shares safely across K1 & K2 epochs.',
            2000,
        ),
        'rows': [
            '1. Deposit 500 Credits',
            '2. Withdraw 500 Credits',
            _clip(f'3. {bag_lbl}', 64),
            _clip(f'4. {w_lbl}', 64),
            '5. < Back to Comlink Hub',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.bank_deposit(daemon, g, p, '500')[1]),
                open_bank_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.bank_withdraw(daemon, g, p, '500')[1]),
                open_bank_menu(daemon, c, p, g),
            ),
            lambda q=first_bag_query, c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.bank_deposit(daemon, g, p, q or '#1', 1)[1]),
                open_bank_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.bank_withdraw(daemon, g, p, '#1', 1)[1]),
                open_bank_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: open_main_comlink(daemon, c, p, g),
        ],
    )


def open_character_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
        return False
    lvl = daemon._effective_level(guest_entry)
    cost = econ.respec_cost_for_level(lvl)
    spec = {
        'button': 'Galactic Comlink',
        'title': 'CHARACTER SERVICES',
        'text': _clip(f'{pname} (Level {lvl})\nPromote class, respec build, heal, or attune Alignment.', 2000),
        'rows': [
            _clip(f'1. Respec Character ({cost} cr)', 64),
            '2. Level 8+ Class / Prestige Promotion',
            '3. Kolto Supply Crate (200 cr)',
            '4. Workbench, Repair & Craft (>Synth)',
            '5. < Back to Comlink Hub',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.respec_player(daemon, g, p, confirm=True)[1]),
                open_character_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: daemon._open_class_promotion_menu(c, p, g, page=1),
            lambda p=pname, g=guest_entry: daemon._buy_kolto_crystal(p, g),
            lambda c=int(cid), p=pname, g=guest_entry: craft_mod.open_workbench_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_main_comlink(daemon, c, p, g),
        ],
    )


@travel_profiles.guarded
def open_ship_hangar_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Open paginated Starship Hangar selector, Orbital Shuttle & Fleet Ops link (`SHIP-1`/`SHIP-2`)."""
    hulls = daemon._available_ship_hulls()
    prec = travel_profiles.read(daemon, pname)
    fleet_mod.ensure_fleet_fields(prec)
    unlocked = set(daemon._player_unlocked_ships(prec))
    active = daemon._active_ship_hull_for(pname)

    chunk_size = 3
    total_pages = max(1, (len(hulls) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = hulls[cur_page * chunk_size:(cur_page + 1) * chunk_size]

    orbit = fleet_mod.staged_orbit_for(prec, active.key)
    orbit_str = f" @ {orbit}" if orbit else ''
    lines = [
        f"Active: {active.short_name}{orbit_str}",
        f"Unlocked: {len(unlocked)}/{len(hulls)} hulls (Page {cur_page + 1}/{total_pages})",
    ]
    rows = []
    actions = []
    for idx, h in enumerate(chunk, 1):
        h_orbit = fleet_mod.staged_orbit_for(prec, h.key)
        orb_hint = f" @{h_orbit}" if h_orbit else ''
        if h.key == active.key:
            tag = 'ACTIVE'
            act_row = f"{idx}. Board {h.short_name}{orb_hint} [ACTIVE]"[:62]
            act_cb = lambda g=guest_entry, p=pname, hk=h.key: daemon._board_ship(p, g, hk)
        elif h.key in unlocked:
            tag = 'OWNED'
            act_row = f"{idx}. Select: {h.short_name}{orb_hint}"[:62]
            act_cb = lambda c=int(cid), p=pname, g=guest_entry, hk=h.key, pg=cur_page: (
                daemon._select_ship_hull(p, g, hk),
                open_ship_hangar_menu(daemon, c, p, g, page=pg),
            )
        else:
            c_val, d_note = daemon._effective_hull_unlock_cost(pname, h)
            tag = f"{c_val}cr ({d_note})"
            act_row = f"{idx}. Unlock {h.short_name} ({c_val}cr)"[:62]
            act_cb = lambda c=int(cid), p=pname, g=guest_entry, hk=h.key, pg=cur_page: (
                daemon._unlock_ship_hull(p, g, hk),
                open_ship_hangar_menu(daemon, c, p, g, page=pg),
            )
        lines.append(f"{idx}. {h.name} [{tag}]")
        rows.append(act_row)
        actions.append(act_cb)

    rows.append(f"{len(rows) + 1}. Fleet Ops (Stage, Crew & Bays)"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_ship_fleet_menu(daemon, c, p, g))
    if total_pages > 1:
        nxt = (cur_page + 1) % total_pages
        rows.append(f"{len(rows) + 1}. Next Hulls ({nxt + 1}/{total_pages}) >>"[:62])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_ship_hangar_menu(daemon, c, p, g, page=np))
    else:
        rows.append(f"{len(rows) + 1}. < Back to World & Combat"[:62])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_world_combat_menu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Starship Hangar',
        'title': _clip(f'STARSHIP HANGAR ({cur_page + 1}/{total_pages})', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Close',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


@travel_profiles.guarded
def open_ship_fleet_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    """Fleet Staging, Crew Roster, Fuel Escrow, Deck Homestead Bays & Salvage Ops (`SHIP-2`)."""
    prec = travel_profiles.read(daemon, pname)
    fleet_mod.ensure_fleet_fields(prec)
    active = daemon._active_ship_hull_for(pname)
    orbit = fleet_mod.staged_orbit_for(prec, active.key)
    orbit_lbl = orbit or 'Docked Port'
    crew_cnt = sum(1 for e in prec['ship_crew'].values() if isinstance(e, dict) and int(e.get('rank') or 0) > 0)
    bay_lvls = sum(int(v or 0) for v in (prec['ship_upgrades'].get(active.key) or {}).values())
    missions_n = len(prec['ship_missions'])
    cur_z = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').lower()
    shuttle_lbl = (
        '1. Shuttle: Ebon <-> Capital Ship'
        if sandbox_mod.is_ship_zone(cur_z)
        else '1. Stage Flagship in Orbit'
    )
    shuttle_cb = (
        (lambda p=pname, g=guest_entry: (
            daemon._say_to_player(p, g, fleet_mod.shuttle_to_ship(daemon, g, p, '')[1]),
        ))
        if sandbox_mod.is_ship_zone(cur_z)
        else (lambda c=int(cid), p=pname, g=guest_entry: open_ship_staging_menu(daemon, c, p, g, page=0))
    )
    lines = [
        f"Flagship: {active.short_name} @ {orbit_lbl}",
        f"Fuel Escrow: {prec['ship_fuel_escrow']} cr | Crew: {crew_cnt}/5",
        f"Active Hull Upgrades: {bay_lvls} tiers | Salvage: {missions_n}/{fleet_mod.MISSION_MAX_ACTIVE}",
        'Invest credits into orbital mobility, crew & bays.',
    ]
    spec = settings_page._validate_spec({
        'button': 'Fleet Ops',
        'title': 'FLAGSHIP FLEET & HOMESTEAD OPS',
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [
            shuttle_lbl,
            '2. Orbital Staging & Fuel Jump',
            '3. Crew Roster, Captains & Escrow',
            '4. Homestead Deck Upgrade Bays',
            '5. Quartermaster Salvage (Ore / Claim)',
        ],
        'back': 'Close',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            shuttle_cb,
            lambda c=int(cid), p=pname, g=guest_entry: open_ship_staging_menu(daemon, c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: open_ship_crew_menu(daemon, c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: open_ship_upgrades_menu(daemon, c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(
                    p, g,
                    (fleet_mod.claim_salvage_missions(daemon, p)[1]
                     if prec['ship_missions']
                     else fleet_mod.start_salvage_mission(daemon, g, p, 'ore')[1]),
                ),
                open_ship_fleet_menu(daemon, c, p, g),
            ),
        ],
    )


@travel_profiles.guarded
def open_ship_staging_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    prec = travel_profiles.read(daemon, pname)
    fleet_mod.ensure_fleet_fields(prec)
    active = daemon._active_ship_hull_for(pname)
    jump_cost, j_note = fleet_mod.effective_jump_cost(daemon, pname, active.key, prec=prec)
    gmode = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1').lower()
    ports = []
    for planet, zid in sandbox_mod.PLANET_SPACEPORT.items():
        zspec = sandbox_mod.ZONE_BY_ID.get(zid)
        if zspec is None:
            continue
        if (gmode == 'k1' and zspec.game_id == 'k2') or (gmode == 'k2' and zspec.game_id == 'k1'):
            continue
        if not (sandbox_mod.zone_installed(daemon.game_dir, zid) or sandbox_mod.zone_installed(daemon.root, zid)):
            continue
        ports.append((planet, zid))

    chunk_size = 3
    total_pages = max(1, (len(ports) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = ports[cur_page * chunk_size:(cur_page + 1) * chunk_size]
    cur_orbit = fleet_mod.staged_orbit_for(prec, active.key) or 'Docked'
    lines = [
        f"Hull: {active.name}",
        f"Current Orbit: {cur_orbit}",
        f"Jump Cost: {jump_cost} cr ({j_note})",
    ]
    rows = []
    actions = []
    for idx, (planet, zid) in enumerate(chunk, 1):
        rows.append(f"{idx}. Stage -> {planet} ({jump_cost}cr)"[:62])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, hk=active.key, z=zid, pg=cur_page: (
            daemon._say_to_player(p, g, fleet_mod.stage_ship(daemon, g, p, hk, z)[1]),
            open_ship_staging_menu(daemon, c, p, g, page=pg),
        ))
    if not rows:
        rows.append('1. No Orbital Ports Installed')
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_ship_fleet_menu(daemon, c, p, g))
    nxt = (cur_page + 1) % total_pages
    rows.append(f"{len(rows) + 1}. Next Worlds ({nxt + 1}/{total_pages}) >>"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_ship_staging_menu(daemon, c, p, g, page=np))
    rows.append(f"{len(rows) + 1}. < Back to Fleet Ops"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_ship_fleet_menu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Orbital Staging',
        'title': _clip(f'ORBITAL STAGING ({cur_page + 1}/{total_pages})', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Close',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


@travel_profiles.guarded
def open_ship_crew_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    prec = travel_profiles.read(daemon, pname)
    fleet_mod.ensure_fleet_fields(prec)
    role_keys = tuple(fleet_mod.CREW_ROLES.keys())
    chunk_size = 2
    total_pages = max(1, (len(role_keys) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = role_keys[cur_page * chunk_size:(cur_page + 1) * chunk_size]

    lines = [f"Fuel & Payroll Escrow: {prec['ship_fuel_escrow']} cr"]
    for rk in role_keys:
        ce = prec['ship_crew'].get(rk) or {}
        rk_lvl = int(ce.get('rank') or 0)
        st = 'PAUSED' if ce.get('paused') else (f'R{rk_lvl}' if rk_lvl > 0 else 'Open')
        lines.append(f"{fleet_mod.CREW_ROLES[rk]['short']}: {st}")

    rows = ['1. Fund Payroll Escrow (+500 cr)']
    actions = [
        lambda c=int(cid), p=pname, g=guest_entry, pg=cur_page: (
            daemon._say_to_player(p, g, fleet_mod.deposit_fuel_escrow(daemon, g, p, 500)[1]),
            open_ship_crew_menu(daemon, c, p, g, page=pg),
        ),
    ]
    for rk in chunk:
        ce = prec['ship_crew'].get(rk) or {}
        cur_lvl = int(ce.get('rank') or 0)
        idx_num = len(rows) + 1
        if cur_lvl >= fleet_mod.MAX_CREW_RANK:
            rows.append(f"{idx_num}. {fleet_mod.CREW_ROLES[rk]['short']} [MAX R3]"[:62])
        else:
            nxt_r = cur_lvl + 1
            c_cost = fleet_mod.CREW_HIRE_COSTS[nxt_r]
            verb = 'Hire' if cur_lvl == 0 else f'Prom R{nxt_r}'
            rows.append(f"{idx_num}. {verb} {fleet_mod.CREW_ROLES[rk]['short']} ({c_cost}cr)"[:62])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, role=rk, pg=cur_page: (
            daemon._say_to_player(p, g, fleet_mod.hire_or_promote_crew(daemon, g, p, role)[1]),
            open_ship_crew_menu(daemon, c, p, g, page=pg),
        ))
    nxt = (cur_page + 1) % total_pages
    rows.append(f"{len(rows) + 1}. Next Crew Roles ({nxt + 1}/{total_pages}) >>"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_ship_crew_menu(daemon, c, p, g, page=np))
    rows.append(f"{len(rows) + 1}. < Back to Fleet Ops"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_ship_fleet_menu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Ship Crew',
        'title': _clip(f'FLAGSHIP CREW ROSTER ({cur_page + 1}/{total_pages})', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Close',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


@travel_profiles.guarded
def open_ship_upgrades_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    prec = travel_profiles.read(daemon, pname)
    fleet_mod.ensure_fleet_fields(prec)
    active = daemon._active_ship_hull_for(pname)
    bay_keys = tuple(fleet_mod.DECK_BAYS.keys())
    chunk_size = 3
    total_pages = max(1, (len(bay_keys) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = bay_keys[cur_page * chunk_size:(cur_page + 1) * chunk_size]

    lines = [f"Homestead Bays: {active.short_name}"]
    for bk in bay_keys:
        t = fleet_mod.bay_tier(prec, active.key, bk)
        lines.append(f"{fleet_mod.DECK_BAYS[bk]['short']}: Tier {t}/3")

    rows = []
    actions = []
    for idx, bk in enumerate(chunk, 1):
        t = fleet_mod.bay_tier(prec, active.key, bk)
        if t >= fleet_mod.MAX_UPGRADE_TIER:
            rows.append(f"{idx}. {fleet_mod.DECK_BAYS[bk]['short']} [MAX T3]"[:62])
        else:
            nxt_t = t + 1
            cost = fleet_mod.UPGRADE_TIER_COSTS[nxt_t]
            rows.append(f"{idx}. Build {fleet_mod.DECK_BAYS[bk]['short']} T{nxt_t} ({cost}cr)"[:62])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, hk=active.key, bkey=bk, pg=cur_page: (
            daemon._say_to_player(p, g, fleet_mod.upgrade_deck_bay(daemon, g, p, hk, bkey)[1]),
            open_ship_upgrades_menu(daemon, c, p, g, page=pg),
        ))
    nxt = (cur_page + 1) % total_pages
    rows.append(f"{len(rows) + 1}. Next Bays ({nxt + 1}/{total_pages}) >>"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_ship_upgrades_menu(daemon, c, p, g, page=np))
    rows.append(f"{len(rows) + 1}. < Back to Fleet Ops"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_ship_fleet_menu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Deck Bays',
        'title': _clip(f'HOMESTEAD DECK BAYS ({cur_page + 1}/{total_pages})', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Close',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_world_combat_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    boss_lbl = daemon.boss['name'] if (daemon.boss and daemon.boss.get('id')) else 'Sanctuary / Clear'
    spec = {
        'button': 'Galactic Comlink',
        'title': 'WORLD, TRAVEL & COMBAT',
        'text': _clip(f'Sector: {daemon.zone.label}\nWorld Boss: {boss_lbl}', 2000),
        'rows': [
            '1. Board Active Ship (Galaxy Map)',
            '2. Starship Hangar & Hulls (>Ship)',
            '3. Raid Attunements & Keys (>Check)',
            '4. Safe Unstuck to Hub Plaza',
            '5. Taunt, Track Boss & Save Vault',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda p=pname, g=guest_entry: daemon._board_ship(p, g, ''),
            lambda c=int(cid), p=pname, g=guest_entry: open_ship_hangar_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_raid_attunement_menu(daemon, c, p, g),
            lambda p=pname, g=guest_entry: daemon._unstuck_to_hub(p, g),
            lambda p=pname, g=guest_entry: (
                taunt_nearest_hostile(daemon, g, p),
                daemon.sync_vault_snapshots(),
            ),
        ],
    )


@travel_profiles.guarded
def open_raid_attunement_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    prec = travel_profiles.read(daemon, pname)
    cmgr = getattr(daemon, 'craft_mgr', None)
    held_keys = {}
    if cmgr is not None:
        with cmgr.lock:
            cmgr._load_unlocked()
            held_keys = dict(cmgr._ensure_crafter_unlocked(pname)['transponder_keys'])
    lines = []
    for rk, rspec in raids_mod.RAID_ATTUNEMENT_SPECS.items():
        ev = raids_mod.ensure_attunement_persisted(daemon, pname, rk, profile=prec)
        tag = '[OPEN]' if ev['unlocked'] else '[LOCK]'
        kcnt = int(held_keys.get(rk) or 0)
        kt = f' (Key x{kcnt})' if kcnt > 0 else ''
        lines.append(f'{tag} {rspec["title"]}{kt}')
    lines.append('Unlock via Faction R2+Hidden,')
    lines.append('or fp_enclave.')
    wrapped = settings_page._wrap_desc(lines, width=44).replace('—', '-')
    bind_target = next((rk for rk, cnt in held_keys.items() if int(cnt or 0) > 0), 'star_forge')
    spec = {
        'button': 'Galactic Comlink',
        'title': 'RAID ATTUNEMENT TRACKER',
        'text': wrapped[:1990],
        'rows': [
            _clip(f'1. Bind Key ({bind_target})', 64),
            '2. Check Revan Echoes',
            '3. Track World Boss / Holocron Rift',
            '4. < Back to World & Combat',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda rk=bind_target, c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, raids_mod.use_transponder_key(daemon, p, rk)[1]),
                open_raid_attunement_menu(daemon, c, p, g),
            ),
            lambda p=pname, g=guest_entry: daemon._say_to_player(p, g, raids_mod.format_attunement_status(daemon, p)),
            lambda p=pname, g=guest_entry: daemon._handle_rift_command(p, g, '', time.monotonic()),
            lambda c=int(cid), p=pname, g=guest_entry: open_world_combat_menu(daemon, c, p, g),
        ],
    )


def open_faction_leads_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Comlink leads: the messages this player has received, then where each faction's base is and who to ask for.

    GUIDE-3: places are named in words a player can follow ("Anchorhead Hunting Lodge on Tatooine"), never zone ids.
    """
    if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
        return False
    gmode = getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1'
    prec = daemon._ensure_player(pname)
    msgs = leads_mod.message_rows(prec, limit=4)
    chunk_size = 4
    fac_pages = max(1, (len(factions_mod.FACTIONS) + chunk_size - 1) // chunk_size)
    total_pages = fac_pages + (1 if msgs else 0)
    cur_page = int(page) % total_pages
    nxt = (cur_page + 1) % total_pages
    lines, rows, actions = [], [], []
    if msgs and cur_page == 0:
        title = 'MESSAGES RECEIVED'
        for idx, m in enumerate(msgs, 1):
            lead = m['lead']
            lines.append(f"{m['label']}")
            rows.append(f"{idx}. {m['label']}"[:62])
            actions.append(
                lambda p=pname, g=guest_entry, ld=lead: daemon._say_to_player(
                    p, g, leads_mod.prefix_for(ld) + str(ld.get('line') or '')
                )
            )
        rows.append(f"{len(msgs) + 1}. Faction Bases (Page {nxt + 1}/{total_pages})"[:62])
    else:
        fpage = cur_page - (1 if msgs else 0)
        title = f'FACTION BASES ({fpage + 1}/{fac_pages})'
        chunk = factions_mod.FACTIONS[fpage * chunk_size:(fpage + 1) * chunk_size]
        for idx, fspec in enumerate(chunk, 1):
            place = factions_mod.hq_place_words(fspec.faction_id, gmode)
            leader = next((n for n in fspec.npcs if n.role == 'leader'), fspec.npcs[0])
            lines.append(f"{fspec.short_label}: {place} ({leader.name})")
            rows.append(f"{idx}. {fspec.short_label}: {place}"[:62])
            actions.append(
                lambda p=pname, g=guest_entry, s=fspec, gm=gmode: daemon._say_to_player(
                    p, g, factions_mod.format_faction_lore_lead(s, galaxy_mode=gm)
                )
            )
        rows.append(f"{len(chunk) + 1}. Next (Page {nxt + 1}/{total_pages})"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_faction_leads_menu(daemon, c, p, g, page=np))
    wrapped = settings_page._wrap_desc(lines, width=44).replace('—', '-')
    spec = {
        'button': 'Leads',
        'title': _clip(title, 40),
        'text': wrapped[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Back',
    }
    return daemon.send_remote_menu(int(cid), spec, actions)



@travel_profiles.guarded
def open_story_and_destiny_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    prec = travel_profiles.read(daemon, pname)
    ch = story_mod.ensure_chronicle(prec)
    dest_tag = destiny_mod.format_destiny_tag(prec) or f'None (Choose at Lv{destiny_mod.DESTINY_UNLOCK_LEVEL}+)'
    nems = story_mod.active_nemeses(prec)
    lines = [
        f"Act: {ch['act_title']}",
        f"Destiny: {dest_tag}",
        f"Active Nemeses: {len(nems)} | Deeds: {len(ch.get('deeds') or ())}",
    ]
    spec = settings_page._validate_spec({
        'button': 'Story & Destiny',
        'title': 'STORY CHRONICLE & DESTINY',
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [
            '1. Print Story Chronicle',
            _clip(f"2. Destiny: {dest_tag}", 64),
            '3. < Back to Factions',
        ],
        'back': 'Close',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda p=pname, g=guest_entry: daemon._say_to_player(p, g, story_mod.format_story_chronicle(daemon._ensure_player(p))),
            lambda c=int(cid), p=pname, g=guest_entry: daemon._open_destiny_menu(c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: open_factions_menu(daemon, c, p, g),
        ],
    )


@travel_profiles.guarded
def open_factions_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    prec = travel_profiles.read(daemon, pname)
    rep_map = prec.get('reputation') or {}
    affs = set(prec.get('affiliations') or ())
    lines = []
    for fspec in factions_mod.FACTIONS:
        val = int(rep_map.get(fspec.faction_id, 0))
        if val > 0 or fspec.faction_id in affs:
            csnap = factions_mod.career_snapshot_for_player(prec, fspec.faction_id)
            conflicts = factions_mod.active_rival_conflicts(prec, fspec.faction_id)
            c_txt = ' !RivalLock' if conflicts else ''
            cen_txt = f" !{csnap['censure_status'].capitalize()}" if csnap.get('censure_status') not in ('good_standing', None) else ''
            ch_txt = f" Ch.{csnap['prestige_roman']}" if csnap.get('prestige_chapter', 0) >= 1 else ''
            mark = '*' if fspec.faction_id in affs else ''
            doc_short = f" [{csnap['doctrine_name']}]" if csnap.get('doctrine_name') else ''
            lines.append(
                f"{mark}{fspec.short_label}: Stg{csnap['stage_num']} {csnap['rank_title']}{ch_txt} ({val}){doc_short}{c_txt}{cen_txt}"
            )
    for aq in (prec.get('active_dynamic_quests') or ()):
        if isinstance(aq, dict) and not aq.get('completed') and aq.get('faction_induction_id'):
            st = dq_mod.current_stage(aq) or {}
            lines.append(f"[Trial] {aq.get('title')}: {st.get('label') or 'Active'}")
    if not lines:
        lines.append('No standings yet. Visit HQ Recruiters!')
    lines.append('Earn induction via HQ Lore Trials.')
    lines.append('Positive rep cuts rival standing 50%.')
    wrapped = settings_page._wrap_desc(lines, width=44).replace('—', '-')
    spec = {
        'button': 'Galactic Comlink',
        'title': 'FACTIONS & RIVAL STANDINGS',
        'text': wrapped[:1990],
        'rows': [
            '1. Print Full Standings & Perks',
            '2. Messages & Faction Bases (>View)',
            '3. Story Chronicle & Destiny (>View)',
            '4. Faction Councils & Influence Book (>View)',
            '5. < Back to Party & Social',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda p=pname, g=guest_entry: daemon._say_to_player(
                p, g,
                f"[REP] {p}: " + (' | '.join(lines[:4]) or 'none')
                + f" | Perks: {len(prec.get('unlocked_perks') or ())}",
            ),
            lambda c=int(cid), p=pname, g=guest_entry: open_faction_leads_menu(daemon, c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: open_story_and_destiny_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_influence_book_menu(daemon, c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: open_social_menu(daemon, c, p, g),
        ],
    )


def open_influence_book_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Paginated Comlink Influence Book (`AILIVE-3`) inspecting Council decrees & casus belli."""
    cmgr = getattr(daemon, 'council_mgr', None)
    entries = cmgr.recent_book_entries(limit=24) if cmgr is not None else []
    snap = cmgr.summary_snapshot() if cmgr is not None else {}
    mode_lbl = str(snap.get('autonomy_mode') or getattr(getattr(daemon, 'config', None), 'council_autonomy_mode', 'directives_only'))
    enabled = bool(snap.get('enabled', getattr(getattr(daemon, 'config', None), 'council_enabled', True)))

    chunk_size = 3
    total_pages = max(1, (len(entries) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = entries[cur_page * chunk_size:(cur_page + 1) * chunk_size]

    lines = [
        f"Councils: {'ON' if enabled else 'OFF'} | Mode: {mode_lbl}",
        f"Sittings: {int((snap.get('stats') or {}).get('sittings') or len(entries))} logged",
    ]
    rows = []
    actions = []
    if not chunk:
        lines.append('No Council decrees yet. Active wars build pressure!')
        rows.append('1. View Galaxy War Map (>Conquest)')
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_conquest_map_menu(daemon, c, p, g, page=0))
    else:
        for idx, e in enumerate(chunk, 1):
            st_tag = 'OK' if e.get('accepted') else 'BLK'
            lines.append(
                f"{idx}. {e.get('short_name')}: {e.get('chosen_move')} [{st_tag}] - {_clip_words(e.get('casus_belli', ''), 140)}"
            )
            rows.append(f"{idx}. {e.get('short_name')}: {str(e.get('chosen_move') or '')[:26]} [{st_tag}]"[:62])
            actions.append(
                lambda p=pname, g=guest_entry, item=e: daemon._say_to_player(
                    p, g,
                    f"[INFLUENCE BOOK] {item.get('short_name')} ({item.get('chosen_move')} -> {item.get('outcome')}): "
                    f"{item.get('casus_belli')}",
                )
            )
    nxt = (cur_page + 1) % total_pages
    rows.append(f"{len(rows) + 1}. Next Decrees ({nxt + 1}/{total_pages})"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_influence_book_menu(daemon, c, p, g, page=np))
    rows.append(f"{len(rows) + 1}. < Back to Factions"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_factions_menu(daemon, c, p, g))

    wrapped = settings_page._wrap_desc(lines, width=44).replace('—', '-')
    spec = settings_page._validate_spec({
        'button': 'Influence Book',
        'title': _clip(f'INFLUENCE BOOK ({cur_page + 1}/{total_pages})', 40),
        'text': wrapped[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Close',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)



def _party_action(daemon, cid, pname, entry, party):
    """Freeze both the original session and the party displayed to that player."""
    original = transit.snapshot(entry)
    members = tuple(party['members']) if party else ()
    leader = party.get('leader') if party else None
    pid = party.get('id') if party else None

    def current():
        clients = daemon._latest_clients()
        live = [c for c in clients if transit.same_session(original, c)]
        if (len(live) != 1 or original['id'] != cid or original['guest'].get('name') != pname
                or not live[0].get('welcomed') or not live[0]['guest'].get('id')
                or daemon._party_of(pname) is not party):
            return None
        if party and (party.get('id') != pid or party.get('leader') != leader or tuple(party['members']) != members):
            return None
        if any(c is not live[0] and str(c.get('name') or (c.get('guest') or {}).get('name')) == str(cid)
               for c in clients):
            return None
        return live[0], clients

    def leave():
        state = current()
        if not state:
            return False
        guest, clients = state
        return daemon._handle_party_command(pname, guest, 'leave', clients)

    def back():
        if not current():
            return False
        return open_social_menu(daemon, cid, pname, original)

    def open_party():
        state = current()
        if not state:
            return False
        guest, clients = state
        if not party:
            return daemon._handle_party_command(pname, guest, 'create', clients)
        spec = dict(button='Strike Party', title=f'STRIKE PARTY #{pid}',
                    text=f"Leader: {leader}\nMembers: {', '.join(members)}\nLeaving aboard a ship can separate you from the crew.",
                    rows=['1. Back to Party, Jobs & Factions', '2. Leave Strike Party'], back='Close')
        return daemon.send_remote_menu(cid, spec, [back, leave], menu_kind='strike_party')

    return open_party


def open_social_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
        return False
    party = daemon._party_of(pname)
    p_txt = f"Party #{party['id']}: {', '.join(party['members'])}" if party else 'Solo'
    g = daemon.guild_mgr.guild_of(pname) if hasattr(daemon, 'guild_mgr') else None
    g_txt = f"Guild: <{g['tag']}> {g['name']}" if g else 'Guild: None'
    spec = {
        'button': 'Galactic Comlink',
        'title': 'PARTY, GUILD & FACTIONS',
        'text': _clip(f'{p_txt}\n{g_txt}\nUse /w <p> <msg> or !g <msg> for private chat.', 2000),
        'rows': [
            '1. View Strike Party' if party else '1. Form Strike Party',
            '2. Open Bounty & Job Board',
            '3. Weekly Bounties & Titles (>View)',
            '4. Hired Mercenary Squad (>Roster)',
            '5. Factions & Rival Standings (>View)',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            _party_action(daemon, int(cid), pname, guest_entry, party),
            lambda c=int(cid), p=pname, g=guest_entry: daemon._open_job_board_menu(c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_bounties_and_titles_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_mercenary_menu(daemon, c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: open_factions_menu(daemon, c, p, g),
        ],
    )


def open_lieutenant_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    """Open opt-in Signature Lieutenant management & budget-guarded Player2 menu (`MERC-2`)."""
    if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
        return False
    mgr = getattr(daemon, 'merc_mgr', None)
    if mgr is None:
        return False
    prof = mgr.get_or_init_lieutenant_profile(daemon, pname)
    active = mgr.lieutenant_for_owner(pname)
    snap = mgr.get_budget(daemon).snapshot()
    spent = snap.get('spent_today') or 0.0
    daily = snap.get('daily') or 200
    presets = ('vanguard', 'sentinel', 'corsair', 'slicer')
    cur_p = str(prof.get('preset') or 'vanguard')
    nxt_p = presets[(presets.index(cur_p) + 1) % len(presets)] if cur_p in presets else 'vanguard'

    is_droid_lt = merc_mod.is_droid_merc(preset_key=cur_p)
    lines = [
        f"Lieutenant: {prof['name']} ({prof.get('title') or cur_p})",
        f"State: {'ACTIVE' if active else 'Quarters (Opt-In)'} | Cost: 0 cr/hr",
        f"LLM Budget: {spent:g}/{daily:g}J | {snap.get('last_minute', 0)}/{snap.get('minute_limit', 6)}/min",
    ]
    if active and active.get('protocol_names'):
        lines.append(f"Protocols: {', '.join(active['protocol_names'])}")
    lines.append(f"Persona: {_clip_words(prof['personality'], 84)}")

    summon_lbl = (
        f"1. Dismiss {prof['name']} to Quarters"
        if active else
        (f"1. Fit & Summon {prof['name']} ({cur_p.title()})" if is_droid_lt else f"1. Summon {prof['name']} ({cur_p.title()})")
    )
    rows = [
        settings_page._clip_utf8(summon_lbl, 62),
        settings_page._clip_utf8(f"2. Switch Preset -> {nxt_p.title()}", 62),
        '3. Quick Tactical Check-In',
        '4. Print Persona & Joule Budget',
        '5. < Back to Mercenary Squads',
    ]

    def _toggle_summon():
        if mgr.lieutenant_for_owner(pname) is not None:
            _, msg = mgr.dismiss_lieutenant(daemon, pname)
            daemon._say_to_player(pname, guest_entry, msg)
            open_lieutenant_menu(daemon, int(cid), pname, guest_entry)
            return
        if is_droid_lt:
            open_droid_protocol_menu(
                daemon, int(cid), pname, guest_entry, '', lieutenant_preset=cur_p,
            )
            return
        _, msg, _ = mgr.summon_lieutenant(daemon, guest_entry, pname, cur_p)
        daemon._say_to_player(pname, guest_entry, msg)
        open_lieutenant_menu(daemon, int(cid), pname, guest_entry)

    def _cycle_preset():
        if mgr.lieutenant_for_owner(pname) is not None:
            mgr.dismiss_lieutenant(daemon, pname)
        mgr.get_or_init_lieutenant_profile(daemon, pname, preset_key=nxt_p)
        daemon._say_to_player(pname, guest_entry, f"[LIEUTENANT] {pname}: switched preset to {nxt_p.title()}.")
        open_lieutenant_menu(daemon, int(cid), pname, guest_entry)

    menu_spec = settings_page._validate_spec({
        'button': 'Lieutenant',
        'title': settings_page._clip_utf8(f"SIGNATURE LIEUTENANT // {cur_p.upper()}", 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(
        int(cid),
        menu_spec,
        [
            _toggle_summon,
            _cycle_preset,
            lambda p=pname, g=guest_entry: mgr.talk_to_lieutenant(daemon, g, p, 'Tactical status check?'),
            lambda p=pname, g=guest_entry: daemon._say_to_player(p, g, mgr.format_lieutenant_status(daemon, p)),
            lambda c=int(cid), p=pname, g=guest_entry: open_mercenary_menu(daemon, c, p, g, page=0),
        ],
    )


def open_droid_protocol_menu(
    daemon,
    cid: int,
    pname: str,
    guest_entry: dict,
    spec_key: str,
    *,
    selected: tuple[str, ...] = (),
    page: int = 0,
    return_page: int = 0,
    lieutenant_preset: str = '',
) -> bool:
    """Open 2-slot Droid Protocol fitting page before hiring a droid merc or summoning T3-V9 (`DROID-1`)."""
    if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
        return False
    mgr = getattr(daemon, 'merc_mgr', None)
    if mgr is None:
        return False
    lt_preset = mgr._clean_lt_preset(lieutenant_preset) if str(lieutenant_preset or '').strip() else ''
    k2_ok = merc_mod.has_k2_content(daemon)

    if lt_preset:
        if not merc_mod.is_droid_merc(preset_key=lt_preset):
            return open_lieutenant_menu(daemon, int(cid), pname, guest_entry)
        prof = mgr.get_or_init_lieutenant_profile(daemon, pname, preset_key=lt_preset)
        _, _, resolved_sel = merc_mod.validate_droid_protocols(
            selected,
            preset_key=lt_preset,
            k2_available=k2_ok,
        )
        base_cost = 0
        base_upkeep = 0
        chassis_name = str(prof['name'])
        chassis_role = str(prof.get('title') or 'Droid Lieutenant')
        confirm_verb = 'Summon'
        cancel_label = '< Cancel to Lieutenant'
        sk_arg = ''
    else:
        spec = merc_mod.resolve_merc_spec(spec_key)
        if spec is None or not merc_mod.is_droid_merc(spec):
            return open_mercenary_menu(daemon, cid, pname, guest_entry, page=return_page)
        _, _, resolved_sel = merc_mod.validate_droid_protocols(
            selected,
            spec=spec,
            k2_available=k2_ok,
        )
        base_cost = int(spec.hire_cost)
        base_upkeep = int(spec.upkeep_per_hr)
        chassis_name = spec.name
        chassis_role = spec.role.title()
        confirm_verb = 'Hire'
        cancel_label = '< Cancel to Mercenary Squads'
        sk_arg = spec.key

    sel_keys = tuple(p.key for p in resolved_sel)
    extra_cost, extra_upkeep = merc_mod.protocol_cost_and_upkeep(resolved_sel)
    total_cost = base_cost + extra_cost
    total_upkeep = base_upkeep + extra_upkeep
    fitted_lbl = ' + '.join(p.name for p in resolved_sel) if resolved_sel else 'None (Base Chassis)'

    def _next_selection(toggle_key: str) -> tuple[str, ...]:
        pspec = merc_mod.DROID_PROTOCOL_BY_KEY.get(toggle_key)
        if pspec is None:
            return sel_keys
        if toggle_key in sel_keys:
            return tuple(k for k in sel_keys if k != toggle_key)
        out = list(sel_keys)
        if pspec.category == 'plating':
            # Swap existing plating cleanly so UI never triggers 2-plating error.
            out = [k for k in out if merc_mod.DROID_PROTOCOL_BY_KEY[k].category != 'plating']
        if len(out) >= merc_mod.DROID_PROTOCOL_SLOTS:
            return tuple(out)
        out.append(toggle_key)
        return tuple(out)

    def _confirm_action(c=int(cid), p=pname, g=guest_entry, sk=sk_arg, sl=sel_keys, rp=return_page, lp=lt_preset):
        if lp:
            daemon._say_to_player(p, g, mgr.summon_lieutenant(daemon, g, p, lp, protocols=sl)[1])
            open_lieutenant_menu(daemon, c, p, g)
        else:
            daemon._say_to_player(p, g, mgr.hire_merc(daemon, g, p, sk, protocols=sl)[1])
            open_mercenary_menu(daemon, c, p, g, page=rp)

    def _cancel_action(c=int(cid), p=pname, g=guest_entry, rp=return_page, lp=lt_preset):
        if lp:
            open_lieutenant_menu(daemon, c, p, g)
        else:
            open_mercenary_menu(daemon, c, p, g, page=rp)

    pg = int(page) % 2
    short_nm = chassis_name.split()[-1] if len(chassis_name) > 16 else chassis_name
    hire_row = f"{total_cost}cr"
    total_lbl = 'Total Summon' if lt_preset else 'Total Hire'
    lines = [
        f"Chassis: {chassis_name} ({chassis_role})",
        f"Slots ({len(sel_keys)}/{merc_mod.DROID_PROTOCOL_SLOTS}): {fitted_lbl}",
        f"{total_lbl}: {total_cost} cr | Upkeep: {total_upkeep} cr/hr",
    ]
    rows: list[str] = []
    actions = []

    if pg == 0:
        platings = [p for p in merc_mod.DROID_PROTOCOLS if p.category == 'plating']
        for idx, pspec in enumerate(platings, 1):
            mark = '[ON] ' if pspec.key in sel_keys else ''
            rows.append(_clip(f"{idx}. {mark}{pspec.name} (+{pspec.ac_bonus} Def, {pspec.hire_cost}cr)", 64))
            actions.append(
                lambda pk=pspec.key, c=int(cid), p=pname, g=guest_entry, sk=sk_arg, rp=return_page, lp=lt_preset:
                open_droid_protocol_menu(
                    daemon, c, p, g, sk, selected=_next_selection(pk), page=0, return_page=rp, lieutenant_preset=lp,
                )
            )
        rows.append('4. Next: Systems & Cancel (2/2) >')
        actions.append(
            lambda c=int(cid), p=pname, g=guest_entry, sk=sk_arg, sl=sel_keys, rp=return_page, lp=lt_preset:
            open_droid_protocol_menu(
                daemon, c, p, g, sk, selected=sl, page=1, return_page=rp, lieutenant_preset=lp,
            )
        )
        rows.append(_clip(f"5. {confirm_verb} {short_nm} ({hire_row}, {len(sel_keys)}/2)", 64))
        actions.append(_confirm_action)
    else:
        systems = [p for p in merc_mod.available_droid_protocols(daemon) if p.category != 'plating']
        for idx, pspec in enumerate(systems, 1):
            mark = '[ON] ' if pspec.key in sel_keys else ''
            rows.append(_clip(f"{idx}. {mark}{pspec.name} ({pspec.summary}, {pspec.hire_cost}cr)", 64))
            actions.append(
                lambda pk=pspec.key, c=int(cid), p=pname, g=guest_entry, sk=sk_arg, rp=return_page, lp=lt_preset:
                open_droid_protocol_menu(
                    daemon, c, p, g, sk, selected=_next_selection(pk), page=1, return_page=rp, lieutenant_preset=lp,
                )
            )
        rows.append(_clip(f"{len(rows) + 1}. < Back: Dura Plating (1/2)", 64))
        actions.append(
            lambda c=int(cid), p=pname, g=guest_entry, sk=sk_arg, sl=sel_keys, rp=return_page, lp=lt_preset:
            open_droid_protocol_menu(
                daemon, c, p, g, sk, selected=sl, page=0, return_page=rp, lieutenant_preset=lp,
            )
        )
        rows.append(_clip(f"{len(rows) + 1}. {confirm_verb} {short_nm} ({hire_row}, {len(sel_keys)}/2)", 64))
        actions.append(_confirm_action)
        rows.append(_clip(f"{len(rows) + 1}. {cancel_label}", 64))
        actions.append(_cancel_action)

    menu_spec = settings_page._validate_spec({
        'button': 'Fit Protocols',
        'title': _clip(f'FIT DROID PROTOCOLS ({pg + 1}/2)', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), menu_spec, actions)


def open_mercenary_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Paginated Mercenary Hiring & Guild Wars 4-Slot Squad Roster menu (`MERC-1`/`MERC-2`)."""
    if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
        return False
    mgr = getattr(daemon, 'merc_mgr', None)
    if mgr is None:
        return False
    members, is_ops = mgr.group_members_for(daemon, pname)
    group_mercs = mgr.mercs_for_group(daemon, members)
    pool = list(merc_mod.MERC_ARCHETYPES)
    chunk_size = 2
    total_pages = max(1, (len(pool) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = pool[cur_page * chunk_size:(cur_page + 1) * chunk_size]
    active_lt = mgr.lieutenant_for_owner(pname)

    lines = [
        f"Slots: {len(members)} Humans + {len(group_mercs)} Mercs / 4",
        f"Mode: {'Ops >4 Locked' if (is_ops and len(members) > 4) else '0-Joule AI + Opt-In Lt'}",
        f"Lieutenant: {active_lt['name'] + ' [ACTIVE]' if active_lt else 'Quarters (Opt-In)'}",
    ]
    rows = []
    actions = []
    for idx, spec in enumerate(chunk, 1):
        lines.append(f"{idx}. {spec.name} ({spec.role.title()}) {spec.hire_cost}cr")
        if merc_mod.is_droid_merc(spec):
            rows.append(f"{idx}. Fit & Hire {spec.name[:20]} ({spec.hire_cost}cr+)"[:62])
            actions.append(
                lambda k=spec.key, c=int(cid), p=pname, g=guest_entry, pg=cur_page:
                open_droid_protocol_menu(daemon, c, p, g, k, selected=(), page=0, return_page=pg)
            )
        else:
            rows.append(f"{idx}. Hire {spec.name[:24]} ({spec.hire_cost}cr)"[:62])
            actions.append(
                lambda k=spec.key, c=int(cid), p=pname, g=guest_entry, pg=cur_page: (
                    daemon._say_to_player(p, g, mgr.hire_merc(daemon, g, p, k)[1]),
                    open_mercenary_menu(daemon, c, p, g, page=pg),
                )
            )
    rows.append(f"{len(rows) + 1}. Signature Lieutenant (>Manage)"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_lieutenant_menu(daemon, c, p, g))
    nxt = (cur_page + 1) % total_pages
    rows.append(f"{len(rows) + 1}. Next Contracts ({nxt + 1}/{total_pages})"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_mercenary_menu(daemon, c, p, g, page=np))
    rows.append(f"{len(rows) + 1}. Dismiss All AI ({len(mgr.mercs_for_owner(pname))})"[:62])
    actions.append(
        lambda c=int(cid), p=pname, g=guest_entry, pg=cur_page: (
            daemon._say_to_player(p, g, mgr.dismiss_for_owner(daemon, p, 'all')[1]),
            open_mercenary_menu(daemon, c, p, g, page=pg),
        )
    )
    menu_spec = settings_page._validate_spec({
        'button': 'Mercenary Squad',
        'title': _clip(f'MERCENARY SQUADS ({cur_page + 1}/{total_pages})', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), menu_spec, actions)


@travel_profiles.guarded
def open_bounties_and_titles_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    """Weekly Rotating Bounties & Streak Tracker (`BOUNTY-1`)."""
    bmgr = getattr(daemon, 'bounty_mgr', None)
    if bmgr is None:
        return False
    weekly_claims.retry_menu_reload(daemon, pname)
    prec = travel_profiles.read(daemon, pname)
    now = time.time()
    wb = bmgr.ensure_state(prec, ts=now)
    contracts = bmgr.contracts_for_daemon(daemon, ts=now)
    history = weekly_claims.statuses(daemon, pname, wb['week_key'])
    prog = wb.get('progress') or {}
    claimed = set(wb.get('claimed') or ())
    streak = int(wb.get('bounty_streak') or 0)
    lines = [
        f"Week: {wb['week_key']} | Streak: {streak}/3 (x{bmgr.streak_multiplier(streak):.2f})",
        f"Active Title: {bmgr.active_title_label(prec) or 'None'}",
    ]
    for c in contracts:
        cur = int(prog.get(c['slot'], 0))
        tag = weekly_claims.label(history, claimed, c, cur)
        lines.append(f"[{tag}] {c['title']} ({c['credits']}cr)")
    ev_active = bool(getattr(getattr(daemon, 'event_mgr', None), 'active_event', None))
    spec = settings_page._validate_spec({
        'button': 'Weekly Bounties',
        'title': 'WEEKLY BOUNTIES & TITLES',
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [
            '1. Claim Ready Weekly Bounties',
            '2. Equip Earned Titles (>Titles)',
            f"3. Invasion Alert Status ({'ACTIVE' if ev_active else 'Clear'})"[:62],
            '4. < Back to Party & Social',
        ],
        'back': 'Close',
    })
    original = transit.snapshot(guest_entry)

    def claim_ready():
        if original['id'] != int(cid) or not rewards.claimant(daemon, original, pname):
            return
        _, message = bmgr.claim_completed(daemon, original, pname)
        name = rewards.claimant(daemon, original, pname)
        if name:
            item_receipt.notify(daemon, original, name, message)
            if rewards.claimant(daemon, original, name):
                open_bounties_and_titles_menu(daemon, cid, name, original)

    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            claim_ready,
            lambda c=int(cid), p=pname, g=guest_entry: open_titles_menu(daemon, c, p, g, page=0),
            lambda p=pname, g=guest_entry: daemon._say_to_player(
                p, g, daemon.event_mgr.status_summary(daemon) if hasattr(daemon, 'event_mgr') and daemon.event_mgr else 'Events offline.'
            ),
            lambda c=int(cid), p=pname, g=guest_entry: open_social_menu(daemon, c, p, g),
        ],
    )


@travel_profiles.guarded
def open_titles_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Strict whitelisted player Title selector (`BOUNTY-1`)."""
    bmgr = getattr(daemon, 'bounty_mgr', None)
    if bmgr is None:
        return False
    prec = travel_profiles.read(daemon, pname)
    bmgr.evaluate_title_unlocks(prec)
    unlocked = list(prec.get('unlocked_titles') or ())
    specs = [bounties_mod.TITLE_BY_ID[tid] for tid in unlocked if tid in bounties_mod.TITLE_BY_ID]
    paginated = len(specs) > 3
    chunk_size = 2 if paginated else 3
    total_pages = max(1, (len(specs) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = specs[cur_page * chunk_size:(cur_page + 1) * chunk_size]
    cur_lbl = bmgr.active_title_label(prec) or 'None'
    lines = [f"Active Title: [{cur_lbl}]", f"Unlocked: {len(specs)}/{len(bounties_mod.TITLE_CATALOG)}"]
    rows = []
    actions = []
    if not chunk:
        lines.append('No titles unlocked yet.')
        rows.append('1. Clear Active Title')
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: (
            daemon._say_to_player(p, g, bmgr.set_active_title(daemon, p, 'clear', guest_entry=g)[1]),
            open_titles_menu(daemon, c, p, g, page=0),
        ))
    else:
        for idx, tspec in enumerate(chunk, 1):
            lines.append(f"{idx}. [{tspec.label}] - {tspec.unlock_rule}")
            rows.append(_clip(f"{idx}. Equip [{tspec.label}]", 62))
            actions.append(
                lambda tid=tspec.title_id, c=int(cid), p=pname, g=guest_entry, pg=cur_page: (
                    daemon._say_to_player(p, g, bmgr.set_active_title(daemon, p, tid, guest_entry=g)[1]),
                    open_titles_menu(daemon, c, p, g, page=pg),
                )
            )
        rows.append(f"{len(rows) + 1}. Clear Active Title")
        actions.append(
            lambda c=int(cid), p=pname, g=guest_entry, pg=cur_page: (
                daemon._say_to_player(p, g, bmgr.set_active_title(daemon, p, 'clear', guest_entry=g)[1]),
                open_titles_menu(daemon, c, p, g, page=pg),
            )
        )
    if paginated:
        nxt = (cur_page + 1) % total_pages
        rows.append(_clip(f"{len(rows) + 1}. Next Titles ({nxt + 1}/{total_pages}) >", 62))
        actions.append(
            lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_titles_menu(daemon, c, p, g, page=np)
        )
    rows.append(f"{len(rows) + 1}. < Back to Weekly Bounties")
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_bounties_and_titles_menu(daemon, c, p, g))
    spec = settings_page._validate_spec({
        'button': 'Earned Titles',
        'title': _clip(f'PLAYER TITLES ({cur_page + 1}/{total_pages})', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': rows,
        'back': 'Close',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)



def taunt_nearest_hostile(daemon, guest_entry: dict, speaker: str) -> tuple[bool, str]:
    """Pull nearest live boss or camp/patrol enemy onto `speaker` via `coopsandbox taunt`."""
    gpos = (guest_entry.get('guest') or {}).get('position') or daemon.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
    candidates: list[tuple[float, int, str]] = []
    if daemon.boss and daemon.boss.get('id'):
        bpos = daemon.boss.get('anchor') or gpos
        candidates.append((math.dist(gpos[:2], bpos[:2]), int(daemon.boss['id']), str(daemon.boss.get('name') or 'World Boss')))
    for camp in getattr(daemon, 'camps', ()) or ():
        cpos = camp.get('anchor') or gpos
        for mid in (camp.get('mobs') or ()):
            candidates.append((math.dist(gpos[:2], cpos[:2]), int(mid), str(camp.get('name') or 'Hostile')))
    for pat in getattr(daemon, 'patrols', ()) or ():
        if pat.get('mob_id'):
            wps = pat.get('waypoints') or (gpos,)
            ppos = wps[int(pat.get('wp_idx') or 0) % len(wps)]
            candidates.append((math.dist(gpos[:2], ppos[:2]), int(pat['mob_id']), 'Patrol'))
    hmgr = getattr(daemon, 'holodeck_mgr', None)
    if hmgr is not None and hmgr.has_active_session():
        for mid, mrec in (hmgr.session.get('mobs') or {}).items():
            mpos = mrec.get('pos') or gpos
            candidates.append((math.dist(gpos[:2], mpos[:2]), int(mid), str(mrec.get('name') or 'Holodeck')))
    if not candidates:
        msg = f"{speaker}: no active boss or hostile targets nearby to taunt."
        daemon._say_to_player(speaker, guest_entry, msg)
        return False, msg
    _, npc_cid, label = min(candidates, key=lambda x: x[0])
    tref = str(int(guest_entry['id'])) if guest_entry.get('id') is not None else speaker
    try:
        res = daemon._sandbox_op('taunt', tref, npc_cid)
        if not (res or {}).get('ok'):
            raise RuntimeError('taunt failed')
    except RuntimeError as err:
        msg = f"{speaker}: taunt failed ({err})."
        daemon._say_to_player(speaker, guest_entry, msg)
        return False, msg
    msg = f"[TAUNT] {speaker} pulled threat from {label} (#{npc_cid})!"
    daemon._say_to_player(speaker, guest_entry, msg)
    return True, msg


@travel_profiles.guarded
def open_conquest_beacon_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    """Open native `ModMenuScreen` Control Beacon interface for `daemon.zone.zone_id`."""
    cmgr = getattr(daemon, 'conquest_mgr', None)
    if cmgr is None:
        return False
    prec = travel_profiles.read(daemon, pname)
    fid = conquest_mod.player_primary_faction(prec)
    snap = cmgr.get_territory(daemon.zone.zone_id)
    held = cmgr.held_counts()
    actor_held = held.get(fid, 0) if fid else 0
    underdog = conquest_mod.underdog_capture_multiplier(actor_held)
    lines = []
    if snap is None:
        hq_own = conquest_mod.immutable_hq_owner(daemon.zone.zone_id, daemon.config.galaxy_mode)
        if hq_own:
            lines.append(f"Immutable HQ: {conquest_mod.faction_short_name(hq_own)}")
        else:
            lines.append('Safe / non-contestable sanctuary zone.')
    else:
        lines.append(f"Holder: {snap['owner_name']} (Held: {held.get(snap['owner'], 0)})")
        if snap['challenger']:
            lines.append(f"Challenger: {snap['challenger_name']} {snap['progress_bar']}")
        else:
            lines.append(f"Beacon: {snap['progress_bar']} (Uncontested)")
        if snap['is_locked']:
            lines.append(f"Stabilized: {conquest_mod._format_duration_short(snap['lock_remaining_sec'])} left")
        if fid:
            fshort = conquest_mod.faction_short_name(fid)
            note = f"Your Banner: {fshort} ({actor_held} held"
            if underdog > 1.0:
                note += f", Underdog x{underdog:.2f}"
            note += ')'
            lines.append(note)
        else:
            lines.append('Unaligned: complete a Faction HQ Trial first.')
        if snap['overextension_mult'] > 1.0:
            lines.append(f"Holder Overextended: x{snap['overextension_mult']:.2f} speed")
        if snap.get('rally_active'):
            lines.append(
                f"Rally Warrant: {conquest_mod.faction_short_name(snap.get('rally_faction') or '')} +20% ({conquest_mod._format_duration_short(snap.get('rally_remaining_sec', 0))})"
            )

    wrapped = settings_page._wrap_desc(lines, width=44).replace('—', '-')
    if not fid:
        act_row = '1. Join a Faction First (>Bases)'
        act_cb = lambda c=int(cid), p=pname, g=guest_entry: (
            conquest_mod.apply_daemon_beacon_push(daemon, c, p, g),
            open_faction_leads_menu(daemon, c, p, g),
        )
    elif snap is not None and snap.get('is_locked'):
        act_row = '1. Beacon Stabilized (Inspect Lock)'
        act_cb = lambda c=int(cid), p=pname, g=guest_entry: conquest_mod.apply_daemon_beacon_push(daemon, c, p, g)
    elif snap is not None and fid == snap.get('owner'):
        act_row = f"1. Reinforce {conquest_mod.faction_short_name(fid)[:24]}"[:62]
        act_cb = lambda c=int(cid), p=pname, g=guest_entry: conquest_mod.apply_daemon_beacon_push(daemon, c, p, g)
    else:
        banner = conquest_mod.faction_short_name(fid)[:24] if fid else 'Banner'
        act_row = f"1. Push Control ({banner})"[:62]
        act_cb = lambda c=int(cid), p=pname, g=guest_entry: conquest_mod.apply_daemon_beacon_push(daemon, c, p, g)

    csnap = factions_mod.career_snapshot_for_player(prec, fid) if fid else {}
    if csnap.get('can_use_officer_warrant'):
        war_row = '4. Issue Officer Rally Warrant (+20%)'
    elif csnap.get('censure_status') in ('probation', 'excommunicated'):
        war_row = '4. Warrant Locked (HQ Atonement Req.)'
    else:
        war_row = '4. Officer Warrant (Stage 4 / 450+ Rep)'

    spec = {
        'button': 'Control Beacon',
        'title': _clip(f"CONQUEST // {daemon.zone.planet.upper()}", 40),
        'text': wrapped[:1990],
        'rows': [
            _clip(act_row, 62),
            '2. Open Galaxy War Map (>Map)',
            '3. Messages & Faction Bases (>View)',
            _clip(war_row, 62),
            '5. Refresh Beacon Telemetry',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            act_cb,
            lambda c=int(cid), p=pname, g=guest_entry: open_conquest_map_menu(daemon, c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: open_faction_leads_menu(daemon, c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: conquest_mod.apply_daemon_rally_warrant(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_conquest_beacon_menu(daemon, c, p, g),
        ],
    )


@travel_profiles.guarded
def open_field_quartermaster_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Open Warfront Field Quartermaster supply menu with Conquest tariffs & rival refusal."""
    cmgr = getattr(daemon, 'conquest_mgr', None)
    snap = cmgr.get_territory(daemon.zone.zone_id) if cmgr is not None else None
    zone_owner = str((snap or {}).get('owner') or '').strip().lower()
    prec = travel_profiles.read(daemon, pname)
    pfid = conquest_mod.player_primary_faction(prec)
    cen = factions_mod.censure_record(prec, pfid) if pfid else {'status': 'good_standing'}
    on_prob = cen.get('status') in ('probation', 'excommunicated')
    is_safe = bool(daemon._zone_is_safe()) if hasattr(daemon, '_zone_is_safe') else False
    gid = econ._player_epoch(daemon)
    v_mult = econ._daemon_price_multiplier(daemon)
    try:
        credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError:
        credits = 0

    owner_short = conquest_mod.faction_short_name(zone_owner) if zone_owner else 'Frontier'
    if pfid and zone_owner and factions_mod.are_factions_rival(pfid, zone_owner):
        refusal_txt = (
            f"{owner_short} Field Quartermaster refuses service to rival "
            f"{conquest_mod.faction_short_name(pfid)} forces!"
        )
        daemon._say_to_player(pname, guest_entry, f"[QUARTERMASTER] {pname}: {refusal_txt}")
        spec = settings_page._validate_spec({
            'button': 'Field Quartermaster',
            'title': settings_page._clip_utf8(f"{owner_short.upper()} SUPPLY REFUSED", 40),
            'text': settings_page._wrap_desc([refusal_txt, f"Your Banner: {conquest_mod.faction_short_name(pfid)}"], width=44)[:1990],
            'rows': ['1. View Galaxy War Map (>Conquest)'],
            'back': 'Close',
        })
        return daemon.send_remote_menu(
            int(cid),
            spec,
            [lambda c=int(cid), p=pname, g=guest_entry: open_conquest_map_menu(daemon, c, p, g, page=0)],
        )

    pool = [it for it in (econ.tier_items(1, game_id=gid) + econ.tier_items(2, game_id=gid)) if not econ.is_raid_restricted(it.resref)]
    chunk_size = 3
    total_pages = max(1, (len(pool) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = pool[cur_page * chunk_size:(cur_page + 1) * chunk_size]

    c_tariff = econ.council_tariff_for(daemon, daemon.zone.zone_id, pfid)
    sample_note = 'Standard Field Rates'
    if chunk:
        _, _, sample_note = econ.field_quartermaster_price(
            chunk[0], zone_owner=zone_owner, player_faction=pfid,
            on_probation=on_prob, is_safe_or_hq=is_safe, game_id=gid, price_multiplier=v_mult,
            council_tariff_delta=c_tariff,
        )
    lines = [
        f"Controller: {owner_short} | Credits: {credits} cr",
        f"Tariff: {sample_note}",
    ]
    rows = []
    actions = []
    for idx, item in enumerate(chunk, 1):
        price, _, _ = econ.field_quartermaster_price(
            item, zone_owner=zone_owner, player_faction=pfid,
            on_probation=on_prob, is_safe_or_hq=is_safe, game_id=gid, price_multiplier=v_mult,
            council_tariff_delta=c_tariff,
        )
        p_val = int(price or 0)
        lines.append(f"{idx}. {item.name} - {p_val} cr (Lv{item.min_level})")
        rows.append(f"{idx}. {item.name[:32]} ({p_val}cr)"[:62])
        actions.append(
            lambda p=pname, g=guest_entry, code=item.code, c=int(cid), pg=cur_page: (
                daemon._say_to_player(p, g, econ.buy_field_quartermaster_item(daemon, g, p, code, 1)[1]),
                open_field_quartermaster_menu(daemon, c, p, g, page=pg),
            )
        )
    nxt = (cur_page + 1) % total_pages
    rows.append(f"{len(chunk) + 1}. Next Supplies ({nxt + 1}/{total_pages})"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_field_quartermaster_menu(daemon, c, p, g, page=np))
    rows.append(f"{len(chunk) + 2}. View Sector Warfront Map"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_conquest_map_menu(daemon, c, p, g, page=0))

    spec = settings_page._validate_spec({
        'button': 'Field Quartermaster',
        'title': _clip(f"{owner_short.upper()} QUARTERMASTER", 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Close',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)



def open_conquest_map_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Paginated Galaxy War Map `ModMenuScreen` displaying live 12-faction territory ownership."""
    cmgr = getattr(daemon, 'conquest_mgr', None)
    if cmgr is None:
        return False
    snap = cmgr.galaxy_overview()
    terrs = snap.get('territories') or []
    chunk_size = 4
    total_pages = max(1, (len(terrs) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = terrs[cur_page * chunk_size:(cur_page + 1) * chunk_size]

    held = snap.get('held_counts') or {}
    leaders = sorted(
        ((fid, cnt) for fid, cnt in held.items() if cnt > 0),
        key=lambda kv: (-kv[1], kv[0]),
    )
    lead_summary = ', '.join(f"{conquest_mod.faction_short_name(f)}:{c}" for f, c in leaders[:3]) or 'None claimed'
    lines = [f"Held: {lead_summary}"]
    rows = []
    actions = []
    for idx, t in enumerate(chunk, 1):
        chal_txt = f"->{t['challenger_name']} {int(round(t['progress']))}%" if t['challenger'] else ''
        lock_txt = ' [LOCK]' if t['is_locked'] else ''
        lines.append(f"{t['zone_id']}: {t['owner_name']}{chal_txt}{lock_txt}")
        rows.append(f"{idx}. {t['zone_id']} ({t['owner_name'][:20]}){lock_txt}"[:62])
        actions.append(
            lambda p=pname, g=guest_entry, z=t['zone_id']: [
                daemon._say_to_player(p, g, ln) for ln in cmgr.format_conquest_status(z)
            ]
        )

    nxt = (cur_page + 1) % total_pages
    rows.append(f"{len(chunk) + 1}. Next War Sectors ({nxt + 1}/{total_pages})"[:62])
    actions.append(
        lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_conquest_map_menu(daemon, c, p, g, page=np)
    )
    wrapped = settings_page._wrap_desc(lines, width=44).replace('—', '-')
    spec = {
        'button': 'Galaxy War Map',
        'title': _clip(f'GALAXY WAR MAP ({cur_page + 1}/{total_pages})', 40),
        'text': wrapped[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Close',
    }
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_holodeck_parse_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    """Open latest Combat Holodeck DPS/mitigation parse summary (`ARENA-1`)."""
    hmgr = getattr(daemon, 'holodeck_mgr', None)
    parse = hmgr.last_parse.get(pname) if hmgr is not None else None
    if not parse:
        lines = [
            'No practice parses recorded yet.',
            'Select any encounter from the Holodeck',
            'menu to measure DPS, crits, and deflects.',
        ]
    else:
        lines = [
            f"Bout: {parse['preset_title']} ({parse['outcome']})",
            f"Time: {parse['elapsed_s']:.1f}s | DPS: {parse['dps']:.1f}",
            f"DMG Dealt: {parse['damage_dealt']} | Taken: {parse['damage_taken']}",
            f"Hits: {parse['hits']} (Crits: {parse['crits']})",
            f"Deflect: {parse['deflects']} | Parry: {parse['parries']} | Redir: {parse['redirects']}",
            f"Mitigation: {parse['mitigation_pct']:.0f}% | Dodge/Hit: {parse['telegraphs_dodged']}/{parse['telegraphs_hit']}",
            'Rewards: 0 XP, 0 cr, 0 drops (Practice)',
        ]
    wrapped = settings_page._wrap_desc(lines, width=44).replace('—', '-')
    spec = settings_page._validate_spec({
        'button': 'Combat Holodeck',
        'title': 'HOLODECK COMBAT PARSE',
        'text': wrapped[:1990],
        'rows': [
            '1. Print Parse to Chat',
            '2. < Back to Holodeck Menu',
        ],
        'back': 'Close',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda p=pname, g=guest_entry, pr=parse: daemon._say_to_player(
                p, g,
                f"[HOLODECK PARSE] {pr['preset_title']} ({pr['outcome']}): DMG {pr['damage_dealt']} ({pr['dps']:.1f} DPS), "
                f"Crits {pr['crits']}, Deflect {pr['deflects']}, Mitigation {pr['mitigation_pct']:.0f}%, 0 XP/0 cr."
                if pr else f"{p}: no practice parse yet.",
            ),
            lambda c=int(cid), p=pname, g=guest_entry: open_holodeck_menu(daemon, c, p, g, page=0),
        ],
    )


def open_holodeck_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Open `ModMenuScreen` Combat Holodeck Terminal selector (`ARENA-1`)."""
    hmgr = getattr(daemon, 'holodeck_mgr', None)
    if hmgr is None:
        return False
    sess = hmgr.session
    if sess is not None:
        lines = [
            f"Active Bout: {sess['preset']['title']}",
            f"Live Projections: {len(sess['mobs'])} | Wave {sess['wave_idx'] + 1}/{len(sess['preset']['waves'])}",
            f"Squad Size: {len(sess['participants'])}/8 | Practice: 0 XP / 0 cr",
            'Deaths restore 100% HP at terminal.',
        ]
        wrapped = settings_page._wrap_desc(lines, width=44).replace('—', '-')
        already_in = hmgr.is_participant(pname)
        spec = settings_page._validate_spec({
            'button': 'Combat Holodeck',
            'title': 'COMBAT HOLODECK (ACTIVE)',
            'text': wrapped[:1990],
            'rows': [
                '1. Join Active Practice' if not already_in else '1. Refresh Bout Status',
                '2. Stop / Reset Holodeck',
                '3. View Last Combat Parse',
            ],
            'back': 'Close',
        })
        return daemon.send_remote_menu(
            int(cid),
            spec,
            [
                (
                    lambda c=int(cid), p=pname, g=guest_entry: (
                        daemon._say_to_player(p, g, hmgr.join_active(daemon, p, g, time.monotonic())[1]),
                        open_holodeck_menu(daemon, c, p, g, page=0),
                    )
                ) if not already_in else (
                    lambda c=int(cid), p=pname, g=guest_entry: open_holodeck_menu(daemon, c, p, g, page=0)
                ),
                lambda c=int(cid), p=pname, g=guest_entry: (
                    hmgr.stop_session(daemon, reason='Reset', now=time.monotonic()),
                    open_holodeck_menu(daemon, c, p, g, page=0),
                ),
                lambda c=int(cid), p=pname, g=guest_entry: open_holodeck_parse_menu(daemon, c, p, g),
            ],
        )

    presets = raids_mod.HOLODECK_PRESETS
    chunk_size = 3
    total_pages = max(1, (len(presets) + chunk_size - 1) // chunk_size)
    cur_page = int(page) % total_pages
    chunk = presets[cur_page * chunk_size:(cur_page + 1) * chunk_size]
    lines = [
        'Simulated Holo-Dueling (Zero Risk/Reward)',
        '0 XP | 0 Credits | 0 Loot | 0 Durability Loss',
    ]
    rows = []
    actions = []
    for idx, pr in enumerate(chunk, 1):
        lines.append(f"{idx}. {pr['title']}: {pr['desc']}")
        rows.append(f"{idx}. {pr['short']}"[:62])
        def _start(p=pname, g=guest_entry, pid=pr['id']):
            snap = getattr(daemon, '_last_step_snapshot', None)
            cur_clients = (snap[0] or {}).get('clients') if isinstance(snap, tuple) and snap else None
            _, out_msg = hmgr.start_bout(daemon, p, g, pid, clients=cur_clients, now=time.monotonic())
            daemon._say_to_player(p, g, out_msg)
        actions.append(_start)
    nxt = (cur_page + 1) % total_pages
    rows.append(f"{len(rows) + 1}. Next Opponents ({nxt + 1}/{total_pages})"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_holodeck_menu(daemon, c, p, g, page=np))
    rows.append(f"{len(rows) + 1}. View Last Combat Parse"[:62])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_holodeck_parse_menu(daemon, c, p, g))

    wrapped = settings_page._wrap_desc(lines, width=44).replace('—', '-')
    spec = settings_page._validate_spec({
        'button': 'Combat Holodeck',
        'title': _clip(f'COMBAT HOLODECK ({cur_page + 1}/{total_pages})', 40),
        'text': wrapped[:1990],
        'rows': [_clip(r, 62) for r in rows],
        'back': 'Close',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


@travel_profiles.guarded
def open_ship_salvage_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    """Open Quartermaster Salvage Ops `ModMenuScreen` (`SHIP-3` walking Quartermaster click)."""
    prec = travel_profiles.read(daemon, pname)
    fleet_mod.ensure_fleet_fields(prec)
    unlocked = set(daemon._player_unlocked_ships(prec))
    cost_f, dur_f, _stage_hull, _eng_t = fleet_mod._active_mission_discounts(prec, unlocked=unlocked)
    m_cost = int(cost_f)
    m_dur = int(dur_f)
    missions = [m for m in prec['ship_missions'] if isinstance(m, dict)]
    now_ts = time.time()
    ready_n = sum(1 for m in missions if now_ts >= float(m.get('ready_at') or 0.0))
    qm_rk = fleet_mod.crew_rank(prec, 'quartermaster', active_only=True)
    lines = [
        f"Quartermaster Rank: {qm_rk}/3 | Active: {len(missions)}/{fleet_mod.MISSION_MAX_ACTIVE}",
        f"Ready to Claim: {ready_n} | Batch Cost: {m_cost} cr ({m_dur}s)",
        'Dispatch a planetary salvage team or claim loot:',
    ]
    spec = settings_page._validate_spec({
        'button': 'Quartermaster',
        'title': 'QUARTERMASTER SALVAGE OPS',
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [
            _clip(f'1. Launch Ore Survey ({m_cost}cr)', 62),
            _clip(f'2. Launch Crystal Survey ({m_cost}cr)', 62),
            _clip(f'3. Launch Bio Survey ({m_cost}cr)', 62),
            _clip(f'4. Claim Ready Salvage ({ready_n})', 62),
            '5. < Back to Fleet Ops',
        ],
        'back': 'Close',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, fleet_mod.start_salvage_mission(daemon, g, p, 'ore')[1]),
                open_ship_salvage_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, fleet_mod.start_salvage_mission(daemon, g, p, 'crystal')[1]),
                open_ship_salvage_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, fleet_mod.start_salvage_mission(daemon, g, p, 'bio')[1]),
                open_ship_salvage_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, fleet_mod.claim_salvage_missions(daemon, p)[1]),
                open_ship_salvage_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: open_ship_fleet_menu(daemon, c, p, g),
        ],
    )


@travel_profiles.guarded
def open_ship_trophy_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    """Open Flagship Trophy Gallery & Honours `ModMenuScreen` (`SHIP-3`)."""
    owner = pname
    hull_key = ''
    hull_short = 'Flagship'
    if hasattr(daemon, '_ship_instance_for'):
        sinfo = daemon._ship_instance_for(pname, refresh_owner=True) or {}
        owner = str(sinfo.get('owner') or pname).strip() or pname
        hull_key = str(sinfo.get('hull_key') or '').strip().lower()
        hull_short = str(sinfo.get('hull_short') or hull_short)
    prec = travel_profiles.read(daemon, owner) if owner != pname else travel_profiles.read(daemon, pname)
    fleet_mod.ensure_fleet_fields(prec)
    if not hull_key:
        active = daemon._active_ship_hull_for(owner)
        hull_key = active.key
        hull_short = active.short_name
    cur_zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    shard_hull = sandbox_mod.SHIP_HULL_BY_ZONE_ID.get(cur_zid)
    if shard_hull is not None:
        hull_key = shard_hull.key
        hull_short = shard_hull.short_name
    trophy_t = fleet_mod.bay_tier(prec, hull_key, 'trophy_hall')
    boss_kills = int(prec.get('boss_kills') or 0)
    raid_clears = int(prec.get('raid_clears') or 0)
    conq_pts = int(prec.get('conquest_points') or 0)
    bay_lvls = sum(int(v or 0) for v in (prec['ship_upgrades'].get(hull_key) or {}).values())
    lines = [
        f"Owner: {owner} | {hull_short} (Trophy T{trophy_t}/3)",
        f"Raid Clears: {raid_clears} | World Bosses: {boss_kills}",
        f"Conquest Honours: {conq_pts} | Deck Tiers: {bay_lvls}",
        'Showcase galactic conquests aboard your ship.',
    ]
    spec = settings_page._validate_spec({
        'button': 'Trophy Hall',
        'title': 'FLAGSHIP TROPHY GALLERY',
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': [
            '1. Upgrade Homestead Deck Bays',
            '2. Open Fleet Ops & Crew Roster',
            '3. View Raid Attunements & Keys',
        ],
        'back': 'Close',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: open_ship_upgrades_menu(daemon, c, p, g, page=0),
            lambda c=int(cid), p=pname, g=guest_entry: open_ship_fleet_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_raid_attunement_menu(daemon, c, p, g),
        ],
    )


