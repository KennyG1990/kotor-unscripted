"""Live Multi-Shard Hidden-Engine OpenGL E2E Verification Harness (`AILIVE-1` + `AILIVE-2` + `AILIVE-3`).

Verifies against isolated headless `engine.exe` shards and a 1920x1080 OpenGL client:
  1. `AILIVE-1`: Zero idle LLM calls (`0/hr` when undisturbed), lazy NPC Cards (`<= 12 KB`),
     `NpcRoleRag` memory recall, precondition-gated role-aware `compile_npc_prompt` (`>= 40%`
     prompt reduction on non-authoritative merchant vs Faction HQ Leader + skipped_reasons),
     and live `cluster-status.json` `ailive` / `councils` telemetry export.
  2. `AILIVE-2`: Live multi-round `ModMenuScreen` Negotiation Table via Hidden Beks HQ Leader
     Gadon Thek (`tar_m11aa`), real `1920x1080` OpenGL frame (`ailive-negotiation-table.png`),
     lowball counter-offer reduction, accepted deal deducting real live credits (`coopsandbox
     grant ... -` verified via `inspect_inventory`) + awarding `+15` faction rep + persisting
     NPC Card deal memory, visible validator rejection receipt on hallucinated item (zero silent
     rewrite), and `$0` hierarchical threat gossip to Gadon Thek with OPSEC secret suppression
     for `Bek Scout Jax`.
  3. `AILIVE-3`: Token-authenticated loopback HTTP RCON (`set council_autonomy_mode`, invalid mode
     rejection, `set council_cadence_minutes`, `councils`), seeded Conquest frontier pressure
     producing real Council decree in `<state_dir>/influence_book.json`, Stage 3 negative checks
     rejecting immutable HQ `korr_m35aa` and `launch_conquest_push` under `directives_only`,
     Council tariff surcharge verified against `sell_floor * 2 + 1`, and live Comlink Influence
     Book UI traversal + `1920x1080` OpenGL frame (`ailive-influence-book.png`).
"""
from __future__ import annotations

import concurrent.futures
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    ailive_cards as cards_mod,
    ailive_councils as coun_mod,
    ailive_decisions as dec_mod,
    ailive_gossip as gos_mod,
    conquest as cq_mod,
    engine as eng_mod,
    mmo_comlink as comlink_mod,
    mmo_economy as econ,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
    story_director as story_mod,
)
import mmo_dynamic_quests_e2e_harness as dq_h  # noqa: E402
import mmo_systematic_overhaul_harness as msys  # noqa: E402
from hidden_clients import _spawn_profile_client  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
VALIDATION_JSON = ROOT / 'validation' / '2026-12-07-ailive-1-2-3-e2e.json'
SHOT_NEGOTIATE = ARTIFACT_DIR / 'ailive-negotiation-table.png'
SHOT_INFLUENCE = ARTIFACT_DIR / 'ailive-influence-book.png'


def _wait_next_menu(cluster, daemon, ch: eng_mod.Channel, prev_opened: int, timeout: float = 15.0) -> str:
    eng_mod.wait_for(
        lambda: (cluster.step_all(), daemon.menus_opened > prev_opened and (ch.state('dumpstate') or {}).get('screen') == 'in_game_menu')[1],
        lambda ok: bool(ok),
        timeout=timeout,
    )
    dq_h._pump_measure(cluster, 0.35)
    return str((ch.state('dumpstate') or {}).get('screen') or '')


def _rcon_http(cluster, rcon_info: dict, command: str) -> tuple[int, dict]:
    url = f"http://{rcon_info['host']}:{rcon_info['port']}/rcon"
    payload = json.dumps({'command': command}).encode('utf-8')
    headers = {
        'Content-Type': 'application/json',
        'X-Rcon-Token': str(rcon_info['token']),
    }

    def _call():
        req = Request(url, data=payload, headers=headers, method='POST')
        try:
            with urlopen(req, timeout=20.0) as resp:
                return resp.status, json.loads(resp.read().decode('utf-8'))
        except HTTPError as err:
            raw = err.read().decode('utf-8', 'replace')
            try:
                return err.code, json.loads(raw)
            except ValueError:
                return err.code, {'ok': False, 'error': raw}

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(_call)
        deadline = time.monotonic() + 25.0
        while not fut.done() and time.monotonic() < deadline:
            cluster.step_all()
            time.sleep(0.05)
        return fut.result(timeout=5.0)


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    VALIDATION_JSON.parent.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-ailive-e2e'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    shots = {}
    metrics = {}

    def check(name: str, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:420]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    try:
        src_game_dir = ROOT / 'test-install'
        iso_game_dir = msys._build_isolated_game_dir(src_game_dir, run / 'iso_game')
        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while udp_port == 27015:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='MMO AILIVE 1-2-3 E2E Cluster',
            port=udp_port,
            max_players=8,
            zone_id='tar_m11aa',
            bot_count=0,
            xp_multiplier=1.0,
            jedi_unlock_level=8,
            admin_players=[],
            rcon_port=0,
            idle_shard_ttl_sec=240,
            max_llm_calls_per_hour=60,
            council_enabled=True,
            council_autonomy_mode='directives_only',
            council_cadence_minutes=10,
            council_max_llm_calls_per_hour=12,
            starting_credits=500,
        ).clean()

        offline_router = sbx_srv.SandboxAiRouter(ROOT, cfg, explicit_key='')
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=107, ai_router=offline_router,
            loopback_only=True, isolated_runtime=True,
        )
        rcon_info = cluster.start_rcon_server()
        gw = cluster.boot_gateway()
        tar11_daemon = gw['daemon']
        tar11_host = gw['host']

        eset = eng_mod.engine_set(ROOT)
        c1_dir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], c1_dir)
        addr = f'127.0.0.1:{udp_port}'
        _, c1 = _spawn_profile_client(
            c1_dir, iso_game_dir, 'BekNegotiator', 'scoundrel', 'male', addr,
            run / 'c1_client', run / 'profile_c1.json', cluster, procs, log_files, channels,
        )
        msys._wait_clients_ready(cluster, [c1], 'tar_m11aa', timeout=65.0)
        dq_h._pump_measure(cluster, 1.4)

        g1 = tar11_daemon._find_guest_by_name((tar11_host.state('netstatus') or {}).get('clients'), 'BekNegotiator')
        cid = int((g1 or {}).get('id') or 0)
        if g1:
            tar11_daemon._grant_xp_and_credits(g1, 0, 1500)
        dq_h._pump_measure(cluster, 1.0)
        g1 = tar11_daemon._find_guest_by_name((tar11_host.state('netstatus') or {}).get('clients'), 'BekNegotiator') or g1

        # ------------------------------------------------------------------
        # 1. AILIVE-1: Zero Idle Calls + Lazy <=12KB NPC Cards + Prompt Compiler
        # ------------------------------------------------------------------
        idle_entries = cluster.council_mgr.maybe_tick_census(now=1000.0, force=True)
        telem_idle = tar11_daemon.ai_router.ai_telemetry_snapshot()

        gadon_rec = tar11_daemon.hub_legends.get('p2legend_hq_bek_leader')
        zaerdra_rec = tar11_daemon.hub_legends.get('p2legend_hq_bek_officer')
        jax_rec = tar11_daemon.hub_legends.get('p2legend_hq_bek_secret')
        qm_rec = tar11_daemon.hub_legends.get('p2legend_hq_bek_qm')

        gadon_key = cards_mod.sanitize_npc_key(gadon_rec['tag'])
        gadon_card = cluster.npc_cards.load_or_mint(
            gadon_key, name=gadon_rec['name'], role='leader', faction_id='hidden_beks', zone_id='tar_m11aa',
        )
        cards_mod.append_prose_memory(
            gadon_card,
            'Recovered stolen swoop accelerator prototype from Lower City sewer ambush.',
            importance=0.85,
            tags=('swoop', 'prototype'),
        )
        gadon_card['ledger'].append({
            'secret_id': 'bek_seed_proto',
            'tier': 'operational',
            'summary': 'Bek swoop bypass prototype stored beneath Lower City garage.',
        })
        cluster.npc_cards.save(gadon_card, keep_player='BekNegotiator')

        leader_dossier = story_mod.build_npc_ground_truth_dossier(
            tar11_daemon, gadon_rec, 'BekNegotiator', g1,
            speech='Tell me about the stolen swoop prototype and our Hidden Beks trial.',
        )
        merchant_rec = dict(id=0, name='Cantina Vendor', role='merchant', faction_id='', title='Supply Peddler')
        vendor_dossier = story_mod.build_npc_ground_truth_dossier(
            tar11_daemon, merchant_rec, 'BekNegotiator', g1,
            speech='Got any basic medpacs for sale?',
        )
        qm_dossier = story_mod.build_npc_ground_truth_dossier(
            tar11_daemon, qm_rec, 'BekNegotiator', g1,
            speech='Need garage quartermaster gear.',
        )
        leader_chars = int((leader_dossier.get('prompt_telemetry') or {}).get('char_count') or 0)
        vendor_chars = int((vendor_dossier.get('prompt_telemetry') or {}).get('char_count') or 0)
        vendor_skips = dict((vendor_dossier.get('prompt_telemetry') or {}).get('skipped_reasons') or {})
        recalled = list(leader_dossier.get('recalled_memories') or ())
        card_file_bytes = (cluster_dir / 'npc_cards' / f'{gadon_key}.json').stat().st_size
        cl_status = cluster.write_cluster_status()

        reduction_pct = round((1.0 - (vendor_chars / max(1, leader_chars))) * 100.0, 1)
        check(
            'ailive1_idle_zero_calls_and_lazy_cards_and_compiler',
            idle_entries == []
            and telem_idle.get('npc_calls_last_hour') == 0
            and telem_idle.get('council_calls_last_hour') == 0
            and card_file_bytes <= cards_mod.MAX_CARD_BYTES
            and bool(recalled)
            and any('accelerator' in str(r.get('text') or '').lower() for r in recalled)
            and vendor_chars <= int(leader_chars * 0.60)
            and 'faction_induction' in vendor_skips
            and 'tariff_authority' in vendor_skips
            and 'not_faction_leader' == (qm_dossier.get('prompt_telemetry') or {}).get('skipped_reasons', {}).get('faction_induction')
            and 'ailive' in cl_status
            and 'councils' in cl_status,
            dict(
                idle_calls=telem_idle.get('npc_calls_last_hour'),
                card_bytes=card_file_bytes,
                recalled_count=len(recalled),
                leader_chars=leader_chars,
                vendor_chars=vendor_chars,
                reduction_pct=reduction_pct,
                vendor_skips=sorted(vendor_skips.keys()),
            ),
        )
        metrics['ailive1'] = dict(leader_chars=leader_chars, vendor_chars=vendor_chars, reduction_pct=reduction_pct, card_bytes=card_file_bytes)

        # ------------------------------------------------------------------
        # 2. AILIVE-2: Live Multi-Round Negotiation Table ModMenuScreen + Credit Deduction
        # ------------------------------------------------------------------
        cr_before, _ = econ.inspect_inventory(tar11_daemon, g1, 'BekNegotiator')
        gadon_hid = int(gadon_rec['id'])
        lpos = dq_h._find_host_entity_pos(tar11_host, gadon_hid) or list(gadon_rec.get('pos') or [0.0, 0.0, 0.0])
        tar11_daemon._move_guest('BekNegotiator', (float(lpos[0]) - 1.5, float(lpos[1]) - 1.0, float(lpos[2])))
        dq_h._pump_measure(cluster, 1.0)
        cli_gadon_id = eng_mod.wait_for(
            lambda: (cluster.step_all(), dq_h._find_client_local_id_for_host(c1, gadon_hid))[1],
            lambda oid: oid > 0,
            timeout=15,
        )
        prev_m = tar11_daemon.menus_opened
        sc_leader = msys._open_terminal_menu(cluster, c1, cli_gadon_id)
        eng_mod.wait_for(
            lambda: (cluster.step_all(), tar11_daemon.menus_opened > prev_m)[1],
            lambda ok: ok,
            timeout=10,
        )
        dq_h._pump_measure(cluster, 0.4)

        prev_m = tar11_daemon.menus_opened
        c1.cmd('guiclick BTN_SOUND')  # Row 5: Negotiate Terms / Intel (>Table)
        sc_neg = _wait_next_menu(cluster, tar11_daemon, c1, prev_m, timeout=15.0)
        shots['negotiation_table'] = dict(
            file=SHOT_NEGOTIATE.name,
            **msys._capture_png(c1, c1_dir, 'ailive_negotiation_table', SHOT_NEGOTIATE),
        )

        sess_key = ('beknegotiator', gadon_key)
        sess = tar11_daemon._negotiations.get(sess_key) or {}
        ask_initial = int(sess.get('ask_value') or 0)
        patience_initial = int(sess.get('patience') or 0)

        # Round 1: Low offer (Row 1 BTN_GAMEPLAY) -> counter-offer reduces ask_value & patience
        prev_m = tar11_daemon.menus_opened
        c1.cmd('guiclick BTN_GAMEPLAY')
        sc_neg_r2 = _wait_next_menu(cluster, tar11_daemon, c1, prev_m, timeout=15.0)
        sess_r2 = tar11_daemon._negotiations.get(sess_key) or {}
        ask_after_r1 = int(sess_r2.get('ask_value') or 0)
        patience_after_r1 = int(sess_r2.get('patience') or 0)
        expected_paid = max(int(sess_r2.get('ask_value') or 0), int(sess_r2.get('fair_value') or 0))

        # Round 2: Meet Full Terms (Row 3 BTN_AUTOPAUSE) -> Agreed + real coopsandbox grant deduction
        c1.cmd('guiclick BTN_AUTOPAUSE')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), (tar11_daemon._negotiations.get(sess_key) or {}).get('status') == 'agreed')[1],
            lambda ok: ok,
            timeout=15,
        )
        dq_h._pump_measure(cluster, 0.8)
        dq_h._close_all_screens(cluster, c1)

        cr_after, _ = econ.inspect_inventory(tar11_daemon, g1, 'BekNegotiator')
        bek_rep_after = int((tar11_daemon._ensure_player('BekNegotiator').get('reputation') or {}).get('hidden_beks', 0))
        gadon_saved = cluster.npc_cards.get_if_exists(gadon_key) or {}
        gadon_rel_after = cards_mod.get_player_relation(gadon_saved, 'BekNegotiator')

        check(
            'ailive2_live_negotiation_table_opengl_and_credit_deduction',
            sc_leader == 'in_game_menu'
            and sc_neg == 'in_game_menu'
            and sc_neg_r2 == 'in_game_menu'
            and shots['negotiation_table']['width'] == 1920
            and max(shots['negotiation_table']['mean_rgb']) > 12
            and cr_before >= 1500
            and ask_after_r1 < ask_initial
            and patience_after_r1 < patience_initial
            and (tar11_daemon._negotiations.get(sess_key) or {}).get('status') == 'agreed'
            and (cr_before - cr_after) == expected_paid
            and bek_rep_after >= 15
            and int(gadon_rel_after.get('trust') or 0) > 0,
            dict(
                cr_before=cr_before,
                cr_after=cr_after,
                paid=cr_before - cr_after,
                expected_paid=expected_paid,
                ask_initial=ask_initial,
                ask_after_r1=ask_after_r1,
                bek_rep=bek_rep_after,
                gadon_trust=gadon_rel_after.get('trust'),
                shot=shots['negotiation_table'],
            ),
        )
        metrics['ailive2'] = dict(cr_before=cr_before, cr_after=cr_after, paid=cr_before - cr_after)

        # ------------------------------------------------------------------
        # 3. AILIVE-2: Validator Rejection Receipt + $0 Gossip + OPSEC Suppression
        # ------------------------------------------------------------------
        trust_before_threat = int(cards_mod.get_player_relation(cluster.npc_cards.get_if_exists(gadon_key), 'BekNegotiator').get('trust') or 0)
        rej = dec_mod.validate_npc_decision(
            gadon_saved,
            'BekNegotiator',
            {'action': 'dispatch_contract', 'reward_item': 'fake_star_forge_saber'},
            {'npc': {'name': 'Gadon Thek', 'role': 'leader', 'faction_id': 'hidden_beks'}, 'valid_catalog': set(econ.SHOP_ITEMS.keys()) if hasattr(econ, 'SHOP_ITEMS') else {'g_i_medeqpmnt01'}},
        )
        cluster.npc_cards.save(gadon_saved, keep_player='BekNegotiator')

        jax_key = cards_mod.sanitize_npc_key(jax_rec['tag'])
        jax_card = cluster.npc_cards.load_or_mint(
            jax_key, name=jax_rec['name'], role='secret', faction_id='hidden_beks', zone_id='tar_m11aa',
        )
        gos_mod.mint_secret(
            cluster.npc_cards,
            'bek_underground_cache',
            'Hidden Bek escape shaft coordinates beneath Lower City apartments.',
            tier='secret',
            faction_id='hidden_beks',
            witness_keys=[jax_key],
        )
        calls_before_gossip = tar11_daemon.ai_router.ai_telemetry_snapshot()['npc_calls_last_hour']
        z_dossier = story_mod.build_npc_ground_truth_dossier(
            tar11_daemon, zaerdra_rec, 'BekNegotiator', g1,
            speech='You pathetic fool, step aside or I will destroy this whole garage!',
        )
        pdva_threat = story_mod.validate_and_apply_pdva(
            tar11_daemon,
            zaerdra_rec,
            'BekNegotiator',
            g1,
            {'reply': 'Watch your tongue in Bek turf.', 'proposed_action': 'none', 'npc_bark': ''},
            z_dossier,
        )
        opsec_check = gos_mod.propagate_mess_talk(
            cluster.npc_cards,
            jax_key,
            player_name='BekNegotiator',
            rumor_text='Confirmed perimeter scout movement.',
            tell_others=True,
            secret_id='bek_underground_cache',
            peer_keys=[cards_mod.sanitize_npc_key(zaerdra_rec['tag'])],
        )
        calls_after_gossip = tar11_daemon.ai_router.ai_telemetry_snapshot()['npc_calls_last_hour']
        gadon_after_threat = cluster.npc_cards.get_if_exists(gadon_key) or {}
        trust_after_threat = int(cards_mod.get_player_relation(gadon_after_threat, 'BekNegotiator').get('trust') or 0)
        z_card_after = cluster.npc_cards.get_if_exists(cards_mod.sanitize_npc_key(zaerdra_rec['tag'])) or {}
        leaked_to_zaerdra = [s for s in (gos_mod.resolve_known_intel(z_card_after) or ()) if s.get('secret_id') == 'bek_underground_cache']

        check(
            'ailive2_validator_rejection_receipt_and_zero_cost_gossip_opsec',
            not rej['ok']
            and rej['accepted_action'] == 'none'
            and len(gadon_saved.get('receipts') or ()) >= 1
            and pdva_threat['ok']
            and calls_before_gossip == calls_after_gossip
            and trust_after_threat < trust_before_threat
            and any('HEARD from Zaerdra' in str(m.get('text') or '') for m in (gadon_after_threat.get('mem_prose') or ()))
            and opsec_check['opsec_blocked']
            and not opsec_check['secret_leaked']
            and not leaked_to_zaerdra,
            dict(
                rejection_reason=rej['reason'],
                receipts_count=len(gadon_saved.get('receipts') or ()),
                trust_before=trust_before_threat,
                trust_after=trust_after_threat,
                opsec_blocked=opsec_check['opsec_blocked'],
                leaked_secrets=len(leaked_to_zaerdra),
                llm_calls_delta=calls_after_gossip - calls_before_gossip,
            ),
        )

        # ------------------------------------------------------------------
        # 4. AILIVE-3: HTTP RCON Live Tuning + Council Sitting + Immutable HQ Rejection
        # ------------------------------------------------------------------
        rc_ok_code, rc_ok = _rcon_http(cluster, rcon_info, 'set council_autonomy_mode autonomous_skirmishes')
        rc_bad_code, rc_bad = _rcon_http(cluster, rcon_info, 'set council_autonomy_mode invalid_mode')
        rc_cad_code, rc_cad = _rcon_http(cluster, rcon_info, 'set council_cadence_minutes 5')
        rc_list_code, rc_list = _rcon_http(cluster, rcon_info, 'councils')

        # Seed Conquest pressure on tar_m03aa (black_vulkars contesting + 2 beacon_loss events for hidden_beks)
        cluster.conquest_mgr.apply_beacon_action('tar_m03aa', 'Scout', 'hidden_beks', delta=100.0, bypass_cooldown=True)
        cluster.conquest_mgr.apply_beacon_action('tar_m03aa', 'Vulkar', 'black_vulkars', delta=60.0, bypass_cooldown=True)
        cluster.council_mgr.record_world_event({
            'kind': 'beacon_loss', 'faction_id': 'hidden_beks', 'aggressor_faction': 'black_vulkars', 'severity': 60,
        })
        cluster.council_mgr.record_world_event({
            'kind': 'spy_exposed', 'faction_id': 'hidden_beks', 'aggressor_faction': 'black_vulkars', 'severity': 60,
        })
        coun_entries = cluster.council_mgr.maybe_tick_census(now=5000.0, force=True)
        book_path = cluster_dir / 'influence_book.json'
        book_json = json.loads(book_path.read_text(encoding='utf-8')) if book_path.is_file() else {}
        coun_snap = cluster.council_mgr.summary_snapshot()

        # Negative Stage 3 checks: immutable HQ korr_m35aa AND launch_conquest_push under directives_only
        census_now = coun_mod.run_zero_llm_census(cluster.conquest_mgr, galaxy_mode=cfg.galaxy_mode, now=5010.0)
        bek_pic = census_now['dossiers']['hidden_beks']
        bad_hq = coun_mod.validate_council_move(
            {'chosen_move': 'launch_conquest_push', 'target_zone': 'korr_m35aa', 'target_faction': 'sith_academy'},
            bek_pic, conquest_mgr=cluster.conquest_mgr, autonomy_mode='full_autonomous', galaxy_mode=cfg.galaxy_mode,
        )
        bad_dir = coun_mod.validate_council_move(
            {'chosen_move': 'launch_conquest_push', 'target_zone': 'tar_m03aa', 'target_faction': 'black_vulkars'},
            bek_pic, conquest_mgr=cluster.conquest_mgr, autonomy_mode='directives_only', galaxy_mode=cfg.galaxy_mode,
        )

        # Council tariff arbitrage invariant check
        sample_item = econ.tier_items(2, game_id='k1')[0]
        qm_price, _, qm_note = econ.field_quartermaster_price(
            sample_item, zone_owner='hidden_beks', player_faction='black_vulkars', is_safe_or_hq=False, game_id='k1',
            council_tariff_delta=0.10,
        )
        qm_rival_blocked = (qm_price is None)
        qm_neutral_p, _, qm_neutral_note = econ.field_quartermaster_price(
            sample_item, zone_owner='hidden_beks', player_faction='the_exchange', is_safe_or_hq=False, game_id='k1',
            council_tariff_delta=0.10,
        )
        sell_v = econ.sell_value_for(sample_item.resref, game_id='k1')

        check(
            'ailive3_rcon_live_tuning_council_sitting_and_hq_rejection',
            rc_ok_code == 200 and rc_ok.get('ok')
            and tar11_daemon.config.council_autonomy_mode == 'autonomous_skirmishes'
            and rc_bad_code == 400 and not rc_bad.get('ok')
            and rc_cad_code == 200 and cluster.config.council_cadence_minutes == 5
            and rc_list_code == 200 and 'autonomous_skirmishes' in str(rc_list.get('output_text') or '')
            and len(coun_entries) >= 1
            and book_path.is_file()
            and len(book_json.get('entries') or ()) >= 1
            and int((coun_snap.get('pressure') or {}).get('hidden_beks', -1)) == 0
            and not bad_hq['ok'] and cluster.conquest_mgr.get_territory('korr_m35aa') is None
            and not bad_dir['ok']
            and qm_rival_blocked
            and qm_neutral_p > sell_v * 2
            and '+Council +10%' in qm_neutral_note,
            dict(
                rcon_mode=tar11_daemon.config.council_autonomy_mode,
                rcon_bad_code=rc_bad_code,
                entries_logged=len(coun_entries),
                first_move=(coun_entries[0].get('chosen_move') if coun_entries else ''),
                bad_hq_reason=bad_hq['reason'],
                bad_dir_reason=bad_dir['reason'],
                qm_neutral_p=qm_neutral_p,
                sell_v=sell_v,
            ),
        )
        metrics['ailive3'] = dict(sittings=len(coun_entries), first_move=(coun_entries[0].get('chosen_move') if coun_entries else ''))

        # ------------------------------------------------------------------
        # 5. AILIVE-3: Live Comlink Influence Book Traversal & 1080p OpenGL Screen
        # ------------------------------------------------------------------
        prev_m = tar11_daemon.menus_opened
        comlink_mod.open_main_comlink(tar11_daemon, cid, 'BekNegotiator', g1)
        sc_com = _wait_next_menu(cluster, tar11_daemon, c1, prev_m, timeout=15.0)

        prev_m = tar11_daemon.menus_opened
        c1.cmd('guiclick BTN_SOUND')     # 5. Party, Jobs & Factions
        _wait_next_menu(cluster, tar11_daemon, c1, prev_m, timeout=15.0)

        prev_m = tar11_daemon.menus_opened
        c1.cmd('guiclick BTN_GRAPHICS')  # 4. Factions & Rival Standings
        _wait_next_menu(cluster, tar11_daemon, c1, prev_m, timeout=15.0)

        prev_m = tar11_daemon.menus_opened
        c1.cmd('guiclick BTN_GRAPHICS')  # 4. Faction Councils & Influence Book
        sc_book = _wait_next_menu(cluster, tar11_daemon, c1, prev_m, timeout=15.0)

        shots['influence_book'] = dict(
            file=SHOT_INFLUENCE.name,
            **msys._capture_png(c1, c1_dir, 'ailive_influence_book', SHOT_INFLUENCE),
        )
        c1.cmd('guiclick BTN_GAMEPLAY')    # 1. Print first Council decree detail
        dq_h._pump_measure(cluster, 1.0)
        dq_h._close_all_screens(cluster, c1)
        has_book_chat = any('[INFLUENCE BOOK]' in ev for ev in tar11_daemon.events[-12:])

        check(
            'ailive3_live_comlink_influence_book_opengl',
            sc_com == 'in_game_menu'
            and sc_book == 'in_game_menu'
            and shots['influence_book']['width'] == 1920
            and max(shots['influence_book']['mean_rgb']) > 12
            and has_book_chat,
            dict(sc_com=sc_com, sc_book=sc_book, has_book_chat=has_book_chat, shot=shots['influence_book']),
        )

    finally:
        for ch in channels:
            for _, fn in (('quit', lambda c=ch: c.cmd('quit')), ('close', lambda c=ch: c.close())):
                try:
                    fn()
                except Exception:
                    pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for p in procs:
            try:
                p.wait(timeout=6)
            except Exception:
                try:
                    p.kill()
                    p.wait(timeout=3)
                except Exception:
                    pass
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass

    passed_all = bool(checks) and all(c['passed'] for c in checks)
    sanitized = dict(
        date='2026-12-07',
        suite='AILIVE-1 + AILIVE-2 + AILIVE-3 Live Hidden-Engine OpenGL E2E',
        all_passed=passed_all,
        passed_count=sum(1 for c in checks if c['passed']),
        total_count=len(checks),
        metrics=metrics,
        screenshots={
            k: {**{kk: vv for kk, vv in v.items() if kk != 'path'}, 'file': v.get('file') or f'{k}.png'}
            for k, v in shots.items()
        },
        checks=checks,
    )
    VALIDATION_JSON.write_text(json.dumps(sanitized, indent=2), encoding='utf-8')
    print(f"Summary: {sanitized['passed_count']}/{sanitized['total_count']} passed -> {VALIDATION_JSON.name}", flush=True)
    return 0 if passed_all else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
