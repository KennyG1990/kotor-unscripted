"""KotOR Hub NPC Witnessed Memory, Social, Affect & Chronicle adapter (`SIM-2`).

Strict Lane Boundary:
- Society Sim ONLY sees opaque actor IDs (`local_0001`, `visitor_0001`), generic hub
  site codes (`site_plaza`, `site_market`, `site_cantina`, `site_dock`), and neutral
  prose summaries.
- ZERO Star Wars / KotOR identifiers, player character names, secret OPSEC ledgers,
  LLM prompts/keys, or `cluster.db` economy state ever cross onto the Society Sim wire.
- Zero idle LLM calls and zero `NpcCardStore` (`<= 12 KB`) bloat: on-demand query only.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import threading
import time

from ..ailive_cards import sanitize_npc_key
from ..world_news import END_WORDS as _WORLD_NEWS_END_WORDS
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
    _safe_float,
    _safe_int,
    _safe_state_key,
)

HUB_PILOT_ZONES: frozenset[str] = frozenset({'tar_m02aa', 'danm13', 'tat_m17aa'})
OPSEC_BLOCKED_TIERS: frozenset[str] = frozenset({'operational', 'strategic', 'crown'})
OPSEC_BLOCKED_ROLES: frozenset[str] = frozenset({'secret'})

_EVENT_SUMMARIES: dict[str, str] = {
    'threat_active': 'An armed threat was spotted near {site_label}.',
    'threat_cleared': 'A major threat near {site_label} was defeated.',
    'disruption_active': 'A sudden disturbance erupted near {site_label}.',
    'disruption_cleared': 'Calm returned after the disturbance at {site_label}.',
    'frontier_clash': 'Armed clashes shifted local control near {site_label}.',
    'public_aid': 'A visitor offered open assistance at {site_label}.',
    'public_dispute': 'A tense public confrontation broke out at {site_label}.',
    'public_exchange': 'A visitor spoke openly with a local contact at {site_label}.',
}

_SITE_LABELS: dict[str, str] = {
    'site_plaza': 'the central plaza',
    'site_market': 'the market district',
    'site_cantina': 'the tavern commons',
    'site_dock': 'the landing concourse',
}

_RUMOR_SUMMARIES: dict[str, str] = {
    'threat_active': 'A local witness reported an active threat near {site_label}.',
    'threat_cleared': 'Word spread that the threat near {site_label} ended.',
    'disruption_active': 'Locals passed along word of trouble near {site_label}.',
    'disruption_cleared': 'Locals heard the disturbance at {site_label} settled.',
    'public_dispute': 'A colleague reported a hostile dispute with a visitor.',
    'public_aid': 'A colleague reported cooperative aid and help from a visitor.',
    'alert': 'A colleague shared a recent public alert.',
}

_QUERY_TOPIC_MAP: tuple[tuple[str, tuple[str, ...]], ...] = (
    ('threat', ('boss', 'attack', 'threat', 'danger', 'enemy', 'beast', 'raid', 'attacking', 'hostile', 'kill')),
    ('threat disturbance', ('rift', 'trouble', 'disturbance', 'shake', 'quake', 'incident', 'alert', 'news', 'going on', 'happening')),
    ('plaza', ('plaza', 'enclave', 'courtyard', 'hall', 'center', 'square', 'hub')),
    ('market', ('market', 'shop', 'vendor', 'trade', 'price', 'goods', 'buy', 'sell', 'credit')),
    ('cantina', ('cantina', 'bar', 'tavern', 'drink', 'rumor', 'gossip', 'heard')),
    ('dock', ('dock', 'port', 'ship', 'shuttle', 'hangar', 'arrive')),
    ('dispute hostile', ('insult', 'threaten', 'rude', 'anger', 'fight', 'dispute', 'hostile', 'fool', 'regret')),
    ('aid help', ('help', 'aid', 'assist', 'friend', 'trust', 'good', 'work', 'respect', 'thank', 'honor')),
)

_SAFE_CODE_RE = re.compile(r'[^a-z0-9_]+')
_ACTOR_ID_LOCAL_RE = re.compile(r'\blocal_\d+\b')
_ACTOR_ID_VISITOR_RE = re.compile(r'\bvisitor_\d+\b')
_EVENT_TOKEN_RE = re.compile(r'\b(?:obs|aff|chr|see|soc|tell|rumor|exp)_[a-z0-9_]+\b')


def _sanitize_prose_for_prompt(text: str) -> str:
    """Ensure opaque Society Sim site/actor/event IDs never enter NPC dialogue prompts."""
    out = ' '.join(str(text or '').split())
    for code, label in _SITE_LABELS.items():
        out = out.replace(code, label)
    out = _ACTOR_ID_LOCAL_RE.sub('a local contact', out)
    out = _ACTOR_ID_VISITOR_RE.sub('a visitor', out)
    out = _EVENT_TOKEN_RE.sub('', out)
    out = re.sub(r'\(\s*\)', '', out)
    return ' '.join(out.split())


def _norm_npc_key(raw: str) -> str:
    return sanitize_npc_key(str(raw or '').strip() or 'local')


def _norm_visitor_key(raw: str) -> str:
    return ' '.join(str(raw or 'visitor').strip().lower().split()) or 'visitor'


def build_hub_memory_manifest(*, world: str = 'hub_memory') -> dict:
    """Build a strictly domain-agnostic Society Sim `br2` manifest for hub NPC memory & social state."""
    return {
        'version': 1,
        'world': world,
        'provides': ['actorIds', 'witnesses'],
        'enable': ['identity', 'memory', 'retrieval', 'social', 'affect', 'chronicle'],
        'checkpointEncoding': 'br2',
        'compaction': {
            'retainObservations': 32,
            'retainTransfers': 16,
            'retainUses': 16,
        },
        'requiresCapabilities': {
            'social': 1,
            'affect': 1,
            'chronicle': 1,
            'sourcedDialogue': 1,
            'locklessCheckpointExport': 1,
        },
    }


def _neutral_site_for_pos(daemon, pos) -> str:
    """Map world geometry strictly inside the game lane onto a generic site token."""
    districts = getattr(daemon, 'districts', None) or {}
    if isinstance(pos, (list, tuple)) and len(pos) >= 2 and isinstance(districts, dict) and districts:
        try:
            px, py = float(pos[0]), float(pos[1])
            best_name, best_d = '', float('inf')
            for dname, dpt in districts.items():
                if isinstance(dpt, (list, tuple)) and len(dpt) >= 2:
                    d = math.hypot(float(dpt[0]) - px, float(dpt[1]) - py)
                    if d < best_d:
                        best_d, best_name = d, str(dname).lower()
            if any(w in best_name for w in ('market', 'vendor', 'bazaar')):
                return 'site_market'
            if any(w in best_name for w in ('cantina', 'tavern')):
                return 'site_cantina'
            if any(w in best_name for w in ('dock', 'port', 'frontier', 'outpost')):
                return 'site_dock'
        except (TypeError, ValueError):
            pass
    return 'site_plaza'


def _neutral_question(raw_question: str) -> str:
    low = str(raw_question or '').lower()
    tokens: list[str] = []
    for neutral_tok, triggers in _QUERY_TOPIC_MAP:
        if any(t in low for t in triggers):
            tokens.append(neutral_tok)
    if not tokens:
        tokens = ['threat', 'disturbance', 'plaza', 'aid', 'dispute', 'rumor']
    elif 'rumor' not in tokens:
        tokens.append('rumor')
    return ' '.join(tokens)[:120]


class HubMemoryAdapter:
    """Tracks hub public events, witness memory, social ties, and affect via Society Sim."""

    def __init__(
        self,
        daemon,
        *,
        cli_dll: Path | str | None = None,
        dotnet: str = 'dotnet',
        timeout_sec: float = 4.0,
    ) -> None:
        self.zone_id = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
        self.dotnet = str(dotnet or 'dotnet')
        self.timeout_sec = max(0.5, float(timeout_sec))
        self._lock = threading.RLock()

        state_root = Path(getattr(daemon, 'server_dir', Path('.')) or Path('.'))
        state_key = _safe_state_key(daemon, self.zone_id)
        self.state_dir = state_root / 'society_sim' / f'hub_{state_key}'
        self.manifest_path = self.state_dir / 'manifest.json'
        self.checkpoint_path = self.state_dir / 'world.sim'
        self.marker_path = self.state_dir / 'pair.json'

        self.degraded = False
        self.degraded_reason = ''
        self.client: SocietySimClient | None = None
        self.tick = 1
        self._ev_seq = 0

        self._npc_to_actor: dict[str, str] = {}
        self._actor_to_npc: dict[str, str] = {}
        self._visitor_to_actor: dict[str, str] = {}
        self._blocked_npc_keys: set[str] = set()
        self._seen_news_phases: dict[str, str] = {}
        self._registered_actors: set[str] = set()
        self._recent_event_ids: list[str] = []
        self._last_save_at = 0.0
        self._dirty = False

        # Sanitized telemetry
        self.events_observed = 0
        self.rumors_propagated = 0
        self.queries_served = 0
        self.opsec_blocked = 0
        self.saves_completed = 0
        self.quarantined_files: list[str] = []
        self.query_latencies_ms: list[float] = []

        self._sync_secret_roles(daemon)
        self._boot(daemon, cli_dll=cli_dll)

    def _next_id(self, prefix: str) -> str:
        self._ev_seq += 1
        clean = _SAFE_CODE_RE.sub('_', prefix.lower()).strip('_') or 'ev'
        return f'{clean}_{self.tick}_{self._ev_seq}'

    def _degrade(self, daemon, reason: str) -> None:
        if not self.degraded:
            self.degraded = True
            self.degraded_reason = str(reason)
            if daemon is not None and hasattr(daemon, '_log_admin'):
                daemon._log_admin(f'[SOCIETY-SIM-HUB] Disabled hub memory -> local cards ({reason}).')
        self.close()

    def _boot(self, daemon, *, cli_dll: Path | str | None = None) -> None:
        try:
            cfg_bin = str(getattr(getattr(daemon, 'config', None), 'society_sim_binary', '') or '')
            dll = Path(cli_dll) if cli_dll is not None else resolve_cli_dll(cfg_bin)
            if dll is None or not dll.is_file():
                self._degrade(daemon, 'SocietySim.Cli.dll unavailable')
                return

            if _checkpoint_lock_held(self.checkpoint_path):
                self._degrade(daemon, 'hub checkpoint slot .lock held by another active shard')
                return

            self.state_dir.mkdir(parents=True, exist_ok=True)
            self.manifest_path.write_text(
                json.dumps(build_hub_memory_manifest(), indent=2, allow_nan=False) + '\n',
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

            if expected_sha is not None and marker and isinstance(marker.get('host'), dict):
                self._restore_host_meta(marker['host'])
        except Exception as err:
            self._degrade(daemon, f'hub init failed: {err}')

    def _restore_host_meta(self, meta: dict) -> None:
        self.tick = max(1, _safe_int(meta.get('tick'), 1))
        self._ev_seq = max(self._ev_seq, _safe_int(meta.get('evSeq'), 0))
        raw_npcs = meta.get('npcToActor')
        if isinstance(raw_npcs, dict):
            for nk, aid in raw_npcs.items():
                if not str(nk or '').strip():
                    continue
                sk = _norm_npc_key(nk)
                sa = str(aid).strip()
                if sk and sa:
                    self._npc_to_actor[sk] = sa
                    self._actor_to_npc[sa] = sk
                    self._registered_actors.add(sa)
        raw_vis = meta.get('visitorToActor')
        if isinstance(raw_vis, dict):
            for vk, aid in raw_vis.items():
                if not str(vk or '').strip():
                    continue
                sv = _norm_visitor_key(vk)
                sa = str(aid).strip()
                if sv and sa:
                    self._visitor_to_actor[sv] = sa
                    self._registered_actors.add(sa)
        raw_recent = meta.get('recentEventIds')
        if isinstance(raw_recent, list):
            self._recent_event_ids = [str(x) for x in raw_recent if isinstance(x, str)][-64:]
        raw_seen = meta.get('seenNewsPhases')
        if isinstance(raw_seen, dict):
            for nk, nph in list(raw_seen.items())[-64:]:
                sk = str(nk or '').strip().lower()
                sp = str(nph or '').strip().lower()
                if sk and sp:
                    self._seen_news_phases[sk] = sp

    def _sync_secret_roles(self, daemon=None) -> None:
        legends = getattr(daemon, 'hub_legends', None) if daemon is not None else None
        if not isinstance(legends, dict):
            return
        for raw_tag, rec in legends.items():
            if not isinstance(rec, dict):
                continue
            role = str(rec.get('role') or '').strip().lower()
            raw_k = str(rec.get('tag') or raw_tag).strip()
            if role in OPSEC_BLOCKED_ROLES and raw_k:
                self._blocked_npc_keys.add(_norm_npc_key(raw_k))

    def _is_blocked_npc(self, npc_key: str, *, role: str = '', daemon=None) -> bool:
        if str(role or '').strip().lower() in OPSEC_BLOCKED_ROLES:
            if str(npc_key or '').strip():
                self._blocked_npc_keys.add(_norm_npc_key(npc_key))
            return True
        if not str(npc_key or '').strip():
            return False
        self._sync_secret_roles(daemon)
        return _norm_npc_key(npc_key) in self._blocked_npc_keys

    def _bind_registered_actor(self, aid: str, *, kind: str) -> None:
        cli = self.client
        assert cli is not None
        if aid in self._registered_actors:
            return
        cli.call('bindActor', actorId=aid, hostKey=aid, kind=kind, capabilities=['witness'])
        cli.call('registerActor', actorId=aid)
        self._registered_actors.add(aid)

    def ensure_npc(
        self,
        npc_key: str,
        *,
        display_label: str = '',
        kind: str = 'local',
        role: str = '',
        daemon=None,
    ) -> str:
        """Map a KotOR NPC key onto an opaque `local_NNNN` Society Sim actor and bind+register it."""
        _ = display_label
        clean_key = _norm_npc_key(npc_key)
        with self._lock:
            if self._is_blocked_npc(clean_key, role=role, daemon=daemon):
                raise ValueError(f'OPSEC secret NPC {clean_key} blocked from Society Sim')
            existing = self._npc_to_actor.get(clean_key)
            aid = existing or f'local_{len(self._npc_to_actor) + 1:04d}'
            if self.client is not None and not self.degraded:
                eff_kind = 'local' if kind not in ('local', 'merchant', 'leader', 'officer') else kind
                self._bind_registered_actor(aid, kind=eff_kind)
            if existing is None:
                self._npc_to_actor[clean_key] = aid
                self._actor_to_npc[aid] = clean_key
            return aid

    def ensure_visitor(self, player_name: str) -> str:
        """Map a KotOR player name onto an opaque `visitor_NNNN` Society Sim actor."""
        folded = _norm_visitor_key(player_name)
        with self._lock:
            existing = self._visitor_to_actor.get(folded)
            aid = existing or f'visitor_{len(self._visitor_to_actor) + 1:04d}'
            if self.client is not None and not self.degraded:
                self._bind_registered_actor(aid, kind='visitor')
            if existing is None:
                self._visitor_to_actor[folded] = aid
            return aid

    def record_public_event(
        self,
        *,
        event_kind: str,
        summary_code: str,
        witness_npc_keys: list[str] | tuple[str, ...],
        site_code: str = 'site_plaza',
        subject_player: str = '',
        cause_ids: list[str] | tuple[str, ...] = (),
        salience: int = 55,
        affect_kind: str = '',
        affect_intensity: int = 1,
        secret_tier: str = 'routine',
        daemon=None,
    ) -> dict | None:
        """Record a non-secret public event witnessed by explicit hub NPCs."""
        tier_norm = str(secret_tier or 'routine').strip().lower()
        if tier_norm in OPSEC_BLOCKED_TIERS:
            with self._lock:
                self.opsec_blocked += 1
            return None

        with self._lock:
            if self.degraded or self.client is None:
                return None
            clean_keys: list[str] = []
            seen_clean: set[str] = set()
            blocked_found = False
            for raw_k in (witness_npc_keys or ()):
                if not str(raw_k or '').strip():
                    continue
                nk = _norm_npc_key(raw_k)
                if self._is_blocked_npc(nk, daemon=daemon):
                    blocked_found = True
                    continue
                if nk not in seen_clean:
                    seen_clean.add(nk)
                    clean_keys.append(nk)
            if blocked_found and not clean_keys:
                self.opsec_blocked += 1
                return None
            if blocked_found:
                self.opsec_blocked += 1
            if not clean_keys:
                return None
            try:
                witness_pairs: list[tuple[str, str]] = []
                seen_aids: set[str] = set()
                for nk in clean_keys:
                    w_aid = self.ensure_npc(nk, daemon=daemon)
                    if w_aid not in seen_aids:
                        seen_aids.add(w_aid)
                        witness_pairs.append((nk, w_aid))
                witness_aids = sorted(seen_aids)
                subj_aid = self.ensure_visitor(subject_player) if str(subject_player or '').strip() else None
                site = site_code if site_code in _SITE_LABELS else 'site_plaza'
                code = str(summary_code or 'threat_active').strip().lower()
                template = _EVENT_SUMMARIES.get(code, 'A notable public event occurred at {site_label}.')
                text = template.format(site_label=_SITE_LABELS[site])
                kind_tok = _SAFE_CODE_RE.sub('_', str(event_kind or 'incident').lower()).strip('_') or 'incident'

                self.tick += 1
                ev_id = self._next_id('obs')
                chr_id = self._next_id('chr')

                obs_kwargs: dict = {
                    'eventId': ev_id,
                    'tick': self.tick,
                    'text': text,
                    'witnesses': witness_aids,
                    'site': site,
                    'kind': kind_tok,
                }
                if subj_aid is not None:
                    obs_kwargs['subject'] = subj_aid
                self.client.call('observe', **obs_kwargs)

                # Seed Social observation per witness so any witness can later `tell` peers cleanly.
                see_ids: dict[str, str] = {}
                for nk, w_aid in witness_pairs[:4]:
                    sid = self._next_id('see')
                    self.client.call(
                        'recordSocial',
                        eventId=sid,
                        tick=self.tick,
                        actorId=w_aid,
                        kind='see',
                        subject=(subj_aid or site),
                        predicate='status',
                        value=kind_tok,
                    )
                    see_ids[nk] = sid
                see_id = see_ids[witness_pairs[0][0]]

                if subj_aid is not None and kind_tok in ('aid', 'dispute'):
                    vis_soc_kind = 'help' if kind_tok == 'aid' else 'deception'
                    for _, w_aid in witness_pairs[:2]:
                        self.client.call(
                            'recordSocial',
                            eventId=self._next_id('soc'),
                            tick=self.tick,
                            actorId=subj_aid,
                            kind=vis_soc_kind,
                            other=w_aid,
                        )

                chr_actors = list(witness_aids)
                if subj_aid is not None and subj_aid not in chr_actors:
                    chr_actors.append(subj_aid)
                self.client.call(
                    'recordChronicle',
                    entryId=chr_id,
                    tick=self.tick,
                    kind=kind_tok,
                    salience=max(1, min(100, int(salience or 55))),
                    summary=text,
                    site=site,
                    actors=sorted(set(chr_actors)),
                    causeIds=sorted({str(c) for c in (cause_ids or ()) if str(c).strip()}),
                    evidenceIds=[ev_id],
                    witnesses=witness_aids,
                    visibility='witnessed',
                )

                if affect_kind in ('bereavement', 'insolvency', 'betrayal', 'hardship', 'rescue', 'recognition'):
                    intensity = max(1, min(3, int(affect_intensity or 1)))
                    for w_aid in witness_aids[:2]:
                        aff_kwargs: dict = {
                            'eventId': self._next_id('aff'),
                            'tick': self.tick,
                            'actorId': w_aid,
                            'kind': affect_kind,
                            'evidenceId': ev_id,
                            'site': site,
                            'intensity': intensity,
                        }
                        if subj_aid is not None:
                            aff_kwargs['otherActorId'] = subj_aid
                        self.client.call('recordAffect', **aff_kwargs)

                self._recent_event_ids.append(chr_id)
                del self._recent_event_ids[:-64]
                self.events_observed += 1
                self._dirty = True
                return {
                    'event_id': ev_id,
                    'chronicle_id': chr_id,
                    'see_id': see_id,
                    'see_ids': see_ids,
                    'witnesses': witness_aids,
                }
            except _RECOVERABLE_ERRORS as err:
                self._degrade(daemon, f'observe error: {err}')
                return None

    def propagate_witnessed_rumor(
        self,
        *,
        speaker_npc_key: str,
        recipient_npc_keys: list[str] | tuple[str, ...],
        origin_event_id: str,
        rumor_code: str = 'alert',
        site_code: str = 'site_plaza',
        social_kind: str = 'help',
        see_event_id: str = '',
        secret_tier: str = 'routine',
        daemon=None,
    ) -> dict | None:
        """Share a non-secret reported account from a witness NPC to peers (`$0` LLM calls)."""
        tier_norm = str(secret_tier or 'routine').strip().lower()
        if tier_norm in OPSEC_BLOCKED_TIERS:
            with self._lock:
                self.opsec_blocked += 1
            return None

        with self._lock:
            if self.degraded or self.client is None:
                return None
            sp_key = _norm_npc_key(speaker_npc_key)
            if self._is_blocked_npc(sp_key, daemon=daemon):
                self.opsec_blocked += 1
                return None
            rec_keys: list[str] = []
            blocked_rec = False
            for k in (recipient_npc_keys or ()):
                if not str(k or '').strip():
                    continue
                nk = _norm_npc_key(k)
                if nk == sp_key:
                    continue
                if self._is_blocked_npc(nk, daemon=daemon):
                    blocked_rec = True
                    continue
                rec_keys.append(nk)
            if blocked_rec:
                self.opsec_blocked += 1
            if not rec_keys:
                return None
            try:
                sp_aid = self.ensure_npc(sp_key, daemon=daemon)
                rec_aids = sorted({self.ensure_npc(rk, daemon=daemon) for rk in rec_keys if rk != sp_key})
                if not rec_aids:
                    return None
                site = site_code if site_code in _SITE_LABELS else 'site_plaza'
                text = _RUMOR_SUMMARIES.get(str(rumor_code or 'alert').lower(), _RUMOR_SUMMARIES['alert']).format(
                    site_label=_SITE_LABELS[site]
                )
                self.tick += 1
                rec_id = self._next_id('rumor')
                learn_kwargs: dict = {
                    'recordId': rec_id,
                    'domain': 'gossip',
                    'basis': 'reported',
                    'source': sp_aid,
                    'tick': self.tick,
                    'knownTo': rec_aids,
                    'text': text,
                }
                if origin_event_id:
                    learn_kwargs['originId'] = str(origin_event_id)
                self.client.call('learn', **learn_kwargs)

                skind = social_kind if social_kind in ('help', 'deception') else 'help'
                for r_aid in rec_aids[:4]:
                    if see_event_id:
                        self.client.call(
                            'recordSocial',
                            eventId=self._next_id('tell'),
                            tick=self.tick,
                            actorId=sp_aid,
                            kind='tell',
                            other=r_aid,
                            reference=str(see_event_id),
                        )
                    else:
                        self.client.call(
                            'recordSocial',
                            eventId=self._next_id('soc'),
                            tick=self.tick,
                            actorId=sp_aid,
                            kind=skind,
                            other=r_aid,
                        )
                self.rumors_propagated += len(rec_aids)
                self._dirty = True
                return {'record_id': rec_id, 'speaker': sp_aid, 'recipients': rec_aids}
            except _RECOVERABLE_ERRORS as err:
                self._degrade(daemon, f'rumor propagation error: {err}')
                return None

    def _pick_witness_keys(self, daemon, *, limit: int = 2) -> list[str]:
        legends = getattr(daemon, 'hub_legends', None)
        if not isinstance(legends, dict) or not legends:
            return []
        self._sync_secret_roles(daemon)
        keys: list[str] = []
        for raw_tag, rec in sorted(legends.items()):
            if not isinstance(rec, dict):
                continue
            raw_tag_str = str(rec.get('tag') or raw_tag).strip()
            role = str(rec.get('role') or '').strip().lower()
            if not raw_tag_str or role in OPSEC_BLOCKED_ROLES or raw_tag_str.lower().startswith('p2lead_'):
                continue
            nk = _norm_npc_key(raw_tag_str)
            if nk in self._blocked_npc_keys:
                continue
            keys.append(nk)
            if len(keys) >= limit:
                break
        return keys

    def on_world_event(self, daemon, *, kind: str, phase: str, pos=None, key: str = '') -> dict | None:
        """Record public shard news into Society Sim witnesses (`$0` LLM calls)."""
        with self._lock:
            if self.degraded or self.client is None:
                return None
            k_norm = str(key or '').strip().lower()
            plow = str(phase or '').strip().lower()
            if k_norm and self._seen_news_phases.get(k_norm) == plow:
                return None
            witnesses = self._pick_witness_keys(daemon, limit=2)
            if not witnesses:
                return None
            site = _neutral_site_for_pos(daemon, pos)
            klow = str(kind or '').lower()
            cleared = plow in ('fallen', 'gone', 'ended', 'cleared', 'quiet', *_WORLD_NEWS_END_WORDS)
            if klow == 'boss':
                code = 'threat_cleared' if cleared else 'threat_active'
                evk = 'threat'
                sal = 80
            elif klow == 'rift':
                code = 'disruption_cleared' if cleared else 'disruption_active'
                evk = 'disturbance'
                sal = 70
            else:
                code = 'disruption_cleared' if cleared else 'frontier_clash'
                evk = 'civic'
                sal = 60
            res = self.record_public_event(
                event_kind=evk,
                summary_code=code,
                witness_npc_keys=witnesses,
                site_code=site,
                salience=sal,
                affect_kind=('recognition' if cleared else ''),
                affect_intensity=1,
                secret_tier='routine',
                daemon=daemon,
            )
            if res is not None and k_norm:
                self._seen_news_phases[k_norm] = plow
                if len(self._seen_news_phases) > 64:
                    oldest = next(iter(self._seen_news_phases))
                    del self._seen_news_phases[oldest]
            return res

    def sync_world_news(self, daemon, items) -> int:
        """Propagate felt cross-shard world_news items (new or phase-changed) into hub witnesses."""
        if self.degraded or self.client is None or not items:
            return 0
        applied = 0
        with self._lock:
            for item in list(items)[:6]:
                if not isinstance(item, dict):
                    continue
                iid = str(item.get('id') or '').strip()
                phase = str(item.get('phase') or '').strip()
                if not iid or not phase:
                    continue
                if self._seen_news_phases.get(iid.lower()) == phase.lower():
                    continue
                res = self.on_world_event(
                    daemon,
                    kind=str(item.get('kind') or 'civic'),
                    phase=phase,
                    pos=item.get('pos'),
                    key=iid,
                )
                if res is not None:
                    applied += 1
        return applied

    def on_dialogue_interaction(
        self,
        daemon,
        *,
        npc_key: str,
        npc_role: str = '',
        player_name: str,
        tone: dict | None = None,
        applied_action: str = '',
        peer_keys: list[str] | tuple[str, ...] = (),
    ) -> dict | None:
        """Record public dialogue interaction outcome (never OPSEC secrets) and update peers."""
        if self._is_blocked_npc(npc_key, role=npc_role, daemon=daemon):
            with self._lock:
                self.opsec_blocked += 1
            return None
        t = tone or {}
        hostile = int(t.get('threat') or 0) > 0 or int(t.get('insult') or 0) > 0 or int(t.get('hostility') or 0) >= 35
        helpful = bool(applied_action and applied_action not in ('none', '')) or int(t.get('respect') or 0) > 0
        if not (hostile or helpful):
            return None
        code = 'public_dispute' if hostile else 'public_aid'
        aff_kind = 'hardship' if hostile else 'recognition'
        res = self.record_public_event(
            event_kind=('dispute' if hostile else 'aid'),
            summary_code=code,
            witness_npc_keys=[npc_key],
            site_code='site_plaza',
            subject_player=player_name,
            salience=(75 if hostile else 50),
            affect_kind=aff_kind,
            affect_intensity=(2 if hostile else 1),
            secret_tier='routine',
            daemon=daemon,
        )
        if res and peer_keys and hostile:
            sp_see_id = (res.get('see_ids') or {}).get(_norm_npc_key(npc_key), res.get('see_id', ''))
            self.propagate_witnessed_rumor(
                speaker_npc_key=npc_key,
                recipient_npc_keys=peer_keys,
                origin_event_id=res['event_id'],
                see_event_id=sp_see_id,
                rumor_code='public_dispute',
                social_kind='deception',
                secret_tier='routine',
                daemon=daemon,
            )
        return res

    def query_dialogue_context(
        self,
        npc_key: str,
        *,
        question: str,
        player_name: str = '',
        max_chars: int = 280,
        npc_role: str = '',
        daemon=None,
    ) -> dict | None:
        """On-demand read-only retrieval of witnessed/reported chronicle & affect for one NPC."""
        with self._lock:
            if self.degraded or self.client is None:
                return None
            if not str(npc_key or '').strip():
                return None
            if self._is_blocked_npc(npc_key, role=npc_role, daemon=daemon):
                self.opsec_blocked += 1
                return None
            clean_key = _norm_npc_key(npc_key)
            aid = self._npc_to_actor.get(clean_key)
            if not aid or aid not in self._registered_actors:
                return None
            t0 = time.perf_counter()
            try:
                vkey = _norm_visitor_key(player_name)
                cand_listener = self._visitor_to_actor.get(vkey) if str(player_name or '').strip() else None
                listener_aid = cand_listener if (cand_listener and cand_listener in self._registered_actors) else None
                q = _neutral_question(question)
                pkt_kwargs: dict = {
                    'actorId': aid,
                    'question': q,
                    'asOfTick': self.tick,
                    'limit': 3,
                    'maxBytes': 1024,
                }
                if listener_aid is not None:
                    pkt_kwargs['listenerId'] = listener_aid
                pkt = self.client.call('compileContext', **pkt_kwargs)
                aff_all = self.client.call('affectStatus', actorId=aid, asOfTick=self.tick)
                ch_view = self.client.call('chronicleStatus', view='actor', actorId=aid, asOfTick=self.tick, limit=3)
                soc_view = self.client.call('socialStatus', actorId=aid)

                evidence = pkt.get('evidence') or ()
                entries = ch_view.get('entries') or ()
                actors_aff = aff_all.get('actors') or ()
                mood = str(actors_aff[0].get('mood') or 'steady') if actors_aff else 'steady'
                rels = soc_view.get('relationships') or ()

                if not evidence and not entries and mood == 'steady' and not rels:
                    return None

                snippets: list[str] = []
                witnessed_count = 0
                reported_count = 0
                seen_texts: set[str] = set()
                for ev in evidence:
                    if str(ev.get('domain') or '').strip().lower() in ('intelligence', 'persona'):
                        continue
                    basis = str(ev.get('basis') or 'witnessed')
                    if basis == 'witnessed':
                        witnessed_count += 1
                    elif basis == 'reported':
                        reported_count += 1
                    txt = _sanitize_prose_for_prompt(ev.get('text') or '')
                    if txt and txt not in seen_texts:
                        seen_texts.add(txt)
                        snippets.append(f'[{basis}] {txt}')
                for ent in entries:
                    if len(snippets) >= 3:
                        break
                    basis = str(ent.get('basis') or 'witnessed')
                    txt = _sanitize_prose_for_prompt(ent.get('summary') or '')
                    if txt and txt not in seen_texts:
                        seen_texts.add(txt)
                        snippets.append(f'[{basis}] {txt}')

                if not snippets and mood == 'steady':
                    return None

                parts: list[str] = []
                if mood != 'steady':
                    parts.append(f'mood={mood}')
                if snippets:
                    parts.append('; '.join(snippets[:2]))
                summary = ' | '.join(parts) if parts else f'mood={mood}'
                cap = max(80, int(max_chars or 280))
                if len(summary) > cap:
                    summary = summary[: cap - 3].rstrip() + '...'

                self.queries_served += 1
                return {
                    'summary': summary,
                    'mood': mood,
                    'witnessed_count': witnessed_count,
                    'reported_count': reported_count,
                    'chronicle_count': len(entries),
                    'relationship_count': len(rels),
                    'llm_calls': 0,
                }
            except _RECOVERABLE_ERRORS as err:
                self._degrade(daemon, f'context query error: {err}')
                return None
            finally:
                dt_ms = (time.perf_counter() - t0) * 1000.0
                self.query_latencies_ms.append(dt_ms)
                if len(self.query_latencies_ms) > 256:
                    self.query_latencies_ms = self.query_latencies_ms[-256:]

    def save_checkpoint(self, *, now: float | None = None) -> dict | None:
        """Persist a paired `beginSave` Society Sim hub checkpoint and atomic host marker."""
        with self._lock:
            if self.degraded or self.client is None or not self.client.is_alive():
                return None
            ref_now = float(time.monotonic() if now is None else now)
            receipt = self.client.begin_save_durable(timeout_sec=12.0)
            sha = str(receipt.get('payloadSha256') or '')
            host_meta = {
                'tick': self.tick,
                'evSeq': self._ev_seq,
                'npcToActor': dict(self._npc_to_actor),
                'visitorToActor': dict(self._visitor_to_actor),
                'recentEventIds': list(self._recent_event_ids[-64:]),
                'seenNewsPhases': dict(list(self._seen_news_phases.items())[-64:]),
            }
            write_pair_marker(self.marker_path, payload_sha256=sha, host_meta=host_meta)
            self._last_save_at = ref_now
            self._dirty = False
            self.saves_completed += 1
            return receipt

    def maybe_save(self, now: float | None = None, *, min_interval_sec: float = 30.0, daemon=None) -> dict | None:
        """Flush paired checkpoint periodically when dirty; zero RPCs or disk I/O when clean/idle."""
        with self._lock:
            if self.degraded or self.client is None or not self._dirty:
                return None
            cur = float(time.monotonic() if now is None else now)
            if (cur - self._last_save_at) < float(min_interval_sec):
                return None
            try:
                return self.save_checkpoint(now=cur)
            except _RECOVERABLE_ERRORS as err:
                self._degrade(daemon, f'periodic checkpoint failed: {err}')
                return None

    def close(self) -> None:
        """Persist checkpoint cleanly if healthy and terminate child process."""
        with self._lock:
            cli = self.client
            if cli is None:
                return
            try:
                if self._dirty and not self.degraded and cli.is_alive():
                    try:
                        self.save_checkpoint()
                    except _RECOVERABLE_ERRORS:
                        pass
            finally:
                self.client = None
                cli.close()

    def snapshot(self) -> dict:
        """Return sanitized JSON-serializable telemetry (zero machine paths or raw names)."""
        with self._lock:
            lats = sorted(self.query_latencies_ms)
            n = len(lats)
            p50 = lats[n // 2] if n else 0.0
            p95 = lats[min(n - 1, int(n * 0.95))] if n else 0.0
            return {
                'zone_id': self.zone_id,
                'degraded': bool(self.degraded),
                'degraded_reason': self.degraded_reason,
                'tick': self.tick,
                'npcs_tracked': len(self._npc_to_actor),
                'visitors_tracked': len(self._visitor_to_actor),
                'events_observed': self.events_observed,
                'rumors_propagated': self.rumors_propagated,
                'queries_served': self.queries_served,
                'opsec_blocked': self.opsec_blocked,
                'saves_completed': self.saves_completed,
                'query_latency_ms': {'p50': round(p50, 3), 'p95': round(p95, 3), 'samples': n},
                'quarantined_files': list(self.quarantined_files),
            }
