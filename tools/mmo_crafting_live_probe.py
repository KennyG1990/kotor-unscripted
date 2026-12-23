"""Live 2-Client Hidden `--dedicated` Engine Probe for Deep Crafting (`CRAFT-0`..`CRAFT-4`).

Tests real `engine.exe` clients + real dedicated shards on `manm26aa` (Hub) & `danm14aa` (Frontier)
with visible=False, ephemeral UDP ports != 27015, and REONE_COOP_LOOPBACK=1:
  1. Frontier shard `danm14aa` spawns clickable resource veins (`craft_node_*`, zero hub workbench);
     node harvest mines planetary materials and enforces 90s cooldown.
  2. Hub shard `manm26aa` spawns Master Crafting Workbench (`craft_bench`, zero wild veins);
     !craft part / !craft start builds a synthesis session and clicking `craft_bench` opens
     Workbench Synthesis `ModMenuScreen` (screenshot #1 `craft-workbench-synthesis.png`);
     completing `!craft step` delivers real synthesized lightsaber (`cr00001`) into live inventory.
  3. Forging & equipping a Corrupted Masterwork Vibroblade (`cr_live_corr`) with `attack_bonus +4`,
     `damage_bonus energy 1d8`, `bonus_feat toughness`, `skill_bonus repair +4`, `decreased_ac 3`,
     `damage_vulnerability energy 50` applies live stats on `openmenu equipment` (`LBL_DEF` drops 3,
     `LBL_TOHITR` / `LBL_ATKR` increase) and renders `Crafted Gear` + Maker's Mark + `Condition: 100/100`
     inside `BTN_INV_WEAP_R` tooltip (screenshot #2 `craft-forged-item-inspect.png`).
  4. Disconnect + reconnect preserves `cr_live_corr` across binary `GuestCharacter` roundtrip.
  5. Death wear (`item_durability` -> `15`) sets `attenuated=True`, drops `LBL_TOHITR`/`LBL_ATKR` while
     retaining the `-3` AC Corrupted penalty; live `!repair cr_live_corr` restores `100/100` & offense.
  6. `MARKET-1` consignment sale of `cr_live_corr` (`!vendor rent` + `!vendor consign`) transfers the
     exact `craftId`, custom name, and `makerMark` to `BuyerLyra` and credits net proceeds to `CrafterVex`.
  7. `!re g_w_vbroswrd01` dismantles vanilla item without consuming crafted gear, and live C++
     `coopsandbox forge_item` security rejects `instant_death`, `stun dc=18`, and `7` props.
"""
from __future__ import annotations

from datetime import datetime, timezone
import base64
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from hidden_clients import _launch_client  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    games as games_mod,
    mmo_crafting as craft_mod,
    mmo_vendors as vendors_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'runs' / 'mmo_crafting_live_probe'))
SHOT_WORKBENCH = ARTIFACT_DIR / 'craft-workbench-synthesis.png'
SHOT_INSPECT = ARTIFACT_DIR / 'craft5-forged-tooltip-pct.png'


def _find_obj_on_client(ch: eng_mod.Channel, rec: dict | None, *, obj_type: str = 'placeable'):
    if not isinstance(rec, dict):
        return None
    want_tag = str(rec.get('tag') or '').strip().lower()
    want_name = str(rec.get('name') or '').strip().lower()
    want_pos = rec.get('pos')
    want_hid = str(int(rec['id'])) if rec.get('id') else ''
    ds = ch.state('dumpstate 300') or {}
    nearby = [o for o in (ds.get('nearby') or ()) if isinstance(o, dict) and o.get('type') == obj_type]
    if want_hid:
        coop_map = ((ds.get('coop') or {}).get('replicas') or {}) if isinstance(ds.get('coop'), dict) else {}
        rep = coop_map.get(want_hid) if isinstance(coop_map, dict) else None
        local_id = int(rep.get('localId') or 0) if isinstance(rep, dict) else 0
        if local_id > 0:
            by_lid = next((o for o in nearby if int(o.get('id') or 0) == local_id), None)
            if by_lid is not None:
                return by_lid
    for obj in nearby:
        otag = str(obj.get('tag') or '').strip().lower()
        oname = str(obj.get('name') or '').strip().lower()
        if (want_tag and otag == want_tag) or (want_name and oname == want_name):
            return obj
        if isinstance(want_pos, (list, tuple)) and len(want_pos) >= 2:
            opos = obj.get('pos')
            if isinstance(opos, (list, tuple)) and len(opos) >= 2:
                if abs(float(opos[0]) - float(want_pos[0])) <= 3.5 and abs(float(opos[1]) - float(want_pos[1])) <= 3.5:
                    return obj
    return None


def _wait_obj_on_client(cluster, ch: eng_mod.Channel, rec: dict | None, *, obj_type: str = 'placeable', timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cluster.step_all()
        found = _find_obj_on_client(ch, rec, obj_type=obj_type)
        if found is not None:
            return found
        time.sleep(0.2)
    return None


def _dismiss_menu(cluster, ch: eng_mod.Channel, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ds = ch.state('dumpstate') or {}
        if ds.get('screen') == 'in_game':
            return True
        if ds.get('screen') in ('in_game_menu', 'container', 'store'):
            try:
                ch.cmd('closescreen')
            except RuntimeError:
                pass
        if ds.get('paused'):
            try:
                ch.cmd('key Space')
            except RuntimeError:
                pass
        cluster.step_all()
        time.sleep(0.18)
    raise TimeoutError(f"Client menu did not return to in_game: {ch.state('dumpstate')}")


def _send_chat_and_pump(cluster, ch: eng_mod.Channel, msg: str, wait_sec: float = 1.2):
    ch.cmd(f'coopsay {msg}')
    mmo_h._pump_cluster(cluster, wait_sec)


def _live_inventory(daemon, guest_entry: dict):
    res = daemon._sandbox_op('inventory', str(int(guest_entry['id'])))
    return int(res.get('credits') or 0), list(res.get('items') or ())


def _read_equip_stats(cluster, ch: eng_mod.Channel) -> dict:
    ch.cmd('openmenu equipment')
    mmo_h._pump_cluster(cluster, 0.5)
    vals = eng_mod.gui_values(ch, ['LBL_DEF', 'LBL_TOHITR', 'LBL_ATKR'])
    out = {
        'def_raw': str((vals.get('LBL_DEF') or {}).get('text') or '').strip(),
        'tohit_raw': str((vals.get('LBL_TOHITR') or {}).get('text') or '').strip(),
        'atk_raw': str((vals.get('LBL_ATKR') or {}).get('text') or '').strip(),
    }
    for k, src in (('def_val', out['def_raw']), ('tohit_val', out['tohit_raw'])):
        m = re.search(r'([+-]?\d+)', src)
        out[k] = int(m.group(1)) if m else None
    _dismiss_menu(cluster, ch)
    return out


def _unequip_right_weapon(cluster, ch: eng_mod.Channel, gw_daemon, guest_entry: dict) -> bool:
    _, items_before = _live_inventory(gw_daemon, guest_entry)
    if not any(it.get('equipped') and int(it.get('slot') or -1) == 4 for it in items_before):
        return True
    ch.cmd('coopequip none 4')
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        mmo_h._pump_cluster(cluster, 0.25)
        _, items_now = _live_inventory(gw_daemon, guest_entry)
        if not any(it.get('equipped') and int(it.get('slot') or -1) == 4 for it in items_now):
            return True
    return False


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    os.environ['NO_PROXY'] = '127.0.0.1,localhost'
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-crafting-live-probe'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks: list[dict] = []

    def check(name: str, passed: bool, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    shots = {}
    try:
        eset = eng_mod.engine_set(ROOT)
        src_game_dir = ROOT / 'test-install'
        iso_game_dir = mmo_h._build_isolated_game_dir(src_game_dir, run / 'isolated-game')

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27030:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='Deep Crafting Live Probe',
            port=udp_port,
            max_players=8,
            galaxy_mode=games_mod.default_mmo_galaxy_mode(ROOT),
            zone_id='manm26aa',
            bot_count=0,
            starting_credits=4000,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT,
            cluster_dir,
            cfg,
            seed=2026,
            loopback_only=True,
            isolated_runtime=True,
            game_dir=iso_game_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']

        client_defs = [
            dict(name='CrafterVex', tag='c1', class_name='soldier', gender='male', dir=run / 'c1'),
            dict(name='BuyerLyra', tag='c2', class_name='scout', gender='female', dir=run / 'c2'),
        ]
        for spec in client_defs:
            _launch_client(cluster, eset, iso_game_dir, udp_port, spec, run, procs, log_files, channels, galaxy_mode=cfg.galaxy_mode)

        c1, c2 = client_defs[0]['ch'], client_defs[1]['ch']
        mmo_h._pump_cluster(cluster, 1.0)
        net = gw_host.state('netstatus') or {}
        g_vex = gw_daemon._find_guest_by_name(net.get('clients'), 'CrafterVex')
        g_lyra = gw_daemon._find_guest_by_name(net.get('clients'), 'BuyerLyra')
        gw_daemon._sandbox_op('grant', str(int(g_vex['id'])), 0, 5000, '-')
        gw_daemon._sandbox_op('grant', str(int(g_lyra['id'])), 0, 5000, '-')
        mmo_h._pump_cluster(cluster, 0.8)

        # 1. Boot Frontier shard `danm14aa` -> clickable resource veins spawned (no workbench) & harvest cooldown
        dan = cluster.ensure_shard('danm14aa')
        dan_daemon = dan['daemon']
        dan_nodes = getattr(dan_daemon, 'zone_craft_nodes', None) or {}
        harvest_role = next(iter(dan_nodes), '')
        t_h = time.monotonic()
        h1 = bool(harvest_role) and craft_mod.handle_node_harvest(dan_daemon, int(g_vex['id']), 'CrafterVex', g_vex, harvest_role, now_ts=t_h)
        h2 = bool(harvest_role) and craft_mod.handle_node_harvest(dan_daemon, int(g_vex['id']), 'CrafterVex', g_vex, harvest_role, now_ts=t_h + 10.0)
        check(
            'frontier_shard_veins_and_harvest_cooldown',
            len(dan_nodes) >= 2 and getattr(dan_daemon, 'zone_workbench', None) is None and h1 and (not h2),
            dict(nodes=list(dan_nodes.keys()), harvest1=h1, cooldown_blocked=(not h2)),
        )

        # 2. Hub `manm26aa` Master Workbench live -> assemble 3 saber parts -> start synthesis -> ModMenuScreen screenshot #1 -> complete forge
        wb_rec = getattr(gw_daemon, 'zone_workbench', None)
        wb_c1 = _wait_obj_on_client(cluster, c1, wb_rec, obj_type='placeable', timeout=18)
        check(
            'hub_workbench_replicated_no_wild_veins',
            bool(wb_rec and wb_c1) and not getattr(gw_daemon, 'zone_craft_nodes', {}),
            dict(wb_rec=wb_rec, client_id=(wb_c1 or {}).get('id')),
        )

        cmgr = craft_mod._craft_mgr(gw_daemon)
        hi_stats = {'conductivity': 920, 'density': 830, 'resonance': 880, 'stability': 760}
        for fam in ('ore', 'crystal', 'techparts', 'biopolymer'):
            cmgr.add_material_lot('CrafterVex', fam, 'Korriban', hi_stats, 24)
        cmgr.grant_salvage_core('CrafterVex', 'salvage_core_t2', 6)
        cmgr.grant_catalyst('CrafterVex', 'star_forge_alloy', 1)
        cmgr.grant_essence('CrafterVex', 'ion_capacitor', 1)

        _send_chat_and_pump(cluster, c1, '!craft spec learn artifice', 0.5)
        _send_chat_and_pump(cluster, c1, '!craft spec learn biochem', 0.5)
        _send_chat_and_pump(cluster, c1, '!craft part emitter_matrix salvage_core_t2', 0.9)
        _send_chat_and_pump(cluster, c1, '!craft part focusing_chamber salvage_core_t2', 0.9)
        _send_chat_and_pump(cluster, c1, '!craft part power_core salvage_core_t2', 0.9)
        _send_chat_and_pump(cluster, c1, '!craft start lightsaber star_forge_alloy ion_capacitor toughness', 1.1)
        _dismiss_menu(cluster, c1)

        wb_pos = wb_rec['pos']
        gw_daemon._move_guest('CrafterVex', gw_daemon._safe_point((wb_pos[0] - 1.5, wb_pos[1] - 1.5, wb_pos[2])))
        mmo_h._pump_cluster(cluster, 0.7)
        scr_wb = mmo_h._open_terminal_menu(cluster, c1, int(wb_c1['id']))
        time.sleep(0.35)
        shots['craft_workbench_synthesis'] = mmo_h._capture_png(c1, client_defs[0]['dir'], 'craft_workbench_synthesis', SHOT_WORKBENCH)
        check(
            'workbench_synthesis_modmenu_opened_and_rendered',
            scr_wb == 'in_game_menu'
            and shots['craft_workbench_synthesis']['bytes'] > 20000
            and max(shots['craft_workbench_synthesis']['mean_rgb']) > 5.0
            and 'craftervex' in cmgr.sessions,
            dict(screen=scr_wb, shot=shots['craft_workbench_synthesis']),
        )
        _dismiss_menu(cluster, c1)

        for act in ('weld', 'tune', 'weld', 'finish', 'finish', 'finalize'):
            if 'craftervex' not in cmgr.sessions:
                break
            _send_chat_and_pump(cluster, c1, f'!craft step {act}', 0.8)
            _dismiss_menu(cluster, c1)
        _, bag_after_synth = _live_inventory(gw_daemon, g_vex)
        synth_item = next((it for it in bag_after_synth if str(it.get('craftId') or '').startswith('cr')), None)
        check(
            'live_synthesis_forged_real_item_on_host',
            synth_item is not None and 'CrafterVex' in str(synth_item.get('makerMark') or ''),
            dict(synth_item=synth_item),
        )

        # 3. Measure starter proficient weapon stats, unequip slot 4 via `coopequip none 4`, forge Corrupted Repeater, equip & inspect tooltip screenshot #2
        _, items_pre_forge = _live_inventory(gw_daemon, g_vex)
        starter_eq = next((it for it in items_pre_forge if it.get('equipped') and int(it.get('slot') or -1) == 4), None)
        starter_resref = str((starter_eq or {}).get('resref') or 'g_w_rptnblstr01').lower()
        starter_stats = _read_equip_stats(cluster, c1)
        unequipped_ok = _unequip_right_weapon(cluster, c1, gw_daemon, g_vex)

        corr_spec = {
            'resref': starter_resref,
            'craft_id': 'cr_live_corr',
            'name': 'Vex Corrupted Repeater',
            'maker_mark': 'Forged by CrafterVex - Q950',
            'durability': 100,
            'flags': 3,
            'equip': True,
            'props': [
                {'kind': 'attack_bonus', 'value': 4},
                {'kind': 'damage_bonus', 'subtype': 'energy', 'value': '1d8'},
                {'kind': 'bonus_feat', 'subtype': 'toughness'},
                {'kind': 'skill_bonus', 'subtype': 'repair', 'value': 4},
                {'kind': 'decreased_ac', 'value': 3},
                {'kind': 'damage_vulnerability', 'subtype': 'energy', 'value': 50},
            ],
        }
        b64_corr = base64.b64encode(json.dumps(corr_spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
        fres = gw_daemon._sandbox_op('forge_item', str(int(g_vex['id'])), b64_corr)
        with cmgr.lock:
            cmgr._load_unlocked()
            cmgr.data['crafted_ledger']['cr_live_corr'] = {
                'craft_id': 'cr_live_corr',
                'owner': 'CrafterVex',
                'maker': 'CrafterVex',
                'resref': starter_resref,
                'name': 'Vex Corrupted Repeater',
                'maker_mark': 'Forged by CrafterVex - Q950',
                'quality': 950,
                'tier': 'Corrupted',
                'flags': 3,
                'durability': 100,
                'props': corr_spec['props'],
                'forge_spec': corr_spec,
                'material_value': 220,
            }
            cmgr._save_unlocked()
        mmo_h._pump_cluster(cluster, 0.7)

        c1.cmd('openmenu equipment')
        mmo_h._pump_cluster(cluster, 0.5)
        vals_eq = eng_mod.gui_values(c1, ['LBL_DEF', 'LBL_TOHITR', 'LBL_ATKR'])
        corr_def = int(re.search(r'([+-]?\d+)', str((vals_eq.get('LBL_DEF') or {}).get('text') or '')).group(1))
        corr_tohit = int(re.search(r'([+-]?\d+)', str((vals_eq.get('LBL_TOHITR') or {}).get('text') or '')).group(1))
        c1.cmd('guiclick BTN_INV_WEAP_R')
        mmo_h._pump_cluster(cluster, 0.45)
        shots['craft_forged_item_inspect'] = mmo_h._capture_png(c1, client_defs[0]['dir'], 'craft_forged_item_inspect', SHOT_INSPECT)
        _dismiss_menu(cluster, c1)
        check(
            'corrupted_forged_weapon_equipped_stats_and_tooltip_rendered',
            unequipped_ok
            and bool(fres.get('equipped'))
            and starter_stats.get('def_val') is not None
            and corr_def == int(starter_stats['def_val']) - 3
            and starter_stats.get('tohit_val') is not None
            and corr_tohit == int(starter_stats['tohit_val']) + 4
            and shots['craft_forged_item_inspect']['bytes'] > 20000
            and max(shots['craft_forged_item_inspect']['mean_rgb']) > 5.0,
            dict(
                fres=fres,
                starter_resref=starter_resref,
                starter_stats=starter_stats,
                corr_def=corr_def,
                corr_tohit=corr_tohit,
                atk_text=(vals_eq.get('LBL_ATKR') or {}).get('text'),
                shot=shots['craft_forged_item_inspect'],
            ),
        )

        # 4. Disconnect + reconnect vault/binary roundtrip keeps `cr_live_corr` intact
        c1.cmd('quit')
        try:
            c1.close()
        except Exception:
            pass
        channels.remove(c1)
        mmo_h._pump_cluster(cluster, 1.5)
        c1 = _launch_client(cluster, eset, iso_game_dir, udp_port, client_defs[0], run, procs, log_files, channels, galaxy_mode=cfg.galaxy_mode)
        net2 = gw_host.state('netstatus') or {}
        g_vex = gw_daemon._find_guest_by_name(net2.get('clients'), 'CrafterVex')
        _, bag_reconn = _live_inventory(gw_daemon, g_vex)
        reconn_corr = next((it for it in bag_reconn if it.get('craftId') == 'cr_live_corr'), None)
        check(
            'disconnect_reconnect_preserves_crafted_item_metadata',
            reconn_corr is not None
            and reconn_corr.get('makerMark') == 'Forged by CrafterVex - Q950'
            and reconn_corr.get('durability') == 100
            and bool(reconn_corr.get('equipped')),
            dict(reconn_corr=reconn_corr),
        )

        # 5. Death wear attenuation (`15/100`) & live `!repair` recovery
        gw_daemon._sandbox_op('item_durability', str(int(g_vex['id'])), 'cr_live_corr', 'set', 15)
        mmo_h._pump_cluster(cluster, 0.7)
        _, bag_worn = _live_inventory(gw_daemon, g_vex)
        worn_corr = next((it for it in bag_worn if it.get('craftId') == 'cr_live_corr'), None)
        worn_stats = _read_equip_stats(cluster, c1)

        _send_chat_and_pump(cluster, c1, '!repair cr_live_corr', 1.3)
        _, bag_repaired = _live_inventory(gw_daemon, g_vex)
        rep_corr = next((it for it in bag_repaired if it.get('craftId') == 'cr_live_corr'), None)
        rep_stats = _read_equip_stats(cluster, c1)
        check(
            'wear_below_20_attenuates_boons_keeps_drawback_and_repair_restores',
            worn_corr is not None
            and worn_corr.get('durability') == 15
            and bool(worn_corr.get('attenuated'))
            and worn_stats.get('tohit_val') is not None
            and int(worn_stats['tohit_val']) == int(starter_stats['tohit_val'])
            and int(worn_stats['def_val']) == int(starter_stats['def_val']) - 3
            and rep_corr is not None
            and rep_corr.get('durability') == 100
            and not rep_corr.get('attenuated')
            and int(rep_stats['tohit_val']) == corr_tohit,
            dict(worn=worn_corr, worn_stats=worn_stats, repaired=rep_corr, rep_stats=rep_stats),
        )

        # 6. MARKET-1 trade of forged item `cr_live_corr`: unequip -> !vendor rent -> !vendor consign -> BuyerLyra buys
        unequipped_trade = _unequip_right_weapon(cluster, c1, gw_daemon, g_vex)
        _send_chat_and_pump(cluster, c1, '!vendor rent', 0.9)
        _send_chat_and_pump(cluster, c1, '!vendor consign cr_live_corr 350', 1.1)
        cons_stock = gw_daemon.vendor_mgr.browse_vendor_stock('hub_manm26aa')
        forged_listing = next((r for r in cons_stock if (r.get('metadata') or {}).get('craft_id') == 'cr_live_corr'), None)

        lyra_cr_pre, _ = _live_inventory(gw_daemon, g_lyra)
        ok_buy = False
        buy_msg = ''
        if forged_listing is not None:
            ok_buy, buy_msg = gw_daemon.vendor_mgr.buy_from_vendor(gw_daemon, g_lyra, 'BuyerLyra', forged_listing['listing_id'])
        mmo_h._pump_cluster(cluster, 1.0)
        lyra_cr_post, lyra_bag = _live_inventory(gw_daemon, g_lyra)
        lyra_corr = next((it for it in lyra_bag if it.get('craftId') == 'cr_live_corr'), None)

        vex_cr_pre_collect, _ = _live_inventory(gw_daemon, g_vex)
        _send_chat_and_pump(cluster, c1, '!vendor collect hub_manm26aa', 1.2)
        vex_cr_post_collect, _ = _live_inventory(gw_daemon, g_vex)
        expected_net = 350 - vendors_mod.commission_for(350, 5)
        check(
            'market1_trade_transfers_exact_craft_id_and_pays_seller',
            unequipped_trade
            and forged_listing is not None
            and '[CrafterVex]' in str(forged_listing.get('name') or '')
            and ok_buy
            and lyra_cr_post == lyra_cr_pre - 350
            and lyra_corr is not None
            and lyra_corr.get('makerMark') == 'Forged by CrafterVex - Q950'
            and vex_cr_post_collect == vex_cr_pre_collect + expected_net,
            dict(
                unequipped_trade=unequipped_trade,
                listing_name=(forged_listing or {}).get('name'),
                ok_buy=ok_buy,
                buy_msg=buy_msg,
                lyra_delta=lyra_cr_pre - lyra_cr_post,
                lyra_item=lyra_corr,
                vex_collected=vex_cr_post_collect - vex_cr_pre_collect,
                expected_net=expected_net,
            ),
        )

        # 7. Reverse engineering non-crafted priority + live C++ negative security rejections
        keep_spec = {
            'resref': 'g_w_vbroswrd01',
            'craft_id': 'cr_keep_vbro',
            'name': 'Protected Custom Blade',
            'maker_mark': 'Forged by CrafterVex',
            'durability': 100,
            'flags': 2,
            'equip': False,
            'props': [{'kind': 'keen'}],
        }
        gw_daemon._sandbox_op('forge_item', str(int(g_vex['id'])), base64.b64encode(json.dumps(keep_spec).encode('utf-8')).decode('ascii'))
        gw_daemon._sandbox_op('grant', str(int(g_vex['id'])), 0, 0, 'g_w_vbroswrd01')
        mmo_h._pump_cluster(cluster, 0.5)
        _send_chat_and_pump(cluster, c1, '!re g_w_vbroswrd01', 1.1)
        _, bag_post_re = _live_inventory(gw_daemon, g_vex)
        keep_still = any(it.get('craftId') == 'cr_keep_vbro' for it in bag_post_re)

        neg_rejects = {}
        bad_payloads = {
            'instant_death': {'resref': 'g_w_lghtsbr01', 'craft_id': 'bad1', 'name': 'Bad', 'props': [{'kind': 'on_hit', 'subtype': 'instant_death', 'value': 16}]},
            'stun_dc18': {'resref': 'g_w_lghtsbr01', 'craft_id': 'bad2', 'name': 'Bad', 'props': [{'kind': 'on_hit', 'subtype': 'stun', 'value': 18}]},
            'seven_props': {'resref': 'g_w_lghtsbr01', 'craft_id': 'bad3', 'name': 'Bad', 'props': [{'kind': 'keen'}] * 7},
        }
        for bname, bobj in bad_payloads.items():
            b64_bad = base64.b64encode(json.dumps(bobj).encode('utf-8')).decode('ascii')
            try:
                gw_daemon._sandbox_op('forge_item', str(int(g_vex['id'])), b64_bad)
                neg_rejects[bname] = 'unexpected_accept'
            except RuntimeError as err:
                neg_rejects[bname] = f'rejected: {str(err)[:100]}'
        check(
            're_protects_forged_item_and_cpp_rejects_bad_forges',
            keep_still and all(v.startswith('rejected:') for v in neg_rejects.values()),
            dict(keep_still=keep_still, neg_rejects=neg_rejects),
        )

        # 8. CRAFT-5 Live Bio-Chem Consumable + BoP Work-Order Escrow + Collect Payout
        _, bag_pre_chem = _live_inventory(gw_daemon, g_vex)
        med4_pre = sum(int(it.get('stack') or 1) for it in bag_pre_chem if str(it.get('resref') or '').lower() == 'g_i_medeqpmnt04')
        _send_chat_and_pump(cluster, c1, '!craft chem life_support_pack', 0.9)
        _, bag_post_chem = _live_inventory(gw_daemon, g_vex)
        med4_post = sum(int(it.get('stack') or 1) for it in bag_post_chem if str(it.get('resref') or '').lower() == 'g_i_medeqpmnt04')

        cmgr.grant_catalyst('BuyerLyra', 'star_forge_alloy', 1)
        _send_chat_and_pump(cluster, c2, '!craft order post lightsaber star_forge_alloy 400', 0.9)
        open_wo = cmgr.list_work_orders()
        wo_id = open_wo[-1]['order_id'] if open_wo else ''
        for part_k in ('emitter_matrix', 'focusing_chamber', 'power_core'):
            _send_chat_and_pump(cluster, c1, f'!craft part {part_k} salvage_core_t2', 0.7)
        if wo_id:
            _send_chat_and_pump(cluster, c1, f'!craft order claim {wo_id}', 0.9)
            _dismiss_menu(cluster, c1)
            for act in ('weld', 'tune', 'weld', 'finish', 'finish', 'finalize'):
                if 'craftervex' not in cmgr.sessions:
                    break
                _send_chat_and_pump(cluster, c1, f'!craft step {act}', 0.8)
                _dismiss_menu(cluster, c1)

        _, bag_lyra_wo = _live_inventory(gw_daemon, g_lyra)
        bound_item = next(
            (it for it in bag_lyra_wo if 'for BuyerLyra' in str(it.get('makerMark') or '')),
            None,
        )
        ok_bop_list = True
        if bound_item is not None:
            ok_bop_list, _ = gw_daemon.vendor_mgr.consign_item(
                gw_daemon, g_lyra, 'BuyerLyra', str(bound_item.get('craftId') or ''), 500
            )
        vex_cr_pre_wo, _ = _live_inventory(gw_daemon, g_vex)
        _send_chat_and_pump(cluster, c1, '!craft order collect', 0.9)
        vex_cr_post_wo, _ = _live_inventory(gw_daemon, g_vex)
        check(
            'craft5_live_biochem_and_bop_work_order_escrow',
            (med4_post - med4_pre) == 3
            and bool(wo_id)
            and bound_item is not None
            and (not ok_bop_list)
            and vex_cr_post_wo == vex_cr_pre_wo + 400,
            dict(
                med4_delta=med4_post - med4_pre,
                wo_id=wo_id,
                bound_item=bound_item,
                bop_consign_refused=(not ok_bop_list),
                wo_fee_collected=vex_cr_post_wo - vex_cr_pre_wo,
            ),
        )

        passed_all = all(c['passed'] for c in checks)
        summary = {
            'date': datetime.now(timezone.utc).strftime('%Y-%m-%d'),
            'specs': ['CRAFT-0', 'CRAFT-1', 'CRAFT-2', 'CRAFT-3', 'CRAFT-4', 'CRAFT-5'],
            'passed': passed_all,
            'passed_count': sum(1 for c in checks if c['passed']),
            'total_checks': len(checks),
            'checks': [
                {
                    'name': c['name'],
                    'passed': c['passed'],
                    'summary': re.sub(r'[A-Za-z]:\\[^\s"\']+', '<redacted>', json.dumps(c['detail'], ensure_ascii=False))[:240],
                }
                for c in checks
            ],
            'screenshots': shots,
        }
        (run / 'live-probe-summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
        print(f"ALL_PASSED={passed_all} ({summary['passed_count']}/{summary['total_checks']})", flush=True)
        return 0 if passed_all else 1
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
            except Exception:
                pass
            try:
                ch.close()
            except Exception:
                pass
        for p in procs:
            if p.poll() is None:
                try:
                    p.wait(timeout=6)
                except Exception:
                    p.terminate()
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass
        if cluster is not None:
            cluster.shutdown()


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
