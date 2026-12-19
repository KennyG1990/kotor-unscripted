"""Standalone Arma-style Dedicated Galaxy Cluster Server & AI Ping CLI.

Starts demand-paged headless planet shards (`play/fork/host/engine.exe --dedicated --coop-no-pause`)
via `SandboxClusterCoordinator` so up to 16 players can roam independently across planets.
"""
import argparse
import json
from pathlib import Path
import signal
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import diagnostics as diag_mod  # noqa: E402
from kotor_player2.mmo_server import held_recovery  # noqa: E402
from kotor_player2.sandbox_cluster import (  # noqa: E402,F401
    SandboxClusterCoordinator,
    build_dedicated_args,
    read_load_telemetry,
    wait_for_dedicated_world,
)
from kotor_player2.mmo_directory import validate_directory_url  # noqa: E402
from kotor_player2.sandbox_server import (  # noqa: E402
    SandboxServerConfig,
    apply_server_preset,
    load_server_config,
    ping_ai_backend,
    save_server_config,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description='KotOR: Unscripted Dedicated Galaxy Cluster Server')
    parser.add_argument('--config', default='', help='Optional JSON server config path.')
    parser.add_argument('--port', type=int, default=0, help='Override gateway UDP host port.')
    parser.add_argument('--galaxy-mode', choices=('k1', 'k2', 'combined'), default='',
                        help='Universe ruleset: k1 (default), combined (K1+K2 PokeMMO unified K2 rules), or k2 (TSL only).')
    parser.add_argument('--zone', default='', help='Override gateway starting module ID (default: manm26aa).')
    parser.add_argument('--max-players', type=int, default=0, help='Override max players per planet shard (1-32).')
    parser.add_argument('--max-galaxy-players', type=int, default=0, help='Override total Persistent Galaxy player cap (1-128).')
    parser.add_argument('--password', default=None, help='Override server password.')
    parser.add_argument('--public-host', default=None, help='Optional public IP/hostname advertised in cross-shard redirects.')
    parser.add_argument('--xp-mult', type=float, default=0.0, help='Override XP multiplier (0.25-5.0).')
    parser.add_argument('--jedi-level', type=int, default=0, help='Override Level-8 Jedi/Sith Trial unlock level.')
    parser.add_argument('--bots', type=int, default=-1, help='Override ambient GTA bot count per shard (0-8).')
    parser.add_argument('--idle-ttl', type=int, default=0, help='Idle non-gateway shard hibernation seconds (30-3600).')
    parser.add_argument('--day-cycle', type=float, default=0.0, help='Day/night full cycle duration in seconds (0 = keep config).')
    parser.add_argument('--initial-hour', type=float, default=-1.0, help='Starting solar hour 0..24 (-1 = keep config).')
    parser.add_argument('--preset', choices=('standard', 'hardcore', 'fast-progression', 'raid-night'), default='',
                        help='Apply a Conan-style gameplay preset before individual overrides.')
    parser.add_argument('--enemy-scaling', type=float, default=-1.0, help='Extra enemy scaling per connected player (0.0-2.0).')
    parser.add_argument('--enemy-hp-mult', type=float, default=0.0, help='Enemy HP multiplier for mobs & champions (0.25-10.0).')
    parser.add_argument('--enemy-dmg-mult', type=float, default=0.0, help='Enemy damage multiplier (0.25-5.0).')
    parser.add_argument('--credit-mult', type=float, default=0.0, help='Credit reward multiplier (0.25-10.0).')
    parser.add_argument('--loot-mult', type=float, default=0.0, help='Loot drop multiplier (0.25-5.0).')
    parser.add_argument('--vendor-mult', type=float, default=0.0, help='Vendor purchase price multiplier (0.25-5.0).')
    parser.add_argument('--pvp', action='store_true', help='Enable open PvP defaults on shards.')
    parser.add_argument('--gear-attunement', action='store_true', help='Opt-in GEAR-3: enable level-scaled Keyed gear attunement slots (default off).')
    parser.add_argument('--species-traits', action='store_true', help='Opt-in RACE-5: enable SW5e species gameplay traits host option (default off).')
    parser.add_argument('--alignment-boons', action='store_true', help='Opt-in ALIGN-1: enable SW5e Force Alignment boons host option (default off).')
    parser.add_argument('--society-sim', action='store_true', help='Opt-in SIM-1..3: enable optional .NET 10 Society Sim sidecar for wilderness ecology, hub NPC memory, and offscreen freight routes (default off).')
    parser.add_argument('--society-sim-binary', default='', help='Optional path override to SocietySim.Cli.dll / executable.')
    parser.add_argument('--motd', default=None, help='Message of the Day shown when players arrive.')
    parser.add_argument('--rcon-port', type=int, default=-1, help='Pin loopback RCON HTTP port (0 = ephemeral, 1024-65535 for SSH tunnel).')
    parser.add_argument('--auto-update', action='store_true', help='Opt-in: poll GitHub for clean fast-forward updates and restart cleanly.')
    parser.add_argument('--github-repo', default='', help='GitHub owner/repo for auto-update checks.')
    parser.add_argument('--github-branch', default='', help='GitHub branch for auto-update checks.')
    parser.add_argument('--github-remote-url', default='', help='Optional git remote URL override for updates.')
    parser.add_argument('--update-interval', type=float, default=0.0, help='Seconds between GitHub update checks.')
    parser.add_argument('--k1-dir', default='', help='Override KotOR I data directory (default: <repo>/test-install).')
    parser.add_argument('--k2-dir', default='', help='Override KotOR II data directory (default: <repo>/games/k2).')
    parser.add_argument('--state-dir', default='', help='Isolated cluster directory (for testing).')
    parser.add_argument('--loopback-only', action='store_true', help='Bind REONE_COOP_LOOPBACK=1 (local tests).')
    parser.add_argument('--single-port-mux', action='store_true', help='Expose only 1 external UDP port and bind backend shards to localhost.')
    parser.add_argument('--public', action='store_true', help='Opt-in: list this server in the Public Server Directory (default: unlisted/private).')
    parser.add_argument('--directory-url', default='', help='Custom Public Server Directory HTTP(S) base URL.')
    parser.add_argument('--council-mode', choices=('directives_only', 'autonomous_skirmishes', 'full_autonomous'),
                        default='', help='AILIVE-3 4X Faction Council reactivity mode.')
    parser.add_argument('--no-councils', action='store_true', help='Disable periodic AILIVE-3 Faction Council sittings.')
    parser.add_argument('--council-cadence', type=int, default=0, help='Minutes between zero-LLM 4X Council census ticks.')
    parser.add_argument('--council-max-llm', type=int, default=-1, help='Hourly LLM cap for Council sittings (0 = deterministic offline fallback).')
    parser.add_argument('--max-llm-calls', type=int, default=-1, help='Hourly server-wide LLM call cap for NPC dialogue.')
    parser.add_argument('--ping-ai', action='store_true', help='Ping configured OpenRouter/Player2 endpoint and exit.')
    parser.add_argument('--max-seconds', type=float, default=0.0, help='Optional clean stop duration for tests.')
    parser.add_argument('--launcher-guard', default='', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.launcher_guard:
        import re
        if not re.fullmatch(r'stop-[a-f0-9]{32}', args.launcher_guard):
            parser.error('Invalid launcher stop signal.')
    cfg = load_server_config(ROOT)
    if args.config and Path(args.config).is_file():
        raw = json.loads(Path(args.config).read_text(encoding='utf-8'))
        known = {k: v for k, v in raw.items() if k in SandboxServerConfig.__dataclass_fields__}
        cfg = SandboxServerConfig(**known).clean()
    if args.preset:
        apply_server_preset(cfg, args.preset)
    if args.port > 0:
        cfg.port = args.port
    if args.galaxy_mode:
        cfg.galaxy_mode = args.galaxy_mode
    if args.zone:
        cfg.zone_id = args.zone
    if args.max_players > 0:
        cfg.max_players = args.max_players
    if args.max_galaxy_players > 0:
        cfg.max_galaxy_players = args.max_galaxy_players
    if args.password is not None:
        cfg.password = args.password
    if args.public_host is not None:
        cfg.public_host = args.public_host
    if args.xp_mult > 0:
        cfg.xp_multiplier = args.xp_mult
    if args.jedi_level > 0:
        cfg.jedi_unlock_level = args.jedi_level
    if args.bots >= 0:
        cfg.bot_count = args.bots
    if args.idle_ttl > 0:
        cfg.idle_shard_ttl_sec = args.idle_ttl
    if args.day_cycle > 0:
        cfg.day_night_cycle_sec = args.day_cycle
    if args.initial_hour >= 0.0:
        cfg.initial_world_hour = args.initial_hour
    if args.enemy_scaling >= 0.0:
        cfg.enemy_scaling_per_player = args.enemy_scaling
    if args.enemy_hp_mult > 0.0:
        cfg.enemy_hp_multiplier = args.enemy_hp_mult
    if args.enemy_dmg_mult > 0.0:
        cfg.enemy_damage_multiplier = args.enemy_dmg_mult
    if args.credit_mult > 0.0:
        cfg.credit_multiplier = args.credit_mult
    if args.loot_mult > 0.0:
        cfg.loot_drop_multiplier = args.loot_mult
    if args.vendor_mult > 0.0:
        cfg.vendor_price_multiplier = args.vendor_mult
    if args.pvp:
        cfg.pvp_enabled = True
    if args.gear_attunement:
        cfg.gear_attunement_enabled = True
    if args.species_traits:
        cfg.species_traits = True
    if args.alignment_boons:
        cfg.alignment_boons = True
    if args.society_sim:
        cfg.society_sim_enabled = True
    if args.society_sim_binary:
        cfg.society_sim_binary = args.society_sim_binary
    if args.motd is not None:
        cfg.motd = args.motd
    if args.rcon_port >= 0:
        cfg.rcon_port = args.rcon_port
    if args.auto_update:
        cfg.auto_update_enabled = True
    if args.github_repo:
        cfg.github_repo = args.github_repo
    if args.github_branch:
        cfg.github_branch = args.github_branch
    if args.github_remote_url:
        cfg.github_remote_url = args.github_remote_url
    if args.update_interval > 0:
        cfg.update_check_interval_sec = args.update_interval
    if args.single_port_mux:
        cfg.single_port_mux = True
    if args.public:
        cfg.public_listing = True
    if args.directory_url:
        try:
            cfg.directory_url = validate_directory_url(args.directory_url)
        except ValueError as exc:
            print(f'[Directory] {exc}', file=sys.stderr, flush=True)
            return 2
    if args.council_mode:
        cfg.council_autonomy_mode = args.council_mode
    if args.no_councils:
        cfg.council_enabled = False
    if args.council_cadence > 0:
        cfg.council_cadence_minutes = args.council_cadence
    if args.council_max_llm >= 0:
        cfg.council_max_llm_calls_per_hour = args.council_max_llm
    if args.max_llm_calls >= 0:
        cfg.max_llm_calls_per_hour = args.max_llm_calls
    cfg.clean()

    if args.ping_ai:
        res = ping_ai_backend(ROOT, vars(cfg))
        print(json.dumps(res, ensure_ascii=False), flush=True)
        return 0 if res.get('ok') else 1

    if args.state_dir:
        server_dir = Path(args.state_dir).resolve()
        redirect_note = ''
    else:
        server_dir, _, redirect_note = diag_mod.resolve_sandbox_server_dir(ROOT)
    server_dir.mkdir(parents=True, exist_ok=True)
    if redirect_note:
        print(f'[Diagnostics] {redirect_note}', file=sys.stderr, flush=True)
    if not args.state_dir:
        save_server_config(ROOT, cfg)

    cluster = SandboxClusterCoordinator(
        ROOT,
        server_dir,
        cfg,
        loopback_only=bool(args.loopback_only),
        isolated_runtime=bool(args.state_dir),
        launcher_guard=0 if args.launcher_guard else None,
        game_dir=(Path(args.k1_dir).resolve() if args.k1_dir else None),
        k2_game_dir=(Path(args.k2_dir).resolve() if args.k2_dir else None),
    )

    warning = held_recovery.warning(server_dir)
    if warning:
        print(warning, file=sys.stderr, flush=True)
    crashed = False
    stop_flag = {'stop': False}

    def _on_sig(signum, frame):
        stop_flag['stop'] = True

    signal.signal(signal.SIGINT, _on_sig)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, _on_sig)

    try:
        rcon_info = cluster.start_rcon_server()
        gw = cluster.boot_gateway()
        cluster.directory_publisher.maybe_publish(force=True)
        cluster.write_cluster_status()
        print(json.dumps(dict(ready=True, port=cfg.port, rcon_port=rcon_info['port'], zone=cfg.zone_id, max_players=cfg.max_players, max_galaxy_players=cfg.max_galaxy_players, boot=gw['boot']), ensure_ascii=False), flush=True)
        began = time.monotonic()
        stop_file = server_dir / 'stop-server'
        if not args.launcher_guard and stop_file.exists():
            stop_file.unlink()
        launch_stop = server_dir / args.launcher_guard if args.launcher_guard else None
        while (cluster.all_procs_alive() and not stop_flag['stop'] and not stop_file.exists()
               and not (launch_stop and launch_stop.exists())):
            cluster.step_all()
            if args.max_seconds and (time.monotonic() - began) >= args.max_seconds:
                break
            cluster.wait_next_tick(0.45)
    except Exception as exc:
        traceback.print_exc()
        for tp in sorted(server_dir.glob('load-telemetry-*.ndjson')):
            snap = read_load_telemetry(tp)
            if snap.get('fatal'):
                print(
                    f"[LOAD FATAL:{snap.get('stage')}] {snap.get('fatal_detail')} ({tp.name})",
                    file=sys.stderr,
                    flush=True,
                )
        try:
            bundle = diag_mod.collect_diagnostic_bundle(
                ROOT,
                server_dir,
                exit_code=1,
                reason=f'{type(exc).__name__}: {exc}',
            )
            _jpath, md_path = diag_mod.save_crash_bundle(server_dir, bundle)
            print(f'[Diagnostics] Saved scrubbed crash report: {md_path}', file=sys.stderr, flush=True)
            if not args.state_dir and diag_mod.should_auto_upload(server_dir, cfg):
                tok = diag_mod.load_diag_token_settings(server_dir).get('token') or ''
                up = diag_mod.upload_github_issue(bundle, repo=cfg.github_repo, token=tok, state_dir=server_dir)
                print(f"[Diagnostics] GitHub Auto-Upload: {up.get('issue_url') or up.get('message')}", file=sys.stderr, flush=True)
        except Exception as diag_err:
            print(f'[Diagnostics] Failed writing crash bundle: {diag_err}', file=sys.stderr, flush=True)
        crashed = True
    finally:
        result = cluster.shutdown()
        if isinstance(result, held_recovery.Result) and result.code:
            print(result.message, file=sys.stderr, flush=True)
    if crashed:
        if isinstance(result, held_recovery.Result) and result.failed:
            return held_recovery.CRASH_AND_FAILURE
        return 1
    return result.code if isinstance(result, held_recovery.Result) else 0


if __name__ == '__main__':
    sys.exit(main())
