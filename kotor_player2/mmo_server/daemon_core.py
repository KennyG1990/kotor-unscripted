"""Daemon start-up, engine ops, the per-tick step, shutdown and the status file."""
from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
import json
import random
import time
import weakref
from .. import ailive_cards as ailive_cards_mod
from .. import cluster_store as store_mod
from .. import conquest as conquest_mod
from .. import destiny as destiny_mod
from .. import mmo_bounties as bounties_mod
from .. import mmo_crafting as craft_mod
from .. import mmo_economy as econ_mod
from .. import mmo_events as events_mod
from .. import mmo_krayt as krayt_mod
from .. import mmo_mercenaries as merc_mod
from .. import mmo_raids as raids_mod
from .. import mmo_ship_fleet as fleet_mod
from .. import mmo_social as social_mod
from .. import mmo_vendors as vendors_mod
from .. import sandbox as sandbox_mod
from .. import story_director as story_mod
from ..mmo_director import CHEST_LOOT_TABLE
from ..mmo_director import K2_CHEST_LOOT_TABLE
from ..mmo_director import strip_and_seed_containers

from . import admission, alignment, group_chat, held_recovery, party_delivery, party_identity, party_restore, ship_delivery
from .ai_router import SandboxAiRouter
from .status_file import PUBLICATION_ERRORS, write_snapshot
from .roster import standalone_row
from .config import SandboxServerConfig
from .constants import _SANDBOX_OP_NAME_RE

_MUTATING_GUEST_SANDBOX_OPS = frozenset({
    'grant', 'take_item', 'forge_item', 'promote_class', 'respec',
    'perk', 'set_level', 'set_alignment', 'revive', 'move', 'send_menu', 'title',
    'item_attune',
})


class DaemonCoreMixin:
    """Daemon start-up, engine ops, the per-tick step, shutdown and the status file."""

    def __init__(self, root, host, server_dir, config: SandboxServerConfig, *,
                 ai_router=None, seed=None, transfer_callback=None, broadcast_callback=None,
                 shared_players_lock=None, game_dir=None, k1_game_dir=None, k2_game_dir=None,
                 conquest_mgr=None, cluster_store=None, npc_cards=None, council_mgr=None,
                 keep_store_open: bool | None = None, caravan_sim=None):
        self.root = Path(root)
        self.game_dir = Path(game_dir) if game_dir is not None else (self.root / 'test-install')
        self.k1_game_dir = Path(k1_game_dir) if k1_game_dir is not None else None
        self.k2_game_dir = Path(k2_game_dir) if k2_game_dir is not None else None
        self.host = host
        self.server_dir = Path(server_dir)
        self.server_dir.mkdir(parents=True, exist_ok=True)
        self.config = config.clean()
        self.zone = sandbox_mod.ZONE_BY_ID[self.config.zone_id]
        self.rng = random.Random(seed)
        self.ai_router = ai_router or SandboxAiRouter(self.root, self.config)
        self.transfer_callback = transfer_callback
        self.broadcast_callback = broadcast_callback
        self.shared_players_lock = shared_players_lock
        self._owns_cluster_store = cluster_store is None
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(
                self.server_dir,
                lock=self.shared_players_lock,
                keep_open=bool(keep_store_open) if keep_store_open is not None else False,
            )
        )
        self._in_tick = False
        self._tick_save_pending = False
        self._hud_client_ids = False
        self._party_chat_ids = None
        self._supports_poll_events = None
        self._last_relay_messages = []
        self._last_step_snapshot = None

        self.leader_id = None
        self.player_id = None
        self.last_give_error = ''
        self.anchors = []
        self._vanilla_entry_pos = None
        self.districts = {}       # district_name -> (x, y, z)
        self.hub_legends = {}     # tag -> dict(id, role, name, tag, talkRequests)
        self._pending_greetings = {}  # player -> dict(due, expires): the hub greeter has yet to meet them
        self._npc_focus = {}      # player (lower) -> (npc tag, until): the hub NPC they are talking to
        self._next_ambient_at = 0.0
        self.guide_log = []       # greetings and overheard remarks, newest last (GUIDE-2 evidence)
        self.roaming_bots = {}    # tag -> dict(...)
        self.container_timers = {}
        self.containers_stripped = 0
        self.containers_seeded = 0
        self.mob_drops_granted = 0
        self.travels_completed = 0

        self.camps = []           # list of dict(name, xp, credits, templates, anchor, mobs={id: dict}, slots=[...], respawn_at)
        self.patrols = []         # periodic wandering hostile patrol squads
        self.boss = None          # dict(name, tpl, add_tpl, xp, credits, anchor, id, phase, total_phases, maxhp, dead_until)
        self.boss_kills = 0
        self.arena_challenge = None
        self.relic_rift = None
        self.rifts_captured = 0
        self._force_primers = {}
        self._seen_cast_keys = {}
        self.force_combos_triggered = 0
        self.wards_shattered = 0
        self.trials = {}          # client_name -> dict(side, champion_id, champion_name, spawned_at, missing_since)
        self.hidden_spawns = {}   # client_name -> dict(faction_id, champion_id, champion_name, spawned_at, missing_since)
        self.seen_chat_window = []
        self.seen_chat_events_window = []
        self.players = self._load_players()
        party_identity.remember_existing(self.cluster_store, self.players)
        self._guest_sessions = {}
        self._guest_short_rests = {}
        self._level_retry = {}
        self._held_profiles = set()
        self._shutdown = held_recovery.Shutdown()
        self._held_senders = set()
        self._active_guest_names = set()
        self._active_client_cids = {}
        self._latest_clients_cache = []
        self._dirty_players = set()
        self._recently_evicted = {}
        self._evicted_sessions = {}
        self._unstuck_cd = {}
        self._rest_cd = {}
        self._rally_cd = {}
        self.parties = {}          # party_id -> dict(id=int, leader=str, members=[str, ...])
        self.party_invites = {}    # invitee_name -> party_id
        self._medbay_grace_until = {}
        self._synced_party = {}
        self._party_bindings = {}
        self._party_pending = {}
        self._party_member_ids = False
        self._synced_align = {}
        self._alignment_bindings = {}
        self._alignment_unsaved = {}
        self._alignment_unconfirmed = set()
        self._alignment_poll = False
        self._synced_align_boons = {}
        self._synced_alignment_boons = None
        self._synced_sanctuary = {}
        self._synced_ffa = {}
        self._synced_order = {}
        self._synced_align_pvp = {}
        self._synced_phase = {}
        self._phase_bindings = {}
        self._phase_client_ids = False
        self._alignment_client_ids = False
        self._ship3_phase_obj_supported = None
        self._ship3_capability_logged = False
        self._ship_deck_slots = {}
        self._ship_door_pts = []
        self._ship_patrol_pts = []
        self._ship_deck_phases = {}
        self._ship3_object_phase = {}
        self._ship3_dirty_phases = set()
        self._ship3_last_sync_at = 0.0
        self._ship3_reap_grace_sec = float(fleet_mod.SHIP3_REAP_GRACE_SEC)
        self._synced_contestant = {}
        self._beacon_contestant_until = {}
        self._zone_entry_grace_sent = set()
        self._tech_cd = {}
        self.last_bot_move = 0.0
        self.last_patrol_move = 0.0
        self.last_npc_check = 0.0
        self.last_status_write = 0.0
        self._autoskip_active = False
        self._downed_players = {}
        self.world_hour = float(self.config.initial_world_hour)
        self._world_clock_synced_at = time.monotonic()
        self._npc_bark_cd = {}
        self._last_shard_bark_at = 0.0
        self._npc_barks_sent = 0
        self.terminals = {}       # role -> dict(id, tag, name, pos)
        self._pending_menus = {}  # clientId -> list[callable]
        self._last_hud_sent = {}  # clientId -> (hash, monotonic_ts)
        self._last_vault_sync = 0.0
        self.flashpoint = None
        self._zone_has_default_hostiles = False
        self._removed_story_ids = set()
        self._sealed_transit_cd = {}
        self.quest_broker = None
        self.board_offers = []
        self.dq_spawns = {}
        self.zone_consignment_vendor = None
        self.zone_player_vendors = {}
        self.trade_mgr = econ_mod.TradeManager()
        self.trade_mgr._daemon = weakref.ref(self)
        self.guild_mgr = social_mod.GuildManager(
            self.server_dir, lock=self.shared_players_lock, cluster_store=self.cluster_store
        )
        self.guild_mgr._daemon = weakref.ref(self)
        self.ops_mgr = raids_mod.OpsGroupManager(
            self.server_dir, lock=self.shared_players_lock, cluster_store=self.cluster_store
        )
        self.shard_key = self.config.zone_id
        self.is_gateway = False
        self._is_inbound_transit = None
        self._has_outbound_transit = None
        self._has_overlapping_transit = None
        self._resume_attempted = {}
        self._pending_resume_onboarding = {}
        self._deferred_resume_players = set()
        self._paused_resume_players = set()
        self._on_vault_persisted = None
        self._pending_arrival_onboarding = set()
        self._active_client_sessions = {}
        self._reconnect_resume_transfers = set()
        self._request_gateway_vault_sync = None
        self._stale_gateway_vault_sessions = {}
        self._stale_gateway_vault_blocked = {}
        self.events = []
        self.whisper_mgr = social_mod.WhisperManager()
        self.craft_mgr = craft_mod.CraftingManager(
            self.server_dir, lock=self.shared_players_lock, cluster_store=self.cluster_store
        )
        self.craft_mgr._daemon = weakref.ref(self)
        self.vendor_mgr = vendors_mod.VendorManager(
            self.server_dir, lock=self.shared_players_lock, cluster_store=self.cluster_store, daemon=self
        )
        self.merc_mgr = merc_mod.MercenaryManager()
        self.event_mgr = events_mod.GalaxyEventManager()
        self.krayt_mgr = krayt_mod.KraytHuntManager()
        self.holodeck_mgr = raids_mod.HolodeckPracticeManager()
        self.bounty_mgr = bounties_mod.WeeklyBountyManager()
        self.society_sim = None
        self.hub_memory_sim = None
        self.caravan_sim = caravan_sim
        self._owns_caravan_sim = False
        self.conquest_mgr = (
            conquest_mgr
            if conquest_mgr is not None
            else conquest_mod.ConquestManager(
                self.server_dir,
                galaxy_mode=self.config.galaxy_mode,
                lock=self.shared_players_lock,
                cluster_store=self.cluster_store,
            )
        )
        self.npc_cards = (
            npc_cards
            if npc_cards is not None
            else ailive_cards_mod.NpcCardStore(self.server_dir, lock=self.shared_players_lock)
        )
        self.council_mgr = council_mgr
        self._negotiations = {}
        self.zone_consignment_vendor = None
        self.zone_player_vendors = {}
        self.zone_craft_nodes = {}
        self.zone_harvesters = {}
        self.zone_workbench = None
        self.zone_conquest_beacon = None
        self.zone_garrison = {'owner': '', 'patrol_ids': [], 'quartermaster': None}
        self._last_vendor_tick = 0.0
        self._last_harvester_tick = 0.0
        self._last_fleet_payroll_tick = 0.0
        self._last_conquest_upkeep_at = 0.0
        self._last_runtime_prune_at = 0.0
        self._vendor_walkable_pts = []
        self._vendor_occupied_hub = []
        self._prev_guest_hp = {}
        self._last_combat_hit = {}
        self.menus_opened = 0
        self.interactions_handled = 0
        party_restore.initialize(self)

    def _sandbox_op(self, op, *args, require_receipt=False):
        op_s = str(op or '')
        if not _SANDBOX_OP_NAME_RE.fullmatch(op_s):
            raise RuntimeError(f'sandbox_op: invalid op {op!r}')
        clean_args = []
        for a in args:
            s = str(a)
            if '\r' in s or '\n' in s or '\x00' in s:
                raise RuntimeError(f'sandbox_op {op_s}: control characters rejected')
            clean_args.append(s)
        cmd_str = 'coopsandbox ' + ' '.join((op_s, *clean_args))
        blocked_target = None
        if op_s in _MUTATING_GUEST_SANDBOX_OPS and clean_args:
            blocked_target = clean_args[0]
        elif op_s == 'align_boons' and len(clean_args) >= 2 and clean_args[0] == 'set_boon':
            blocked_target = clean_args[1]
        if blocked_target is not None and admission.service_blocked_target(self, blocked_target):
            raise RuntimeError('Character in gateway transit')
        res = self.host.cmd(cmd_str)
        out_lines = (res or {}).get('output') or []
        if require_receipt and (not isinstance(res, dict) or res.get('ok') is not True
                                or not isinstance(out_lines, list) or len(out_lines) != 1):
            raise RuntimeError('Missing command acknowledgement')
        if out_lines:
            try:
                parsed = json.loads(out_lines[-1])
                if isinstance(parsed, dict):
                    return parsed
            except (ValueError, TypeError):
                pass
        if require_receipt:
            raise RuntimeError('Invalid command receipt')
        return {'ok': bool((res or {}).get('ok', True))}

    def _safe_point(self, pos, clearance=0.85):
        px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
        try:
            res = self._sandbox_op('safe_point', f'{px:.2f}', f'{py:.2f}', f'{pz:.2f}', f'{float(clearance):.2f}')
            if isinstance(res, dict) and res.get('ok') and 'x' in res and 'y' in res and 'z' in res:
                return (float(res['x']), float(res['y']), float(res['z']))
        except RuntimeError:
            pass
        return (px, py, pz)

    def _despawn_personal_champion(self, gname):
        for store in (self.trials, self.hidden_spawns):
            rec = store.pop(gname, None)
            if rec and rec.get('champion_id'):
                try:
                    self._sandbox_op('kill', int(rec['champion_id']))
                except RuntimeError:
                    pass

    def _prune_runtime_state(self, now: float, *, clients=None, wall_now: float | None = None) -> dict:
        """Periodically remove expired monotonic cooldowns and stale transient sessions without harming active state."""
        ts = float(now)
        epoch_now = float(time.time() if wall_now is None else wall_now)
        counts = {
            'cooldowns': 0,
            'hud': 0,
            'negotiations': 0,
            'crafting_sessions': 0,
            'router_cooldowns': 0,
        }

        def _prune_deadline_map(store: dict) -> int:
            if not isinstance(store, dict) or not store:
                return 0
            expired = [k for k, v in store.items() if float(v or 0.0) <= ts]
            for k in expired:
                store.pop(k, None)
            return len(expired)

        for dmap in (
            self._unstuck_cd,
            self._rest_cd,
            self._rally_cd,
            self._medbay_grace_until,
            self._beacon_contestant_until,
            self._npc_bark_cd,
            self._recently_evicted,
        ):
            counts['cooldowns'] += _prune_deadline_map(dmap)

        if isinstance(self._sealed_transit_cd, dict) and self._sealed_transit_cd:
            stale_transit = [k for k, v in self._sealed_transit_cd.items() if (ts - float(v or 0.0)) >= 60.0]
            for k in stale_transit:
                self._sealed_transit_cd.pop(k, None)
            counts['cooldowns'] += len(stale_transit)

        if isinstance(self._tech_cd, dict) and self._tech_cd:
            stale_tech = [k for k, v in self._tech_cd.items() if float(v or 0.0) <= (ts - 600.0)]
            for k in stale_tech:
                self._tech_cd.pop(k, None)
            counts['cooldowns'] += len(stale_tech)

        active_cids = {
            int(c['id'])
            for c in (clients or ())
            if isinstance(c, dict) and c.get('id') is not None
        }
        if isinstance(self._last_hud_sent, dict) and self._last_hud_sent:
            stale_hud = []
            for k, val in self._last_hud_sent.items():
                sent_at = float(val[1]) if isinstance(val, (tuple, list)) and len(val) >= 2 else 0.0
                if clients is not None:
                    if int(k) not in active_cids and (ts - sent_at) >= 60.0:
                        stale_hud.append(k)
                elif (ts - sent_at) >= 300.0:
                    stale_hud.append(k)
            for k in stale_hud:
                self._last_hud_sent.pop(k, None)
            counts['hud'] = len(stale_hud)

        if isinstance(self._negotiations, dict) and self._negotiations:
            stale_neg = []
            for skey, sess in self._negotiations.items():
                if not isinstance(sess, dict):
                    stale_neg.append(skey)
                    continue
                if sess.get('status') != 'open':
                    stale_neg.append(skey)
                    continue
                upd = float(sess.get('updated_at') or sess.get('opened_at') or 0.0)
                if upd <= 0.0 or (epoch_now - upd) > 900.0:
                    stale_neg.append(skey)
            for skey in stale_neg:
                self._negotiations.pop(skey, None)
            counts['negotiations'] = len(stale_neg)

        if hasattr(self, 'craft_mgr') and self.craft_mgr is not None and hasattr(self.craft_mgr, 'prune_stale_sessions'):
            counts['crafting_sessions'] = len(
                self.craft_mgr.prune_stale_sessions(now_ts=epoch_now, max_idle_sec=1800.0)
            )
        if hasattr(self.ai_router, 'prune_cooldowns'):
            counts['router_cooldowns'] = int(self.ai_router.prune_cooldowns(now=ts))
        return counts

    def consume_relay_messages(self) -> list:
        msgs = list(getattr(self, '_last_relay_messages', ()) or ())
        self._last_relay_messages = []
        return msgs

    def step(self):
        """Advance server tick: real-time zero-pause enforcement, chests, spawns, boss, chat, GTA bots."""
        with self._shutdown.tick():
            return self._step()

    def _step(self):
        try:
            poll = self._poll_tick()
        except Exception:
            admission.select(self, [], incomplete=True)
            raise
        return self._advance_tick(poll)

    def _poll_tick(self):
        """Read one host sample before any area starts provisioning."""
        dump = None
        net = None
        polled_chat = None
        polled_chat_events = None
        polled_events = None
        bundled_guest_actions = None
        self._last_relay_messages = []
        self._party_chat_ids = None

        if getattr(self, '_supports_step_bundle', None) is not False:
            want_actions = 1 if (hasattr(self, '_has_combat_entities') and self._has_combat_entities()) else 0
            try:
                sb = self._sandbox_op('step_bundle', 1000, want_actions)
            except RuntimeError as err:
                msg = str(err).lower()
                if getattr(self, '_supports_step_bundle', None) is None and (
                    'unknown' in msg or 'usage:' in msg or 'unsupported' in msg
                ):
                    self._supports_step_bundle = False
                else:
                    raise
            else:
                if (
                    isinstance(sb, dict)
                    and 'dump' in sb
                    and 'net' in sb
                    and 'chat' in sb
                    and 'events' in sb
                ):
                    self._supports_step_bundle = True
                    if sb.get("hudClientIds") is True:
                        self._hud_client_ids = True
                    self._supports_poll_events = True
                    dump = sb.get('dump') or {}
                    net = sb.get('net') or {}
                    polled_chat = sb.get('chat') or ()
                    if 'chat_events' in sb:
                        polled_chat_events = sb.get('chat_events') or ()
                    polled_events = sb.get('events') or ()
                    self._party_chat_ids = group_chat.capability(sb)
                    party_delivery.discover(self, sb)
                    ship_delivery.discover(self, sb)
                    alignment.discover(self, sb)
                    self._last_relay_messages = list(sb.get('messages') or ())
                    raw_ga = sb.get('guest_actions')
                    bundled_guest_actions = raw_ga if isinstance(raw_ga, dict) else {}
                elif getattr(self, '_supports_step_bundle', None) is None:
                    self._supports_step_bundle = False

        if dump is None or net is None:
            dump = self.host.state('dumpstate 1000')
            net = self.host.state('netstatus')
            if getattr(self, '_supports_poll_events', None) is not False:
                try:
                    pe = self._sandbox_op('poll_events')
                except RuntimeError as err:
                    msg = str(err).lower()
                    if getattr(self, '_supports_poll_events', None) is None and (
                        'unknown' in msg or 'usage:' in msg or 'unsupported' in msg
                    ):
                        self._supports_poll_events = False
                else:
                    if isinstance(pe, dict) and 'chat' in pe and 'events' in pe:
                        self._supports_poll_events = True
                        polled_chat = pe.get('chat') or ()
                        if 'chat_events' in pe:
                            polled_chat_events = pe.get('chat_events') or ()
                        polled_events = pe.get('events') or ()
                        self._party_chat_ids = group_chat.capability(pe)
                        party_delivery.discover(self, pe)
                        ship_delivery.discover(self, pe)
                        alignment.discover(self, pe)
                        self._last_relay_messages = list(pe.get('messages') or ())
                    elif getattr(self, '_supports_poll_events', None) is None:
                        self._supports_poll_events = False
        admission.checked_roster(net)
        return admission.Poll(net, dump, polled_chat, polled_chat_events, polled_events, bundled_guest_actions)

    def _schedule_tick_player_save(self, pname: str | None = None) -> None:
        if pname:
            self._dirty_players.add(pname)
        if getattr(self, '_in_tick', False):
            self._tick_save_pending = True
            return
        self._save_players()

    def _flush_tick_player_saves(self) -> None:
        pending = bool(getattr(self, '_tick_save_pending', False))
        self._tick_save_pending = False
        if pending and self._dirty_players:
            self._save_players()

    def _advance_tick(self, poll, collisions=None, *, incomplete=False):
        # Provisioning and combat consume the same detached host snapshot.
        # An alignment we just sent must not be undone by the older sample.
        self._alignment_poll = True
        store = getattr(self, 'cluster_store', None)
        pool_ctx = (
            store.pooled_connection()
            if (store is not None and hasattr(store, 'pooled_connection'))
            else nullcontext()
        )
        self._in_tick = True
        self._tick_save_pending = False
        try:
            with pool_ctx:
                return self._process_tick(poll, collisions, incomplete=incomplete)
        finally:
            self._in_tick = False
            self._tick_save_pending = False
            self._alignment_poll = False

    def _presync_tier5_boons_before_enable(self):
        if not hasattr(self.host, 'state'):
            return
        try:
            net = self.host.state('netstatus')
        except Exception:
            return
        if not isinstance(net, dict):
            return
        for row in net.get('clients') or ():
            name = admission.character(row)
            if name in self._active_guest_names and not admission.paused(self, name) and name in self.players:
                alignment.sync_tier5_boons(self, name, row, self.players[name], force=True, pre_enable=True)

    def _sync_alignment_boons_config(self):
        want = bool(getattr(self.config, 'alignment_boons', False))
        prev = getattr(self, '_synced_alignment_boons', None)
        if prev is None and not want:
            self._synced_alignment_boons = False
            return False
        if prev is want:
            return want
        if want:
            self._presync_tier5_boons_before_enable()
        try:
            res = self._sandbox_op('align_boons', 1 if want else 0)
        except RuntimeError as err:
            msg = str(err).lower()
            if 'unknown' in msg or 'usage:' in msg or 'unsupported' in msg:
                self._synced_alignment_boons = want
            return getattr(self, '_synced_alignment_boons', None)
        if not isinstance(res, dict) or res.get('ok', True):
            self._synced_alignment_boons = want
        return self._synced_alignment_boons

    def _sync_species_traits_config(self):
        want = bool(getattr(self.config, 'species_traits', False))
        prev = getattr(self, '_synced_species_traits', None)
        if prev is None and not want:
            self._synced_species_traits = False
            return False
        if prev is want:
            return want
        try:
            res = self._sandbox_op('species_traits', 1 if want else 0)
        except RuntimeError as err:
            msg = str(err).lower()
            if 'unknown' in msg or 'usage:' in msg or 'unsupported' in msg:
                self._synced_species_traits = want
            return getattr(self, '_synced_species_traits', None)
        if not isinstance(res, dict) or res.get('ok', True):
            self._synced_species_traits = want
        return self._synced_species_traits

    def _process_tick(self, poll, collisions, *, incomplete):
        now = time.monotonic()
        raw = poll.net
        clients = admission.select(self, raw.get('clients') or [], collisions, incomplete=incomplete)
        net = dict(raw, clients=alignment.observe_poll(self, clients))
        dump, bundled_guest_actions = poll.dump, poll.actions
        polled_chat, polled_chat_events, polled_events = poll.chat, poll.chat_events, poll.events
        if hasattr(self.ai_router, 'drain_completed'):
            self.ai_router.drain_completed(now=now)
        self._clear_story_blockers(dump)
        if self.zone.zone_id == 'liv_m99aa':
            self._cleanup_liv_m99aa_npcs(dump.get('nearby'))
        if dump.get('leader'):
            self.leader_id = int(dump['leader'])
        if dump.get('player') or self.leader_id:
            self.player_id = int(dump.get('player') or self.leader_id)

        clients_pre = net.get('clients') or []
        if hasattr(self.ai_router, 'heartbeat'):
            self.ai_router.heartbeat(clients_pre, now=now)
        last_container_scan = float(getattr(self, '_last_container_scan_at', 0.0) or 0.0)
        if clients_pre or last_container_scan <= 0.0 or ((now - last_container_scan) >= 2.0):
            stripped, seeded = strip_and_seed_containers(
                self.host, self.leader_id, dump.get('nearby'),
                container_timers=self.container_timers, rng=self.rng,
                chest_respawn_sec=self.config.chest_respawn_sec, now=now,
                loot_table=(K2_CHEST_LOOT_TABLE if (self.zone.game_id == 'k2' or self.config.galaxy_mode == 'k2') else CHEST_LOOT_TABLE),
            )
            self.containers_stripped += stripped
            self.containers_seeded += seeded
            self._last_container_scan_at = now

        self._sync_alignment_boons_config()
        self._sync_species_traits_config()
        self._provision_new_guests(clients_pre)
        has_blocked_gw = bool(
            getattr(self, '_stale_gateway_vault_sessions', None)
            or getattr(self, '_stale_gateway_vault_blocked', None)
        )
        if self._held_profiles or has_blocked_gw:
            net['clients'] = [
                c for c in clients_pre
                if not admission.held(self, admission.character(c))
                and not admission.service_blocked(self, admission.character(c))
            ]
            # Consume even rejected clicks so they cannot execute on release.
            # Keep rolling chat history intact. Dispatch matches only admitted rows.
            if polled_events is None:
                try:
                    polled_events = (self._sandbox_op('interact_poll') or {}).get('events')
                except RuntimeError:
                    polled_events = ()
            polled_events = list(admission.gameplay_events(polled_events, net['clients']))
        self._prune_expired_menus(now)
        by_id = {x.get('id'): x for x in (dump.get('nearby') or []) if isinstance(x, dict) and x.get('id')}
        self._update_combat_and_spawns(net, dump, now, guest_actions=bundled_guest_actions)
        self._process_chat_and_clicks(net, by_id=by_id, chat_lines=polled_chat, chat_events=polled_chat_events)
        clients = net.get('clients') or []
        self._poll_interactions(clients, by_id, now, polled_events=polled_events)
        if self._held_profiles or has_blocked_gw:
            clients = [
                c for c in clients
                if not admission.held(self, admission.character(c))
                and not admission.service_blocked(self, admission.character(c))
            ]
        if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
            self.merc_mgr.step(self, clients, by_id, now)
        if hasattr(self, 'event_mgr') and self.event_mgr is not None:
            self.event_mgr.step(self, clients, by_id, now)
        if getattr(self, 'krayt_mgr', None) is not None:
            self.krayt_mgr.step(self, clients, by_id, now)
        if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
            self.holodeck_mgr.step(self, clients, by_id, now, polled_events=polled_events)
        if hasattr(self, '_step_ship_deck_phases'):
            self._step_ship_deck_phases(clients, by_id, now)
        if getattr(self, 'society_sim', None) is not None:
            try:
                self.society_sim.step(self, by_id, clients, now)
            except Exception as err:
                if hasattr(self, '_log_admin'):
                    self._log_admin(f'[SOCIETY-SIM] Step error ignored: {err}')
        if getattr(self, 'hub_memory_sim', None) is not None:
            try:
                self.hub_memory_sim.maybe_save(now, daemon=self)
            except Exception as err:
                if hasattr(self, '_log_admin'):
                    self._log_admin(f'[SOCIETY-SIM] Hub save error ignored: {err}')
        if getattr(self, 'caravan_sim', None) is not None:
            if getattr(self, '_owns_caravan_sim', False):
                try:
                    self.caravan_sim.step(
                        now,
                        conquest_mgr=getattr(self, 'conquest_mgr', None),
                        active_players=len(clients),
                    )
                except Exception as err:
                    if hasattr(self, '_log_admin'):
                        self._log_admin(f'[SOCIETY-SIM] Caravans step error ignored: {err}')
            if hasattr(self, '_tick_caravan_shortage_news'):
                try:
                    self._tick_caravan_shortage_news(now)
                except Exception as err:
                    if hasattr(self, '_log_admin'):
                        self._log_admin(f'[SOCIETY-SIM] Caravans news error ignored: {err}')
            if getattr(self, '_owns_caravan_sim', False):
                try:
                    self.caravan_sim.maybe_save(now)
                except Exception as err:
                    if hasattr(self, '_log_admin'):
                        self._log_admin(f'[SOCIETY-SIM] Caravans save error ignored: {err}')
        active_guests = self._active_guest_rows(clients)
        self._step_short_rest_attunement(active_guests)
        self._publish_mmo_hud(active_guests, by_id, now, roster=raw.get("clients") or [])
        if (now - self._last_vendor_tick) >= 15.0:
            self._last_vendor_tick = now
            vendors_mod.step_vendors(self, now)
        if (now - self._last_harvester_tick) >= 15.0:
            self._last_harvester_tick = now
            if hasattr(self, 'craft_mgr') and self.craft_mgr is not None:
                for h_msg in self.craft_mgr.step_harvesters(self):
                    self._say(h_msg)
        if (now - getattr(self, '_last_fleet_payroll_tick', 0.0)) >= 30.0:
            self._last_fleet_payroll_tick = now
            for c_ent in active_guests:
                pn_c = ((c_ent.get('guest') or {}).get('name') or c_ent.get('name') or '').strip()
                if pn_c and not admission.service_blocked(self, pn_c):
                    for p_msg in fleet_mod.process_crew_payroll(self, pn_c, guest=c_ent['guest']):
                        self._say_to_player(pn_c, c_ent, p_msg)
        if (now - self._last_conquest_upkeep_at) >= 15.0:
            self._last_conquest_upkeep_at = now
            for ev in self.conquest_mgr.tick_upkeep():
                prev_n = conquest_mod.faction_short_name(ev.get('previous_owner') or '')
                self._say(f"[CONQUEST UPKEEP] {prev_n} overextension collapsed at {ev.get('label') or ev.get('zone_id')}!")
                if ev.get('zone_id') == self.zone.zone_id:
                    conquest_mod.sync_zone_conquest_garrison(self, force_respawn=True)
            if conquest_mod.is_contestable_zone(self.zone.zone_id, self.config.galaxy_mode)[0]:
                t_now = self.conquest_mgr.get_territory(self.zone.zone_id) or {}
                if str(t_now.get('owner') or '') != str((getattr(self, 'zone_garrison', None) or {}).get('owner') or ''):
                    conquest_mod.sync_zone_conquest_garrison(self)
        self._flush_tick_player_saves()
        if clients_pre and (now - self._last_vault_sync) >= 5.0:
            skip_vault = (
                self._skip_vault_sync_names()
                if hasattr(self, '_skip_vault_sync_names')
                else set()
            )
            has_outbound = getattr(self, '_has_outbound_transit', None)
            if callable(has_outbound):
                for c in clients_pre:
                    if has_outbound(c):
                        cname = (c.get('guest') or {}).get('name') or c.get('name')
                        if cname:
                            skip_vault.add(cname)
            if skip_vault:
                self.sync_vault_snapshots(clients=clients_pre, skip_names=skip_vault)
            else:
                self.sync_vault_snapshots(clients=clients_pre)

        if self.anchors and now - self.last_bot_move >= 4.0:
            self.last_bot_move = now
            for bot in self.roaming_bots.values():
                if now >= bot['next_move_at']:
                    pt = self.rng.choice(self.anchors)
                    try:
                        self.host.cmd(f"moveto {pt[0]:.2f} {pt[1]:.2f} run=0 @{bot['tag']}")
                    except RuntimeError:
                        pass
                    bot['next_move_at'] = now + self.rng.uniform(4.0, 9.0)

        if (now - self._last_runtime_prune_at) >= 30.0:
            self._last_runtime_prune_at = now
            self._prune_runtime_state(now, clients=clients_pre)

        if now - self.last_status_write >= 2.0:
            self.last_status_write = now
            if self.transfer_callback is None:
                try:
                    self.write_status(net=raw)
                except PUBLICATION_ERRORS:
                    warning = '[SERVER] Status refresh delayed. Retrying on the next interval.'
                    if not self.events or self.events[-1] != warning:
                        self.events.append(warning)
        self._last_step_snapshot = (raw, dump)
        return (raw, dump)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.shutdown()
        return False

    def shutdown(self):
        return self._shutdown.finish(lambda: [(self.zone.zone_id, self)], self._shutdown_managers)

    def _shutdown_managers(self):
        if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
            try:
                self.merc_mgr.despawn_all(self)
            except Exception:
                pass
        if hasattr(self, 'event_mgr') and self.event_mgr is not None:
            try:
                self.event_mgr.cleanup(self)
            except Exception:
                pass
        if getattr(self, 'krayt_mgr', None) is not None:
            try:
                self.krayt_mgr.cleanup(self)
            except Exception:
                pass
        if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
            try:
                self.holodeck_mgr.cleanup(self)
            except Exception:
                pass
        if hasattr(self, '_reap_all_ship_deck_phases'):
            try:
                self._reap_all_ship_deck_phases()
            except Exception:
                pass
        for _sim_attr in ('society_sim', 'hub_memory_sim'):
            _sim = getattr(self, _sim_attr, None)
            if _sim is not None:
                try:
                    _sim.close()
                except Exception:
                    pass
                setattr(self, _sim_attr, None)
        if getattr(self, '_owns_caravan_sim', False):
            _csim = getattr(self, 'caravan_sim', None)
            if _csim is not None:
                try:
                    _csim.close()
                except Exception:
                    pass
                self.caravan_sim = None
            self._owns_caravan_sim = False
        if hasattr(self.ai_router, 'shutdown'):
            self.ai_router.shutdown(wait=False)
        if getattr(self, '_owns_cluster_store', False) and getattr(self, 'cluster_store', None) is not None:
            self.cluster_store.close()

    def _handle_destiny_spend_event(
        self,
        pname: str,
        guest_entry: dict | None,
        mode: str,
        *,
        target_alive: bool = True,
        ally_distance_m: float = 0.0,
        now: float | None = None,
    ) -> dict:
        if admission.service_blocked(self, pname):
            return {'ok': False, 'reason': 'transit_blocked', 'message': 'Hyperspace transit in progress.'}
        prec = self._ensure_player(pname, mark_dirty=True)
        force_class_ids = {
            int(s['class_id'])
            for s in (*sandbox_mod.ADVANCED_CLASS_SPECS.values(), *sandbox_mod.PRESTIGE_CLASS_SPECS.values())
            if s.get('force')
        }
        g_info = (guest_entry or {}).get('guest') or {}
        g_cids = {int(g_info.get('class_id') or -1)} | {
            int(c.get('class') or -1) for c in (g_info.get('classes') or ()) if isinstance(c, dict)
        }
        is_force = bool(
            prec.get('awakened')
            or story_mod.class_group_of(prec) == 'force'
            or bool(g_cids & force_class_ids)
            or bool(g_info.get('forceUser'))
            or int(g_info.get('maxFp') or 0) > 0
        )
        res = destiny_mod.spend(
            prec,
            mode,
            now=now,
            target_alive=target_alive,
            ally_distance_m=ally_distance_m,
            is_force_user=is_force,
        )
        if res.get('ok'):
            self._dirty_players.add(pname)
            self._save_players(names=[pname])
        if res.get('message'):
            if guest_entry is not None:
                self._say_to_player(pname, guest_entry, f"[DESTINY] {pname}: {res['message']}")
            else:
                self._say(f"[DESTINY] {pname}: {res['message']}")
        return res

    def _step_short_rest_attunement(self, active_guests):
        """Complete queued GEAR-3 short-rest keying when a guest finishes a short rest."""
        tracker = getattr(self, '_guest_short_rests', None)
        if tracker is None:
            tracker = {}
            self._guest_short_rests = tracker
        active_pkeys: set[str] = set()
        cmgr = getattr(self, 'craft_mgr', None)
        attune_on = bool(cmgr is not None and craft_mod.gear_attune_enabled(self))
        for c_ent in active_guests:
            g = c_ent.get('guest') or {}
            pn_c = (g.get('name') or c_ent.get('name') or '').strip()
            if not pn_c:
                continue
            pkey = pn_c.lower()
            active_pkeys.add(pkey)
            raw_sr = g.get('shortRests')
            if raw_sr is None:
                continue
            try:
                gid = int(g.get('id') or 0)
                cur_sr = int(raw_sr)
            except (TypeError, ValueError, OverflowError):
                continue
            prev = tracker.get(pkey)
            tracker[pkey] = (gid, cur_sr)
            if (
                prev is not None
                and prev[0] == gid
                and cur_sr > prev[1]
                and attune_on
                and not admission.service_blocked(self, pn_c)
            ):
                _, kmsg = cmgr.complete_short_rest_attunement(self, c_ent, pn_c)
                if kmsg:
                    self._say_to_player(pn_c, c_ent, kmsg)
        for stale_key in [k for k in tracker if k not in active_pkeys]:
            del tracker[stale_key]

    def _active_guest_rows(self, clients):
        """Keep connection-only and departing rows out of character services."""
        active = {}
        now = time.monotonic()
        for client in clients:
            guest = client.get('guest') or {}
            name = guest.get('name') or client.get('name')
            if name not in self._active_guest_names or admission.recently_evicted(self, name, now=now):
                continue
            try:
                cid = int(client.get('id'))
                gid = int(guest.get('id') or 0)
            except (TypeError, ValueError, OverflowError):
                continue
            if gid <= 0:
                continue
            # Payroll uses a stripped name. Do not let roster order select the
            # owner of a shared name, even if the last row won the CID cache.
            key = name.strip()
            if key in active or self._active_client_cids.get(name) != cid:
                active[key] = None
            else:
                active[key] = client
        return [client for client in active.values() if client is not None]

    def write_status(self, *, net=None):
        clients = (net or {}).get('clients') or []
        summary = dict(
            server_name=self.config.server_name,
            port=self.config.port,
            zone=self.zone.zone_id,
            zone_label=self.zone.label,
            players=[
                standalone_row(c, self.players, self.cluster_store, self.config.galaxy_mode, self._party_of)
                for c in clients
            ],
            parties=[dict(id=p['id'], leader=p['leader'], members=list(p['members'])) for p in self.parties.values()],
            camps_alive=sum(len(c['mobs']) for c in self.camps),
            patrols_alive=sum(1 for p in self.patrols if p.get('mob_id') is not None),
            containers_stripped=self.containers_stripped,
            containers_seeded=self.containers_seeded,
            boss=(
                dict(
                    name=self.boss['name'],
                    phase=self._boss_human_phase()[0],
                    total_phases=self._boss_human_phase()[1],
                    alive=self.boss['id'] is not None,
                    ward_active=bool(self.boss.get('ward_active')),
                )
                if self.boss else None
            ),
            boss_kills=self.boss_kills,
            relic_rift=(
                dict(
                    active=bool(self.relic_rift.get('active')),
                    carrier=self.relic_rift.get('carrier'),
                    guards=len(self.relic_rift.get('guards') or {}),
                )
                if self.relic_rift else None
            ),
            rifts_captured=self.rifts_captured,
            force_combos_triggered=self.force_combos_triggered,
            wards_shattered=self.wards_shattered,
            mercs_active=len(self.merc_mgr.active_mercs) if hasattr(self, 'merc_mgr') and self.merc_mgr is not None else 0,
            active_event=(
                dict(
                    event_id=self.event_mgr.active_event.get('event_id'),
                    name=self.event_mgr.active_event.get('name'),
                    stage=self.event_mgr.active_event.get('stage'),
                )
                if hasattr(self, 'event_mgr') and self.event_mgr is not None and self.event_mgr.active_event
                else None
            ),
            events=self.events[-8:],
            updated_at=time.time(),
        )
        recovery_warning = held_recovery.warning(self.cluster_store.state_dir)
        if recovery_warning:
            summary['storage_warning'] = recovery_warning
        write_snapshot(self.server_dir, summary)
        return summary
