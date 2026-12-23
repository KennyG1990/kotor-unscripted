"""Weekly Rotating Galaxy Bounties, Streak Multipliers & Anti-Spoof Titles (`BOUNTY-1`).

Contracts:
- Shared galaxy-wide ISO-week bounties computed deterministically from `(year, iso_week, server_seed, galaxy_mode)`.
- Capped 3-week streak multiplier (`+10%/week` up to `+30%`) on Salvage Cores & credits, zero duplicate claims.
- Curated short (`<= 15` chars) Title Registry strictly whitelisted against `prec['unlocked_titles']`.
- Syncs C++ chat prefix (`[<Title>] <Name>`) via `coopsandbox title`.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import datetime as _dt
import math
import random
import time

from .mmo_server import admission, rewards, weekly_claims


def _safe_int(val, default: int = 0) -> int:
    if isinstance(val, bool) or val is None:
        return int(default)
    if isinstance(val, float) and not math.isfinite(val):
        return int(default)
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return int(default)


def _parse_pos_int(val) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    if isinstance(val, float) and not math.isfinite(val):
        return 0
    try:
        parsed = int(val)
    except (TypeError, ValueError, OverflowError):
        return 0
    return parsed if parsed > 0 else 0


MAX_STREAK_WEEKS = 3
STREAK_BONUS_PER_WEEK = 0.10


@dataclass(frozen=True)
class TitleSpec:
    title_id: str
    label: str
    unlock_rule: str


TITLE_CATALOG: tuple[TitleSpec, ...] = (
    TitleSpec('light_savior', 'Light Savior', 'Reach 90+ Light alignment'),
    TitleSpec('darth', 'Darth', 'Reach 10 or below Dark alignment'),
    TitleSpec('gray_sentinel', 'Gray Sentinel', 'Reach Lv10+ at Balanced alignment (40..60)'),
    TitleSpec('bounty_hunter', 'Bounty Hunter', 'Claim at least 1 Weekly Bounty'),
    TitleSpec('guild_master', 'Guild Elite', 'Claim all 3/3 Weekly Bounties in a week'),
    TitleSpec('apex_tracker', 'Apex Tracker', 'Reach 3-week Weekly Bounty Streak'),
    TitleSpec('galaxy_hero', 'Galaxy Hero', 'Defend a Galaxy Invasion Event'),
    TitleSpec('merc_captain', 'Merc Captain', 'Contract a Hired Mercenary Companion'),
    TitleSpec('jedi_master', 'Jedi Master', 'Reach 450+ Jedi Order standing'),
    TitleSpec('sith_lord', 'Sith Lord', 'Reach 450+ Sith Academy standing'),
    TitleSpec('mandalorian', 'Clan Vindicator', 'Reach 250+ Mandalorian Clan standing'),
)

TITLE_BY_ID: dict[str, TitleSpec] = {t.title_id: t for t in TITLE_CATALOG}


_WEEKLY_CULL_POOL = (
    ('Frontier Cull: Hostile Packs', 'Defeat frontier enemies across any wild zone'),
    ('Rim Security Sweep', 'Eliminate raiders and rogue patrols off-world'),
    ('Hyper-Lane Threat Reduction', 'Clear violent threats near planetary outposts'),
)
_WEEKLY_CONTRACT_POOL = (
    ('Syndicate & Court Contracts', 'Complete dynamic quests, arbitrations, or invasion events'),
    ('Outer Rim Arbiter Dispatches', 'Close multi-step planetary jobs or invasion defenses'),
    ('Sector Stabilization Ledger', 'Finish dynamic contracts or defend invasion waves'),
)
_WEEKLY_ELITE_POOL = (
    ('Apex Target Elimination', 'Defeat a World Boss, Event Commander, or Faction Champion'),
    ('Dread Champion Bounty', 'Bring down an elite zone boss or Event Commander'),
    ('High-Value Threat Warrant', 'Take down a World Boss or Event Commander'),
)


def current_iso_week(ts: float | None = None) -> tuple[int, int]:
    dt = _dt.datetime.fromtimestamp(ts, tz=_dt.timezone.utc) if ts is not None else _dt.datetime.now(_dt.timezone.utc)
    iso = dt.isocalendar()
    return int(iso[0]), int(iso[1])


def previous_iso_week(year: int, iso_week: int) -> tuple[int, int]:
    monday = _dt.date.fromisocalendar(int(year), int(iso_week), 1)
    prev_iso = (monday - _dt.timedelta(days=7)).isocalendar()
    return int(prev_iso[0]), int(prev_iso[1])


def week_key(year: int, iso_week: int) -> str:
    return f'{int(year)}-W{int(iso_week):02d}'


def generate_weekly_bounties(year: int, iso_week: int, *, server_seed: str = '', galaxy_mode: str = 'k1') -> list[dict]:
    """Deterministically build 3 identical shared galaxy-wide contracts for `(year, iso_week, seed, mode)`."""
    rng = random.Random(f"kotor-weekly:{int(year)}:W{int(iso_week):02d}:{str(server_seed or '')}:{str(galaxy_mode or 'k1').lower()}")
    c_title, c_desc = rng.choice(_WEEKLY_CULL_POOL)
    q_title, q_desc = rng.choice(_WEEKLY_CONTRACT_POOL)
    e_title, e_desc = rng.choice(_WEEKLY_ELITE_POOL)
    wk = week_key(year, iso_week)
    return [
        dict(
            slot='cull',
            contract_id=f'{wk}:cull',
            title=c_title,
            description=c_desc,
            target=6,
            credits=350,
            xp=250,
            salvage_cores=2,
        ),
        dict(
            slot='contract',
            contract_id=f'{wk}:contract',
            title=q_title,
            description=q_desc,
            target=1,
            credits=450,
            xp=350,
            salvage_cores=2,
        ),
        dict(
            slot='elite',
            contract_id=f'{wk}:elite',
            title=e_title,
            description=e_desc,
            target=1,
            credits=600,
            xp=500,
            salvage_cores=3,
        ),
    ]


class WeeklyBountyManager:
    """Manages ISO-week rotating bounties, streak multipliers, and strictly whitelisted titles."""

    @staticmethod
    def ensure_state(prec: dict, *, ts: float | None = None) -> dict:
        yr, wk_num = current_iso_week(ts)
        cur_wk = week_key(yr, wk_num)
        prev_wk = week_key(*previous_iso_week(yr, wk_num))

        wb = prec.get('weekly_bounties')
        if not isinstance(wb, dict):
            wb = {}
        completed_weeks = [str(x) for x in (wb.get('completed_weeks') or ()) if x][-12:]
        streak = max(0, min(MAX_STREAK_WEEKS, _safe_int(wb.get('bounty_streak'), 0)))

        stored_wk = str(wb.get('week_key') or '')
        if stored_wk != cur_wk:
            # Keep streak only if the player finished the immediately prior ISO week (or first initialize).
            if stored_wk and prev_wk not in completed_weeks:
                streak = 0
            wb = {
                'week_key': cur_wk,
                'progress': {'cull': 0, 'contract': 0, 'elite': 0},
                'claimed': [],
                'completed_weeks': completed_weeks,
                'bounty_streak': streak,
            }
            prec['weekly_bounties'] = wb
        else:
            raw_prog = wb.get('progress')
            if isinstance(raw_prog, dict):
                wb['progress'] = {
                    slot_k: max(0, _safe_int(raw_prog.get(slot_k), 0))
                    for slot_k in ('cull', 'contract', 'elite')
                }
            else:
                wb['progress'] = {'cull': 0, 'contract': 0, 'elite': 0}
            wb.setdefault('claimed', [])
            wb['completed_weeks'] = completed_weeks
            wb['bounty_streak'] = streak
        return wb

    @staticmethod
    def streak_multiplier(streak: int) -> float:
        capped = max(0, min(MAX_STREAK_WEEKS, _safe_int(streak, 0)))
        return round(1.0 + capped * STREAK_BONUS_PER_WEEK, 2)

    def evaluate_title_unlocks(self, prec: dict) -> list[str]:
        if not isinstance(prec, dict):
            return []
        unlocked = [str(t) for t in (prec.get('unlocked_titles') or ()) if str(t) in TITLE_BY_ID]
        seen = set(unlocked)
        newly: list[str] = []

        def _unlock(tid: str) -> None:
            if tid in TITLE_BY_ID and tid not in seen:
                seen.add(tid)
                unlocked.append(tid)
                newly.append(tid)

        align = _safe_int(prec.get('alignment'), 50)
        lvl = max(1, _safe_int(prec.get('last_level'), 1))
        rep = prec.get('reputation') if isinstance(prec.get('reputation'), dict) else {}
        wb = prec.get('weekly_bounties') if isinstance(prec.get('weekly_bounties'), dict) else {}
        claimed = list(wb.get('claimed') or ())
        comp_weeks = list(wb.get('completed_weeks') or ())
        streak = _safe_int(wb.get('bounty_streak'), 0)

        if align >= 90:
            _unlock('light_savior')
        if align <= 10:
            _unlock('darth')
        if lvl >= 10 and 40 <= align <= 60:
            _unlock('gray_sentinel')
        if _safe_int(prec.get('weekly_bounties_claimed'), 0) >= 1 or claimed or comp_weeks:
            _unlock('bounty_hunter')
        if comp_weeks or len(claimed) >= 3:
            _unlock('guild_master')
        if streak >= MAX_STREAK_WEEKS:
            _unlock('apex_tracker')
        if _safe_int(prec.get('events_completed'), 0) >= 1:
            _unlock('galaxy_hero')
        if _safe_int(prec.get('mercs_hired_total'), 0) >= 1:
            _unlock('merc_captain')
        if _safe_int(rep.get('jedi_order'), 0) >= 450:
            _unlock('jedi_master')
        if _safe_int(rep.get('sith_academy'), 0) >= 450:
            _unlock('sith_lord')
        if _safe_int(rep.get('mandalorians'), 0) >= 250:
            _unlock('mandalorian')

        prec['unlocked_titles'] = unlocked
        return newly

    def contracts_for_daemon(self, daemon, *, ts: float | None = None) -> list[dict]:
        yr, wk_num = current_iso_week(ts)
        cfg = getattr(daemon, 'config', None)
        seed = str(getattr(getattr(daemon, 'craft_mgr', None), 'server_seed', '') or getattr(cfg, 'server_name', '') or '')
        gmode = str(getattr(cfg, 'galaxy_mode', 'k1') or 'k1')
        return generate_weekly_bounties(yr, wk_num, server_seed=seed, galaxy_mode=gmode)

    def record_progress(self, daemon, pname: str, slot: str, delta: int = 1, *, ts: float | None = None) -> int:
        step = _parse_pos_int(delta)
        if not pname or step <= 0:
            return 0
        if admission.service_blocked(daemon, pname):
            return 0
        prec = daemon._ensure_player(pname, mark_dirty=True)
        wb = self.ensure_state(prec, ts=ts)
        contracts = {c['slot']: c for c in self.contracts_for_daemon(daemon, ts=ts)}
        spec = contracts.get(slot)
        if spec is None:
            return 0
        cur = max(0, _safe_int((wb['progress'] or {}).get(slot), 0))
        nxt = min(int(spec['target']), cur + step)
        wb['progress'][slot] = nxt
        self.evaluate_title_unlocks(prec)
        return nxt

    def claim_completed(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        slot_query: str = '',
        *,
        ts: float | None = None,
    ) -> tuple[bool, str]:
        raw_name = (
            ((guest_entry or {}).get('guest') or {}).get('name')
            or (guest_entry or {}).get('name')
            or pname
        )
        if admission.service_blocked(daemon, pname) or admission.service_blocked(daemon, raw_name):
            return False, f"[BOUNTY] {pname or raw_name}: hyperspace transit in progress - bounties unavailable until arrival."
        if guest_entry is not None:
            pname = rewards.claimant(daemon, guest_entry, pname)
            if not pname:
                return False, 'Weekly claim cancelled. Reopen the menu with the active character.'
        ts = time.time() if ts is None else ts
        if pname in daemon._weekly_refresh_required:
            return False, 'Weekly progress needs review. Reopen the menu.'
        live = daemon._ensure_player(pname)
        try:
            prec = deepcopy(live)
            original = weekly_claims.snapshot(prec)
        except (TypeError, ValueError, RecursionError):
            return weekly_claims.report(daemon, 'Weekly profile unavailable. Review character progress.')
        wb = self.ensure_state(prec, ts=ts)
        contracts = self.contracts_for_daemon(daemon, ts=ts)
        sq = str(slot_query or '').strip().lower()
        target_slots = [c for c in contracts if not sq or sq == c['slot'] or sq in c['title'].lower()]
        if not target_slots:
            return False, f"[BOUNTY] {pname}: unknown weekly bounty '{slot_query}'."

        claimed_set = set(wb.get('claimed') or ())
        if sq and all(c['slot'] in claimed_set for c in target_slots):
            return False, f"[BOUNTY] {pname}: weekly contract '{sq}' is already claimed this week."

        ready = [
            c for c in target_slots
            if c['slot'] not in claimed_set and int((wb['progress'] or {}).get(c['slot'], 0)) >= int(c['target'])
        ]
        if not ready:
            if all(c['slot'] in claimed_set for c in target_slots):
                return False, f"[BOUNTY] {pname}: all weekly contracts for {wb['week_key']} are already claimed."
            return False, f"[BOUNTY] {pname}: no completed weekly bounties ready to claim yet."

        try:
            ticket = weekly_claims.reserve(
                daemon, pname, wb['week_key'], [c['slot'] for c in ready], claimed_set, live, original,
            )
        except weekly_claims.StaleProfile:
            return weekly_claims.recover(daemon, pname, 'Weekly profile changed. Reopen the menu.')
        except Exception:
            return weekly_claims.report(daemon, 'Weekly claim unavailable. Reopen the menu.')
        if not ticket.slots:
            return False, 'Weekly reward already claimed or held for review.'
        try:
            return self._deliver(daemon, guest_entry, prec, wb, ticket, contracts)
        except Exception:
            # Delivery may have reached the host. Never remove a reservation on error.
            return weekly_claims.recover(daemon, pname, 'Weekly reward needs operator review. No automatic retry.', ticket=ticket)

    def _deliver(self, daemon, guest_entry, prec, wb, ticket, contracts):
        pname = ticket.name
        claimed_set = set(wb['claimed'])
        mult = self.streak_multiplier(int(wb.get('bounty_streak') or 0))
        total_cr = 0
        total_xp = 0
        total_cores = 0
        claimed_names = []
        for c in contracts:
            if c['slot'] not in ticket.slots:
                continue
            wb['claimed'].append(c['slot'])
            claimed_set.add(c['slot'])
            prec['weekly_bounties_claimed'] = int(prec.get('weekly_bounties_claimed') or 0) + 1
            total_cr += int(round(c['credits'] * mult))
            total_xp += int(c['xp'])
            total_cores += max(1, int(round(c['salvage_cores'] * mult)))
            claimed_names.append(c['title'])

        if guest_entry is not None:
            award = rewards.grant(daemon, guest_entry, total_xp, total_cr, expected=pname, pending=prec)
        else:
            award = rewards.Reward(total_xp, total_cr)
            prec['xp_granted'] = int(prec.get('xp_granted') or 0) + total_xp
            prec['credits_granted'] = int(prec.get('credits_granted') or 0) + total_cr
        delivered, _ = daemon.craft_mgr.grant_salvage_core(pname, 'salvage_core_t1', total_cores)
        if not delivered:
            raise RuntimeError('Weekly salvage delivery failed')

        streak_note = ''
        if len(claimed_set) >= len(contracts) and wb['week_key'] not in wb['completed_weeks']:
            wb['completed_weeks'].append(wb['week_key'])
            wb['completed_weeks'] = wb['completed_weeks'][-12:]
            wb['bounty_streak'] = min(MAX_STREAK_WEEKS, int(wb.get('bounty_streak') or 0) + 1)
            streak_note = f" | Weekly Streak: {wb['bounty_streak']}/{MAX_STREAK_WEEKS} (+{int(wb['bounty_streak'] * 10)}%)"

        newly_titles = self.evaluate_title_unlocks(prec)
        weekly_claims.finish(daemon, ticket, prec, award.confirmed)
        t_note = ''
        if newly_titles:
            labels = ', '.join(TITLE_BY_ID[t].label for t in newly_titles if t in TITLE_BY_ID)
            t_note = f" | Unlocked Title: {labels}"
        return (
            True,
            f"[WEEKLY BOUNTY] {award.summary}, +{total_cores} Salvage Cores. {pname} claimed {', '.join(claimed_names)}{streak_note}{t_note}!",
        )

    @staticmethod
    def active_title_label(prec: dict) -> str:
        tid = str((prec or {}).get('active_title') or '').strip()
        if tid and tid in set((prec or {}).get('unlocked_titles') or ()) and tid in TITLE_BY_ID:
            return TITLE_BY_ID[tid].label
        return ''

    def sync_engine_title(self, daemon, pname: str, guest_entry: dict | None = None) -> None:
        if admission.service_blocked(daemon, pname):
            return
        prec = daemon._ensure_player(pname)
        label = self.active_title_label(prec)
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else pname
        if hasattr(daemon, '_sandbox_op'):
            try:
                daemon._sandbox_op('title', tref, label if label else 'clear')
            except RuntimeError:
                pass

    def set_active_title(self, daemon, pname: str, query: str, guest_entry: dict | None = None) -> tuple[bool, str]:
        if admission.service_blocked(daemon, pname):
            return False, f"[TITLE] {pname}: hyperspace transit in progress - titles unavailable until arrival."
        prec = daemon._ensure_player(pname, mark_dirty=True)
        self.evaluate_title_unlocks(prec)
        q = str(query or '').strip()
        qlow = q.lower()
        if qlow in ('clear', 'none', 'off', '-'):
            prec['active_title'] = ''
            daemon._save_players(names=[pname])
            self.sync_engine_title(daemon, pname, guest_entry)
            return True, f"[TITLE] {pname} cleared active chat title."

        norm = qlow.replace('-', '_').replace(' ', '_')
        unlocked = set(prec.get('unlocked_titles') or ())
        matched = None
        for t in TITLE_CATALOG:
            if norm == t.title_id or qlow == t.label.lower():
                matched = t
                break
        if matched is None:
            return False, f"[TITLE] {pname}: '{q}' is not a valid unlocked title."
        if matched.title_id not in unlocked:
            return False, f"[TITLE] {pname}: '{matched.label}' is locked ({matched.unlock_rule})."

        prec['active_title'] = matched.title_id
        daemon._save_players(names=[pname])
        self.sync_engine_title(daemon, pname, guest_entry)
        return True, f"[TITLE] {pname} equipped title [{matched.label}]."

    def format_weekly_lines(self, daemon, pname: str, *, ts: float | None = None) -> list[str]:
        if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
            return [f"[WEEKLY BOUNTIES] {pname}: character sync in progress - bounties unavailable until arrival."]
        prec = daemon._ensure_player(pname)
        wb = self.ensure_state(prec, ts=ts)
        contracts = self.contracts_for_daemon(daemon, ts=ts)
        streak = int(wb.get('bounty_streak') or 0)
        mult = self.streak_multiplier(streak)
        history = weekly_claims.statuses(daemon, pname, wb['week_key'])
        lines = [f"[WEEKLY BOUNTIES {wb['week_key']}] Streak: {streak}/{MAX_STREAK_WEEKS} (x{mult:.2f} rewards):"]
        claimed = set(wb.get('claimed') or ())
        prog = wb.get('progress') or {}
        for idx, c in enumerate(contracts, 1):
            cur = int(prog.get(c['slot'], 0))
            st = weekly_claims.label(history, claimed, c, cur)
            lines.append(f"  {idx}. [{c['slot'].upper()}] {c['title']}: {st} (+{c['credits']}cr, +{c['salvage_cores']} Cores)")
        return lines

    def format_title_summary(self, daemon, pname: str) -> str:
        if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
            return f"[TITLES] {pname}: character sync in progress - titles unavailable until arrival."
        prec = daemon._ensure_player(pname)
        self.evaluate_title_unlocks(prec)
        unlocked = list(prec.get('unlocked_titles') or ())
        cur = self.active_title_label(prec) or 'None'
        if not unlocked:
            return f"[TITLES] {pname}: Active={cur} | None unlocked yet (hit Alignment >=90/<=10, complete Weekly Bounties, or Events)."
        labels = ', '.join(f"{TITLE_BY_ID[t].label} ({t})" for t in unlocked if t in TITLE_BY_ID)
        return f"[TITLES] {pname}: Active=[{cur}] | Unlocked: {labels} (set it in the Comlink's titles screen)"
