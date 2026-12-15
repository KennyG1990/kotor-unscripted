"""SandboxAiRouter: the server's model calls (Player2 or OpenRouter) for NPCs, councils and quests."""
from __future__ import annotations

from pathlib import Path
import collections
import concurrent.futures
import os
import threading
import time
from .. import backend
from ..registration import project_game_id
from .. import locker as locker_mod

from .config import (
    SandboxServerConfig,
    load_server_config,
    save_server_config,
)
from .constants import DEFAULT_PROJECT_GAME_ID


def _project_game_client_id(root):
    return project_game_id(root) or DEFAULT_PROJECT_GAME_ID


def _resolve_openrouter_key(root, explicit_key=''):
    key = str(explicit_key or '').strip()
    if key:
        return key
    env_key = str(os.environ.get('OPENROUTER_API_KEY') or '').strip()
    if env_key:
        return env_key
    try:
        via = locker_mod.route('openrouter', root)
        if via and via.key:
            return via.key
    except Exception:
        pass
    kept_key, _ = backend.openrouter_choice(root)
    return kept_key

class HourlyCapError(RuntimeError):
    """Raised when a server AI call exceeds the hourly call allowance."""


class SandboxAiRouter:
    """Routes dedicated server NPC queries & ping checks across OpenRouter (with fallbacks) or Player2.

    Supports non-blocking bounded background execution (`submit_async` / `drain_completed`) so live
    LLM calls never stall shard combat, Medbay evacuations, or cluster `step()` ticks (`MMO-BUG-10`).
    """

    def __init__(self, root, config: SandboxServerConfig, *, explicit_key='', client_factory=None,
                 ai_cooldown_sec: float = 3.5, max_workers: int = 4, call_budget=None):
        self.root = Path(root)
        self.config = config.clean()
        self.explicit_key = str(explicit_key or '').strip()
        self._custom_client_factory = client_factory is not None
        if client_factory is None:
            from ..player2 import Player2Client
            self.client_factory = Player2Client
        else:
            self.client_factory = client_factory
        self._call_budget = call_budget
        self._embed_cache = collections.OrderedDict()
        self._embed_cache_max = 512
        self.game_client_id = _project_game_client_id(self.root)
        self.ai_cooldown_sec = max(0.0, float(ai_cooldown_sec))
        self._max_workers = max(1, min(8, int(max_workers or 4)))
        self._async_lock = threading.RLock()
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self._max_workers,
            thread_name_prefix='sbx_ai',
        )
        self._inflight = {}         # (player_lower, kind_lower) -> dict(token, submitted_at, timeout_sec, fallback, callback)
        self._completed = collections.deque()
        self._player_cooldowns = {} # player_lower -> monotonic_ready_at
        self._closed = False
        self._health_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix='p2_health')
        self._health_pending = None
        self._last_health = float('-inf')
        self._health_status = 'idle'
        self._call_timestamps = {
            'npc': collections.deque(),
            'council': collections.deque(),
        }
        self._npcCalls = {
            'attempted': 0,
            'executed': 0,
            'fallback': 0,
            'capped': 0,
            'errors': 0,
            'council_executed': 0,
            'council_fallback': 0,
            'skip_reasons': {},
            'calls_by_name': {},
        }

    def has_hourly_room(self, kind: str = 'npc', *, cap: int | None = None, now: float | None = None) -> bool:
        """Read-only check whether the sliding 3600s hourly allowance still has capacity."""
        k = 'council' if str(kind).strip().lower() == 'council' else 'npc'
        ts = time.monotonic() if now is None else float(now)
        if cap is None:
            limit = int(self.config.council_max_llm_calls_per_hour if k == 'council' else self.config.max_llm_calls_per_hour)
        else:
            limit = max(0, int(cap))
        with self._async_lock:
            dq = self._call_timestamps.get(k)
            if dq is None:
                return limit > 0
            while dq and (ts - dq[0]) >= 3600.0:
                dq.popleft()
            return limit > 0 and len(dq) < limit

    def _reserve_llm_call(self, kind: str = 'npc', *, cap: int | None = None,
                          now: float | None = None) -> tuple[bool, str, float | None]:
        """Reserve one hourly call slot (`SPEC-409 §1b`) and return `(allowed, reason, stamp)`."""
        k = 'council' if str(kind).strip().lower() == 'council' else 'npc'
        ts = time.monotonic() if now is None else float(now)
        if cap is None:
            limit = int(self.config.council_max_llm_calls_per_hour if k == 'council' else self.config.max_llm_calls_per_hour)
        else:
            limit = max(0, int(cap))
        with self._async_lock:
            self._npcCalls['attempted'] = int(self._npcCalls['attempted']) + 1
            dq = self._call_timestamps.setdefault(k, collections.deque())
            while dq and (ts - dq[0]) >= 3600.0:
                dq.popleft()
            if limit <= 0 or len(dq) >= limit:
                self._npcCalls['capped'] = int(self._npcCalls['capped']) + 1
                self._npcCalls['fallback'] = int(self._npcCalls['fallback']) + 1
                reasons = self._npcCalls['skip_reasons']
                rkey = f'{k}:capped'
                reasons[rkey] = int(reasons.get(rkey, 0)) + 1
                return False, 'hourly_cap_reached', None
            dq.append(ts)
            if k == 'council':
                self._npcCalls['council_executed'] = int(self._npcCalls['council_executed']) + 1
            else:
                self._npcCalls['executed'] = int(self._npcCalls['executed']) + 1
            return True, 'ok', ts

    def allow_llm_call(self, kind: str = 'npc', *, cap: int | None = None, now: float | None = None) -> tuple[bool, str]:
        """Enforce server-wide hourly Joule/call limits (`SPEC-409 §1b`) using a 3600s sliding window."""
        ok, reason, _ = self._reserve_llm_call(kind, cap=cap, now=now)
        return ok, reason

    def refund_llm_call(self, kind: str | None, stamp: float | None) -> None:
        """Return an unused hourly slot when local CallBudget or missing credentials rejected the call."""
        if stamp is None or kind is None:
            return
        k = 'council' if str(kind).strip().lower() == 'council' else 'npc'
        with self._async_lock:
            dq = self._call_timestamps.get(k)
            if dq is not None:
                for idx in range(len(dq) - 1, -1, -1):
                    if dq[idx] == stamp:
                        del dq[idx]
                        break
            if k == 'council':
                self._npcCalls['council_executed'] = max(0, int(self._npcCalls['council_executed']) - 1)
            else:
                self._npcCalls['executed'] = max(0, int(self._npcCalls['executed']) - 1)

    def _maybe_refund_on_error(self, kind: str | None, stamp: float | None, err: Exception) -> None:
        from ..budget import OverBudget
        from ..player2 import Player2Error
        if isinstance(err, OverBudget) or (isinstance(err, Player2Error) and not getattr(err, 'answered', True)):
            self.refund_llm_call(kind, stamp)

    def record_fallback(self, kind: str = 'npc', reason: str = 'offline') -> None:
        k = 'council' if str(kind).strip().lower() == 'council' else 'npc'
        with self._async_lock:
            if k == 'council':
                self._npcCalls['council_fallback'] = int(self._npcCalls['council_fallback']) + 1
            self._npcCalls['fallback'] = int(self._npcCalls['fallback']) + 1
            reasons = self._npcCalls['skip_reasons']
            rkey = f'{k}:{str(reason or "offline")[:32]}'
            reasons[rkey] = int(reasons.get(rkey, 0)) + 1

    def ai_telemetry_snapshot(self, *, now: float | None = None) -> dict:
        ts = time.monotonic() if now is None else float(now)
        with self._async_lock:
            for dq in self._call_timestamps.values():
                while dq and (ts - dq[0]) >= 3600.0:
                    dq.popleft()
            return {
                'player2_health': self._health_status,
                'attempted': int(self._npcCalls['attempted']),
                'executed': int(self._npcCalls['executed']),
                'fallback': int(self._npcCalls['fallback']),
                'capped': int(self._npcCalls['capped']),
                'errors': int(self._npcCalls['errors']),
                'council_executed': int(self._npcCalls['council_executed']),
                'council_fallback': int(self._npcCalls['council_fallback']),
                'npc_calls_last_hour': len(self._call_timestamps.get('npc') or ()),
                'council_calls_last_hour': len(self._call_timestamps.get('council') or ()),
                'max_llm_calls_per_hour': int(self.config.max_llm_calls_per_hour),
                'council_max_llm_calls_per_hour': int(self.config.council_max_llm_calls_per_hour),
                'skip_reasons': dict(self._npcCalls['skip_reasons']),
                'calls_by_name': dict(self._npcCalls['calls_by_name']),
            }

    def heartbeat(self, clients, *, now=None):
        """At most one local health request a minute for the entire active cluster."""
        if self.config.ai_provider != 'player2' or self.game_client_id == DEFAULT_PROJECT_GAME_ID:
            return False
        if not any(c.get('welcomed') and (c.get('guest') or {}).get('id') for c in clients):
            return False
        ts = time.monotonic() if now is None else float(now)
        with self._async_lock:
            if self._closed or ts - self._last_health < 60:
                return False
            if self._health_pending is not None and not self._health_pending.done():
                return False
            self._last_health = ts
            self._health_status = 'pending'
            self._health_pending = self._health_executor.submit(self._check_health)
            return True

    def _check_health(self):
        with self._async_lock:
            if self._closed or self.config.ai_provider != 'player2':
                self._health_status = 'idle'
                return
        try:
            client = self.client_factory(self.game_client_id, route=backend.player2_route(), root=self.root)
            client.health()
            result = 'reachable'
        except Exception as exc:
            # No raw exception text or credentials in public server diagnostics.
            result = type(exc).__name__
        with self._async_lock:
            self._health_status = result

    def has_live_backend(self) -> bool:
        """Return True when a live AI route (or test client factory) is active for async dispatch."""
        if self._custom_client_factory:
            return True
        if self.config.ai_provider == 'player2':
            return True
        return bool(_resolve_openrouter_key(self.root, self.explicit_key))

    def inflight_count(self) -> int:
        with self._async_lock:
            return len(self._inflight)

    def submit_async(self, player_name: str, request_kind: str, fn, callback, *,
                     fallback=None, timeout_sec: float = 12.0,
                     bypass_cooldown: bool = False, now: float | None = None) -> tuple[bool, str]:
        """Submit a blocking LLM call to the bounded background worker pool without stalling tick loops."""
        ts = time.monotonic() if now is None else float(now)
        p_key = str(player_name or 'server').strip().lower() or 'server'
        k_key = str(request_kind or 'npc').strip().lower() or 'npc'
        req_key = (p_key, k_key)
        with self._async_lock:
            if self._closed:
                return False, 'closed'
            if req_key in self._inflight:
                return False, 'in_flight'
            cd_until = float(self._player_cooldowns.get(p_key, 0.0))
            if not bypass_cooldown and ts < cd_until:
                return False, 'cooldown'
            self._player_cooldowns[p_key] = ts + self.ai_cooldown_sec
            token = object()
            self._inflight[req_key] = dict(
                token=token,
                submitted_at=ts,
                timeout_sec=max(0.05, float(timeout_sec)),
                fallback=fallback,
                callback=callback,
            )

        def _worker():
            try:
                out = fn()
            except Exception:
                out = fallback
            with self._async_lock:
                self._completed.append((req_key, token, out, callback))

        try:
            self._executor.submit(_worker)
        except Exception:
            with self._async_lock:
                self._inflight.pop(req_key, None)
            return False, 'executor_unavailable'
        return True, 'queued'

    def drain_completed(self, *, now: float | None = None, max_items: int = 16) -> int:
        """Invoke completed or timed-out AI callbacks safely on the main server thread."""
        ts = time.monotonic() if now is None else float(now)
        ready = []
        with self._async_lock:
            timed_out_keys = [
                rk for rk, info in self._inflight.items()
                if (ts - float(info['submitted_at'])) >= float(info['timeout_sec'])
            ]
            for rk in timed_out_keys:
                info = self._inflight.pop(rk, None)
                if info and callable(info.get('callback')):
                    ready.append((info['callback'], info.get('fallback')))
            count = 0
            while self._completed and count < max_items:
                req_key, token, payload, cb = self._completed.popleft()
                cur = self._inflight.get(req_key)
                if cur is None or cur.get('token') is not token:
                    continue
                self._inflight.pop(req_key, None)
                if callable(cb):
                    ready.append((cb, payload if payload is not None else cur.get('fallback')))
                count += 1
        for cb, payload in ready:
            try:
                cb(payload)
            except Exception:
                pass
        return len(ready)

    def prune_cooldowns(self, *, now: float | None = None) -> int:
        """Remove expired per-player cooldown timestamps without disturbing active cooldowns."""
        ts = time.monotonic() if now is None else float(now)
        removed = 0
        with self._async_lock:
            expired = [k for k, v in self._player_cooldowns.items() if float(v or 0.0) <= ts]
            for k in expired:
                self._player_cooldowns.pop(k, None)
                removed += 1
        return removed

    def shutdown(self, wait: bool = False):
        with self._async_lock:
            if self._closed:
                return
            self._closed = True
            self._inflight.clear()
            self._completed.clear()
        self._health_executor.shutdown(wait=wait, cancel_futures=True)
        try:
            self._executor.shutdown(wait=wait, cancel_futures=True)
        except TypeError:
            self._executor.shutdown(wait=wait)

    def _invoke_client_structured(self, client, messages, name, schema, check, *, max_tokens, wait,
                                  failed, cap_kind, budgeted, budget_who, trace_extra):
        if budgeted and callable(getattr(client, '_structured', None)):
            active_budget = self._call_budget
            if active_budget is None and self.config.ai_provider == 'player2' and getattr(client, 'live', False):
                from ..budget import day_budget
                active_budget = day_budget(self.root)
            if active_budget is not None:
                client = active_budget.guard(client, budget_who)
        meta = {'surface': 'sandbox', 'provider': self.config.ai_provider, 'cap_kind': cap_kind or 'none'}
        if isinstance(trace_extra, dict) and trace_extra:
            meta.update(trace_extra)
        try:
            client.trace_extra = meta
        except Exception:
            pass
        if callable(getattr(client, '_structured', None)):
            return client._structured(
                messages, name, schema, 'sandbox', check,
                temperature=self.config.temperature, max_tokens=max_tokens,
                failed=failed, wait=wait,
            )
        return client._structured_call(
            messages, name, schema, 'sandbox', check,
            temperature=self.config.temperature, max_tokens=max_tokens,
            failed=failed, wait=wait,
        )

    def _call_structured(self, messages, name, schema, check, *, max_tokens=220, wait=15,
                         cap_kind='npc', cap_limit=None, cap_prechecked=False, budgeted=True,
                         budget_who='sandbox', trace_extra=None):
        from ..budget import OverBudget
        from ..player2 import Player2Error
        reserved_stamp = None
        if cap_kind is not None and not cap_prechecked:
            allowed, cap_reason, reserved_stamp = self._reserve_llm_call(cap_kind, cap=cap_limit)
            if not allowed:
                raise HourlyCapError(cap_reason)
        with self._async_lock:
            by_name = self._npcCalls['calls_by_name']
            cname = str(name or 'unknown')
            by_name[cname] = int(by_name.get(cname, 0)) + 1

        try:
            if self.config.ai_provider == 'player2':
                client = self.client_factory(self.game_client_id, route=backend.player2_route(), root=self.root)
                out = self._invoke_client_structured(
                    client, messages, name, schema, check,
                    max_tokens=max_tokens, wait=wait,
                    failed='Player2 server AI call failed.',
                    cap_kind=cap_kind, budgeted=budgeted, budget_who=budget_who, trace_extra=trace_extra,
                )
                used = getattr(client, 'last_model', None) or 'player2/app-default'
                return out, used, False

            key = _resolve_openrouter_key(self.root, self.explicit_key)
            if not key:
                err = Player2Error('No OpenRouter API key configured (set OPENROUTER_API_KEY or save key in Locker).')
                err.answered = False
                err.status = 'no_key'
                raise err
            models_to_try = [self.config.primary_model] + [
                m for m in self.config.fallback_models if m != self.config.primary_model
            ]
            last_err = None
            for idx, model_slug in enumerate(models_to_try):
                route = backend.openrouter_route(
                    key, model_slug, usd_hour_cap=self.config.usd_hour_cap, root=str(self.root)
                )
                client = self.client_factory(self.game_client_id, route=route, root=self.root)
                try:
                    out = self._invoke_client_structured(
                        client, messages, name, schema, check,
                        max_tokens=max_tokens, wait=wait,
                        failed=f'OpenRouter model {model_slug} failed.',
                        cap_kind=cap_kind, budgeted=budgeted, budget_who=budget_who, trace_extra=trace_extra,
                    )
                    return out, (getattr(client, 'last_model', None) or model_slug), idx > 0
                except Player2Error as err:
                    last_err = err
                    if isinstance(err, OverBudget) or getattr(err, 'status', None) in (401, 402, 'no_key'):
                        raise
                    continue
            raise last_err or Player2Error('All OpenRouter server models failed.')
        except Exception as err:
            if reserved_stamp is not None:
                self._maybe_refund_on_error(cap_kind, reserved_stamp, err)
            raise

    def ping(self):
        """Perform a live AI round-trip (trying fallbacks on OpenRouter errors) and measure latency."""
        began = time.monotonic()
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                connected=dict(type='boolean'),
                greeting=dict(type='string', minLength=3, maxLength=140),
            ),
            required=['connected', 'greeting'],
        )
        messages = [
            dict(role='system', content='You are the KotOR Galaxy Server responder. Reply strictly in JSON.'),
            dict(role='user', content='Ping check: set connected=true and a short in-universe greeting.'),
        ]
        try:
            res, model_used, fallback_used = self._call_structured(
                messages,
                'sandbox_server_ping',
                schema,
                lambda v: dict(connected=bool(v['connected']), greeting=str(v['greeting']).strip()),
                max_tokens=100,
                wait=12,
                cap_kind=None,
                budgeted=False,
            )
            latency_ms = max(1, int(round((time.monotonic() - began) * 1000)))
            fb_note = ' (via fallback)' if fallback_used else ''
            return dict(
                ok=True,
                provider=self.config.ai_provider,
                model_used=model_used,
                fallback_used=fallback_used,
                latency_ms=latency_ms,
                greeting=res['greeting'],
                message=f"Yep, connected! {self.config.ai_provider} ({model_used}){fb_note} replied in {latency_ms} ms.",
            )
        except Exception as err:
            return dict(
                ok=False,
                provider=self.config.ai_provider,
                model_used='',
                fallback_used=False,
                latency_ms=max(1, int(round((time.monotonic() - began) * 1000))),
                error=str(err),
                message=f'AI ping failed: {err}',
            )

    def generate_npc_interaction(self, npc_role, player_name, player_level, player_rank, speech, zone_label):
        """Return bounded NPC speech + optional quest contract, with deterministic offline fallback."""
        fallback = dict(
            reply=(
                f"{zone_label} stays restless, {player_name} ({player_rank}, Lv {player_level}). "
                f"Speak to faction recruiters at their HQs, or check the job board, to forge your path."
            ),
            quest_kind='hunt_camp' if ('bounty' in str(npc_role) or 'officer' in str(npc_role)) else 'none',
            quest_title='Thin the Perimeter Hostiles' if ('bounty' in str(npc_role) or 'officer' in str(npc_role)) else '',
            target_count=3 if ('bounty' in str(npc_role) or 'officer' in str(npc_role)) else 0,
        )
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                reply=dict(type='string', minLength=8, maxLength=220),
                quest_kind=dict(type='string', enum=['none', 'hunt_camp', 'slay_champion']),
                quest_title=dict(type='string', maxLength=64),
                target_count=dict(type='integer', minimum=0, maximum=8),
            ),
            required=['reply', 'quest_kind', 'quest_title', 'target_count'],
        )
        sys_prompt = (
            f"You are NPC ({npc_role}) on {zone_label} in Star Wars KotOR Persistent Galaxy Server. "
            f"Addressing {player_name} (Rank: {player_rank}, Level {player_level}; Jedi/Sith Force Trial unlock is Lv {self.config.jedi_unlock_level}). "
            f"Never mention chat commands; direct hopefuls to HQ faction recruiters for lore induction. "
            f"Reply in 1-2 crisp in-universe sentences. Only assign quest_kind 'hunt_camp' or 'slay_champion' if asked for work."
        )
        allowed, cap_reason, cap_stamp = self._reserve_llm_call('npc')
        if not allowed:
            fb = dict(fallback)
            fb['capped'] = True
            fb['skip_reason'] = cap_reason
            return fb
        try:
            out, _, _ = self._call_structured(
                [dict(role='system', content=sys_prompt), dict(role='user', content=str(speech or 'Any work around here?')[:200])],
                'sandbox_npc_chat',
                schema,
                lambda v: dict(
                    reply=' '.join(str(v['reply']).split())[:220],
                    quest_kind=v['quest_kind'],
                    quest_title=' '.join(str(v['quest_title']).split())[:64],
                    target_count=int(v['target_count']),
                ),
                max_tokens=180,
                wait=10,
                cap_kind='npc',
                cap_prechecked=True,
            )
            return out
        except Exception as err:
            self._maybe_refund_on_error('npc', cap_stamp, err)
            with self._async_lock:
                self._npcCalls['errors'] = int(self._npcCalls['errors']) + 1
            self.record_fallback('npc', 'call_error')
            return fallback

    def run_grounded_npc_turn(self, dossier: dict, speech: str, *, fallback: dict,
                              max_tokens: int = 240, wait: int = 25, compiled_prompt: str = '') -> dict:
        """Run a PDVA-grounded NPC dialogue turn against Player2 or OpenRouter using canonical state dossier."""
        from ..ailive_decisions import TONE_VALUES
        offers = dossier.get('available_offers') or []
        max_offer_idx = max(0, len(offers) - 1)
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                reply=dict(type='string', minLength=6, maxLength=220),
                npc_bark=dict(type='string', maxLength=96),
                proposed_action=dict(
                    type='string',
                    enum=[
                        'none',
                        'start_induction',
                        'complete_induction',
                        'offer_storylet',
                        'check_turnin',
                        'open_board',
                        'reveal_lore_lead',
                        'accept_offer',
                        'counter_offer',
                        'refuse_offer',
                        'dispatch_contract',
                        'adjust_local_tariff',
                        'share_intel',
                        'guard_secret',
                        'issue_local_bounty',
                        'call_guards',
                    ],
                ),
                offer_index=dict(type='integer', minimum=-1, maximum=max_offer_idx),
                mood=dict(type='string', enum=['respectful', 'cautious', 'hostile', 'warm', 'conspiratorial']),
                player_tone=dict(type='string', enum=list(TONE_VALUES)),
            ),
            required=['reply', 'npc_bark', 'proposed_action', 'offer_index', 'mood', 'player_tone'],
        )
        npc = dossier.get('npc') or {}
        player = dossier.get('player') or {}
        ind = dossier.get('induction_status') or {}
        active_lines = '\n'.join(
            f"- [{q.get('archetype')}] {q.get('title')} | stage={q.get('stage_label')} | has_item={q.get('has_required_item')}"
            for q in (dossier.get('active_quests') or ())
        ) or '- None active'
        offer_lines = '\n'.join(
            f"- {idx}: [{o.get('quest_tier')}/{o.get('archetype')}] {o.get('title')}"
            for idx, o in enumerate(offers)
        ) or '- None on board'
        mem_lines = '; '.join(npc.get('memory') or ()) or 'First meeting.'
        deed_lines = '; '.join(player.get('recent_deeds') or ()) or 'No major deeds recorded yet.'
        nemesis_lines = ', '.join(player.get('active_nemeses') or ()) or 'None'
        base_prompt = compiled_prompt.strip() if str(compiled_prompt or '').strip() else (
            f"You are {npc.get('name')} ({npc.get('title')}, role={npc.get('role')}, faction={npc.get('faction_id') or 'Independent'}) "
            f"in {dossier.get('zone_label')} ({dossier.get('planet')}).\n"
            f"PLAYER DOSSIER (CANONICAL SERVER TRUTH — NEVER CONTRADICT):\n"
            f"- Name={player.get('name')}, Lv={player.get('level')}, Class={player.get('class_key')}, Align={player.get('alignment_band')}, "
            f"Act={player.get('act_title')}\n"
            f"- Affiliations={', '.join(player.get('affiliations') or ()) or 'Unaligned'} | RivalConflicts={', '.join(player.get('rival_conflicts') or ()) or 'None'}\n"
            f"- Deeds: {deed_lines} | Nemeses: {nemesis_lines} | Past Memory With You: {mem_lines}\n"
            f"- Faction Induction State Here: {ind.get('status')} ({ind.get('detail')})\n"
            f"ACTIVE QUESTS:\n{active_lines}\nAVAILABLE OFFERS HERE:\n{offer_lines}\n"
            f"{(str(dossier.get('area_text') or '') + chr(10)) if dossier.get('area_text') else ''}"
            f"RULES: Reply in 1-2 vivid in-character KotOR sentences matching exact deeds/alignment/faction state. "
            f"FIRST-PERSON SPOKEN DIALOGUE ONLY (no third-person narration or *actions*, max 135 chars). "
            f"NEVER mention chat commands or invent quests outside ACTIVE/AVAILABLE. "
            f"Pick `proposed_action` strictly from the enum; validator will reject impossible actions."
        )
        sys_prompt = (
            base_prompt
            + "\nSet `player_tone` to the player's tone: threatening (any threat/ultimatum, even veiled), "
            + "hostile (insult/contempt), transactional (bargain/bribe), respectful (courtesy/honor), or neutral."
        )
        allowed, cap_reason, cap_stamp = self._reserve_llm_call('npc')
        if not allowed:
            fb = dict(fallback)
            fb['capped'] = True
            fb['skip_reason'] = cap_reason
            return fb

        def _check_pdva(v):
            pt = str(v.get('player_tone') or '').strip().lower()
            out_row = dict(
                reply=' '.join(str(v['reply']).split())[:220],
                npc_bark=' '.join(str(v.get('npc_bark') or '').split())[:96],
                proposed_action=str(v.get('proposed_action') or 'none'),
                offer_index=int(v.get('offer_index', -1)),
                mood=str(v.get('mood') or 'cautious'),
            )
            if pt in TONE_VALUES:
                out_row['player_tone'] = pt
            return out_row

        try:
            out, _, _ = self._call_structured(
                [
                    dict(role='system', content=sys_prompt),
                    dict(role='user', content=str(speech or 'What guidance do you have for me?')[:220]),
                ],
                'sandbox_grounded_npc_pdva',
                schema,
                _check_pdva,
                max_tokens=max_tokens,
                wait=wait,
                cap_kind='npc',
                cap_prechecked=True,
            )
            return out
        except Exception as err:
            self._maybe_refund_on_error('npc', cap_stamp, err)
            with self._async_lock:
                self._npcCalls['errors'] = int(self._npcCalls['errors']) + 1
            self.record_fallback('npc', 'call_error')
            return fallback

    def run_council_sitting(self, picture: dict, legal_moves: list[dict], *, fallback: dict,
                            max_tokens: int = 220, wait: int = 20) -> dict:
        """Run one batched LLM Faction Council strategic sitting (`AILIVE-3`), bounded by council cap."""
        if not legal_moves or not self.has_live_backend():
            self.record_fallback('council', 'offline_or_empty')
            return dict(fallback)
        allowed, cap_reason, cap_stamp = self._reserve_llm_call('council', cap=self.config.council_max_llm_calls_per_hour)
        if not allowed:
            fb = dict(fallback)
            fb['capped'] = True
            fb['skip_reason'] = cap_reason
            return fb

        move_enums = sorted({str(m.get('move') or '') for m in legal_moves if m.get('move')})
        if not move_enums:
            self.refund_llm_call('council', cap_stamp)
            self.record_fallback('council', 'no_moves')
            return dict(fallback)
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                chosen_move=dict(type='string', enum=move_enums),
                target_zone=dict(type='string', maxLength=32),
                target_faction=dict(type='string', maxLength=32),
                casus_belli=dict(type='string', minLength=8, maxLength=150),
            ),
            required=['chosen_move', 'target_zone', 'target_faction', 'casus_belli'],
        )
        move_lines = '\n'.join(
            f"- move={m.get('move')} | zone={m.get('target_zone', '')} | rival={m.get('target_faction', '')} | note={m.get('summary', '')}"
            for m in legal_moves[:8]
        )
        sys_prompt = (
            f"You convene the {picture.get('faction_name', 'Faction')} High Council in Star Wars KotOR.\n"
            f"FACTUAL GALAXY CENSUS (IMMUTABLE STATE):\n"
            f"{picture.get('strat_picture_text', '')}\n"
            f"LEGAL MOVES:\n{move_lines}\n"
            f"Pick one legal move and write a crisp in-character `casus_belli` reason (ASCII <= 120 chars)."
        )
        try:
            out, model_used, _ = self._call_structured(
                [
                    dict(role='system', content=sys_prompt),
                    dict(role='user', content='Issue the Council decree now.'),
                ],
                'sandbox_ailive_council_sitting',
                schema,
                lambda v: dict(
                    chosen_move=str(v['chosen_move']).strip(),
                    target_zone=str(v.get('target_zone') or '').strip().lower()[:32],
                    target_faction=str(v.get('target_faction') or '').strip().lower()[:32],
                    casus_belli=' '.join(str(v['casus_belli']).split())[:150],
                ),
                max_tokens=max_tokens,
                wait=wait,
                cap_kind='council',
                cap_prechecked=True,
            )
            out['source'] = self.config.ai_provider
            out['model'] = model_used
            return out
        except Exception as err:
            self._maybe_refund_on_error('council', cap_stamp, err)
            with self._async_lock:
                self._npcCalls['errors'] = int(self._npcCalls['errors']) + 1
            self.record_fallback('council', 'call_error')
            return dict(fallback)

    def voice_hub_greeting(self, packet: dict, *, fallback: dict,
                           max_tokens: int = 160, wait: int = 25) -> dict:
        """Have Player2/OpenRouter voice a hub greeter meeting a newcomer, naming only places on the area card."""
        began = time.monotonic()
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                spoken=dict(type='string', minLength=6, maxLength=170),
                npc_bark=dict(type='string', maxLength=72),
            ),
            required=['spoken', 'npc_bark'],
        )
        pl = packet.get('player') or {}
        picks = str(packet.get('newcomer_text') or '').strip()
        point_to = (f"point them to these places a newcomer needs, with their directions: {picks}." if picks
                    else 'point them to two or three places a newcomer needs, with the directions given.')
        sys_prompt = (
            f"ROLEPLAY: YOU are {packet.get('speaker_name')}, {packet.get('speaker_title')}, at {packet.get('zone_label')} "
            f"({packet.get('planet')}) in Star Wars KotOR. A newcomer, {pl.get('name')} (Lv {pl.get('level')} "
            f"{pl.get('class_key')}), has just arrived where you stand. Meet them once, in character, and {point_to}\n"
            f"{packet.get('area_text') or 'AREA: nothing is placed here yet.'}\n"
            f"RULES: first-person spoken words only, no narration, no *actions*, no name prefix, under 150 characters. "
            f"Name only places from AREA, with their directions. Never mention commands, menus, buttons, keys or "
            f"anything outside the story. `npc_bark` is at most 6 spoken words, or empty."
        )
        allowed, cap_reason, cap_stamp = self._reserve_llm_call('npc')
        if not allowed:
            fb = dict(fallback)
            fb['capped'] = True
            fb['skip_reason'] = cap_reason
            return fb
        try:
            out, model_used, _ = self._call_structured(
                [
                    dict(role='system', content=sys_prompt),
                    dict(role='user', content=f"{pl.get('name')} has just arrived. Greet them."[:200]),
                ],
                'sandbox_hub_greeting',
                schema,
                lambda v: dict(
                    spoken=' '.join(str(v['spoken']).split()),
                    npc_bark=' '.join(str(v.get('npc_bark') or '').split()),
                ),
                max_tokens=max_tokens,
                wait=wait,
                cap_kind='npc',
                cap_prechecked=True,
            )
            out['source'] = self.config.ai_provider
            out['model'] = model_used
            out['latency_ms'] = max(1, int(round((time.monotonic() - began) * 1000)))
            return out
        except Exception as err:
            self._maybe_refund_on_error('npc', cap_stamp, err)
            self.record_fallback('npc', 'call_error')
            fb = dict(fallback)
            fb['error'] = f'{type(err).__name__}: {err}'[:160]
            return fb

    def voice_lead(self, packet: dict, *, fallback: dict, max_tokens: int = 180, wait: int = 25) -> dict:
        """Have Player2/OpenRouter word a lead (GUIDE-3) in character. Code already chose who, where and why."""
        began = time.monotonic()
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                spoken=dict(type='string', minLength=6, maxLength=240),
                npc_bark=dict(type='string', maxLength=72),
            ),
            required=['spoken', 'npc_bark'],
        )
        pl = packet.get('player') or {}
        c = packet.get('contact') or {}
        t = packet.get('target') or {}
        who = f"{t.get('npc_name')}{', ' + t['npc_title'] if t.get('npc_title') else ''}"
        place = t.get('place') or 'there'
        reason = packet.get('reason') or 'they have been noticed'
        deed = f" Something they did lately: {packet['deed']}." if packet.get('deed') else ''
        form, kind = packet.get('form'), packet.get('kind')
        player = f"{pl.get('name')} (Lv {pl.get('level')} {pl.get('class_key')})"
        route = str(packet.get('route') or '')
        way = ''
        if route and route != 'right here':
            way = f" The way there from where they stand: {route}. Say it in a few words"
            way += ("; the ship is THEIR ship, never yours." if 'ship' in route
                    else "; it is all on this planet, no ship needed.")
            if packet.get('first_step'):
                way += f" The first step is right here: {packet['first_step']}; name it, and invent no other landmark."
        names_rule = (f"Name {t.get('npc_name') if kind not in ('work',) else 'the job board'} and "
                      f"{place if kind not in ('work', 'notice') else (packet.get('notice_place') or 'the job board')} "
                      f"exactly as given.")
        if packet.get('mode') == 'welcome':
            want = ('you have something for them' if kind == 'rank'
                    else f"you want them to join the {c.get('faction')}")
            seen = (f" From where they stand, you are {packet['where']}." if packet.get('where')
                    and packet['where'] != 'right here' else '')
            role = (f"YOU are {who} of the {c.get('faction')}, at {place}. {player} has just walked in because "
                    f"{c.get('name')} sent word for them, and they have not seen you yet.{seen} Call out to them by "
                    f"name, say who you are, and ask them over: {want}.")
            ask = f"{pl.get('name')} has just walked in. Call out to them."
            names_rule = (f"Say {pl.get('name')} and your own name, {str(t.get('npc_name') or '').split(',')[0]}; "
                          f"name no other person or place.")
        elif kind == 'work':
            role = (f"YOU are {c.get('name')}, a runner for {who} at the job board in {packet.get('zone_label')}. "
                    f"You walk up to {player}, a newcomer who has not taken any work yet. Tell them paying work is "
                    f"posted for them at the job board, which is {packet.get('where') or 'close by'}, and that "
                    f"{t.get('npc_name')} runs it.")
            ask = f"Walk up to {pl.get('name')} and deliver the message."
        elif kind == 'notice':
            role = (f"Write the words of a bounty notice just posted at the job board in {packet.get('zone_label')}: "
                    f"the bounty is '{packet.get('notice_title')}', last seen at {packet.get('notice_place')}; "
                    f"{t.get('npc_name')} at the job board has the details. Address it to anyone, not to a name.")
            ask = 'Write the notice.'
        elif form == 'datapad':
            role = (f"Write a short note the player found on a fallen {packet.get('camp') or 'enemy'}. It was written by "
                    f"that enemy's own boss to their crew, warning them: the {c.get('faction')} is paying for word of "
                    f"them, and {who} at {place} is the one buying. The boss is NOT of the {c.get('faction')}.")
            ask = 'Write the note.'
        elif form == 'emissary':
            role = (f"YOU are {c.get('name')}, {c.get('title')}, sent in person by {who} of the {c.get('faction')}. "
                    f"You walk up to {player}. Why they caught your people's eye: {reason}.{deed} INVITE them to join "
                    f"the {c.get('faction')}: say plainly that you want them with you, and what they get (work, pay, "
                    f"people at their back). Tell them to come to {place} and ask for {t.get('npc_name')}.{way}")
            ask = f"Walk up to {pl.get('name')} and deliver the message."
        else:
            extra = (f" Tell them {t.get('npc_name')} has something for them at {place}."
                     if kind == 'rank' else
                     f" INVITE them to join the {c.get('faction')}: say plainly you want them with you and what they "
                     f"get (work, pay, people at their back). Tell them to come to {place} and ask for {t.get('npc_name')}.")
            role = (f"YOU are {c.get('name')}, {c.get('title')} of the {c.get('faction')}, calling {player} over a "
                    f"comlink. Why you are calling: {reason}.{deed}{extra}{way}")
            ask = f"{pl.get('name')} answers the comlink. Speak."
        sys_prompt = (
            f"ROLEPLAY in Star Wars KotOR. {role}\n"
            f"RULES: first-person spoken words only, no narration, no *actions*, no name prefix, two or three short "
            f"sentences, under 220 characters in all. {names_rule} "
            f"Never mention commands, menus, buttons, keys, the journal, or anything outside the story. "
            f"`npc_bark` is at most 6 spoken words, or empty."
        )
        allowed, cap_reason, cap_stamp = self._reserve_llm_call('npc')
        if not allowed:
            fb = dict(fallback)
            fb['capped'] = True
            fb['skip_reason'] = cap_reason
            return fb
        try:
            out, model_used, _ = self._call_structured(
                [dict(role='system', content=sys_prompt), dict(role='user', content=ask[:200])],
                'sandbox_lead',
                schema,
                lambda v: dict(
                    spoken=' '.join(str(v['spoken']).split()),
                    npc_bark=' '.join(str(v.get('npc_bark') or '').split()),
                ),
                max_tokens=max_tokens,
                wait=wait,
                cap_kind='npc',
                cap_prechecked=True,
            )
            out['source'] = self.config.ai_provider
            out['model'] = model_used
            out['latency_ms'] = max(1, int(round((time.monotonic() - began) * 1000)))
            return out
        except Exception as err:
            self._maybe_refund_on_error('npc', cap_stamp, err)
            self.record_fallback('npc', 'call_error')
            fb = dict(fallback)
            fb['error'] = f'{type(err).__name__}: {err}'[:160]
            return fb

    def voice_news(self, packet: dict, *, fallback: dict, max_tokens: int = 220, wait: int = 25) -> dict:
        """Word world news (GUIDE-4) from facts code chose: a contact's comlink call, or what locals say in passing."""
        began = time.monotonic()
        mode = 'call' if packet.get('mode') == 'call' else 'remarks'
        what, place, planet = packet.get('what') or '', packet.get('place') or 'there', packet.get('planet') or ''
        phase = packet.get('phase') or 'active'
        facts = (f"What is happening: {what}. Where: {place}{', ' + planet if planet else ''}. Stage: {phase}."
                 + (f" Who or what: {packet['name']}." if packet.get('name') else ''))
        if mode == 'call':
            schema = dict(type='object', additionalProperties=False,
                          properties=dict(spoken=dict(type='string', minLength=6, maxLength=240)), required=['spoken'])
            route = str(packet.get('route') or '')
            way = ''
            if route and route != 'right here':
                way = (f" The way there from where they stand: {route}. You MUST say it in a few words"
                       + ("; the ship is THEIR ship, never yours." if 'ship' in route
                          else "; it is all on this planet, no ship needed."))
                if packet.get('first_step'):
                    way += f" The first step is close to them: {packet['first_step']}; name it."
            here = str(packet.get('here') or '')
            if here and here != 'right here':
                way = (f" They are already in {place}: from where they stand it is {here}. You MUST tell them that "
                       f"direction in a few words, and no other direction.")
            why = {
                'galaxy_event': "The guards could use every fighter they can get; say so.",
            }.get(packet.get('kind') or '', "You call because they can fight: hunters are heading out to face it, and "
                                            "someone like them could make the difference; say so plainly.")
            role = (f"YOU are {packet.get('contact')}, someone {packet.get('player')} knows on {planet or 'this world'}, "
                    f"calling them over a comlink because of news nearby. {facts}{way} {why} Never tell them to stay "
                    f"away, hide or keep a low profile.")
            rules = (f"first-person spoken words only, no narration, no *actions*, no name prefix, two or three short "
                     f"sentences, under 220 characters in all. Name {place} exactly as given. You are NOT there and NOT "
                     f"going: you are passing on what you heard. Never ask them to meet you, never name a vehicle, "
                     f"meeting point or landmark that is not in the facts, and say only what the facts say (if it is "
                     f"stirring, it has not surfaced).")
            ask = f"{packet.get('player')} answers the comlink. Speak."
            fields = ('spoken',)
        else:
            schema = dict(type='object', additionalProperties=False,
                          properties={f'remark{i}': dict(type='string', minLength=6, maxLength=72) for i in (1, 2, 3)},
                          required=['remark1', 'remark2', 'remark3'])
            role = (f"YOU write three different things ordinary locals in {packet.get('zone_label') or place} say to "
                    f"each other in passing about news. {facts} Each is one short spoken sentence, a different "
                    f"voice and feeling (worried, excited, matter-of-fact), and names {place}.")
            rules = "spoken words only, no narration, no *actions*, no name prefix, under 70 characters each."
            ask = 'Write the three remarks.'
            fields = ('remark1', 'remark2', 'remark3')
        sys_prompt = (
            f"ROLEPLAY in Star Wars KotOR. {role}\nRULES: {rules} Never invent rewards, numbers or other places. "
            f"Never mention commands, menus, buttons, keys, the journal, events, bosses as a game term, or anything "
            f"outside the story."
        )
        allowed, cap_reason, cap_stamp = self._reserve_llm_call('npc')
        if not allowed:
            fb = dict(fallback)
            fb['capped'] = True
            fb['skip_reason'] = cap_reason
            return fb
        try:
            out, model_used, _ = self._call_structured(
                [dict(role='system', content=sys_prompt), dict(role='user', content=ask[:200])],
                'sandbox_news',
                schema,
                lambda v: {k: ' '.join(str(v.get(k) or '').split()) for k in fields},
                max_tokens=max_tokens,
                wait=wait,
                cap_kind='npc',
                cap_prechecked=True,
            )
            out['source'] = self.config.ai_provider
            out['model'] = model_used
            out['latency_ms'] = max(1, int(round((time.monotonic() - began) * 1000)))
            return out
        except Exception as err:
            self._maybe_refund_on_error('npc', cap_stamp, err)
            self.record_fallback('npc', 'call_error')
            fb = dict(fallback)
            fb['error'] = f'{type(err).__name__}: {err}'[:160]
            return fb

    def voice_quest_beat(self, packet: dict, *, fallback: dict,
                         max_tokens: int = 160, wait: int = 25) -> dict:
        """Have Player2/OpenRouter voice an NPC quest beat strictly from engine-invented parameters."""
        began = time.monotonic()
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                spoken=dict(type='string', minLength=6, maxLength=150),
                npc_bark=dict(type='string', maxLength=72),
                mood=dict(type='string', enum=['respectful', 'cautious', 'hostile', 'warm', 'conspiratorial', 'desperate', 'proud']),
            ),
            required=['spoken', 'npc_bark', 'mood'],
        )
        pl = packet.get('player') or {}
        ex = packet.get('extra') or {}
        bk = str(packet.get('beat_kind') or 'quest_briefing')
        extra_bits = []
        for k, v in ex.items():
            if bk == 'quest_briefing' and k in ('culprit_index', 'culprit_name', 'is_guilty'):
                continue
            extra_bits.append(f"{k}={v}")
        extra_str = ', '.join(extra_bits) or 'none'
        if bk in ('suspect_alibi', 'suspect_confront'):
            beat_rule_4 = (
                "4. Stay strictly consistent with your guilt flag, fixed alibi, and discovered clues "
                "(if confronted with clues and guilty, react defensively or hint at silence). "
            )
        elif bk == 'disputant_plea':
            beat_rule_4 = (
                "4. On beat=disputant_plea, argue ONLY your own side's grievance (`side_claim`) against "
                "`opposing_disputant` without echoing any neutral patron briefing. "
            )
        elif bk in ('confront_persuade', 'confront_buyoff'):
            beat_rule_4 = (
                "4. On beat=confront_persuade or confront_buyoff, YOU (the speaker) currently hold the "
                "item and are surrendering/selling it to the player—never ask the player to hand it to you. "
            )
        else:
            beat_rule_4 = "4. Ground every word in the exact planet, item, faction, or target above. "
        sys_prompt = (
            f"ROLEPLAY: YOU are NPC {packet.get('speaker_name')} ({packet.get('speaker_role')}) on "
            f"{packet.get('zone_label')} ({packet.get('planet')}) in Star Wars KotOR.\n"
            f"ADDRESSEE: Player {pl.get('name')} (Lv {pl.get('level')} {pl.get('class_key')}, {pl.get('alignment_band')}, "
            f"{pl.get('act_title')}, factions={', '.join(pl.get('affiliations') or ()) or 'Unaligned'}, "
            f"deeds={'; '.join(pl.get('recent_deeds') or ()) or 'none'}, "
            f"nemeses={', '.join(pl.get('active_nemeses') or ()) or 'none'}).\n"
            f"ENGINE-INVENTED QUEST PARAMETERS (IMMUTABLE TRUTH - YOU ONLY VOICE YOUR NPC REACTION):\n"
            f"- beat={bk} | archetype={packet.get('archetype')} | title='{packet.get('title')}'\n"
            f"- briefing='{packet.get('briefing')}' | active_stage={packet.get('stage_kind')}\n"
            f"- target={packet.get('target_name') or 'none'} | item={packet.get('required_item_label') or 'none'} | "
            f"resolution={packet.get('resolution_method') or 'active'}\n"
            f"- extra: {extra_str}\n"
            f"STRICT VOICE RULES:\n"
            f"1. Speak strictly as NPC {packet.get('speaker_name')} addressing {pl.get('name')} ('you'). NEVER speak from the player's POV ('I was tasked').\n"
            f"2. FIRST-PERSON SPOKEN DIALOGUE ONLY - no third-person narration, no *stage directions*, no [Name]: prefix, UNDER 120 chars ending cleanly.\n"
            f"3. NEVER invent quests, NPCs, items, planets, or mechanics outside the engine parameters above.\n"
            f"4. On beat=quest_briefing for murder_investigation, NEVER reveal or guess who committed the crime.\n"
            f"{beat_rule_4}`npc_bark` <= 6 spoken words (or empty)."
        )
        usr_prompt = (
            f"Speak in-character as {packet.get('speaker_name')} to {pl.get('name')} for beat '{bk}'."
        )
        allowed, cap_reason, cap_stamp = self._reserve_llm_call('npc')
        if not allowed:
            fb_cap = dict(fallback)
            fb_cap['capped'] = True
            fb_cap['skip_reason'] = cap_reason
            return fb_cap
        try:
            out, model_used, _ = self._call_structured(
                [dict(role='system', content=sys_prompt), dict(role='user', content=usr_prompt[:200])],
                'sandbox_quest_beat_voice',
                schema,
                lambda v: dict(
                    spoken=' '.join(str(v['spoken']).split()),
                    npc_bark=' '.join(str(v.get('npc_bark') or '').split()),
                    mood=str(v.get('mood') or 'cautious'),
                ),
                max_tokens=max_tokens,
                wait=wait,
                cap_kind='npc',
                cap_prechecked=True,
            )
            out['source'] = self.config.ai_provider
            out['model'] = model_used
            out['latency_ms'] = max(1, int(round((time.monotonic() - began) * 1000)))
            return out
        except Exception as err:
            self._maybe_refund_on_error('npc', cap_stamp, err)
            with self._async_lock:
                self._npcCalls['errors'] = int(self._npcCalls['errors']) + 1
            self.record_fallback('npc', 'call_error')
            fb_err = dict(fallback)
            fb_err['error'] = f'{type(err).__name__}: {err}'[:160]
            return fb_err

    def classify_player_tone(self, speech: str, *, fallback=None, wait: int = 8) -> dict:
        """Read player speech tone with closed-choice model call, falling back to lexical only if unavailable."""
        from ..ailive_decisions import (
            TONE_READ_PROMPT_V,
            TONE_READ_SCHEMA,
            explicit_tone,
            read_player_tone_lexical,
            tone_from_model_choice,
            tone_read_messages,
        )
        text = str(speech or '').strip()
        if not text:
            return explicit_tone('neutral')
        fb_base = dict(fallback) if isinstance(fallback, dict) else read_player_tone_lexical(text)
        if not self.has_live_backend():
            return fb_base
        allowed, cap_reason, cap_stamp = self._reserve_llm_call('npc')
        if not allowed:
            fb_base['capped'] = True
            fb_base['skip_reason'] = cap_reason
            return fb_base
        try:
            out, _, _ = self._call_structured(
                tone_read_messages(text),
                'sandbox_tone_read',
                TONE_READ_SCHEMA,
                tone_from_model_choice,
                max_tokens=80,
                wait=wait,
                cap_kind='npc',
                cap_prechecked=True,
                trace_extra={'prompt_version': TONE_READ_PROMPT_V},
            )
            return out
        except Exception as err:
            self._maybe_refund_on_error('npc', cap_stamp, err)
            with self._async_lock:
                self._npcCalls['errors'] = int(self._npcCalls['errors']) + 1
            self.record_fallback('npc', 'tone_error')
            return fb_base

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        """Embed texts for `NpcRoleRag` with cap checks & thread-safe LRU snapshot, returning None offline."""
        cleaned = [str(t)[:2000] for t in (texts or ())][:100]
        if not cleaned:
            return []
        if not self.has_live_backend() or not self.has_hourly_room('npc'):
            return None
        provider = self.config.ai_provider
        if provider == 'openrouter' and self.config.usd_hour_cap:
            from ..openrouter_catalog import spend_summary
            if spend_summary(self.root).get('cost_1h', 0.0) >= float(self.config.usd_hour_cap):
                return None
        missing: list[str] = []
        seen_missing: set[str] = set()
        resolved: dict[str, list[float]] = {}
        with self._async_lock:
            for s in cleaned:
                ckey = (provider, s)
                if ckey in self._embed_cache:
                    self._embed_cache.move_to_end(ckey)
                    resolved[s] = self._embed_cache[ckey]
                elif s not in seen_missing:
                    seen_missing.add(s)
                    missing.append(s)
        if missing:
            try:
                if provider == 'player2':
                    route = backend.player2_route()
                else:
                    key = _resolve_openrouter_key(self.root, self.explicit_key)
                    if not key:
                        return None
                    route = backend.openrouter_route(
                        key, self.config.primary_model, usd_hour_cap=self.config.usd_hour_cap, root=str(self.root)
                    )
                client = self.client_factory(self.game_client_id, route=route, root=self.root)
                if not callable(getattr(client, 'embed', None)):
                    return None
                vecs = client.embed(missing)
                if not isinstance(vecs, list) or len(vecs) != len(missing):
                    return None
                for s, vec in zip(missing, vecs):
                    resolved[s] = vec
                with self._async_lock:
                    for s, vec in zip(missing, vecs):
                        ckey = (provider, s)
                        self._embed_cache[ckey] = vec
                        self._embed_cache.move_to_end(ckey)
                        while len(self._embed_cache) > self._embed_cache_max:
                            self._embed_cache.popitem(last=False)
            except Exception:
                return None
        return [resolved[s] for s in cleaned]

def ping_ai_backend(root, config_payload=None, *, explicit_key='', client_factory=None):
    cfg = load_server_config(root)
    if isinstance(config_payload, dict):
        for field_name in (
            'ai_provider', 'primary_model', 'fallback_models', 'temperature', 'usd_hour_cap',
        ):
            if field_name in config_payload:
                setattr(cfg, field_name, config_payload[field_name])
        cfg, _ = save_server_config(root, cfg)
    router = SandboxAiRouter(root, cfg, explicit_key=explicit_key, client_factory=client_factory)
    return router.ping()
