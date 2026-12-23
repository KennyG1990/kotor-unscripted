"""#275 hidden-game check: a level-50 character keeps its level when it travels to a KotOR 2 world.

One hidden combined-galaxy client makes a soldier on Taris (tar_m02aa, K1), is raised to level 50, which teaches it
Wave 2 powers (rows 300-311), then travels to the Ebon Hawk (ebo_m12aa, K1) and on to Dxun (401dxn, K2) and back. Before the
fix the Dxun server refused the saved character ("unknown power 300") and the player arrived at level 1 with 12 HP.

- the level and HP match on all three worlds;
- every server accepts the saved character, and no [VAULT] refusal line is logged;
- a frame of the arrival on Dxun is captured (the level itself comes from the host and the client sheet).

    python tools/k2_travel_keeps_level_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --out <file.json>
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import engine as eng_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.mmo_server import daemon_players as dp_mod  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.mmo_economy import inspect_inventory  # noqa: E402
from kotor_player2.mmo_server.constants import K2_STARTER_KITS  # noqa: E402

NAME, LEVEL = 'Farer', 50
ROUTE = (('tar_m02aa', 'ebo_m12aa', 'ebo_m12aa', 'k1'), ('ebo_m12aa', '401dxn', '401dxn', 'k2'))


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


def _entry(cluster, zone, name):
    net = cluster.shards[zone]['host'].state('netstatus') or {}
    return next((c for c in net.get('clients') or () if str((c.get('guest') or {}).get('name') or '') == name), None)


def _snapshot(cluster, zone, ch):
    guest = (_entry(cluster, zone, NAME) or {}).get('guest') or {}
    sheet = ch.state().get('sheet') or {}
    daemon = cluster.shards[zone]['daemon']
    credits, items = inspect_inventory(daemon, _entry(cluster, zone, NAME), NAME)
    bag = sorted((i.get('resref', ''), i.get('stack', 1), i.get('craftId', '')) for i in items)
    return dict(zone=zone, host_level=guest.get('level'), host_hp=guest.get('hp'), client_level=sheet.get('level'),
                credits=credits, items=bag)


def inventory_preserved(worlds):
    """RC10-2 keeps unavailable items in the vault. First K2 arrival grants one soldier kit."""
    def counts(row):
        result = Counter()
        for template, quantity, crafted in row['items']:
            result[template, crafted] += quantity
        return result

    original, outbound, dxun, inbound, home, again, dxun_again, final_ship, final = map(counts, worlds)
    kit = Counter((key, '') for key in K2_STARTER_KITS['soldier'])
    expected = original + kit
    shared = Counter({key: expected[key] for key in kit})
    return (bool(original) and original == outbound and shared <= dxun <= expected
            and inbound == home == again == final_ship == final == expected and dxun_again == dxun)


def main():
    # The inventory invariant is also used by offline CI without the rendering stack.
    import mmo_combined_k1_k2_poc_harness as poc_h
    import mmo_systematic_overhaul_harness as mmo_h

    ap = argparse.ArgumentParser()
    ap.add_argument('--lab', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    lab = Path(args.lab).resolve()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-k2-travel-level'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    frame_name = 'k2-travel-keeps-level-dxun.png'
    checks, evidence, imports, refusals = [], {}, [], []

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:500]}",
              flush=True)

    real_prepare = sbx_clu.prepare_character
    transfers = []

    def traced_prepare(source, destination, entry, **kwargs):
        real_prepare(source, destination, entry, **kwargs)
        transfers.append(destination.zone.zone_id)

    sbx_clu.prepare_character = traced_prepare
    real_import = dp_mod.PlayerRecordsMixin.import_player_vault
    real_refusal = dp_mod.PlayerRecordsMixin._log_vault_refusal

    def traced_import(self, name, **kwargs):
        ok = real_import(self, name, **kwargs)
        imports.append(dict(zone=self.zone.zone_id, ok=bool(ok)))
        return ok

    def traced_refusal(self, name, exc):
        refusals.append(dict(zone=self.zone.zone_id, why=str(exc).rsplit('vault_import:', 1)[-1].strip()[:120]))
        return real_refusal(self, name, exc)

    dp_mod.PlayerRecordsMixin.import_player_vault = traced_import
    dp_mod.PlayerRecordsMixin._log_vault_refusal = traced_refusal
    procs, logs, channels, cluster, frame = [], [], [], None, {}
    try:
        eset = eng_mod.engine_set(lab)
        iso_k1 = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(lab / 'games' / 'k2', run / 'isolated-k2')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='K2 travel level check', port=port, max_players=2, galaxy_mode='combined', zone_id='tar_m02aa',
            bot_count=0, authoritative_vault=True, enforce_raid_level_gate=False, enforce_raid_attunement=False,
            max_llm_calls_per_hour=0, council_enabled=False, council_max_llm_calls_per_hour=0,
            shard_port_span=14, single_port_mux=False, boss_gear_checks=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2713, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso_k1, k2_game_dir=iso_k2)
        gw = cluster.boot_gateway()
        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        _proc, ch = poc_h._launch_combined_client(cdir, iso_k1, iso_k2, NAME, f'127.0.0.1:{port}', cdir, cluster,
                                                  procs, logs, channels)
        eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=40)
        if not (ch.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': NAME, 'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
            eng_mod.create_guest(ch, prof.snapshot())
        poc_h._wait_epoch_ready(cluster, ch, 'tar_m02aa', 'k1', timeout=60.0)
        gw['host'].cmd(f'coopsandbox set_level {NAME} {LEVEL}')
        _pump(cluster, 2.0)
        seen = [_snapshot(cluster, 'tar_m02aa', ch)]
        def travel(frm, to, module, game):
            daemon = cluster.shards[frm]['daemon']
            guest = _entry(cluster, frm, NAME)
            if frm == 'ebo_m12aa':
                ok = daemon._chart_ebon_hawk_course(NAME, to, [guest])
                plotted = daemon._ship_instance_for(NAME, refresh_owner=True)['ship_planet']
                ok = ok and plotted == to and daemon._disembark_ebon_hawk_crew(NAME, guest, plotted, [guest])
            else:
                ok = daemon._board_ship(NAME, guest, clients=[guest])
            if not ok:
                raise RuntimeError(f'Transfer {frm} to {to} refused: {cluster.recent_errors[-1:]}')
            poc_h._wait_epoch_ready(cluster, ch, module, game, timeout=90.0)
            _pump(cluster, 3.0)
            seen.append(_snapshot(cluster, to, ch))

        for leg in ROUTE:
            travel(*leg)
        evidence['worlds'] = seen
        taris, hawk, dxun = seen
        check(f'The soldier is level {LEVEL} on Taris (K1)', taris['host_level'] == LEVEL and (taris['host_hp'] or 0) > 12,
              taris)
        check('It keeps its level and HP on the Ebon Hawk (K1)',
              (hawk['host_level'], hawk['host_hp']) == (taris['host_level'], taris['host_hp']), hawk)
        check('It keeps its level and HP on Dxun (K2)',
              (dxun['host_level'], dxun['host_hp']) == (taris['host_level'], taris['host_hp'])
              and dxun['client_level'] == LEVEL, dxun)

        frame = mmo_h._capture_png(ch, cdir, 'k2_travel_level', run / frame_name)
        evidence['frame'] = {k: frame.get(k) for k in ('width', 'height', 'bytes', 'mean_rgb')}
        check('A frame on Dxun was captured', int(frame.get('bytes') or 0) > 25000 and
              max(frame.get('mean_rgb') or [0]) > 12, evidence['frame'])
        travel('401dxn', 'ebo_m12aa', 'ebo_m12aa', 'k1')
        travel('ebo_m12aa', 'tar_m02aa', 'tar_m02aa', 'k1')
        for leg in ROUTE:
            travel(*leg)
        travel('401dxn', 'ebo_m12aa', 'ebo_m12aa', 'k1')
        travel('ebo_m12aa', 'tar_m02aa', 'tar_m02aa', 'k1')
        # A fresh process must rejoin from the same isolated identity without recreating the guest.
        try:
            ch.cmd('quit')
        except (OSError, RuntimeError):
            pass  # A closed control port is expected on quit. Require actual process exit below.
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            _pump(cluster, 0.5)
            if _proc.poll() is not None and not _entry(cluster, 'tar_m02aa', NAME):
                break
        gone = _proc.poll() is not None and not _entry(cluster, 'tar_m02aa', NAME)
        check('Client exited and Taris released the guest', gone, gone)
        if gone:
            _proc, ch = poc_h._launch_combined_client(
                cdir, iso_k1, iso_k2, NAME, f'127.0.0.1:{port}', run / 'rejoin', cluster, procs, logs, channels)
            poc_h._wait_epoch_ready(cluster, ch, 'tar_m02aa', 'k1', timeout=60)
            _pump(cluster, 3.0)
            evidence['rejoined'] = _snapshot(cluster, 'tar_m02aa', ch)
            check('Fresh client restores the returned character', evidence['rejoined'] == seen[-1],
                  evidence['rejoined'])
        evidence.update(imports=imports, refusals=refusals, transfers=transfers)
        check('Each transfer acknowledged and no vault refusal logged',
              transfers == ['ebo_m12aa', '401dxn', 'ebo_m12aa', 'tar_m02aa'] * 2
              and all(i['ok'] for i in imports) and not refusals, dict(imports=imports, transfers=transfers, refusals=refusals))
        check('Level, HP and credits survive two round trips',
              all(all(row[k] == taris[k] for k in
                  ('host_level', 'host_hp', 'client_level', 'credits')) for row in seen), seen)
        check('Exactly one K2 kit, K1 items restored on both returns, no duplicate grants',
              inventory_preserved(seen), [row['items'] for row in seen])
    finally:
        sbx_clu.prepare_character = real_prepare
        dp_mod.PlayerRecordsMixin.import_player_vault = real_import
        dp_mod.PlayerRecordsMixin._log_vault_refusal = real_refusal
        for c in channels:
            try:
                c.cmd('quit')
            except Exception:
                pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for f in logs:
            f.close()
    passed = sum(c['passed'] for c in checks)
    out = dict(spec='#275 K2 worlds keep a travelling character\'s level', date=stamp[:8],
               tool='tools/k2_travel_keeps_level_hidden_check.py', run=stamp,
               route='tar_m02aa (K1) -> ebo_m12aa (K1) -> 401dxn (K2) and back twice, combined galaxy',
               passed=passed, failed=len(checks) - passed, checks=checks, evidence=evidence, frames=[frame_name])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
