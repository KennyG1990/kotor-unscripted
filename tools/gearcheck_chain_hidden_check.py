"""GEARCHECK-1 Phase 0 hidden-game check: a crafted ward really protects the player who wears it.

One hidden client (Warden) joins Taris Upper City on a dedicated host. Before any gear, a boss check against Mind finds
Warden unprotected. The host then forges armour carrying Mind immunity, Poison immunity and electrical resistance
(the same forge_item path the crafting manager uses) and equips it. After that:

  gear_profile        lists mind and poison immunity and electrical resistance 10
  check:mind          finds Warden protected
  damage+venom:2      lands the damage but no venom (poison immunity)
  inventory           shows the armour's crafted properties

  python tools/gearcheck_chain_hidden_check.py --lab <main checkout with play/fork and test-install> --out <file.json>
"""
import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import engine as eng_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

HERO = 'Warden'
ARMOR = 'g_a_class6001'
BELT = 'g_i_belt001'
BELT_SLOT = 10


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--lab', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    lab = Path(args.lab).resolve()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-gearcheck-chain'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    checks, evidence = [], {}

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:300]}", flush=True)

    procs, logs, channels, cluster = [], [], [], None
    try:
        eset = eng_mod.engine_set(lab)
        iso = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-game')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='GEARCHECK-1 chain check', port=port, max_players=4, zone_id='tar_m02aa', bot_count=0,
            authoritative_vault=True, shard_port_span=14, single_port_mux=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2270, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso)
        gw = cluster.boot_gateway()
        daemon, host = gw['daemon'], gw['host']
        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        _p, ch = mmo_h._launch_client_with_retry(cdir, iso, HERO, f'127.0.0.1:{port}', [], run / f'c1_{HERO}',
                                                 cluster, procs, logs, channels)
        eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=30)
        if not (ch.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile_c1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': HERO, 'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
            eng_mod.create_guest(ch, prof.snapshot())
        eng_mod.wait_for(lambda: mmo_h._client_ready(ch, 'tar_m02aa'), lambda ok: ok, timeout=45)
        mmo_h._pump_cluster(cluster, 1.0)

        def pos():
            g = daemon._find_guest_by_name((host.state('netstatus') or {}).get('clients'), HERO) or {}
            return (g.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]

        def aoe(effect, amount=0):
            p = pos()
            return daemon._sandbox_op('aoe_resolve', 'circle', f'{p[0]:.2f}', f'{p[1]:.2f}', f'{p[2]:.2f}', '3.00',
                                      '0.0', '360.0', int(amount), effect) or {}

        before = daemon._sandbox_op('gear_profile', HERO) or {}
        mind_before = aoe('check:mind')
        evidence['before'] = dict(profile=before, check_mind=mind_before)
        check('Without gear the player is unprotected against a Mind check',
              HERO in (mind_before.get('unprotected') or []) and 'mind' not in (before.get('immunities') or []),
              evidence['before'])

        payload = dict(resref=ARMOR, craft_id=f'gc{stamp[2:8]}{stamp[9:15]}', name='Warded Combat Suit', maker_mark='GEARCHECK-1 check',
                       durability=100, flags=0, equip=True, props=[
                           dict(kind='immunity', subtype='mind_affecting'),
                           dict(kind='immunity', subtype='poison'),
                           dict(kind='damage_resistance', subtype='electrical', value=10),
                       ])
        forged = daemon._sandbox_op('forge_item', HERO,
                                    base64.b64encode(json.dumps(payload).encode('utf-8')).decode('ascii')) or {}
        mmo_h._pump_cluster(cluster, 1.0)
        equip_reply = None
        if forged.get('ok') and not forged.get('equipped'):
            # The starter suit fills the body slot, so the ward lands in the pack. Wear it the way a
            # player does: the client's equipment screen sends the same Equip command, which the host judges.
            try:
                equip_reply = ch.cmd(f'coopequip {ARMOR} 1')
            except Exception as e:  # noqa: BLE001
                equip_reply = f'refused: {e}'
            mmo_h._pump_cluster(cluster, 1.5)
        inv = daemon._sandbox_op('inventory', HERO) or {}
        worn = [it for it in (inv.get('items') or []) if it.get('equipped') and str(it.get('resref') or '').lower() == ARMOR]
        evidence['forged'] = dict(forge=forged, equip_reply=equip_reply, worn=worn)
        check('The crafted ward was forged and the player wears it',
              bool(forged.get('ok')) and bool(worn) and worn[0].get('craftId') == forged.get('craftId'), evidence['forged'])

        after = daemon._sandbox_op('gear_profile', HERO) or {}
        evidence['after'] = after
        check('gear_profile sees the ward: Mind and Poison immunity, electrical resistance 10',
              {'mind', 'poison'} <= set(after.get('immunities') or [])
              and int((after.get('damage_resistance') or {}).get('electrical') or 0) == 10, after)

        mind_after = aoe('check:mind')
        stun_after = aoe('check:stun')
        evidence['checks_after'] = dict(mind=mind_after, stun=stun_after)
        check('A Mind check now finds the player protected, and a Stun check still does not',
              HERO in (mind_after.get('protected') or []) and HERO in (stun_after.get('unprotected') or []),
              evidence['checks_after'])

        venom = aoe('damage+venom:2', 5)
        evidence['venom'] = dict(result=venom)
        check('Venom does not take hold through Poison immunity, though the hit lands',
              HERO in (venom.get('hit') or []) and HERO not in (venom.get('venom') or {})
              and 'poison' in ((venom.get('immune') or {}).get(HERO) or []), evidence['venom'])

        inv = daemon._sandbox_op('inventory', HERO) or {}
        worn = [it for it in (inv.get('items') or []) if it.get('equipped') and str(it.get('resref') or '').lower() == ARMOR]
        evidence['inventory_worn'] = worn
        check('The worn armour carries its crafted properties', bool(worn) and any(worn[0].get('customProps') or []),
              worn)
        evidence['frame'] = mmo_h._capture_png(ch, cdir, 'gearcheck_warded', run / 'gearcheck-warded.png')

        # Two crafted immunity kinds at most (decided 2026-12-11).
        def forge(resref, cid, name, props):
            spec = dict(resref=resref, craft_id=cid, name=name, maker_mark='GEARCHECK-1 check', durability=100,
                        flags=0, equip=False, props=props)
            return daemon._sandbox_op('forge_item', HERO, base64.b64encode(json.dumps(spec).encode('utf-8')).decode('ascii'))

        imm = lambda sub: dict(kind='immunity', subtype=sub)  # noqa: E731
        try:
            forge(BELT, f'g3{stamp[2:8]}{stamp[9:15]}', 'Overwarded Belt', [imm('fear'), imm('stun'), imm('paralysis')])
            refused = None
        except RuntimeError as e:
            refused = str(e)
        evidence['third_on_one_item'] = refused
        check('The forge refuses a third immunity on one item', bool(refused) and 'at most 2 immunities' in refused,
              refused)

        belt = forge(BELT, f'gb{stamp[2:8]}{stamp[9:15]}', 'Steadfast Belt', [imm('fear'), imm('stun')]) or {}
        mmo_h._pump_cluster(cluster, 0.8)
        try:
            belt_equip = ch.cmd(f'coopequip {BELT} {BELT_SLOT}')
        except Exception as e:  # noqa: BLE001
            belt_equip = f'refused: {e}'
        mmo_h._pump_cluster(cluster, 1.5)
        capped = daemon._sandbox_op('gear_profile', HERO) or {}
        fear_capped = aoe('check:fear')
        mind_capped = aoe('check:mind')
        evidence['capped'] = dict(belt=belt, equip=belt_equip, profile=capped, check_fear=fear_capped,
                                  check_mind=mind_capped)
        check('Wearing four crafted immunity kinds, only the first two in slot order count (armour before belt)',
              capped.get('crafted_immunities') == ['mind', 'poison'] and capped.get('dormant_immunities') == ['fear', 'stun']
              and 'fear' not in (capped.get('immunities') or []) and HERO in (fear_capped.get('unprotected') or [])
              and HERO in (mind_capped.get('protected') or []), evidence['capped'])

        try:
            off = ch.cmd('coopequip none 1')
        except Exception as e:  # noqa: BLE001
            off = f'refused: {e}'
        mmo_h._pump_cluster(cluster, 1.5)
        woke = daemon._sandbox_op('gear_profile', HERO) or {}
        fear_woke = aoe('check:fear')
        evidence['armour_off'] = dict(unequip=off, profile=woke, check_fear=fear_woke)
        check('Taking the warded armour off wakes the belt\'s dormant wards',
              woke.get('crafted_immunities') == ['fear', 'stun'] and not woke.get('dormant_immunities')
              and 'mind' not in (woke.get('immunities') or []) and HERO in (fear_woke.get('protected') or []),
              evidence['armour_off'])
        frame = evidence['frame']
        check('A frame of the warded player was captured',
              int(frame.get('bytes') or 0) > 25000 and max(frame.get('mean_rgb') or [0]) > 12, frame)
    finally:
        for c in channels:
            try:
                c.cmd('quit')
                c.close()
            except Exception:
                pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
            except Exception:
                pass
        for f in logs:
            try:
                f.close()
            except Exception:
                pass
    passed = sum(c['passed'] for c in checks)
    out = dict(spec='GEARCHECK-1 (#270)', phase=0, date=stamp[:8], tool='tools/gearcheck_chain_hidden_check.py', run=stamp,
               zone='tar_m02aa', passed=passed, failed=len(checks) - passed, checks=checks,
               evidence={k: v for k, v in evidence.items() if k != 'frame'},
               frame='gearcheck-warded.png' if (evidence.get('frame') or {}).get('bytes') else None)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
