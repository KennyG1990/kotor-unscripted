"""KotOR Wilderness Creature Ecology adapter (`SIM-1`).

Strict Lane Boundary:
- Society Sim ONLY sees generic actor IDs, generic needs (`satiety`, `hydration`,
  `rest`), generic resources (`browse`, `water`), generic activities (`forage`,
  `drink`, `den_rest`), and abstract `site_id` names (`site_den_0`, ...).
- ZERO KotOR/Star Wars zone IDs, species names, coordinates, d20 stats, or
  `cluster.db` economy state ever cross into Society Sim manifests or RPCs.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import threading
import time

from .client import (
    SocietySimClient,
    SocietySimError,
    quarantine_corrupt_checkpoint,
    read_pair_marker,
    resolve_cli_dll,
    write_pair_marker,
)

PILOT_WILDERNESS_ZONES: frozenset[str] = frozenset({'danm14aa', 'tat_m18aa'})
GENERIC_SITES: tuple[str, ...] = ('site_den_0', 'site_forage_0', 'site_water_0', 'site_roam_0')
_RECOVERABLE_ERRORS = (SocietySimError, OSError, KeyError, ValueError, TypeError)
_WILDERNESS_HUMANOID_MARKERS: tuple[str, ...] = (
    'mandalor', 'gammorean', 'sith', 'jedi', 'droid', 'gang',
    'troop', 'guard', 'slaver', 'enforcer', 'commander', 'acolyte',
)


def _safe_state_key(daemon, zone_id: str) -> str:
    raw = str(getattr(daemon, 'shard_key', '') or zone_id or 'default').strip().lower()
    cleaned = ''.join(ch if (ch.isalnum() or ch in ('_', '-')) else '_' for ch in raw).strip('_')
    return cleaned or (zone_id or 'default')


def _is_lock_contention_error(err: BaseException) -> bool:
    low = str(err or '').lower()
    return any(tok in low for tok in (
        '.lock',
        'being used by another process',
        'sharing violation',
        'lock held',
        'checkpoint slot',
    ))


def _checkpoint_lock_held(checkpoint_path: Path) -> bool:
    """Return True if `.sim.lock` is actively held by another running sidecar."""
    lock_path = checkpoint_path.with_name(f'{checkpoint_path.name}.lock')
    if not lock_path.is_file():
        return False
    if os.name == 'nt':
        try:
            with open(lock_path, 'r+b'):
                return False
        except OSError:
            return True
    return False


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return int(default)


def _safe_float(value, default: float = 0.0) -> float:
    try:
        out = float(value)
        return out if math.isfinite(out) else float(default)
    except (TypeError, ValueError, OverflowError):
        return float(default)


def build_wilderness_manifest(*, world: str = 'wilderness') -> dict:
    """Build a strictly domain-agnostic Society Sim `br2` manifest with runtime longevity enabled."""
    return {
        'version': 1,
        'world': world,
        'provides': ['actorIds', 'opportunities', 'actionOutcomes'],
        'enable': ['identity', 'behavior'],
        'checkpointEncoding': 'br2',
        'compaction': {
            'retainObservations': 16,
            'retainTransfers': 16,
            'retainUses': 16,
            'retainNeedDeltas': 32,
            'retainSettledHazards': 32,
            'retainSettledOrders': 64,
        },
        'requiresCapabilities': {
            'autonomy': 2,
            'handoff': 1,
            'sustainedActivity': 1,
            'needReconciliation': 1,
            'runtimeLongevity': 1,
            'locklessCheckpointExport': 1,
        },
    }


def _xy(pos) -> tuple[float, float] | None:
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        try:
            x, y = float(pos[0]), float(pos[1])
        except (TypeError, ValueError):
            return None
        if math.isfinite(x) and math.isfinite(y):
            return x, y
    return None


class WildernessSiteMap:
    """Maps KotOR zone anchor points strictly inside the game lane onto generic Society Sim site IDs."""

    def __init__(self, site_coords: dict[str, tuple[float, float, float]]) -> None:
        self.coords: dict[str, tuple[float, float, float]] = {
            sid: (float(pt[0]), float(pt[1]), float(pt[2]))
            for sid, pt in site_coords.items()
        }

    @classmethod
    def from_daemon(cls, daemon) -> WildernessSiteMap:
        anchors: list[tuple[float, float, float]] = []
        for pt in getattr(daemon, 'outer_anchors', ()) or ():
            if isinstance(pt, (list, tuple)) and len(pt) >= 3:
                anchors.append((float(pt[0]), float(pt[1]), float(pt[2])))
        for camp in getattr(daemon, 'camps', ()) or ():
            pt = camp.get('anchor')
            if isinstance(pt, (list, tuple)) and len(pt) >= 3:
                cand = (float(pt[0]), float(pt[1]), float(pt[2]))
                if cand not in anchors:
                    anchors.append(cand)
        if not anchors:
            lpos = getattr(daemon, '_vanilla_entry_pos', None) or (0.0, 0.0, 0.0)
            bx, by, bz = float(lpos[0]), float(lpos[1]), float(lpos[2])
            anchors = [
                (bx + 26.0, by + 10.0, bz),
                (bx - 24.0, by + 16.0, bz),
                (bx + 18.0, by - 22.0, bz),
                (bx - 26.0, by - 18.0, bz),
            ]
        coords: dict[str, tuple[float, float, float]] = {}
        safe_fn = getattr(daemon, '_safe_point', None)
        for idx, sid in enumerate(GENERIC_SITES):
            raw = anchors[idx % len(anchors)]
            if idx >= len(anchors):
                ang = (idx * 1.7)
                raw = (raw[0] + 6.0 * math.cos(ang), raw[1] + 6.0 * math.sin(ang), raw[2])
            if callable(safe_fn):
                try:
                    raw = safe_fn(raw, clearance=0.75)
                except Exception:
                    pass
            coords[sid] = (float(raw[0]), float(raw[1]), float(raw[2]))
        return cls(coords)

    def site_pos(self, site_id: str) -> tuple[float, float, float]:
        if site_id in self.coords:
            return self.coords[site_id]
        return next(iter(self.coords.values()))

    def nearest_site(self, pos) -> str:
        p = _xy(pos)
        if p is None:
            return 'site_roam_0'
        best_sid = 'site_roam_0'
        best_d = float('inf')
        for sid, spt in self.coords.items():
            d = math.hypot(spt[0] - p[0], spt[1] - p[1])
            if d < best_d:
                best_d = d
                best_sid = sid
        return best_sid


class WildernessEcologyAdapter:
    """Drives non-combat KotOR wilderness creatures via Society Sim Autonomy v2 + `mixed` handoff."""

    def __init__(
        self,
        daemon,
        *,
        cli_dll: Path | str | None = None,
        site_map: WildernessSiteMap | None = None,
        dotnet: str = 'dotnet',
        timeout_sec: float = 4.0,
    ) -> None:
        self.zone_id = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
        self.site_map = site_map or WildernessSiteMap.from_daemon(daemon)
        self.dotnet = str(dotnet or 'dotnet')
        self.timeout_sec = max(0.5, float(timeout_sec))
        self.tick_sec = max(0.5, float(getattr(getattr(daemon, 'config', None), 'society_sim_tick_sec', 2.0) or 2.0))
        self._lock = threading.RLock()

        state_root = Path(getattr(daemon, 'server_dir', Path('.')) or Path('.'))
        state_key = _safe_state_key(daemon, self.zone_id)
        self.state_dir = state_root / 'society_sim' / state_key
        self.manifest_path = self.state_dir / 'manifest.json'
        self.checkpoint_path = self.state_dir / 'world.sim'
        self.marker_path = self.state_dir / 'pair.json'

        self.degraded = False
        self.degraded_reason = ''
        self.client: SocietySimClient | None = None
        self.session_id = ''
        self.tick = 0
        self.batch = 0

        self._mob_to_actor: dict[int, str] = {}
        self._actor_to_mob: dict[str, int] = {}
        self._actor_kinds: dict[str, str] = {}
        self._host_owned_actors: set[str] = set()
        self._rest_rev: dict[str, int] = {}
        self._active_sustained: dict[str, dict] = {}
        self._last_place: dict[str, str] = {}
        self._last_move_at: dict[int, float] = {}
        self._target_revs: dict[str, int] = {'tgt_browse_0': 0, 'tgt_browse_1': 0, 'tgt_water_0': 0}
        self._target_reconcile_revs: dict[str, int] = {}
        self._active_hazards: dict[str, dict] = {}
        self._hazard_revs: dict[str, int] = {}
        self._ev_seq = 0
        self._last_now: float | None = None
        self._last_step_at: float | None = None
        self._last_save_at = 0.0

        # Telemetry (free of machine paths)
        self.ticks_advanced = 0
        self.moves_issued = 0
        self.handoffs_to_host = 0
        self.handoffs_to_sim = 0
        self.hazards_raised = 0
        self.hazards_cleared = 0
        self.saves_completed = 0
        self.states_seen: set[str] = set()
        self.tick_latencies_ms: list[float] = []
        self.quarantined_files: list[str] = []

        self._boot(daemon, cli_dll=cli_dll)

    def _next_event_id(self, prefix: str) -> str:
        self._ev_seq += 1
        return f'{prefix}-{self.tick}-{self._ev_seq}'

    def _degrade(self, daemon, reason: str) -> None:
        if not self.degraded:
            self.degraded = True
            self.degraded_reason = str(reason)
            if daemon is not None and hasattr(daemon, '_log_admin'):
                daemon._log_admin(f'[SOCIETY-SIM] Disabled sidecar fallback -> vanilla patrols ({reason}).')
        self.close()

    def _boot(self, daemon, *, cli_dll: Path | str | None = None) -> None:
        try:
            cfg_bin = str(getattr(getattr(daemon, 'config', None), 'society_sim_binary', '') or '')
            dll = Path(cli_dll) if cli_dll is not None else resolve_cli_dll(cfg_bin)
            if dll is None or not dll.is_file():
                self._degrade(daemon, 'SocietySim.Cli.dll unavailable')
                return

            if _checkpoint_lock_held(self.checkpoint_path):
                self._degrade(daemon, 'checkpoint slot .lock held by another active shard')
                return

            self.state_dir.mkdir(parents=True, exist_ok=True)
            self.manifest_path.write_text(
                json.dumps(build_wilderness_manifest(), indent=2, allow_nan=False) + '\n',
                encoding='utf-8',
            )

            marker = read_pair_marker(self.marker_path)
            has_checkpoint = self.checkpoint_path.is_file()
            expected_sha = marker.get('payloadSha256') if (marker and has_checkpoint) else None
            if (has_checkpoint and expected_sha is None) or (expected_sha is None and self.marker_path.is_file()):
                self.quarantined_files.extend(quarantine_corrupt_checkpoint(self.checkpoint_path, self.marker_path))
                marker = None

            try:
                self.client = SocietySimClient(
                    dll,
                    manifest_path=self.manifest_path,
                    checkpoint_path=self.checkpoint_path,
                    expected_sha256=expected_sha,
                    dotnet=self.dotnet,
                    default_timeout_sec=self.timeout_sec,
                )
            except SocietySimError as err:
                if _is_lock_contention_error(err):
                    self._degrade(daemon, str(err))
                    return
                if expected_sha is not None or self.checkpoint_path.is_file() or self.marker_path.is_file():
                    self.quarantined_files.extend(quarantine_corrupt_checkpoint(self.checkpoint_path, self.marker_path))
                    marker = None
                    expected_sha = None
                    try:
                        self.client = SocietySimClient(
                            dll,
                            manifest_path=self.manifest_path,
                            checkpoint_path=self.checkpoint_path,
                            expected_sha256=None,
                            dotnet=self.dotnet,
                            default_timeout_sec=self.timeout_sec,
                        )
                    except SocietySimError as retry_err:
                        self._degrade(daemon, str(retry_err))
                        return
                else:
                    self._degrade(daemon, str(err))
                    return

            self._initialize_world_definitions()
            if expected_sha is not None and marker and isinstance(marker.get('host'), dict):
                self._restore_runtime_counters(marker['host'])
            self._reconcile_restored_hazards()
            self._replenish_targets_if_low(force=True)
        except Exception as err:
            self._degrade(daemon, f'init failed: {err}')

    def _restore_runtime_counters(self, host_meta: dict) -> None:
        self._ev_seq = max(self._ev_seq, _safe_int(host_meta.get('evSeq'), 0))
        raw_trevs = host_meta.get('targetRevs')
        if isinstance(raw_trevs, dict):
            for k, v in raw_trevs.items():
                self._target_revs[str(k)] = max(self._target_revs.get(str(k), 0), _safe_int(v, 0))
        raw_rcrevs = host_meta.get('targetReconcileRevs')
        if isinstance(raw_rcrevs, dict):
            for k, v in raw_rcrevs.items():
                self._target_reconcile_revs[str(k)] = max(self._target_reconcile_revs.get(str(k), 0), _safe_int(v, 0))
        raw_hrevs = host_meta.get('hazardRevs')
        if isinstance(raw_hrevs, dict):
            for k, v in raw_hrevs.items():
                self._hazard_revs[str(k)] = max(self._hazard_revs.get(str(k), 0), _safe_int(v, 0))
        raw_rrevs = host_meta.get('restRevs')
        if isinstance(raw_rrevs, dict):
            for k, v in raw_rrevs.items():
                self._rest_rev[str(k)] = max(self._rest_rev.get(str(k), 0), _safe_int(v, 0))
        raw_ahaz = host_meta.get('activeHazards')
        if isinstance(raw_ahaz, dict):
            for cid, meta in raw_ahaz.items():
                if not isinstance(meta, dict):
                    continue
                rem = max(0.0, min(30.0, _safe_float(meta.get('remainingSec'), 30.0)))
                sid = str(meta.get('siteId') or 'site_roam_0')
                self._active_hazards[str(cid)] = {'siteId': sid, 'remainingSec': rem}

    def _reconcile_restored_hazards(self) -> None:
        cli = self.client
        if cli is None:
            return
        st = cli.call('hazardStatus')
        for h in st.get('hazards') or ():
            if not isinstance(h, dict) or not h.get('active'):
                continue
            cid = str(h.get('conditionId') or '')
            if not cid.startswith('hz_'):
                continue
            rev = _safe_int(h.get('revision'), 1)
            self._hazard_revs[cid] = max(self._hazard_revs.get(cid, 0), rev)
            if cid not in self._active_hazards:
                sids = h.get('siteIds') or ()
                sid = str(sids[0]) if sids else cid[3:] or 'site_roam_0'
                self._active_hazards[cid] = {'siteId': sid, 'remainingSec': 30.0}

    def _initialize_world_definitions(self) -> None:
        cli = self.client
        assert cli is not None
        cli.call('defineNeed', needId='satiety', capacity=100, decay=1, weight=2)
        cli.call('defineNeed', needId='hydration', capacity=100, decay=1, weight=2)
        cli.call('defineNeed', needId='rest', capacity=100, decay=1, weight=1)
        cli.call('defineResource', resourceId='browse', capacity=20)
        cli.call('defineResource', resourceId='water', capacity=20)
        cli.call(
            'defineAction',
            actionId='forage',
            version=1,
            resourceId='browse',
            units=1,
            duration=2,
            effects=[{'needId': 'satiety', 'delta': 45}, {'needId': 'rest', 'delta': -10}],
            retryDelay=2,
            family='sustenance',
        )
        cli.call(
            'defineAction',
            actionId='drink',
            version=1,
            resourceId='water',
            units=1,
            duration=2,
            effects=[{'needId': 'hydration', 'delta': 45}, {'needId': 'rest', 'delta': -5}],
            retryDelay=2,
            family='hydration',
        )
        # Raise Retention above default 100 to mitigate the upstream Society Sim
        # sighting-expiration exploration starvation loop during live runtime;
        # `validator.py` retains the default Retention=100 to expose the defect.
        cli.call(
            'setupAutonomy',
            execution='mixed',
            retention=1000,
            sites=[
                {'siteId': 'site_den_0', 'neighbors': ['site_forage_0', 'site_roam_0'], 'targets': [], 'sheltered': True},
                {'siteId': 'site_forage_0', 'neighbors': ['site_den_0', 'site_water_0', 'site_roam_0'], 'targets': ['tgt_browse_0']},
                {'siteId': 'site_water_0', 'neighbors': ['site_forage_0', 'site_roam_0'], 'targets': ['tgt_water_0']},
                {'siteId': 'site_roam_0', 'neighbors': ['site_den_0', 'site_forage_0', 'site_water_0'], 'targets': ['tgt_browse_1']},
            ],
        )
        cli.call(
            'defineSustainedActivity',
            activityId='den_rest',
            version=1,
            siteId='site_den_0',
            intervalTicks=1,
            minDuration=2,
            maxDuration=5,
            effectsPerInterval=[{'needId': 'rest', 'delta': 22}],
            checkInterval=1,
            stopThreshold=85,
            safeInterruptInterval=1,
            importance=45,
            safeToInterruptBeforeMin=True,
            family='recovery',
        )
        ex = cli.call('executionStatus')
        self.session_id = str(ex['sessionId'])
        self.tick = int(ex['tick'])
        self.batch = int(ex['batch'])
        self._last_save_at = time.monotonic()

    def _replenish_targets_if_low(self, *, force: bool = False) -> None:
        cli = self.client
        assert cli is not None
        specs = (
            ('tgt_browse_0', 'browse', 10),
            ('tgt_browse_1', 'browse', 8),
            ('tgt_water_0', 'water', 10),
        )
        for tid, rid, target_units in specs:
            existing_units: int | None = None
            try:
                st = cli.call('behaviorStatus', targetId=tid)
                existing_units = int(((st.get('stock') or {}).get('units')) or 0)
            except SocietySimError:
                existing_units = None

            if existing_units is None:
                rev = self._target_revs.get(tid, 0) + 1
                cli.call('supplyTarget', targetId=tid, resourceId=rid, revision=rev, units=target_units)
                self._target_revs[tid] = rev
                continue

            if force or existing_units > 3:
                continue

            rrev = self._target_reconcile_revs.get(tid, 0) + 1
            cli.call(
                'reconcileTarget',
                world='wilderness',
                targetId=tid,
                units=target_units,
                revision=rrev,
                tick=self.tick,
                source='ecology_regen',
                reason='regrowth',
            )
            self._target_reconcile_revs[tid] = rrev

    def _collect_live_wilderness_mobs(self, daemon) -> list[tuple[int, str, str]]:
        """Enumerate non-humanoid creature `(mob_id, actor_id, generic_kind)` tuples from camps and patrols."""
        out: list[tuple[int, str, str]] = []
        for c_idx, camp in enumerate(getattr(daemon, 'camps', ()) or ()):
            for mid_raw, minfo in sorted((camp.get('mobs') or {}).items()):
                mid = int(mid_raw)
                tpl = str(minfo.get('tpl') or '').lower()
                cname = str(camp.get('name') or '').lower()
                if any(tok in tpl or tok in cname for tok in _WILDERNESS_HUMANOID_MARKERS):
                    continue
                slot_idx = minfo.get('slot_idx', f'm{mid}')
                aid = f'fauna_{c_idx}_{slot_idx}'
                out.append((mid, aid, 'grazer' if (c_idx % 2 == 0) else 'stalker'))
        for p_idx, pat in enumerate(getattr(daemon, 'patrols', ()) or ()):
            mid_raw = pat.get('mob_id')
            tpl = str(pat.get('tpl') or '').lower()
            pname = str(pat.get('name') or '').lower()
            if any(tok in tpl or tok in pname for tok in _WILDERNESS_HUMANOID_MARKERS):
                continue
            if mid_raw:
                out.append((int(mid_raw), f'roamer_{p_idx}', 'brood'))
        return out

    def _ensure_actor_enrolled(self, aid: str, kind: str, *, idx: int) -> None:
        cli = self.client
        assert cli is not None
        if aid in self._actor_kinds:
            return
        try:
            existing = cli.call('autonomyStatus', actorId=aid)
            act = existing.get('actor') if isinstance(existing, dict) else None
            if isinstance(act, dict):
                self._actor_kinds[aid] = kind
                self._last_place[aid] = str(act.get('place') or GENERIC_SITES[idx % len(GENERIC_SITES)])
                ex = cli.call('executionStatus', actorId=aid)
                if ex.get('executor') == 'host':
                    self._host_owned_actors.add(aid)
                return
        except SocietySimError:
            pass
        cli.call('bindActor', actorId=aid, hostKey=aid, kind=kind)
        mode = idx % 3
        init_sat = 20 if mode == 0 else (55 if mode == 1 else 70)
        init_hyd = 55 if mode == 0 else (20 if mode == 1 else 75)
        init_rst = 75 if mode == 0 else (70 if mode == 1 else 20)
        cli.call('addNeed', actorId=aid, needId='satiety', level=init_sat)
        cli.call('addNeed', actorId=aid, needId='hydration', level=init_hyd)
        cli.call('addNeed', actorId=aid, needId='rest', level=init_rst)
        home = GENERIC_SITES[idx % len(GENERIC_SITES)]
        cli.call('enrollActor', actorId=aid, home=home, threshold=75, importance=(idx % 5) * 10)
        self._actor_kinds[aid] = kind
        self._last_place[aid] = home

    def _sync_mob_roster(self, daemon, by_id: dict) -> None:
        active_mobs: dict[int, tuple[str, str]] = {}
        for idx, (mid, aid, kind) in enumerate(self._collect_live_wilderness_mobs(daemon)):
            obj = by_id.get(mid)
            if obj is not None and obj.get('dead'):
                continue
            self._ensure_actor_enrolled(aid, kind, idx=idx)
            active_mobs[mid] = (aid, kind)
        self._mob_to_actor = {mid: aid for mid, (aid, _kind) in active_mobs.items()}
        self._actor_to_mob = {aid: mid for mid, aid in self._mob_to_actor.items()}
        self._last_move_at = {mid: ts for mid, ts in self._last_move_at.items() if mid in active_mobs}

    def owns_mob(self, mob_id: int) -> bool:
        """Return True iff Society Sim is healthy and currently drives this non-combat mob."""
        with self._lock:
            if self.degraded or self.client is None:
                return False
            aid = self._mob_to_actor.get(int(mob_id))
            if not aid:
                return False
            return aid not in self._host_owned_actors

    def _release_sustained_if_active(self, aid: str, *, reason: str) -> None:
        cli = self.client
        assert cli is not None
        occ = self._active_sustained.get(aid)
        if not occ:
            st = cli.call('sustainedActivityStatus', actorId=aid)
            active_list = st.get('active') or ()
            if not active_list:
                return
            first = active_list[0]
            occ = {
                'occurrenceId': first['occurrenceId'],
                'activityId': first['activityId'],
                'enteredAt': int(first['startedAt'] if first.get('startedAt') is not None else self.tick),
                'state': str(first.get('state') or 'entering'),
            }
            self._active_sustained[aid] = occ
        ex = cli.call('executionStatus', actorId=aid)
        rev = int(ex['revision'])
        entered_at = int(occ['enteredAt'] if occ.get('enteredAt') is not None else self.tick)
        elapsed = max(0, self.tick - entered_at)
        if occ.get('state') == 'entering':
            cli.call(
                'reportSustainedActivity',
                world='wilderness',
                eventId=self._next_event_id(f'sden-{aid}'),
                actorId=aid,
                occurrenceId=occ['occurrenceId'],
                activityId=occ['activityId'],
                phase='entryDenied',
                tick=self.tick,
                elapsed=0,
                reason=reason,
                revision=rev,
                sessionId=self.session_id,
            )
        else:
            cli.call(
                'reportSustainedActivity',
                world='wilderness',
                eventId=self._next_event_id(f'srel-{aid}'),
                actorId=aid,
                occurrenceId=occ['occurrenceId'],
                activityId=occ['activityId'],
                phase='released',
                tick=self.tick,
                elapsed=elapsed,
                safeInterrupt=True,
                reason=reason,
                revision=rev,
                sessionId=self.session_id,
            )
        self._active_sustained.pop(aid, None)

    def _handoff_to_host(self, aid: str, *, reason: str = 'combat') -> None:
        cli = self.client
        assert cli is not None
        self._release_sustained_if_active(aid, reason=reason)
        ex = cli.call('executionStatus', actorId=aid)
        if ex.get('executor') == 'host':
            self._host_owned_actors.add(aid)
            return
        step = ex.get('step') or {}
        cli.call(
            'setExecutor',
            sessionId=self.session_id,
            actorId=aid,
            executor='host',
            revision=int(ex['revision']) + 1,
            batch=int(ex['batch']),
            turns=int(ex['turns']),
            token=step.get('token'),
            unexecuted=False,
        )
        self._host_owned_actors.add(aid)
        self.handoffs_to_host += 1

    def _handoff_to_sim(self, aid: str) -> None:
        cli = self.client
        assert cli is not None
        ex = cli.call('executionStatus', actorId=aid)
        if ex.get('executor') == 'sim':
            self._host_owned_actors.discard(aid)
            return
        self._release_sustained_if_active(aid, reason='combat_end')
        ex = cli.call('executionStatus', actorId=aid)
        step = ex.get('step')
        if ex.get('waiting') and step:
            cli.call(
                'respondExecution',
                sessionId=self.session_id,
                actorId=aid,
                revision=int(ex['revision']),
                token=step['token'],
                success=False,
            )
            ex = cli.call('executionStatus', actorId=aid)
            step = ex.get('step')
        if step is not None and self.tick >= int(step.get('dueTick') or 0):
            # Step is due; advance until waiting settles or handle next tick.
            return
        has_unfinished_step = step is not None
        cli.call(
            'setExecutor',
            sessionId=self.session_id,
            actorId=aid,
            executor='sim',
            revision=int(ex['revision']) + 1,
            batch=int(ex['batch']),
            turns=int(ex['turns']),
            token=(step or {}).get('token'),
            unexecuted=has_unfinished_step,
        )
        self._host_owned_actors.discard(aid)
        self.handoffs_to_sim += 1
        rrev = self._rest_rev.get(aid, 0) + 1
        cli.call(
            'reconcileNeedLevel',
            world='wilderness',
            actorId=aid,
            needId='rest',
            level=65,
            revision=rrev,
            tick=self.tick,
            source='host_combat_end',
            reason='recovered',
            wake=True,
        )
        self._rest_rev[aid] = rrev

    def _sync_combat_handoffs(self, by_id: dict) -> None:
        seen_aids: set[str] = set()
        for mid, aid in list(self._mob_to_actor.items()):
            seen_aids.add(aid)
            obj = by_id.get(mid)
            if obj is None or obj.get('dead'):
                continue
            in_combat = bool(obj.get('inCombat') or obj.get('target'))
            if in_combat and aid not in self._host_owned_actors:
                self._handoff_to_host(aid, reason='combat')
            elif (not in_combat) and aid in self._host_owned_actors:
                self._handoff_to_sim(aid)
        for aid in list(self._host_owned_actors):
            if aid not in seen_aids:
                self._handoff_to_sim(aid)

    def _tick_sustained_occupancies(self) -> None:
        cli = self.client
        assert cli is not None
        st = cli.call('sustainedActivityStatus')
        for occ in st.get('active') or ():
            aid = str(occ['actorId'])
            occ_id = str(occ['occurrenceId'])
            act_id = str(occ['activityId'])
            state = str(occ['state'])
            if aid in self._host_owned_actors:
                continue
            ex = cli.call('executionStatus', actorId=aid)
            rev = int(ex['revision'])
            if state == 'entering':
                dec = cli.call(
                    'reportSustainedActivity',
                    world='wilderness',
                    eventId=self._next_event_id(f'sent-{aid}'),
                    actorId=aid,
                    occurrenceId=occ_id,
                    activityId=act_id,
                    phase='entered',
                    tick=self.tick,
                    elapsed=0,
                    revision=rev,
                    sessionId=self.session_id,
                )
                self._active_sustained[aid] = {
                    'occurrenceId': occ_id,
                    'activityId': act_id,
                    'enteredAt': self.tick,
                    'state': str(dec.get('state') or 'occupied'),
                }
                self.states_seen.add('den_rest')
            elif state in ('occupied', 'releasing'):
                tracked = self._active_sustained.setdefault(aid, {
                    'occurrenceId': occ_id,
                    'activityId': act_id,
                    'enteredAt': int(occ['startedAt'] if occ.get('startedAt') is not None else self.tick),
                    'state': state,
                })
                entered_at = int(tracked['enteredAt'] if tracked.get('enteredAt') is not None else self.tick)
                elapsed = max(0, self.tick - entered_at)
                dec = cli.call(
                    'reportSustainedActivity',
                    world='wilderness',
                    eventId=self._next_event_id(f'socc-{aid}'),
                    actorId=aid,
                    occurrenceId=occ_id,
                    activityId=act_id,
                    phase='occupied',
                    tick=self.tick,
                    elapsed=elapsed,
                    safeInterrupt=True,
                    revision=rev,
                    sessionId=self.session_id,
                )
                tracked['state'] = str(dec.get('state') or state)
                if dec.get('state') == 'releasing':
                    cli.call(
                        'reportSustainedActivity',
                        world='wilderness',
                        eventId=self._next_event_id(f'srel-{aid}'),
                        actorId=aid,
                        occurrenceId=occ_id,
                        activityId=act_id,
                        phase='released',
                        tick=self.tick,
                        elapsed=elapsed,
                        safeInterrupt=True,
                        reason=str(dec.get('reason') or 'recovered'),
                        revision=rev,
                        sessionId=self.session_id,
                    )
                    self._active_sustained.pop(aid, None)

    def _clear_expired_hazards(self, now: float) -> None:
        cli = self.client
        assert cli is not None
        now_f = float(now)
        for cid, meta in list(self._active_hazards.items()):
            if 'at' not in meta:
                rem = max(0.0, min(30.0, _safe_float(meta.get('remainingSec'), 30.0)))
                meta['at'] = now_f - (30.0 - rem)
            if (now_f - float(meta['at'])) < 30.0:
                continue
            rev = self._hazard_revs.get(cid, 0) + 1
            cli.call(
                'reportHazard',
                conditionId=cid,
                scope='site',
                siteIds=[meta['siteId']],
                severity=0,
                kind='disturbance',
                tick=self.tick,
                until=None,
                revision=rev,
                source='host_quiet',
                active=False,
            )
            self._hazard_revs[cid] = rev
            self._active_hazards.pop(cid, None)
            self.hazards_cleared += 1

    def step(self, daemon, by_id: dict, clients, now: float) -> dict | None:
        """Advance Society Sim by one ecological tick and apply non-combat movement."""
        _ = clients
        with self._lock:
            if self.degraded or self.client is None:
                return None
            if self._last_step_at is not None and (now - self._last_step_at) < self.tick_sec:
                return None
            self._last_step_at = now
            self._last_now = float(now)
            t0 = time.perf_counter()
            try:
                self._sync_mob_roster(daemon, by_id)
                self._sync_combat_handoffs(by_id)
                self._clear_expired_hazards(now)
                self._replenish_targets_if_low(force=False)

                next_tick = self.tick + 1
                next_batch = self.batch + 1
                adv = self.client.call(
                    'advanceAutonomy',
                    until=next_tick,
                    budget=128,
                    batch=next_batch,
                    contextId='live',
                    sessionId=self.session_id,
                )
                self.tick = int(adv['tick'])
                self.batch = int(adv['batch'])
                self.ticks_advanced += 1

                for ev in adv.get('events') or ():
                    kind = str(ev.get('kind') or '')
                    if kind:
                        self.states_seen.add(kind)
                    step_info = ev.get('step') or {}
                    aid_ev = str(ev.get('actorId') or '')
                    act_name = str(step_info.get('actionId') or '')
                    if act_name:
                        self.states_seen.add(act_name)
                    if kind in ('act', 'sustainedStart') and aid_ev in self._actor_to_mob:
                        mid = self._actor_to_mob[aid_ev]
                        dest_site = str(ev.get('siteId') or step_info.get('destination') or '')
                        if dest_site:
                            self._issue_move(daemon, by_id, mid, dest_site, now)

                self._tick_sustained_occupancies()
                self._project_actor_positions(daemon, by_id, now)

                if (now - self._last_save_at) >= 30.0:
                    self.save_checkpoint(now=now)
            except _RECOVERABLE_ERRORS as err:
                self._degrade(daemon, f'tick error: {err}')
                return None
            finally:
                dt_ms = (time.perf_counter() - t0) * 1000.0
                self.tick_latencies_ms.append(dt_ms)
                if len(self.tick_latencies_ms) > 512:
                    self.tick_latencies_ms = self.tick_latencies_ms[-512:]
            return {'tick': self.tick, 'batch': self.batch, 'moves': self.moves_issued}

    def _issue_move(self, daemon, by_id: dict, mid: int, site_id: str, now: float) -> None:
        obj = by_id.get(mid)
        if obj is not None and (obj.get('dead') or obj.get('inCombat') or obj.get('target')):
            return
        if (now - self._last_move_at.get(mid, 0.0)) < 1.5:
            return
        pt = self.site_map.site_pos(site_id)
        try:
            daemon.host.cmd(f'moveto {float(pt[0]):.2f} {float(pt[1]):.2f} run=0 @{int(mid)}')
            self._last_move_at[mid] = now
            self.moves_issued += 1
        except RuntimeError:
            pass

    def _project_actor_positions(self, daemon, by_id: dict, now: float) -> None:
        cli = self.client
        assert cli is not None
        for mid, aid in list(self._mob_to_actor.items()):
            if aid in self._host_owned_actors:
                continue
            st = cli.call('autonomyStatus', actorId=aid)
            act = st.get('actor') or {}
            place = str(act.get('place') or '')
            if not place:
                continue
            self.states_seen.add(f'site:{place}')
            if act.get('shelter'):
                self.states_seen.add('shelter')
            if place != self._last_place.get(aid):
                self._last_place[aid] = place
                self._issue_move(daemon, by_id, mid, place, now)

    def on_mob_killed(self, daemon, mob_id: int, *, pos=None, now: float | None = None) -> None:
        """Notify Society Sim of an area disturbance and settle killed actor ownership safely."""
        with self._lock:
            if self.degraded or self.client is None:
                return
            ts = float(time.monotonic() if now is None else now)
            self._last_now = ts
            aid = self._mob_to_actor.pop(int(mob_id), None)
            if aid:
                self._actor_to_mob.pop(aid, None)
            site_id = self.site_map.nearest_site(pos)
            cid = f'hz_{site_id}'
            rev = self._hazard_revs.get(cid, 0) + 1
            try:
                if aid:
                    self._release_sustained_if_active(aid, reason='defeated')
                    if aid in self._host_owned_actors:
                        self._handoff_to_sim(aid)
                self.client.call(
                    'reportHazard',
                    conditionId=cid,
                    scope='site',
                    siteIds=[site_id],
                    severity=75,
                    kind='disturbance',
                    tick=self.tick,
                    until=None,
                    revision=rev,
                    source='host_casualty',
                    active=True,
                )
                self._hazard_revs[cid] = rev
                self._active_hazards[cid] = {'siteId': site_id, 'at': ts}
                self.hazards_raised += 1
            except _RECOVERABLE_ERRORS as err:
                self._degrade(daemon, f'hazard update error: {err}')

    def save_checkpoint(self, *, now: float | None = None) -> dict | None:
        """Persist a paired `beginSave` Society Sim checkpoint and host marker."""
        with self._lock:
            if self.degraded or self.client is None or not self.client.is_alive():
                return None
            ref_now = (
                self._last_now
                if (now is None and self._last_now is not None)
                else float(time.monotonic() if now is None else now)
            )
            receipt = self.client.begin_save_durable(timeout_sec=12.0)
            sha = str(receipt.get('payloadSha256') or '')
            haz_meta: dict[str, dict] = {}
            for cid, meta in self._active_hazards.items():
                if 'at' in meta:
                    rem = max(0.0, 30.0 - max(0.0, ref_now - float(meta['at'])))
                else:
                    rem = max(0.0, min(30.0, _safe_float(meta.get('remainingSec'), 30.0)))
                haz_meta[cid] = {
                    'siteId': str(meta.get('siteId') or 'site_roam_0'),
                    'remainingSec': round(rem, 3),
                }
            host_meta = {
                'tick': self.tick,
                'batch': self.batch,
                'evSeq': self._ev_seq,
                'targetRevs': dict(self._target_revs),
                'targetReconcileRevs': dict(self._target_reconcile_revs),
                'hazardRevs': dict(self._hazard_revs),
                'restRevs': dict(self._rest_rev),
                'activeHazards': haz_meta,
            }
            write_pair_marker(self.marker_path, payload_sha256=sha, host_meta=host_meta)
            self._last_save_at = ref_now
            self.saves_completed += 1
            return receipt

    def close(self) -> None:
        """Persist checkpoint cleanly if healthy and terminate child process."""
        with self._lock:
            cli = self.client
            if cli is None:
                return
            try:
                if not self.degraded and cli.is_alive():
                    try:
                        self.save_checkpoint()
                    except _RECOVERABLE_ERRORS:
                        pass
            finally:
                self.client = None
                cli.close()

    def snapshot(self) -> dict:
        """Return sanitized JSON-serializable telemetry (no absolute machine paths)."""
        with self._lock:
            lats = sorted(self.tick_latencies_ms)
            n = len(lats)
            p50 = lats[n // 2] if n else 0.0
            p95 = lats[min(n - 1, int(n * 0.95))] if n else 0.0
            return {
                'zone_id': self.zone_id,
                'degraded': bool(self.degraded),
                'degraded_reason': self.degraded_reason,
                'tick': self.tick,
                'batch': self.batch,
                'bound_actors': len(self._mob_to_actor),
                'host_owned_actors': sorted(self._host_owned_actors),
                'ticks_advanced': self.ticks_advanced,
                'moves_issued': self.moves_issued,
                'handoffs_to_host': self.handoffs_to_host,
                'handoffs_to_sim': self.handoffs_to_sim,
                'hazards_raised': self.hazards_raised,
                'hazards_cleared': self.hazards_cleared,
                'saves_completed': self.saves_completed,
                'states_seen': sorted(self.states_seen),
                'latency_ms': {'p50': round(p50, 3), 'p95': round(p95, 3), 'samples': n},
                'quarantined_files': list(self.quarantined_files),
            }
