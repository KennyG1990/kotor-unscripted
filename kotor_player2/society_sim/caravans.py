"""Offscreen NPC Freight Routes, Workday Schedules & Shortage Signals (`SIM-3`).

Single-Authority Economy & Strict Lane Separation:
- `cluster.db` and KotOR economies (`mmo_economy.py`, `mmo_vendors.py`, `vendor_purchase.py`)
  remain sole authorities for player credits, inventory, Galactic Bank vaults, Bazaar escrow,
  crafted ledgers, and `vendor_price_multiplier`. Society Sim NEVER touches player credits or items.
- Society Sim ONLY receives opaque settlement/corridor/commodity tokens (`hub_a..hub_g`,
  `lane_*`, `worker_*`, `captain_*`, `acct_*`, `medical_stock`, `alloy_parts`, `power_cells`) and
  domain-neutral workday/market/network ticks. Zero Star Wars nouns cross onto the wire.
- Opaque Society Sim identifiers are stripped/clamped before any KotOR consumer reads shortage/surplus
  hints (`0.0..1.0`). Zero idle LLM calls and zero idle disk writes (`_dirty` gated).
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import threading
import time

from .. import sandbox as sandbox_mod
from .. import world_news as news_mod
from .client import (
    SocietySimClient,
    SocietySimError,
    quarantine_corrupt_checkpoint,
    read_pair_marker,
    resolve_cli_dll,
    write_pair_marker,
)
from .ecology import (
    _RECOVERABLE_ERRORS,
    _checkpoint_lock_held,
    _is_lock_contention_error,
    _safe_state_key,
)

CARAVAN_HUB_ZONES: tuple[str, ...] = (
    'tar_m02aa',
    'danm13',
    'tat_m17ab',
    'manm26ad',
    'korr_m33aa',
    '301nar',
    '201tel',
)

HUB_ZONE_TO_SITE: dict[str, str] = {
    'tar_m02aa': 'hub_a',
    'danm13': 'hub_b',
    'tat_m17ab': 'hub_c',
    'manm26ad': 'hub_d',
    'korr_m33aa': 'hub_e',
    '301nar': 'hub_f',
    '201tel': 'hub_g',
}
SITE_TO_HUB_ZONE: dict[str, str] = {site: zid for zid, site in HUB_ZONE_TO_SITE.items()}

# KotOR-side presentation labels (never sent to Society Sim).
HUB_DISPLAY_LABELS: dict[str, str] = {
    'tar_m02aa': 'Upper City exchange',
    'danm13': 'Enclave landing',
    'tat_m17ab': 'Anchorhead docks',
    'manm26ad': 'Ahto docking bay',
    'korr_m33aa': 'Dreshdae port',
    '301nar': 'Refugee Landing Pad',
    '201tel': 'Citadel docks',
}

PLANET_TO_HUB_ZONE: dict[str, str] = {
    'taris': 'tar_m02aa',
    'dantooine': 'danm13',
    'dantooine k2': 'danm13',
    'tatooine': 'tat_m17ab',
    'manaan': 'manm26ad',
    'korriban': 'korr_m33aa',
    'korriban k2': 'korr_m33aa',
    'nar shaddaa': '301nar',
    'telos': '201tel',
    'citadel station': '201tel',
}

GOOD_CODES: tuple[str, ...] = ('medical_stock', 'alloy_parts', 'power_cells')
GOOD_LABELS: dict[str, str] = {
    'medical_stock': 'medical supplies',
    'alloy_parts': 'field gear stock',
    'power_cells': 'power cells',
}

_ROUTE_TARGET_STOCK = 12
_ROUTE_INITIAL_STOCK = 12
_ROUTE_BATCH = 6


@dataclass(frozen=True)
class CorridorSpec:
    route_id: str
    work_route_id: str
    from_site: str
    to_site: str
    good: str
    worker_id: str
    travel_ticks: int = 1
    production_ticks: int = 1
    latency_ticks: int = 1


# Every (to_site, good) pair is unique so WorkdayNeighborhood never hits multi-carrier conflicts,
# and every hub receives at least one regular workday + network corridor.
HUB_CORRIDORS: tuple[CorridorSpec, ...] = (
    CorridorSpec('lane_ba', 'wr_ba', 'hub_b', 'hub_a', 'medical_stock', 'worker_01'),
    CorridorSpec('lane_ca', 'wr_ca', 'hub_c', 'hub_a', 'alloy_parts', 'worker_02'),
    CorridorSpec('lane_ab', 'wr_ab', 'hub_a', 'hub_b', 'power_cells', 'worker_03'),
    CorridorSpec('lane_ac', 'wr_ac', 'hub_a', 'hub_c', 'power_cells', 'worker_04'),
    CorridorSpec('lane_ad', 'wr_ad', 'hub_a', 'hub_d', 'alloy_parts', 'worker_05'),
    CorridorSpec('lane_bd', 'wr_bd', 'hub_b', 'hub_d', 'medical_stock', 'worker_06'),
    CorridorSpec('lane_ce', 'wr_ce', 'hub_c', 'hub_e', 'alloy_parts', 'worker_07'),
    CorridorSpec('lane_de', 'wr_de', 'hub_d', 'hub_e', 'power_cells', 'worker_08'),
    CorridorSpec('lane_af', 'wr_af', 'hub_a', 'hub_f', 'medical_stock', 'worker_09'),
    CorridorSpec('lane_fg', 'wr_fg', 'hub_f', 'hub_g', 'alloy_parts', 'worker_10'),
    CorridorSpec('lane_bg', 'wr_bg', 'hub_b', 'hub_g', 'power_cells', 'worker_11'),
)

CAPTAIN_IDS: tuple[str, ...] = tuple(f'captain_{i:02d}' for i in range(1, 8))

_OPAQUE_TOKEN_RE = re.compile(
    r'\b(?:'
    r'hub_[a-g]'
    r'|lane_[a-z]{2}'
    r'|wr_[a-z]{2}'
    r'|worker_\d+'
    r'|captain_\d+'
    r'|acct_[a-z0-9_]+'
    r'|car_[a-z0-9_]+'
    r'|mkt_[a-z0-9_]+'
    r'|(?:wd|mk|nw)_[a-z0-9_]+'
    r')\b',
    re.IGNORECASE,
)


def hub_zone_for_zone(zone_id: str | None) -> str | None:
    """Map a hub or planet/wild zone_id cleanly onto its planetary freight hub zone, or None."""
    zid = str(zone_id or '').strip().lower()
    if not zid:
        return None
    if zid in HUB_ZONE_TO_SITE:
        return zid
    zspec = sandbox_mod.ZONE_BY_ID.get(zid)
    if zspec is None:
        return None
    planet = str(getattr(zspec, 'planet', '') or '').strip().lower()
    return PLANET_TO_HUB_ZONE.get(planet)


def build_caravans_manifest(*, world: str = 'sim_logistics') -> dict:
    """Build a strictly domain-agnostic Society Sim `br2` manifest for logistics + markets."""
    return {
        'version': 1,
        'world': str(world or 'sim_logistics'),
        'provides': ['actorIds', 'accountIds', 'openingBalances', 'placeIds', 'goodIds'],
        'enable': [
            'identity',
            'social',
            'economy',
            'institutions',
            'workday',
            'commerce',
            'markets',
            'network',
        ],
        'checkpointEncoding': 'br2',
        'compaction': {
            'retainObservations': 64,
            'retainTransfers': 64,
            'retainUses': 64,
        },
        'requiresCapabilities': {
            'workday': 2,
            'marketDynamics': 1,
            'settlementNetwork': 1,
            'locklessCheckpointExport': 1,
        },
    }


def clamp_unit_float(val, default: float = 0.0) -> float:
    """Clamp any finite non-boolean numeric value to `[0.0, 1.0]`, rejecting NaN/Inf/extremes."""
    if isinstance(val, bool) or val is None:
        return float(default)
    try:
        num = float(val)
    except (TypeError, ValueError, OverflowError):
        return float(default)
    if not math.isfinite(num):
        return float(default)
    if num <= 0.0:
        return 0.0
    if num >= 1.0:
        return 1.0
    return round(num, 4)


def _clean_nonneg_int(val, default: int = 0, *, maximum: int = 100_000) -> int:
    if isinstance(val, bool) or val is None:
        return int(default)
    try:
        num = float(val)
    except (TypeError, ValueError, OverflowError):
        return int(default)
    if not math.isfinite(num):
        return int(default)
    if num <= 0.0:
        return 0
    if num >= float(maximum):
        return int(maximum)
    return int(round(num))


def scrub_opaque_tokens(text: str) -> str:
    """Strip any internal Society Sim hub/route/worker/account/event IDs from user-facing copy."""
    cleaned = _OPAQUE_TOKEN_RE.sub('', str(text or ''))
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned


def _pressure_tier(shortage_index: float, surplus_index: float) -> str:
    if shortage_index >= 0.45:
        return 'shortage'
    if shortage_index >= 0.20:
        return 'tight'
    if surplus_index >= 0.35 and shortage_index < 0.15:
        return 'surplus'
    return 'normal'


def sanitize_shortage_signal(raw: dict | None, *, zone_id: str = '') -> dict:
    """Normalize any raw/hostile signal payload into bounded single-authority telemetry."""
    src = raw if isinstance(raw, dict) else {}
    zid = str(src.get('zone_id') or zone_id or '').strip().lower()
    shortage = clamp_unit_float(src.get('shortage_index'), 0.0)
    surplus = clamp_unit_float(src.get('surplus_index'), 0.0)
    if shortage >= 0.25:
        surplus = min(surplus, round(max(0.0, 1.0 - shortage), 4))
    disrupted = _clean_nonneg_int(src.get('disrupted_routes'), 0, maximum=100)
    scarce_raw = str(src.get('scarce_good') or '').strip().lower()
    scarce_good = scarce_raw if scarce_raw in GOOD_CODES else ''
    return {
        'zone_id': zid,
        'shortage_index': shortage,
        'surplus_index': surplus,
        'disrupted_routes': disrupted,
        'scarce_good': scarce_good,
        'scarce_label': GOOD_LABELS.get(scarce_good, 'essential supplies') if scarce_good else '',
        'pressure_tier': _pressure_tier(shortage, surplus),
        'tick': _clean_nonneg_int(src.get('tick'), 0, maximum=1_000_000_000),
    }


def _route_open_flag(road_entry: dict | None) -> bool:
    if isinstance(road_entry, dict):
        return bool(road_entry.get('open', True))
    return True


class CaravanLogisticsAdapter:
    """Manages offscreen Society Sim workday freight, caravans & market pressure signals."""

    def __init__(
        self,
        root: Path | str,
        state_dir: Path | str,
        *,
        config=None,
        cli_dll: Path | str | None = None,
        dotnet: str = 'dotnet',
        timeout_sec: float = 4.0,
        step_interval_sec: float = 15.0,
        save_interval_sec: float = 45.0,
    ) -> None:
        self.root = Path(root)
        self.base_state_dir = Path(state_dir)
        self.state_dir = self.base_state_dir / 'society_sim' / 'caravans'
        self.manifest_path = self.state_dir / 'manifest.json'
        self.checkpoint_path = self.state_dir / 'world.sim'
        self.marker_path = self.state_dir / 'pair.json'
        self.dotnet = str(dotnet or 'dotnet')
        self.timeout_sec = max(0.5, float(timeout_sec))
        self.step_interval_sec = max(0.0, float(step_interval_sec))
        self.save_interval_sec = max(0.0, float(save_interval_sec))
        self._lock = threading.RLock()

        self.degraded = False
        self.degraded_reason = ''
        self.client: SocietySimClient | None = None
        self._tick = 0
        self._ev_seq = 0
        self._dirty = False
        self._last_step_at = 0.0
        self._last_save_at = 0.0
        self._caravan_seq = 0

        self._road_revisions: dict[str, int] = {c.work_route_id: 0 for c in HUB_CORRIDORS}
        self._road_open: dict[str, bool] = {c.work_route_id: True for c in HUB_CORRIDORS}
        self._route_status: dict[str, str] = {c.route_id: 'open' for c in HUB_CORRIDORS}
        self._active_disruptions: dict[str, list[str]] = {site: [] for site in HUB_ZONE_TO_SITE.values()}
        self._active_caravans: dict[str, dict] = {}
        self._signals: dict[str, dict] = {
            zid: sanitize_shortage_signal({'zone_id': zid}) for zid in CARAVAN_HUB_ZONES
        }
        self._last_tiers: dict[str, str] = {zid: 'normal' for zid in CARAVAN_HUB_ZONES}
        self._shortage_announced: set[str] = set()
        self._active_alert_keys: dict[str, str] = {}
        self._last_alert_at: dict[str, float] = {}
        self._pending_alerts: list[dict] = []

        # Sanitized telemetry counters
        self.steps_completed = 0
        self.caravans_dispatched = 0
        self.caravans_arrived = 0
        self.disruptions_recorded = 0
        self.saves_completed = 0
        self.quarantined_files: list[str] = []

        cfg_bin = str(getattr(config, 'society_sim_binary', '') or '') if config is not None else ''
        self._boot(cfg_bin=cfg_bin, cli_dll=cli_dll)

    def _next_id(self, prefix: str) -> str:
        self._ev_seq += 1
        clean = re.sub(r'[^a-z0-9_]+', '_', prefix.lower()).strip('_') or 'ev'
        return f'{clean}_{self._tick}_{self._ev_seq}'

    def _degrade(self, reason: str) -> None:
        if not self.degraded:
            self.degraded = True
            self.degraded_reason = str(reason)
        self.close()

    def _client_ready_locked(self) -> bool:
        if self.degraded or self.client is None:
            return False
        if not self.client.is_alive():
            self._degrade('SocietySim subprocess exited')
            return False
        return True

    def _boot(self, *, cfg_bin: str = '', cli_dll: Path | str | None = None) -> None:
        try:
            dll = Path(cli_dll) if cli_dll is not None else resolve_cli_dll(cfg_bin)
            if dll is None or not dll.is_file():
                self._degrade('SocietySim.Cli.dll unavailable')
                return
            if _checkpoint_lock_held(self.checkpoint_path):
                self._degrade('caravan checkpoint slot .lock held by another active process')
                return

            self.state_dir.mkdir(parents=True, exist_ok=True)
            self.manifest_path.write_text(
                json.dumps(build_caravans_manifest(), indent=2, allow_nan=False) + '\n',
                encoding='utf-8',
            )

            marker = read_pair_marker(self.marker_path)
            has_cp = self.checkpoint_path.is_file()
            expected_sha = str(marker.get('payloadSha256') or '') if (has_cp and marker) else None
            if (has_cp and not expected_sha) or (not expected_sha and self.marker_path.is_file()):
                self.quarantined_files.extend(
                    Path(p).name for p in quarantine_corrupt_checkpoint(self.checkpoint_path, self.marker_path)
                )
                marker = None
                expected_sha = None
                has_cp = False

            try:
                self.client = SocietySimClient(
                    dll,
                    manifest_path=self.manifest_path,
                    checkpoint_path=self.checkpoint_path,
                    expected_sha256=expected_sha,
                    dotnet=self.dotnet,
                    default_timeout_sec=self.timeout_sec,
                )
            except _RECOVERABLE_ERRORS as err:
                if _is_lock_contention_error(err):
                    self._degrade(f'checkpoint slot busy: {err}')
                    return
                if expected_sha is not None or has_cp or self.marker_path.exists():
                    self.quarantined_files.extend(
                        Path(p).name for p in quarantine_corrupt_checkpoint(self.checkpoint_path, self.marker_path)
                    )
                    self.client = SocietySimClient(
                        dll,
                        manifest_path=self.manifest_path,
                        checkpoint_path=self.checkpoint_path,
                        expected_sha256=None,
                        dotnet=self.dotnet,
                        default_timeout_sec=self.timeout_sec,
                    )
                    marker = None
                    expected_sha = None
                else:
                    raise

            is_fresh = not (expected_sha is not None and marker and isinstance(marker.get('host'), dict))
            if is_fresh:
                self._bootstrap_fresh()
                self._dirty = False
            else:
                self._restore_host_meta(marker)
                self._refresh_signals_locked()
                self._dirty = False
        except Exception as err:
            self._degrade(str(err))

    def _bootstrap_fresh(self) -> None:
        cli = self.client
        assert cli is not None
        self._tick = 0

        # Register disjoint workday workers, caravan captains, and hub market stewards.
        for corridor in HUB_CORRIDORS:
            cli.call(
                'bindActor',
                hostKey=corridor.worker_id,
                actorId=corridor.worker_id,
                kind='courier',
                capabilities=['paidWork'],
            )
            cli.call('openAccount', account=f'acct_{corridor.worker_id}', currency='unit', amount=1_000)

        for cid in CAPTAIN_IDS:
            cli.call('bindActor', hostKey=cid, actorId=cid, kind='voyager', capabilities=[])
            cli.call('openAccount', account=f'acct_{cid}', currency='unit', amount=100_000)

        for site in sorted(SITE_TO_HUB_ZONE.keys()):
            cli.call('openAccount', account=f'acct_{site}', currency='unit', amount=100_000_000)
            cli.call(
                'defineSettlement',
                eventId=self._next_id('nw_set'),
                tick=self._tick,
                siteId=site,
                kind='port',
                capacity=250,
            )

        residents = [
            {'actor': c.worker_id, 'home': c.from_site, 'account': f'acct_{c.worker_id}'}
            for c in HUB_CORRIDORS
        ]
        work_routes = [
            {
                'id': c.work_route_id,
                'source': c.from_site,
                'destination': c.to_site,
                'good': c.good,
                'employer': f'acct_{c.to_site}',
                'targetStock': _ROUTE_TARGET_STOCK,
                'batch': _ROUTE_BATCH,
                'productionTicks': c.production_ticks,
                'travelTicks': c.travel_ticks,
                'wage': 1,
                'initialStock': _ROUTE_INITIAL_STOCK,
                'carrier': c.worker_id,
            }
            for c in HUB_CORRIDORS
        ]
        # Workday MUST install at tick 0 before network routes / markets advance ticks.
        cli.call('setupWorkday', residents=residents, routes=work_routes)

        for c in HUB_CORRIDORS:
            cli.call(
                'defineRoute',
                eventId=self._next_id('nw_rte'),
                tick=self._tick,
                routeId=c.route_id,
                fromSiteId=c.from_site,
                toSiteId=c.to_site,
                latencyTicks=c.latency_ticks,
                travelTicks=c.travel_ticks,
                riskBps=100,
                tariffBps=0,
                bidirectional=True,
                capacity=10,
                status='open',
            )

        for c in HUB_CORRIDORS:
            cli.call(
                'configureMarket',
                eventId=self._next_id('mk_cfg'),
                tick=self._tick,
                site=c.to_site,
                good=c.good,
                basePrice=100,
                minPrice=50,
                maxPrice=200,
                stepBps=2000,
            )

        self._refresh_signals_locked()

    def _restore_host_meta(self, marker: dict | None) -> None:
        meta = (marker or {}).get('host') if isinstance(marker, dict) else None
        if not isinstance(meta, dict):
            meta = {}
        self._tick = _clean_nonneg_int(meta.get('tick'), 0)
        self._ev_seq = _clean_nonneg_int(meta.get('evSeq'), 0)
        self._caravan_seq = _clean_nonneg_int(meta.get('caravanSeq'), 0)

        revs = meta.get('roadRevisions')
        if isinstance(revs, dict):
            for c in HUB_CORRIDORS:
                if c.work_route_id in revs:
                    self._road_revisions[c.work_route_id] = _clean_nonneg_int(revs[c.work_route_id], 0)
        ropen = meta.get('roadOpen')
        if isinstance(ropen, dict):
            for c in HUB_CORRIDORS:
                if c.work_route_id in ropen:
                    self._road_open[c.work_route_id] = bool(ropen[c.work_route_id])

        # Reconcile live workday road state directly from runtime view as authoritative source.
        cli = self.client
        if cli is not None and cli.is_alive():
            try:
                wd_view = cli.call('workdayStatus')
                self._tick = max(self._tick, _clean_nonneg_int(wd_view.get('tick'), self._tick))
                for road in (wd_view.get('roads') or ()):
                    if isinstance(road, dict) and road.get('route') in self._road_revisions:
                        rid = str(road['route'])
                        self._road_revisions[rid] = _clean_nonneg_int(road.get('revision'), self._road_revisions[rid])
                        self._road_open[rid] = _route_open_flag(road)
                net_view = cli.call('networkStatus', includeCompleted=False)
                self._tick = max(self._tick, _clean_nonneg_int(net_view.get('tick'), self._tick))
                for rte in (net_view.get('routes') or ()):
                    if isinstance(rte, dict) and rte.get('routeId') in self._route_status:
                        self._route_status[str(rte['routeId'])] = str(rte.get('status') or 'open')
                restored_caravans: dict[str, dict] = {}
                for car in (net_view.get('caravans') or ()):
                    if isinstance(car, dict) and car.get('status') == 'inTransit' and car.get('caravanId'):
                        cid = str(car['caravanId'])
                        restored_caravans[cid] = {
                            'caravan_id': cid,
                            'route_id': str(car.get('routeId') or ''),
                            'leader_id': str(car.get('leaderId') or ''),
                            'from_site': str(car.get('fromSiteId') or ''),
                            'to_site': str(car.get('toSiteId') or ''),
                            'eta_tick': _clean_nonneg_int(car.get('etaTick'), self._tick + 2),
                        }
                self._active_caravans = restored_caravans
            except Exception:
                pass

        dis = meta.get('activeDisruptions')
        if isinstance(dis, dict):
            for site in SITE_TO_HUB_ZONE:
                items = dis.get(site)
                self._active_disruptions[site] = [str(x) for x in items] if isinstance(items, list) else []

        tiers = meta.get('lastTiers')
        if isinstance(tiers, dict):
            for zid in CARAVAN_HUB_ZONES:
                if zid in tiers:
                    self._last_tiers[zid] = str(tiers[zid] or 'normal')
        announced = meta.get('shortageAnnounced')
        if isinstance(announced, list):
            self._shortage_announced = {str(z) for z in announced if str(z) in HUB_ZONE_TO_SITE}
        alert_keys = meta.get('activeAlertKeys')
        if isinstance(alert_keys, dict):
            self._active_alert_keys = {
                str(z): str(k)
                for z, k in alert_keys.items()
                if str(z) in HUB_ZONE_TO_SITE and isinstance(k, str) and k.startswith('freight:')
            }

    def _sync_corridor_access_locked(self) -> bool:
        cli = self.client
        if self.degraded or cli is None or not cli.is_alive():
            return False
        changed = False
        disrupted_sites = {site for site, keys in self._active_disruptions.items() if keys}
        for c in HUB_CORRIDORS:
            should_open = (c.from_site not in disrupted_sites) and (c.to_site not in disrupted_sites)
            was_open = self._road_open.get(c.work_route_id, True)
            if should_open != was_open:
                rev = int(self._road_revisions.get(c.work_route_id, 0))
                cli.call('setWorkRoad', route=c.work_route_id, open=should_open, revision=rev)
                self._road_revisions[c.work_route_id] = rev + 1
                self._road_open[c.work_route_id] = should_open
                changed = True

            wanted_status = 'open' if should_open else 'blocked'
            if self._route_status.get(c.route_id, 'open') != wanted_status:
                cli.call(
                    'defineRoute',
                    eventId=self._next_id('nw_rte'),
                    tick=self._tick,
                    routeId=c.route_id,
                    fromSiteId=c.from_site,
                    toSiteId=c.to_site,
                    latencyTicks=c.latency_ticks,
                    travelTicks=c.travel_ticks,
                    riskBps=100 if should_open else 5000,
                    tariffBps=0,
                    bidirectional=True,
                    capacity=10,
                    status=wanted_status,
                )
                self._route_status[c.route_id] = wanted_status
                changed = True

            if not should_open:
                for cid, cinfo in list(self._active_caravans.items()):
                    if cinfo.get('route_id') == c.route_id and not cinfo.get('delayed'):
                        cli.call(
                            'reportCaravanEvent',
                            eventId=self._next_id('nw_delay'),
                            tick=self._tick,
                            caravanId=cid,
                            kind='delay',
                            delayTicks=4,
                            reason='route_hazard',
                        )
                        cinfo['delayed'] = True
                        cinfo['eta_tick'] = int(cinfo.get('eta_tick') or self._tick) + 4
                        changed = True
        return changed

    def on_world_event(self, zone_id: str, *, kind: str = 'galaxy_event', phase: str = 'active', key: str = '') -> bool:
        """Translate a world boss, invasion, rift, or conquest event into corridor disruption/recovery."""
        k_low = str(kind or '').strip().lower()
        key_s = str(key or f'{k_low}:{zone_id}').strip()[:96]
        if key_s.startswith('freight:') or k_low not in ('galaxy_event', 'boss', 'rift', 'conquest'):
            return False
        hub_zid = hub_zone_for_zone(zone_id)
        if not hub_zid:
            return False
        site = HUB_ZONE_TO_SITE[hub_zid]
        p_low = str(phase or '').strip().lower()
        ended = p_low in ('fallen', 'gone', 'ended', 'cleared', 'quiet', *news_mod.END_WORDS)

        with self._lock:
            if not self._client_ready_locked():
                return False
            cur = self._active_disruptions.setdefault(site, [])
            mutated = False
            if ended:
                if key_s in cur:
                    cur.remove(key_s)
                    mutated = True
            else:
                if key_s not in cur:
                    cur.append(key_s)
                    if len(cur) > 16:
                        del cur[:-16]
                    self.disruptions_recorded += 1
                    mutated = True
            try:
                if self._sync_corridor_access_locked():
                    mutated = True
                if mutated:
                    self._dirty = True
                    self._refresh_signals_locked()
            except Exception as err:
                self._degrade(f'on_world_event failed: {err}')
                return False
            return mutated

    def sync_conquest_state(self, conquest_mgr) -> bool:
        """Reflect active planetary territory disputes onto connected freight hubs (read-only)."""
        if conquest_mgr is None:
            return False
        try:
            snap = conquest_mgr.galaxy_overview()
        except Exception:
            return False
        terrs = snap.get('territories') if isinstance(snap, dict) else None
        if not isinstance(terrs, list):
            return False

        contested_by_site: dict[str, set[str]] = {site: set() for site in SITE_TO_HUB_ZONE}
        for row in terrs:
            if not isinstance(row, dict) or not row.get('challenger'):
                continue
            tzid = str(row.get('zone_id') or '').strip().lower()
            hub_zid = hub_zone_for_zone(tzid)
            if hub_zid and hub_zid in HUB_ZONE_TO_SITE:
                contested_by_site[HUB_ZONE_TO_SITE[hub_zid]].add(f'conquest_contested:{tzid}')

        with self._lock:
            if not self._client_ready_locked():
                return False
            changed = False
            for site, wanted in contested_by_site.items():
                cur = self._active_disruptions.setdefault(site, [])
                kept = [k for k in cur if not k.startswith('conquest_contested:') or k in wanted]
                for w in sorted(wanted):
                    if w not in kept:
                        kept.append(w)
                if kept != cur:
                    self._active_disruptions[site] = kept[-16:]
                    changed = True
            try:
                if self._sync_corridor_access_locked():
                    changed = True
                if changed:
                    self._dirty = True
            except Exception as err:
                self._degrade(f'sync_conquest_state failed: {err}')
                return False
            return changed

    def has_active_activity(self) -> bool:
        """Return True if any corridor disruption, non-normal pressure, or convoy is active."""
        with self._lock:
            if any(self._active_disruptions.values()):
                return True
            if self._active_caravans:
                return True
            return any(
                str(sig.get('pressure_tier') or 'normal') != 'normal'
                for sig in self._signals.values()
            )

    def step(
        self,
        now: float | None = None,
        *,
        conquest_mgr=None,
        force: bool = False,
        active_players: int | None = None,
    ) -> dict:
        """Advance offscreen workday haulers, stock consumption, network caravans, and market signals."""
        ts = float(time.monotonic() if now is None else now)
        with self._lock:
            if not self._client_ready_locked():
                return self.all_hub_signals()
            if not force and self._last_step_at > 0.0 and (ts - self._last_step_at) < self.step_interval_sec:
                return self.all_hub_signals()

        # Sync conquest state outside self._lock so conquest_mgr (players_lock) never nests
        # inside self._lock (eliminates AB-BA lock-order inversion across coordinator threads).
        if conquest_mgr is not None:
            self.sync_conquest_state(conquest_mgr)

        with self._lock:
            if not self._client_ready_locked():
                return self.all_hub_signals()
            if not force and active_players is not None and int(active_players) <= 0 and not self.has_active_activity():
                return self.all_hub_signals()
            if not force and self._last_step_at > 0.0 and (ts - self._last_step_at) < self.step_interval_sec:
                return self.all_hub_signals()
            self._last_step_at = ts

            try:
                cli = self.client
                assert cli is not None
                disrupted_sites = {site for site, keys in self._active_disruptions.items() if keys}

                # Consume modest hub stock prior to workday haul progression so closed routes deplete
                # destination shelves while open corridors restock smoothly.
                wd_before = cli.call('workdayStatus')
                stock_map: dict[tuple[str, str], int] = {
                    (str(item['place']), str(item['good'])): _clean_nonneg_int(item.get('onHand'), 0)
                    for item in (wd_before.get('stock') or ())
                    if isinstance(item, dict) and item.get('place') and item.get('good')
                }
                for (site, good), on_hand in sorted(stock_map.items()):
                    if on_hand <= 0:
                        continue
                    draw = min(4 if site in disrupted_sites else 1, on_hand)
                    if draw > 0:
                        cli.call(
                            'consumeStock',
                            eventId=self._next_id(f'use_{site}_{good}'),
                            place=site,
                            good=good,
                            quantity=draw,
                        )

                self._tick += 4
                cli.call('advanceWorkday', targetTick=self._tick, maxSteps=64)

                # Settle any arrived network caravans whose ETA has passed.
                for cid in list(self._active_caravans.keys()):
                    cinfo = self._active_caravans[cid]
                    if self._tick >= int(cinfo.get('eta_tick') or 0):
                        cli.call(
                            'arriveCaravan',
                            eventId=self._next_id('nw_arr'),
                            tick=self._tick,
                            caravanId=cid,
                        )
                        del self._active_caravans[cid]
                        self.caravans_arrived += 1

                # Keep 1-2 bounded periodic convoys traversing open network lanes using idle captains.
                if len(self._active_caravans) < 2:
                    busy_captains = {str(v.get('leader_id') or '') for v in self._active_caravans.values()}
                    idle_captain = next((cap for cap in CAPTAIN_IDS if cap not in busy_captains), None)
                    if idle_captain is not None:
                        open_corridors = [
                            c for c in HUB_CORRIDORS if self._route_status.get(c.route_id, 'open') == 'open'
                        ]
                        if open_corridors:
                            picked = open_corridors[self._caravan_seq % len(open_corridors)]
                            self._caravan_seq += 1
                            car_id = f'car_{self._tick}_{self._caravan_seq}'
                            cli.call(
                                'dispatchCaravan',
                                eventId=self._next_id('nw_disp'),
                                tick=self._tick,
                                caravanId=car_id,
                                routeId=picked.route_id,
                                fromSiteId=picked.from_site,
                                toSiteId=picked.to_site,
                                leaderId=idle_captain,
                            )
                            self._active_caravans[car_id] = {
                                'caravan_id': car_id,
                                'route_id': picked.route_id,
                                'leader_id': idle_captain,
                                'from_site': picked.from_site,
                                'to_site': picked.to_site,
                                'eta_tick': self._tick + picked.travel_ticks,
                                'delayed': False,
                            }
                            self.caravans_dispatched += 1

                # Emit shortage/surplus market signals based on post-advance shelf levels & corridor state.
                wd_after = cli.call('workdayStatus')
                mk_after = cli.call('marketStatus', view='public')
                stock_after = {
                    (str(item['place']), str(item['good'])): _clean_nonneg_int(item.get('onHand'), 0)
                    for item in (wd_after.get('stock') or ())
                    if isinstance(item, dict) and item.get('place') and item.get('good')
                }
                quotes_after = {
                    (str(q['site']), str(q['good'])): q
                    for q in (mk_after.get('quotes') or ())
                    if isinstance(q, dict) and q.get('site') and q.get('good')
                }

                for c in HUB_CORRIDORS:
                    key = (c.to_site, c.good)
                    on_hand = stock_after.get(key, 0)
                    q = quotes_after.get(key) or {}
                    cur_px = _clean_nonneg_int(q.get('currentPrice'), 100)
                    base_px = _clean_nonneg_int(q.get('basePrice'), 100)
                    blocked = self._route_status.get(c.route_id, 'open') != 'open'
                    if on_hand <= (_ROUTE_TARGET_STOCK // 2) or (blocked and on_hand < _ROUTE_TARGET_STOCK):
                        deficit = max(1, _ROUTE_TARGET_STOCK - on_hand)
                        cli.call(
                            'recordMarketSignal',
                            eventId=self._next_id('mk_sig'),
                            tick=self._tick,
                            site=c.to_site,
                            good=c.good,
                            kind='shortage',
                            units=deficit,
                        )
                    elif (not blocked) and on_hand >= (_ROUTE_TARGET_STOCK * 2 // 3) and cur_px > base_px:
                        cli.call(
                            'recordMarketSignal',
                            eventId=self._next_id('mk_sig'),
                            tick=self._tick,
                            site=c.to_site,
                            good=c.good,
                            kind='surplus',
                            units=max(1, on_hand // 2),
                        )

                self._dirty = True
                self.steps_completed += 1
                self._refresh_signals_locked(wall_ts=ts)
            except Exception as err:
                self._degrade(f'step failed: {err}')
            return self.all_hub_signals()

    def _refresh_signals_locked(self, *, wall_ts: float | None = None) -> None:
        cli = self.client
        if self.degraded or cli is None or not cli.is_alive():
            return
        wd_view = cli.call('workdayStatus')
        net_sig = cli.call('settlementSignals', asOfTick=self._tick)
        mk_view = cli.call('marketStatus', view='public')

        stock_by_site: dict[str, list[tuple[str, int]]] = {s: [] for s in SITE_TO_HUB_ZONE}
        for row in (wd_view.get('stock') or ()):
            if not isinstance(row, dict):
                continue
            site = str(row.get('place') or '')
            good = str(row.get('good') or '')
            if site in stock_by_site and good in GOOD_CODES:
                stock_by_site[site].append((good, _clean_nonneg_int(row.get('onHand'), 0)))

        stress_by_site: dict[str, float] = {}
        for sv in (net_sig.get('settlements') or ()):
            if isinstance(sv, dict) and sv.get('siteId'):
                stress_by_site[str(sv['siteId'])] = clamp_unit_float(
                    float(_clean_nonneg_int(sv.get('marketStressScore'), 0)) / 100.0
                )

        surplus_by_site: dict[str, float] = {}
        for site in SITE_TO_HUB_ZONE:
            qrows = [q for q in (mk_view.get('quotes') or ()) if isinstance(q, dict) and q.get('site') == site]
            if not qrows:
                surplus_by_site[site] = 0.0
                continue
            best_surplus = 0.0
            for q in qrows:
                bp = max(1, _clean_nonneg_int(q.get('basePrice'), 100))
                cp = _clean_nonneg_int(q.get('currentPrice'), bp)
                if cp < bp:
                    best_surplus = max(best_surplus, float(bp - cp) / float(bp))
            surplus_by_site[site] = clamp_unit_float(best_surplus)

        now_ts = float(time.monotonic() if wall_ts is None else wall_ts)
        for site, zid in SITE_TO_HUB_ZONE.items():
            shelves = stock_by_site.get(site) or []
            disrupted_n = sum(
                1 for c in HUB_CORRIDORS
                if (c.from_site == site or c.to_site == site) and self._route_status.get(c.route_id, 'open') != 'open'
            )
            shelf_deficit = 0.0
            scarce_good = ''
            lowest_ratio = 1.1
            for good, on_hand in shelves:
                ratio = min(1.0, float(on_hand) / float(_ROUTE_TARGET_STOCK))
                deficit = max(0.0, 1.0 - ratio)
                shelf_deficit = max(shelf_deficit, deficit)
                if ratio < lowest_ratio:
                    lowest_ratio = ratio
                    scarce_good = good
            market_stress = stress_by_site.get(site, 0.0)
            route_factor = min(1.0, disrupted_n * 0.20)
            raw_shortage = max(
                (shelf_deficit * 0.60) + (market_stress * 0.40),
                min(1.0, shelf_deficit * 0.70 + route_factor * 0.30),
            )
            # Only attribute a scarce good when pressure is non-trivial.
            if raw_shortage < 0.20:
                scarce_good = ''
            sig = sanitize_shortage_signal({
                'zone_id': zid,
                'shortage_index': raw_shortage,
                'surplus_index': surplus_by_site.get(site, 0.0),
                'disrupted_routes': disrupted_n,
                'scarce_good': scarce_good,
                'tick': self._tick,
            })
            self._signals[zid] = sig
            self._maybe_queue_alert_locked(zid, sig, now_ts)

    def _maybe_queue_alert_locked(self, zid: str, sig: dict, now_ts: float) -> None:
        cur_tier = sig.get('pressure_tier') or 'normal'
        self._last_tiers[zid] = cur_tier
        last_at = float(self._last_alert_at.get(zid, -9999.0))
        place = HUB_DISPLAY_LABELS.get(zid) or news_mod.place_of(zid) or zid
        goods = sig.get('scarce_label') or 'essential supplies'
        if cur_tier == 'shortage' and zid not in self._shortage_announced:
            if last_at > 0.0 and (now_ts - last_at) < 300.0:
                return
            self._shortage_announced.add(zid)
            self._last_alert_at[zid] = now_ts
            alert_key = f'freight:{zid}:{self._tick}'
            self._active_alert_keys[zid] = alert_key
            self._pending_alerts.append({
                'zone_id': zid,
                'phase': 'shortage',
                'key': alert_key,
                'name': 'freight brokers',
                'what': f"outbound haulers fell behind and {goods} are running tight around {place}",
                'admin_line': f"[FREIGHT SHORTAGE] {zid}: {goods} shortage index={sig['shortage_index']:.2f}",
            })
        elif cur_tier in ('normal', 'surplus') and zid in self._shortage_announced:
            self._shortage_announced.discard(zid)
            self._last_alert_at[zid] = now_ts
            alert_key = self._active_alert_keys.pop(zid, f'freight:{zid}')
            self._pending_alerts.append({
                'zone_id': zid,
                'phase': 'over',
                'key': alert_key,
                'name': 'freight brokers',
                'what': f"incoming supply runs caught up around {place} and crates are stacked again",
                'admin_line': f"[FREIGHT CLEARED] {zid}: supply routes normalized",
            })
        del self._pending_alerts[:-16]

    def consume_news_alerts(self, zone_id: str | None = None) -> list[dict]:
        """Pop queued shortage/recovery news items cleanly for WorldEventsMixin."""
        zid = str(zone_id or '').strip().lower()
        with self._lock:
            if not self._pending_alerts:
                return []
            if not zid:
                out = [dict(a) for a in self._pending_alerts]
                self._pending_alerts.clear()
                return out
            matched: list[dict] = []
            kept: list[dict] = []
            for item in self._pending_alerts:
                if item.get('zone_id') == zid:
                    matched.append(dict(item))
                else:
                    kept.append(item)
            self._pending_alerts = kept
            return matched

    def hub_signal(self, zone_id: str | None) -> dict:
        """Read-only thread-safe shortage/surplus snapshot for one zone (`0` RPCs)."""
        hub_zid = hub_zone_for_zone(zone_id) or str(zone_id or '').strip().lower()
        with self._lock:
            if self.degraded or hub_zid not in self._signals:
                return sanitize_shortage_signal({'zone_id': hub_zid})
            return dict(self._signals[hub_zid])

    def all_hub_signals(self) -> dict[str, dict]:
        with self._lock:
            if self.degraded:
                return {z: sanitize_shortage_signal({'zone_id': z}) for z in CARAVAN_HUB_ZONES}
            return {z: dict(sig) for z, sig in self._signals.items()}

    def council_supply_signals(self) -> dict[str, dict]:
        """Read-only supply pressure map keyed by hub zone_id for 4X council telemetry."""
        with self._lock:
            if self.degraded:
                return {}
            return {z: dict(sig) for z, sig in self._signals.items() if float(sig.get('shortage_index') or 0.0) > 0.0}

    def vendor_display_hint(self, zone_id: str | None) -> str:
        """Return a short bounded flavor hint for consignment menus (`''` when idle/degraded/normal)."""
        sig = self.hub_signal(zone_id)
        tier = str(sig.get('pressure_tier') or 'normal') if sig else 'normal'
        if tier == 'shortage':
            goods = sig.get('scarce_label') or 'essential supplies'
            hint = f'Freight: {goods} running low off-world.'
        elif tier == 'tight':
            hint = 'Freight: outer-lane convoys delayed.'
        elif tier == 'surplus':
            hint = 'Freight: supply lanes running steady.'
        else:
            return ''
        return scrub_opaque_tokens(hint)[:80]

    def save_checkpoint(self, *, force: bool = False, now: float | None = None) -> bool:
        with self._lock:
            if not self._client_ready_locked():
                return False
            cli = self.client
            assert cli is not None
            if not force and not self._dirty:
                return False
            try:
                status = cli.begin_save_durable()
                write_pair_marker(
                    self.marker_path,
                    payload_sha256=str(status.get('payloadSha256') or ''),
                    host_meta={
                        'tick': self._tick,
                        'evSeq': self._ev_seq,
                        'caravanSeq': self._caravan_seq,
                        'roadRevisions': dict(self._road_revisions),
                        'roadOpen': dict(self._road_open),
                        'activeDisruptions': {k: list(v) for k, v in self._active_disruptions.items()},
                        'lastTiers': dict(self._last_tiers),
                        'shortageAnnounced': sorted(self._shortage_announced),
                        'activeAlertKeys': dict(self._active_alert_keys),
                    },
                )
                self._dirty = False
                self._last_save_at = float(time.monotonic() if now is None else now)
                self.saves_completed += 1
                return True
            except Exception as err:
                self._degrade(f'save failed: {err}')
                return False

    def maybe_save(self, now: float | None = None) -> bool:
        ts = float(time.monotonic() if now is None else now)
        with self._lock:
            if self.degraded or not self._dirty:
                return False
            if self._last_save_at > 0.0 and (ts - self._last_save_at) < self.save_interval_sec:
                return False
        return self.save_checkpoint(force=True, now=ts)

    def snapshot_summary(self) -> dict:
        with self._lock:
            return {
                'degraded': self.degraded,
                'degraded_reason': self.degraded_reason,
                'tick': self._tick,
                'steps_completed': self.steps_completed,
                'caravans_dispatched': self.caravans_dispatched,
                'caravans_arrived': self.caravans_arrived,
                'disruptions_recorded': self.disruptions_recorded,
                'saves_completed': self.saves_completed,
                'quarantined_files': list(self.quarantined_files),
                'hubs': {z: dict(sig) for z, sig in self._signals.items()},
            }

    def close(self) -> None:
        with self._lock:
            cli = self.client
            if cli is not None:
                if self._dirty and not self.degraded and cli.is_alive():
                    self.save_checkpoint(force=False)
                self.client = None
                cli.close()

    def __enter__(self) -> CaravanLogisticsAdapter:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
