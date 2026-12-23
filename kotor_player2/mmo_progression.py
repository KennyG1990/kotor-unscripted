"""MMO XP Progression, Classes, Factions, Quests, Bounties, and Origins (`V080-3`)."""
import base64
import json
import math
import time
import uuid

from . import (
    ailive_cards as ailive_cards_mod,
    ailive_decisions as ailive_dec_mod,
    ailive_negotiate as ailive_neg_mod,
    conquest as conquest_mod,
    destiny as destiny_mod,
    dynamic_quests as dq_mod,
    factions as factions_mod,
    mmo_crafting as craft_mod,
    mmo_economy as econ,
    origins as origins_mod,
    sandbox as sandbox_mod,
    settings_page,
    story_director as story_mod,
)
from .mmo_director import is_unique_item
from .mmo_server import admission, alignment, item_receipt, rewards


D20_LEVEL_THRESHOLDS = tuple(lvl * (lvl - 1) * 500 for lvl in range(1, 21))

D20_K2_LEVEL_THRESHOLDS = tuple(lvl * (lvl - 1) * 500 for lvl in range(1, 51))

def d20_level_from_xp(xp, *, max_level: int = 20):
    xp_val = max(0, int(xp or 0))
    cap = max(1, min(50, int(max_level or 20)))
    level = 1
    for idx, req in enumerate(D20_K2_LEVEL_THRESHOLDS[:cap], 1):
        if xp_val >= req:
            level = idx
    return level


def effective_level(guest, profile, galaxy_mode):
    """Compute the displayed level. Only gameplay updates the saved record."""
    max_lvl = 50 if galaxy_mode in ('k2', 'combined') else 20
    class_lvl_sum = sum(
        int(c.get('level') or 0)
        for c in (guest.get('classes') or ())
        if isinstance(c, dict)
    )
    return max(
        int(guest.get('level') or 1),
        class_lvl_sum,
        d20_level_from_xp(int(guest.get('xp') or 0), max_level=max_lvl),
        d20_level_from_xp(int(profile.get('xp_granted') or 0), max_level=max_lvl),
    )


class ProgressionAndQuestsMixin:
    """XP/credit rewards, class/prestige promotion, Force trials, factions, quests, and bounties."""

    def _promote_player_class(self, speaker, guest_entry, target_cls_key: str) -> dict:
        if admission.service_blocked(self, speaker):
            return dict(promoted=False, reason='transit_blocked')
        raw = str(target_cls_key or '').strip().lower()
        raw = sandbox_mod.LEGACY_CLASS_ALIASES.get(raw, raw)
        spec = sandbox_mod.ADVANCED_CLASS_SPECS.get(raw)
        if spec is None:
            self._say(f"{speaker}: unknown advanced class '{target_cls_key}'.")
            return dict(promoted=False, reason='unknown_class')

        g = (guest_entry or {}).get('guest') or {}
        gname = g.get('name') or (guest_entry or {}).get('name') or speaker
        prec = self._ensure_player(gname, mark_dirty=True)
        affs = list(prec.get('affiliations') or ())
        lvl = self._effective_level(guest_entry)
        req_lvl = int(self.config.jedi_unlock_level)

        if prec.get('advanced_class') == spec['key']:
            self._say(f"{gname}: already promoted to {prec.get('composed_title') or spec['label']}.")
            return dict(promoted=False, reason='already_promoted')

        if not spec['force']:
            if (
                prec.get('awakened')
                or prec.get('class_key') in ('guardian', 'consular', 'sentinel')
                or 'jedi_order' in affs
                or 'sith_academy' in affs
            ):
                self._say(f"{gname}: Force-sensitive characters cannot claim {spec['label']} (non-Force specialization).")
                return dict(promoted=False, reason='force_locked')
            if prec.get('advanced_class'):
                self._say(f"{gname}: already specialized as {prec['advanced_class']}.")
                return dict(promoted=False, reason='already_promoted')
        else:
            if prec.get('nonforce_locked') or prec.get('advanced_class') in ('commando', 'bounty_hunter', 'tech_specialist'):
                self._say(f"{gname}: committed non-Force {prec.get('rank') or prec.get('class_key')} builds cannot awaken to the Force.")
                return dict(promoted=False, reason='nonforce_locked')

        if lvl < req_lvl:
            self._say(f"{gname}: reach Level {req_lvl} first to claim {spec['label']} (currently Level {lvl}).")
            return dict(promoted=False, reason='level_too_low', level=lvl, required=req_lvl)

        cid = (guest_entry or {}).get('id')
        tref = str(int(cid)) if cid is not None else gname
        try:
            self._sandbox_op('promote_class', tref, int(spec['class_id']))
        except RuntimeError as exc:
            self._say(f"{gname}: class promotion rejected ({exc}).")
            return dict(promoted=False, reason='engine_rejected', error=str(exc))

        epoch = self._current_epoch_tag() if hasattr(self, '_current_epoch_tag') else 'k1'
        class_items = sandbox_mod.class_items_for_epoch(spec, epoch)
        granted = list(prec.get('granted_items') or [])
        new_items = [tpl for tpl in class_items if tpl not in granted]
        if new_items:
            try:
                self._sandbox_op('grant', tref, 0, 0, ','.join(new_items))
                granted.extend(new_items)
            except RuntimeError:
                pass
        prec['granted_items'] = granted
        prec['advanced_class'] = spec['key']
        prec['class_label'] = spec['label']
        if not spec['force']:
            prec['nonforce_locked'] = True
        else:
            prec['class_key'] = spec['key']
            prec['awakened'] = True
        composed = sandbox_mod.compose_player_title(affs, spec['label'])
        prec['composed_title'] = composed
        prec['rank'] = composed
        prec['starter_feats_granted'] = True
        self._dirty_players.add(gname)
        self._save_players()
        self.sync_vault_snapshots()
        self._say(f"[CLASS PROMOTION] {gname} advanced to {composed}! {spec['blurb']}")
        return dict(promoted=True, advanced_class=spec['key'], class_id=spec['class_id'], title=composed)

    def _promote_prestige_class(self, speaker: str, guest_entry, prestige_key: str) -> dict:
        if admission.service_blocked(self, speaker):
            return dict(promoted=False, reason='transit_blocked')
        if self.config.galaxy_mode == 'k1':
            self._say(f"{speaker}: Prestige classes require Combined or KotOR II server ruleset.")
            return dict(promoted=False, reason='k1_mode_disallowed')
        raw = str(prestige_key or '').strip().lower().replace('-', '_')
        spec = sandbox_mod.PRESTIGE_CLASS_SPECS.get(raw)
        if spec is None:
            opts = ', '.join(sandbox_mod.PRESTIGE_CLASS_SPECS.keys())
            self._say(f"{speaker}: unknown Prestige class '{prestige_key}'. Choose: {opts}.")
            return dict(promoted=False, reason='unknown_prestige_class')
        g = (guest_entry or {}).get('guest') or {}
        gname = g.get('name') or (guest_entry or {}).get('name') or speaker
        prec = self._ensure_player(gname, mark_dirty=True)
        lvl = self._effective_level(guest_entry)
        if lvl < 15:
            self._say(f"{gname}: reach Level 15 first to unlock {spec['label']} Prestige trials (currently Level {lvl}).")
            return dict(promoted=False, reason='level_too_low', level=lvl, required=15)
        cid = (guest_entry or {}).get('id')
        tref = str(int(cid)) if cid is not None else gname
        try:
            self._sandbox_op('promote_class', tref, int(spec['class_id']))
        except RuntimeError as exc:
            self._say(f"{gname}: Prestige promotion rejected ({exc}).")
            return dict(promoted=False, reason='engine_rejected', error=str(exc))
        feats = tuple(spec.get('feats') or ())
        if feats:
            try:
                self._sandbox_op('perk', tref, ','.join(str(int(f)) for f in feats), '-', '-')
            except RuntimeError:
                pass
        granted = list(prec.get('granted_items') or [])
        new_items = [tpl for tpl in spec.get('items', ()) if tpl not in granted]
        if new_items:
            try:
                self._sandbox_op('grant', tref, 0, 0, ','.join(new_items))
                granted.extend(new_items)
            except RuntimeError:
                pass
        prec['granted_items'] = granted
        prec['prestige_class'] = spec['key']
        prec['advanced_class'] = spec['key']
        prec['class_key'] = spec['key']
        prec['class_id'] = int(spec['class_id'])
        prec['class_label'] = spec['label']
        prec['awakened'] = True
        affs = list(prec.get('affiliations') or ())
        composed = sandbox_mod.compose_player_title(affs, spec['label'])
        prec['composed_title'] = composed
        prec['rank'] = composed
        self._dirty_players.add(gname)
        self._save_players()
        self.sync_vault_snapshots()
        self._say(f"[PRESTIGE ASCENSION] {gname} ascended to {composed}! {spec['blurb']}")
        return dict(promoted=True, prestige_class=spec['key'], class_id=spec['class_id'], title=composed)

    def _open_class_promotion_menu(self, cid: int, pname: str, guest, *, page: int = 1):
        prec = self._ensure_player(pname)
        lvl = self._effective_level(guest)
        cur_lbl = prec.get('composed_title') or prec.get('class_label') or prec.get('class_key') or 'Soldier'
        if page == 2:
            spec = {
                'button': 'Class Promote',
                'title': 'LEVEL 8+ CLASS PROMOTION',
                'text': (
                    f"Hero: {pname} (Lv {lvl} — {cur_lbl})\n\n"
                    "Force Disciplines require Level 8+ and are blocked once Non-Force specialized:"
                ),
                'rows': [
                    '1. Guardian (1:1 BAB, Force Jump)',
                    '2. Sentinel (Force Immunity, Balanced)',
                    '3. Consular (Force Focus, High FP)',
                    '4. << Non-Force Advanced Classes',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'guardian'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'sentinel'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'consular'),
                lambda c=int(cid), p=pname, g=guest: self._open_class_promotion_menu(c, p, g, page=1),
            ]
        else:
            spec = {
                'button': 'Class Promote',
                'title': 'LEVEL 8+ CLASS PROMOTION',
                'text': (
                    f"Hero: {pname} (Lv {lvl} — {cur_lbl})\n\n"
                    "Non-Force Specialists require Level 8+, lock out the Force, and use pure vanilla feats/saves:"
                ),
                'rows': [
                    '1. Commando (d12 HP, 1:1 BAB, 1 Feat/Lv)',
                    '2. Bounty Hunter (1:1 BAB, +6 Def, Sneak)',
                    '3. Tech Specialist (High Saves, 8 Sk/Lv)',
                    '4. Force Disciplines (Guardian/Consular) >>',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'commando'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'bounty_hunter'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'tech_specialist'),
                lambda c=int(cid), p=pname, g=guest: self._open_class_promotion_menu(c, p, g, page=2),
            ]
        self.send_remote_menu(int(cid), spec, callbacks)

    def _grant_xp_and_credits(self, guest_entry, xp_delta, credit_delta):
        return rewards.grant(self, guest_entry, xp_delta, credit_delta).xp

    def _give_item_to_guest(self, client_or_name, tpl, *, expected_name=None):
        problem = item_receipt.deliver(self, client_or_name, tpl, expected_name)
        if problem is None:
            return True
        self.last_give_error = problem
        report = getattr(self, 'report_item_error', None)
        if report is not None:
            report(problem)
        return False

    def _find_guest_by_name(self, clients, name):
        for c in clients or ():
            g = c.get('guest') or {}
            if str(g.get('name') or c.get('name') or '').lower() == str(name).lower():
                return c
        return None

    def _nearest_guest(self, clients, pos):
        best, best_d = None, 9999.0
        for c in clients or ():
            g = c.get('guest') or {}
            gpos = g.get('position')
            if gpos:
                d = math.dist(pos[:2], gpos[:2])
                if d < best_d:
                    best, best_d = c, d
        return best if best_d <= 8.5 else None

    def _effective_level(self, guest_entry):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name') or 'Traveller'
        prec = self._ensure_player(gname)
        lvl = effective_level(g, prec, self.config.galaxy_mode)
        if admission.service_blocked(self, gname):
            return max(lvl, int(prec.get('last_level') or 1))
        prec['last_level'] = lvl
        return lvl

    def _handle_trial_request(self, guest_entry, side):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        if admission.service_blocked(self, gname):
            return dict(accepted=False, reason='transit_blocked')
        prec = self._ensure_player(gname)
        lvl = self._effective_level(guest_entry)
        req_lvl = self.config.jedi_unlock_level
        order_label = 'Jedi Order' if side == 'jedi' else 'Sith Academy'
        target_fid = 'jedi_order' if side == 'jedi' else 'sith_academy'
        spec_order = factions_mod.FACTION_BY_ID.get(target_fid)
        if spec_order is not None:
            conflicts = factions_mod.check_join_conflicts(spec_order, prec.get('affiliations') or ())
            if conflicts:
                rnames = ', '.join(f"{c.name} ({c.faction_id})" for c in conflicts)
                self._say(f"[RIVAL CONFLICT] {gname}: cannot join {spec_order.name} while allied with {rnames}.")
                return dict(accepted=False, reason='rival_conflict', conflicts=[c.faction_id for c in conflicts])
        if prec.get('nonforce_locked') or prec.get('advanced_class') in ('commando', 'bounty_hunter', 'tech_specialist'):
            self._say(f"{gname}: committed non-Force {prec.get('rank') or prec.get('class_key')} builds cannot awaken to the Force.")
            return dict(accepted=False, reason='nonforce_locked')
        if prec.get('awakened'):
            self._say(f"{gname}, you already walk as {prec.get('rank')} of the {prec.get('faction').title()}.")
            return dict(accepted=False, reason='already_awakened')
        if lvl < req_lvl:
            self._say(
                f"{gname}, you are Level {lvl}. Earn Level {req_lvl} through camps and bounties before challenging the {order_label} Trials!"
            )
            return dict(accepted=False, reason='level_too_low', level=lvl, required=req_lvl)
        if gname in self.trials:
            self._say(f"{gname}, your {order_label} Trial Champion already awaits you in the field!")
            return dict(accepted=False, reason='already_in_trial')

        gpos = g.get('position') or [0.0, 0.0, 0.0]
        champ_pos = (float(gpos[0]) + 4.5, float(gpos[1]) + 2.0, float(gpos[2]))
        champ_tpls = ('g_assaultdroid01', 'g_darkjedi01') if side == 'jedi' else ('g_darkjedi02', 'g_darkjedi01')
        champ_name = 'Trial Arbiter Droid' if side == 'jedi' else 'Korriban Duelist Shade'
        res = self._spawn_hostile_creature(champ_tpls, champ_pos, tier='champion', allow_near_hub=True)
        if not res:
            self._say(f"{gname}, the Trial grounds are unsettled — wait a moment and try again.")
            return dict(accepted=False, reason='spawn_failed')
        champ_id, _tpl, _hp = res
        self.trials[gname] = dict(
            side=side, champion_id=champ_id, champion_name=champ_name,
            spawned_at=time.monotonic(), missing_since=None,
        )
        self._say(f"[{order_label.upper()} TRIAL] {gname}, defeat {champ_name} (ID {champ_id}) to earn your lightsaber!")
        return dict(accepted=True, champion_id=champ_id, side=side)

    def _apply_perk_op(self, target_ref, feats, spells, fp_bonus):
        if not feats and not spells and int(fp_bonus or 0) <= 0:
            return True
        f_arg = ','.join(str(int(f)) for f in feats) if feats else '-'
        s_arg = ','.join(str(int(s)) for s in spells) if spells else '-'
        fp_arg = str(max(0, int(fp_bonus or 0)))
        try:
            self._sandbox_op('perk', target_ref, f_arg, s_arg, fp_arg)
            return True
        except RuntimeError as err:
            self.last_give_error = f'{target_ref} perk: {err}'
            return False

    def _sync_faction_rank_and_perks(self, guest_entry, spec: factions_mod.FactionSpec, prec: dict):
        g = (guest_entry or {}).get('guest') or {}
        cid = (guest_entry or {}).get('id')
        gname = g.get('name') or (guest_entry or {}).get('name')
        tref = str(int(cid)) if cid is not None else gname
        fid = spec.faction_id
        rep = int((prec.get('reputation') or {}).get(fid, 0))
        _, rank_title = factions_mod.rank_for_reputation(spec, rep)
        prec.setdefault('faction_ranks', {})[fid] = rank_title
        if prec.get('faction') in (fid, 'jedi' if fid == 'jedi_order' else ('sith' if fid == 'sith_academy' else '')):
            prec['rank'] = rank_title

        unlocked = list(prec.get('unlocked_perks') or [])
        newly_unlocked = []
        for perk in factions_mod.unlocked_perks_for_rep(spec, rep):
            key = f'{fid}:{perk.rank_index}'
            if key in unlocked:
                continue
            self._apply_perk_op(tref, perk.feats, perk.spells, perk.fp_bonus)
            for tpl in perk.items:
                self._give_item_to_guest(tref, tpl)
            unlocked.append(key)
            newly_unlocked.append(perk.label)
        prec['unlocked_perks'] = unlocked
        if newly_unlocked:
            self._say(f"[PERK UNLOCKED] {gname} ({spec.name} — {rank_title}): {newly_unlocked[-1]}")
        return rank_title, newly_unlocked

    def _complete_trial(self, guest_entry, trial):
        g = guest_entry.get('guest') or {}
        cid = guest_entry.get('id')
        gname = g.get('name') or guest_entry.get('name')
        target_ref = str(int(cid)) if cid is not None else gname
        if admission.paused(self, gname):
            return
        side = trial['side']
        fid = 'jedi_order' if side == 'jedi' else 'sith_academy'
        spec = factions_mod.FACTION_BY_ID[fid]
        prec = self._ensure_player(gname, mark_dirty=True)

        affs = list(prec.get('affiliations') or [])
        if fid not in affs:
            affs.append(fid)
        prec['affiliations'] = affs
        rep_map = dict(prec.get('reputation') or {})
        gain = max(0, 100 - int(rep_map.get(fid, 0)))
        if gain > 0:
            factions_mod.apply_reputation_delta(prec, fid, gain)
        else:
            rep_map.setdefault(fid, 100)
            prec['reputation'] = rep_map
        prec['faction'] = side
        prec['awakened'] = True
        prec['rank'] = 'Padawan' if side == 'jedi' else 'Sith Acolyte'
        if side == 'jedi':
            prec['alignment'] = max(85, int(prec.get('alignment', 50)))
        else:
            prec['alignment'] = min(15, int(prec.get('alignment', 50)))
        try:
            pvp_order = self._pvp_order_of(prec)
            self._sandbox_op('pvp', 'order', target_ref, pvp_order)
            self._synced_order[gname] = pvp_order
        except RuntimeError:
            pass

        saber = 'g_w_lghtsbr01' if side == 'jedi' else 'g_w_lghtsbr02'
        robe = 'g_a_jedirobe01' if side == 'jedi' else 'g_a_clothes05'
        self._give_item_to_guest(target_ref, saber)
        self._give_item_to_guest(target_ref, robe)
        rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
        alignment.commit(self, gname, guest_entry, prec)
        self._say(f"[ASCENSION] {gname} passed the Trial and awakened as a {rank_title} ({spec.name})!")

    def _default_player_faction(self, prec: dict, raw_faction: str = ''):
        if str(raw_faction or '').strip():
            return factions_mod.resolve_faction(raw_faction)
        hq_spec, _ = factions_mod.hq_npcs_for_zone(self.zone.zone_id, galaxy_mode=self.config.galaxy_mode)
        if hq_spec is not None:
            return hq_spec
        for fid in prec.get('affiliations') or ():
            if fid in factions_mod.FACTION_BY_ID:
                return factions_mod.FACTION_BY_ID[fid]
        return None

    def _start_faction_induction(self, guest_entry, faction_id: str) -> dict:
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        if admission.service_blocked(self, gname):
            return dict(started=False, reason='transit_blocked')
        prec = self._ensure_player(gname, mark_dirty=True)
        fid = str(faction_id or '').strip().lower()
        spec = factions_mod.FACTION_BY_ID.get(fid)
        if spec is None:
            return dict(started=False, reason='unknown_faction')

        affs = list(prec.get('affiliations') or [])
        if fid in affs:
            rep = int((prec.get('reputation') or {}).get(fid, 0))
            _, rtitle = factions_mod.rank_for_reputation(spec, rep)
            self._say(f"{gname}: already a {rtitle} of {spec.name} ({rep} rep).")
            return dict(started=False, already=True, reason='already_member', faction=fid)

        ok_ex, ex_msg = factions_mod.can_reinduct_after_excommunication(prec, fid)
        if not ok_ex:
            self._say(f"[EXCOMMUNICATED] {gname}: {ex_msg}")
            return dict(started=False, reason='excommunicated_cooldown', faction=fid, message=ex_msg)

        conflicts = factions_mod.check_join_conflicts(spec, affs)
        if conflicts:
            rnames = ', '.join(f"{c.name} ({c.faction_id})" for c in conflicts)
            self._say(f"[RIVAL CONFLICT] {gname}: cannot begin {spec.name} induction while allied with {rnames}.")
            return dict(started=False, reason='rival_conflict', conflicts=[c.faction_id for c in conflicts])

        if fid == 'mandalorians' and prec.get('awakened'):
            self._say(f"{gname}: Force-awakened characters cannot swear into the Mandalorian Clans.")
            return dict(started=False, reason='force_locked_out')

        lvl = self._effective_level(guest_entry)
        if spec.trial_required:
            if prec.get('nonforce_locked') or prec.get('advanced_class') in ('commando', 'bounty_hunter', 'tech_specialist'):
                self._say(f"{gname}: committed non-Force {prec.get('rank') or prec.get('class_key')} builds cannot awaken to the Force.")
                return dict(started=False, reason='nonforce_locked')
            req_lvl = int(self.config.jedi_unlock_level)
            if lvl < req_lvl:
                self._say(
                    f"{gname}: you are Level {lvl}. Earn Level {req_lvl} before challenging the {spec.name} Trials!"
                )
                return dict(started=False, reason='level_too_low', level=lvl, required=req_lvl)

        active_ind = next(
            (
                q for q in (prec.get('active_dynamic_quests') or ())
                if isinstance(q, dict) and not q.get('completed') and q.get('faction_induction_id') == fid
            ),
            None,
        )
        if active_ind is not None:
            st = dq_mod.current_stage(active_ind) or {}
            if st.get('kind') == 'return_turnin':
                ok_ti, msg_ti = self._handle_dynamic_quest_turnin(gname, guest_entry, active_ind)
                return dict(started=False, completed=ok_ti, reason=('completed' if ok_ti else 'missing_proof'), message=msg_ti, qid=active_ind.get('qid'))
            self._materialize_player_quests_for_zone(gname, guest_entry=guest_entry)
            self._say(f"[FACTION TRIAL] {gname}: '{active_ind['title']}' — current step: {st.get('label') or 'In progress'}.")
            return dict(started=False, reason='already_active', qid=active_ind.get('qid'))

        ind_q = dq_mod.build_faction_induction_quest(
            spec, self.zone, player_level=lvl, galaxy_mode=self.config.galaxy_mode, rng=self.rng,
        )
        accepted = self._accept_dynamic_quest(gname, guest_entry, ind_q)
        if not accepted:
            return dict(started=False, reason='quest_log_full')
        if hasattr(self, '_leads_on_progress'):
            self._leads_on_progress(gname, guest_entry, faction_id=fid)
        return dict(started=True, qid=ind_q['qid'], faction=fid, title=ind_q['title'])

    def _complete_faction_induction(self, guest_entry, spec: factions_mod.FactionSpec, prec: dict, *, oath_line: str = ''):
        g = (guest_entry or {}).get('guest') or {}
        cid = (guest_entry or {}).get('id')
        gname = g.get('name') or (guest_entry or {}).get('name')
        tref = str(int(cid)) if cid is not None else gname
        if admission.paused(self, gname):
            return
        fid = spec.faction_id
        affs = list(prec.get('affiliations') or [])
        if fid not in affs:
            affs.append(fid)
        prec['affiliations'] = affs
        rep_map = dict(prec.get('reputation') or {})
        gain = max(0, 100 - int(rep_map.get(fid, 0)))
        if gain > 0:
            factions_mod.apply_reputation_delta(prec, fid, gain)
        else:
            rep_map.setdefault(fid, 100)
            prec['reputation'] = rep_map
        rep_map = prec.get('reputation') or {}

        is_force_order = fid in ('jedi_order', 'sith_academy')
        if is_force_order:
            side = 'jedi' if fid == 'jedi_order' else 'sith'
            prec['faction'] = side
            prec['awakened'] = True
            prec['rank'] = 'Padawan' if side == 'jedi' else 'Sith Acolyte'
            if side == 'jedi':
                prec['alignment'] = max(85, int(prec.get('alignment', 50)))
            else:
                prec['alignment'] = min(15, int(prec.get('alignment', 50)))
            epoch = self._current_epoch_tag() if hasattr(self, '_current_epoch_tag') else 'k1'
            saber = 'g_w_lghtsbr01' if side == 'jedi' else 'g_w_lghtsbr02'
            robe = ('a_robe_02' if side == 'jedi' else 'a_robe_05') if epoch == 'k2' else ('g_a_jedirobe01' if side == 'jedi' else 'g_a_clothes05')
            self._give_item_to_guest(tref, saber)
            self._give_item_to_guest(tref, robe)
            try:
                pvp_order = 'jedi' if side == 'jedi' else 'sith'
                self._sandbox_op('pvp', 'order', tref, pvp_order)
                self._synced_order[gname] = pvp_order
            except RuntimeError:
                pass
        else:
            if prec.get('faction') in ('', 'freelancer') or fid == 'mandalorians':
                prec['faction'] = fid
            if fid in ('the_exchange', 'black_vulkars', 'genoharadan'):
                prec['alignment'] = min(30, int(prec.get('alignment', 50)))
            elif fid in ('republic_fleet', 'hidden_beks', 'wookiee_resistance'):
                prec['alignment'] = max(70, int(prec.get('alignment', 50)))
            try:
                pvp_order = self._pvp_order_of(prec)
                self._sandbox_op('pvp', 'order', tref, pvp_order)
                self._synced_order[gname] = pvp_order
            except RuntimeError:
                pass

        rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
        cls_key = prec.get('advanced_class') or prec.get('class_key') or 'soldier'
        cls_spec = sandbox_mod.ADVANCED_CLASS_SPECS.get(cls_key) or sandbox_mod.CLASS_BY_KEY.get(cls_key)
        cls_lbl = prec.get('class_label') or (cls_spec['label'] if isinstance(cls_spec, dict) else (cls_spec.label if cls_spec else 'Soldier'))
        composed_title = sandbox_mod.compose_player_title(prec.get('affiliations') or (), cls_lbl)
        prec['composed_title'] = composed_title
        story_mod.record_deed(
            prec,
            'faction_inducted',
            title=f"Inducted into {spec.name}",
            planet=getattr(self.zone, 'planet', 'Galaxy'),
            faction_id=fid,
            outcome=fid,
            summary=f"Passed lore induction and swore into {spec.name} as {rank_title}.",
            rng=self.rng,
        )
        if (prec.get('destiny') or {}).get('id'):
            destiny_mod.sync_destiny_to_engine(self, gname, guest_entry)
        self._dirty_players.add(gname)
        alignment.commit(self, gname, guest_entry, prec)
        hq_lbl = factions_mod.hq_zone_for_mode(fid, self.config.galaxy_mode)
        tail = f' "{oath_line}"' if oath_line else ''
        self._say(f"[AFFILIATION] {gname} completed Lore Induction and swore into {spec.name} as {rank_title} ({composed_title}, {rep_map.get(fid, 100)} rep, HQ: {hq_lbl})!{tail}")
        return dict(joined=True, faction=fid, rank=rank_title, title=composed_title, rep=rep_map.get(fid, 100))

    def _leave_faction(self, guest_entry, raw_faction: str):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        if admission.service_blocked(self, gname):
            return dict(left=False, reason='transit_blocked')
        prec = self._ensure_player(gname, mark_dirty=True)
        spec = self._default_player_faction(prec, raw_faction)
        affs = list(prec.get('affiliations') or [])
        if spec is None or spec.faction_id not in affs:
            self._say(f"{gname}: you are not currently affiliated with '{raw_faction or 'that faction'}'.")
            return dict(left=False)
        fid = spec.faction_id
        affs.remove(fid)
        prec['affiliations'] = affs
        factions_mod.apply_reputation_delta(prec, fid, -100, floor=0)
        rep_map = dict(prec.get('reputation') or {})
        prec.get('faction_ranks', {}).pop(fid, None)
        if prec.get('faction') in (fid, 'jedi' if fid == 'jedi_order' else ('sith' if fid == 'sith_academy' else '')):
            prec['faction'] = affs[0] if affs else 'freelancer'
            prec['rank'] = (prec.get('faction_ranks') or {}).get(prec['faction'], 'Spacer')
            cls_key = prec.get('advanced_class') or prec.get('class_key') or 'soldier'
            cls_spec = sandbox_mod.ADVANCED_CLASS_SPECS.get(cls_key) or sandbox_mod.CLASS_BY_KEY.get(cls_key)
            cls_lbl = prec.get('class_label') or (cls_spec['label'] if isinstance(cls_spec, dict) else (cls_spec.label if cls_spec else 'Soldier'))
            prec['composed_title'] = sandbox_mod.compose_player_title(affs, cls_lbl)
            if fid in ('jedi_order', 'sith_academy'):
                prec['awakened'] = False
                cid = guest_entry.get('id')
                tref = str(int(cid)) if cid is not None else gname
                try:
                    pvp_order = self._pvp_order_of(prec)
                    self._sandbox_op('pvp', 'order', tref, pvp_order)
                    self._synced_order[gname] = pvp_order
                except RuntimeError:
                    pass
        fq = prec.get('active_faction_quest')
        if isinstance(fq, dict) and fq.get('faction_id') == fid:
            prec['active_faction_quest'] = None
        story_mod.record_deed(
            prec,
            'faction_defected',
            title=f"Defected from {spec.name}",
            planet=getattr(self.zone, 'planet', 'Galaxy'),
            faction_id=fid,
            outcome='defected',
            summary=f"Walked away from {spec.name} and severed rank ties.",
            rng=self.rng,
        )
        if (prec.get('destiny') or {}).get('id'):
            destiny_mod.sync_destiny_to_engine(self, gname, guest_entry)
        self._dirty_players.add(gname)
        self._save_players()
        self._say(f"[DEFECTED] {gname} left {spec.name} (standing reduced to {rep_map[fid]}).")
        return dict(left=True, faction=fid, rep=rep_map[fid])

    def _assign_or_turn_in_faction_quest(self, guest_entry, raw_faction: str = ''):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        if admission.service_blocked(self, gname):
            return dict(assigned=False, reason='transit_blocked')
        prec = self._ensure_player(gname, mark_dirty=True)
        fq = prec.get('active_faction_quest')
        if isinstance(fq, dict):
            spec = factions_mod.FACTION_BY_ID.get(fq.get('faction_id', ''))
            if spec and int(fq.get('progress', 0)) >= int(fq.get('target', 3)):
                award = rewards.grant(self, guest_entry, int(fq.get('xp_reward', 650)), int(fq.get('credit_reward', 350)))
                rep_gain = int(fq.get('rep_reward', 125))
                rep_res = factions_mod.apply_reputation_delta(prec, spec.faction_id, rep_gain)
                rep_map = dict(prec.get('reputation') or {})
                prec['quests_completed'] = int(prec.get('quests_completed') or 0) + 1
                prec['active_faction_quest'] = None
                rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
                self._save_players()
                rc_txt = (
                    ' | Rivals: ' + ', '.join(f'{k}->{nv}' for k, (_, nv) in rep_res['rival_changes'].items())
                    if rep_res.get('rival_changes')
                    else ''
                )
                self._say(f"[FACTION QUEST COMPLETE] {gname}: +{rep_gain} {spec.name} rep ({rep_map[spec.faction_id]}), {award.summary}, Rank {rank_title}{rc_txt}!")
                return dict(completed=True, faction=spec.faction_id, rep=rep_map[spec.faction_id], rank=rank_title)
            self._say(f"{gname}, active faction contract ({(spec.name if spec else fq.get('faction_id'))}): {fq.get('title')} ({fq.get('progress', 0)}/{fq.get('target', 3)}).")
            return dict(assigned=False, quest=fq)

        spec = self._default_player_faction(prec, raw_faction)
        if spec is None:
            self._say(f"{gname}: earn induction at a Faction HQ Recruiter before taking faction contracts.")
            return dict(assigned=False, reason='no_faction')
        if spec.faction_id not in (prec.get('affiliations') or ()):
            hq_z = factions_mod.hq_zone_for_mode(spec.faction_id, self.config.galaxy_mode)
            self._say(f"{gname}: complete {spec.name}'s lore induction at {hq_z} before taking {spec.name} faction contracts.")
            return dict(assigned=False, reason='not_affiliated', faction=spec.faction_id)

        lvl = self._effective_level(guest_entry)
        rep = int((prec.get('reputation') or {}).get(spec.faction_id, 0))
        _, rtitle = factions_mod.rank_for_reputation(spec, rep)
        res = self.ai_router.generate_npc_interaction(
            f"{spec.name} officer", gname, lvl, rtitle, f"Assign a dynamic {spec.name} mission.", self.zone.label
        )
        default_title, default_desc = self.rng.choice(spec.dynamic_quests)
        title = res.get('quest_title') if res.get('quest_kind') == 'hunt_camp' and res.get('quest_title') else default_title
        target = max(2, min(5, int(res.get('target_count') or 3)))
        prec['active_faction_quest'] = dict(
            faction_id=spec.faction_id,
            title=title,
            target=target,
            progress=0,
            rep_reward=125,
            xp_reward=650,
            credit_reward=350,
            is_hidden=False,
        )
        self._save_players()
        self._say(f"[{spec.short_label.upper()} QUEST] {gname}: {title} ({target} camp kills, +125 rep). {default_desc}")
        return dict(assigned=True, quest=prec['active_faction_quest'])

    def _handle_hidden_quest(self, guest_entry, raw_faction: str = ''):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        if admission.service_blocked(self, gname):
            return dict(accepted=False, reason='transit_blocked')
        prec = self._ensure_player(gname, mark_dirty=True)
        spec = self._default_player_faction(prec, raw_faction)
        if spec is None:
            self._say(f"{gname}: earn faction induction at an HQ recruiter to uncover secret missions.")
            return dict(accepted=False, reason='no_faction')
        fid = spec.faction_id
        if fid not in (prec.get('affiliations') or ()):
            self._say(f"{gname}: you must join {spec.name} before accessing their secret contracts.")
            return dict(accepted=False, reason='not_affiliated', faction=fid)
        hq = spec.hidden_quest
        rep = int((prec.get('reputation') or {}).get(fid, 0))
        ok_feat, feat_msg = factions_mod.can_access_faction_feature(prec, fid, min_rep=hq.rep_required)
        if not ok_feat:
            self._say(f"[HIDDEN LOCKED] {gname}: '{hq.title}' — {feat_msg}")
            reason_code = 'rival_conflict' if 'Blocked by rival' in feat_msg else 'rep_too_low'
            return dict(accepted=False, reason=reason_code, rep=rep, required=hq.rep_required)
        if fid in (prec.get('hidden_completed') or ()):
            self._say(f"{gname}: you already completed {spec.name}'s secret operation '{hq.title}'.")
            return dict(accepted=False, reason='already_completed')
        if gname in self.hidden_spawns:
            self._say(f"{gname}: {hq.target_name} is already marked on your perimeter!")
            return dict(accepted=False, reason='already_active')

        gpos = g.get('position') or [0.0, 0.0, 0.0]
        spawn_pt = (float(gpos[0]) + 4.2, float(gpos[1]) + 2.0, float(gpos[2]))
        res = self._spawn_hostile_creature((hq.target_tpl, 'g_darkjedi01', 'g_mandalor01'), spawn_pt, tier='champion', allow_near_hub=True)
        if not res:
            self._say(f"{gname}: covert grounds unsettled — try again in a moment.")
            return dict(accepted=False, reason='spawn_failed')
        cid, _tpl, _hp = res
        self.hidden_spawns[gname] = dict(
            faction_id=fid, champion_id=cid, champion_name=hq.target_name,
            spawned_at=time.monotonic(), missing_since=None,
        )
        prec['active_faction_quest'] = dict(
            faction_id=fid,
            title=hq.title,
            target=1,
            progress=0,
            rep_reward=200,
            xp_reward=900,
            credit_reward=500,
            is_hidden=True,
        )
        self._save_players()
        self._say(f"[HIDDEN QUEST] {gname}: {hq.title} — {hq.prompt} (ID {cid})")
        return dict(accepted=True, champion_id=cid, faction=fid, title=hq.title)

    def _complete_hidden_quest(self, guest_entry, hidden_spawn):
        g = guest_entry.get('guest') or {}
        cid = guest_entry.get('id')
        gname = g.get('name') or guest_entry.get('name')
        if admission.service_blocked(self, gname):
            return dict(completed=False, reason='transit_blocked')
        tref = str(int(cid)) if cid is not None else gname
        fid = hidden_spawn['faction_id']
        spec = factions_mod.FACTION_BY_ID[fid]
        hq = spec.hidden_quest
        prec = self._ensure_player(gname, mark_dirty=True)

        award = rewards.grant(self, guest_entry, 900, 500)
        factions_mod.apply_reputation_delta(prec, fid, 200)
        rep_map = dict(prec.get('reputation') or {})
        for tpl in hq.reward_items:
            self._give_item_to_guest(tref, tpl)
        self._apply_perk_op(tref, hq.bonus_feats, hq.bonus_spells, hq.bonus_fp)
        unlocked = list(prec.get('unlocked_perks') or [])
        if f'{fid}:hidden' not in unlocked:
            unlocked.append(f'{fid}:hidden')
        prec['unlocked_perks'] = unlocked
        completed_list = list(prec.get('hidden_completed') or [])
        if fid not in completed_list:
            completed_list.append(fid)
        prec['hidden_completed'] = completed_list
        prec['quests_completed'] = int(prec.get('quests_completed') or 0) + 1
        fq = prec.get('active_faction_quest')
        if isinstance(fq, dict) and fq.get('faction_id') == fid and fq.get('is_hidden'):
            prec['active_faction_quest'] = None
        rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
        self._save_players()
        self._say(
            f"[SECRET VICTORY] {gname} completed '{hq.title}' ({award.summary}, +200 {spec.name} rep -> {rank_title})! Earned {hq.perk_label or 'Relic Cache'}!"
        )

    def _dispatch_grounded_npc_dialogue(self, guest_entry, npc_rec: dict, speech: str) -> dict:
        """Run NPC speech through canonical dossier + async (or offline fast-path) PDVA sync."""
        g = (guest_entry or {}).get('guest') or {}
        gname = g.get('name') or (guest_entry or {}).get('name') or 'Traveller'
        if admission.service_blocked(self, gname):
            return dict(ok=False, reply='', applied_action='none', rejected_reason='transit_blocked')
        self._set_conversation_partner(gname, npc_rec, time.monotonic())
        dossier = story_mod.build_npc_ground_truth_dossier(
            self, npc_rec, gname, guest_entry, speech,
            check_inventory_fn=self._check_quest_inventory_item,
        )
        fallback = story_mod.build_offline_npc_pdva(dossier, speech)
        router = getattr(self, 'ai_router', None)
        if (
            router is not None
            and hasattr(router, 'has_live_backend')
            and router.has_live_backend()
            and hasattr(router, 'submit_async')
            and hasattr(router, 'run_grounded_npc_turn')
        ):
            def _run_live(d=dossier, s=speech, fb=fallback):
                story_mod.enrich_dossier_with_live_ai(d, router, s)
                return router.run_grounded_npc_turn(
                    d, s, fallback=fb, compiled_prompt=str(d.get('compiled_prompt') or ''),
                )

            queued, status = router.submit_async(
                gname,
                f"npc:{npc_rec.get('name') or 'npc'}",
                _run_live,
                lambda res, nr=npc_rec, pn=gname, ge=guest_entry, d=dossier: story_mod.validate_and_apply_pdva(
                    self, nr, pn, ge, res, d,
                ),
                fallback=fallback,
                timeout_sec=28.0,
            )
            if not queued and status == 'cooldown':
                return story_mod.validate_and_apply_pdva(self, npc_rec, gname, guest_entry, fallback, dossier)
            return dict(ok=True, async_queued=queued, status=status, reply=fallback['reply'])
        return story_mod.validate_and_apply_pdva(self, npc_rec, gname, guest_entry, fallback, dossier)

    def _dispatch_quest_beat_voice(self, pname: str, guest_entry: dict | None, quest: dict | None,
                                   speaker_name: str, speaker_role: str, beat_kind: str,
                                   *, npc_id: int = 0, extra: dict | None = None,
                                   live_only: bool = False) -> dict:
        """Compile server quest parameters and asynchronously voice the NPC reaction via Player2/OpenRouter."""
        packet = story_mod.build_quest_beat_packet(
            self, quest, speaker_name, speaker_role, beat_kind, pname, guest_entry, extra=extra,
        )
        fallback = story_mod.build_offline_beat_voice(packet)
        router = getattr(self, 'ai_router', None)
        if (
            router is not None
            and hasattr(router, 'has_live_backend')
            and router.has_live_backend()
            and hasattr(router, 'submit_async')
            and hasattr(router, 'voice_quest_beat')
        ):
            qid = str((quest or {}).get('qid') or 'hq')[:10]
            req_key = f"qvoice:{qid}:{beat_kind}:{str(speaker_name or 'npc')[:18]}"
            queued, status = router.submit_async(
                pname,
                req_key,
                lambda p=packet, fb=fallback: router.voice_quest_beat(p, fallback=fb),
                lambda res, p=packet, nid=int(npc_id or 0): story_mod.emit_voiced_quest_beat(
                    self, p, res, npc_id=nid,
                ),
                fallback=fallback,
                timeout_sec=28.0,
                bypass_cooldown=True,
            )
            if queued or status == 'in_flight':
                return dict(ok=True, async_queued=queued, status=status, packet=packet)
            if live_only:
                return dict(ok=True, async_queued=False, status=status, packet=packet)
            return story_mod.emit_voiced_quest_beat(self, packet, fallback, npc_id=npc_id)
        if live_only:
            return dict(ok=True, async_queued=False, status='offline_skipped', packet=packet)
        return story_mod.emit_voiced_quest_beat(self, packet, fallback, npc_id=npc_id)

    def _open_faction_leader_menu(self, cid: int, pname: str, guest_entry: dict, npc_rec: dict, spec: factions_mod.FactionSpec):
        prec = self._ensure_player(pname)
        fid = spec.faction_id
        csnap = factions_mod.career_snapshot_for_player(prec, fid)
        rep = int(csnap.get('rep', 0))
        rtitle = str(csnap.get('prestige_title') or csnap.get('rank_title') or 'Aspirant')
        ind_spec = factions_mod.induction_for_faction(fid)
        active_ind = next(
            (q for q in (prec.get('active_dynamic_quests') or ()) if isinstance(q, dict) and not q.get('completed') and q.get('faction_induction_id') == fid),
            None,
        )
        censure_st = csnap.get('censure_status', 'good_standing')
        doc_lbl = f" | Doctrine: {csnap['doctrine_name']}" if csnap.get('doctrine_name') else ''
        cen_lbl = f" | CENSURE: {censure_st.upper()}" if censure_st != 'good_standing' else ''
        if fid in (prec.get('affiliations') or ()):
            row1 = f"1. Request {spec.short_label} Contract"
            act1 = lambda ge=guest_entry, f=fid: self._assign_or_turn_in_faction_quest(ge, f)
            status_line = f"Stage {csnap['stage_num']} {csnap['stage_name']}: {rtitle} ({rep} rep){doc_lbl}{cen_lbl}"
        elif active_ind is not None and (dq_mod.current_stage(active_ind) or {}).get('kind') == 'return_turnin':
            row1 = f"1. Complete {spec.short_label} Oath (Turn In)"
            act1 = lambda ge=guest_entry, f=fid: self._start_faction_induction(ge, f)
            status_line = f"Induction ready for final oath."
        elif active_ind is not None:
            st_lbl = (dq_mod.current_stage(active_ind) or {}).get('label') or 'Trial active'
            row1 = f"1. Check Trial ({active_ind.get('title')})"[:62]
            act1 = lambda ge=guest_entry, f=fid: self._start_faction_induction(ge, f)
            status_line = f"Current Step: {st_lbl}"
        else:
            row1 = f"1. Begin Induction: {ind_spec.title if ind_spec else spec.name}"[:62]
            act1 = lambda ge=guest_entry, f=fid: self._start_faction_induction(ge, f)
            status_line = (ind_spec.lore_pitch if ind_spec else spec.join_blurb) + cen_lbl

        if censure_st in ('warning', 'probation'):
            def _do_penance(p=pname, g=guest_entry, f=fid, s=spec, c=int(cid), nr=npc_rec):
                if admission.service_blocked(self, p):
                    return
                pr = self._ensure_player(p, mark_dirty=True)
                ok_p, msg_p = factions_mod.complete_atonement_penance(pr, f)
                self._save_players()
                self._say_to_player(p, g, f"[ATONEMENT] {p}: {msg_p}")
                if ok_p:
                    self._open_faction_leader_menu(c, p, g, nr, s)
            row2 = '2. Complete Atonement Penance (Clear Probation)'
            act2 = _do_penance
        else:
            row2 = f"2. Ask {npc_rec.get('name')} About {spec.short_label}"[:62]
            act2 = lambda ge=guest_entry, nr=npc_rec, sn=spec.name: self._dispatch_grounded_npc_dialogue(
                ge, nr, f"Tell me what joining the {sn} demands."
            )

        body = settings_page._wrap_desc(
            [f"{npc_rec.get('name')} - {npc_rec.get('title', spec.name)}", status_line],
            width=44,
        ).replace('—', '-')[:1990]
        menu_spec = {
            'button': spec.short_label[:24],
            'title': settings_page._clip_utf8(f"{spec.name.upper()} HQ", 40),
            'text': body,
            'rows': [
                row1[:62],
                row2[:62],
                '3. Check Faction & Career Standings',
                '4. Personal Chronicle',
                '5. Negotiate Terms / Intel (>Table)',
            ],
            'back': 'Leave',
        }
        self.send_remote_menu(
            int(cid),
            menu_spec,
            [
                act1,
                act2,
                lambda p=pname: self._say(
                    f"[REP] {p}: " + (' | '.join(
                        f"{factions_mod.FACTION_BY_ID[k].short_label}:{v}"
                        for k, v in (self._ensure_player(p).get('reputation') or {}).items()
                        if k in factions_mod.FACTION_BY_ID
                    ) or 'none yet')
                ),
                lambda p=pname: self._say(story_mod.format_story_chronicle(self._ensure_player(p))),
                lambda c=int(cid), p=pname, g=guest_entry, nr=npc_rec, s=spec: self._open_npc_negotiation_menu(c, p, g, nr, s),
            ],
        )

    def _open_npc_negotiation_menu(self, cid: int, pname: str, guest_entry: dict, npc_rec: dict, spec: factions_mod.FactionSpec):
        """Open interactive multi-round D&D negotiation table (`AILIVE-2`) in `ModMenuScreen`."""
        fid = spec.faction_id
        npc_name = str(npc_rec.get('name') or spec.short_label)
        npc_key = ailive_cards_mod.sanitize_npc_key(npc_rec.get('tag') or f'{fid}_{npc_name}')
        card = self.npc_cards.load_or_mint(
            npc_key, name=npc_name, role=str(npc_rec.get('role') or 'leader'),
            faction_id=fid, zone_id=getattr(self.zone, 'zone_id', ''),
        )
        sess_key = (pname.lower(), npc_key)
        session = self._negotiations.get(sess_key)
        if not isinstance(session, dict) or session.get('status') != 'open':
            session = ailive_neg_mod.start_negotiation_session(
                card, pname, topic=f"{spec.short_label} Sanction", ask_value=240, base_offer=0,
            )
            self._negotiations[sess_key] = session

        ask_v = int(session.get('ask_value') or 240)
        low_step = max(10, int(round(ask_v * 0.55)))
        fair_step = max(int(session.get('min_tolerance') or ask_v), int(round(ask_v * 0.90)))
        full_step = max(ask_v, int(session.get('fair_value') or ask_v))
        tref = str(int(cid)) if cid is not None else pname

        def _submit(amt: int, tone_kind: str = 'transactional'):
            fresh = guest_entry
            try:
                net_res = self.host.state('netstatus') or {}
                fresh = self._find_guest_by_name(net_res.get('clients'), pname) or guest_entry
            except Exception:
                pass
            try:
                credits_held, _ = econ.inspect_inventory(self, fresh, pname)
            except RuntimeError:
                credits_held = int(((fresh or {}).get('guest') or {}).get('credits') or 0)
            explicit = ailive_dec_mod.explicit_tone(
                tone_kind,
                bribe=1 if tone_kind == 'transactional' else 0,
                respect=1 if tone_kind == 'respectful' else 0,
            )
            res = ailive_neg_mod.step_negotiation_round(
                session, card, offer_credits=amt, tone=explicit, player_credits=credits_held,
            )
            if res.get('status') == 'agreed':
                try:
                    self._sandbox_op('grant', tref, 0, -int(amt), '-')
                except RuntimeError as err:
                    session['status'] = 'open'
                    session['last_note'] = f'Payment failed ({err}).'
                    self._say_to_player(pname, fresh, f"[{npc_name}] Payment failed ({err}).")
                    return
                self.npc_cards.save(card, keep_player=pname)
                prec = self._ensure_player(pname, mark_dirty=True)
                factions_mod.apply_reputation_delta(prec, fid, 15)
                self._save_players()
                self._say_to_player(pname, fresh, f"[{npc_name}] Agreed: {amt} cr accepted (+15 {spec.short_label} rep).")
                return
            self.npc_cards.save(card, keep_player=pname)
            self._say_to_player(pname, fresh, f"[{npc_name}] {session.get('last_note')}")
            if session.get('status') == 'open':
                self._open_npc_negotiation_menu(cid, pname, fresh, npc_rec, spec)

        def _press():
            tone = ailive_dec_mod.explicit_tone('respectful', respect=2)
            band = ailive_dec_mod.compute_dnd_band(card, pname, tone, player_level=self._effective_level(guest_entry))
            if band['outcome'] in ('favorable', 'pass'):
                session['min_tolerance'] = max(20, int(round(session['min_tolerance'] * 0.90)))
                session['ask_value'] = max(session['min_tolerance'], int(round(session['ask_value'] * 0.90)))
                session['last_note'] = f"Persuasion succeeded ({band['total']} vs DC {band['dc']})! Ask lowered to {session['ask_value']} cr."
            else:
                session['patience'] = max(0, int(session['patience']) - 1)
                session['last_note'] = f"Unmoved ({band['total']} vs DC {band['dc']}); patience {session['patience']}."
                if session['patience'] <= 0:
                    session['status'] = 'walked_away'
                    ailive_cards_mod.update_player_relation(card, pname, trust_delta=-8)
            self.npc_cards.save(card, keep_player=pname)
            self._say_to_player(pname, guest_entry, f"[{npc_name}] {session['last_note']}")
            if session.get('status') == 'open':
                self._open_npc_negotiation_menu(cid, pname, guest_entry, npc_rec, spec)

        def _walk():
            session['status'] = 'closed'
            self._say_to_player(pname, guest_entry, f"[{npc_name}] Talks adjourned.")

        menu_spec = ailive_neg_mod.render_negotiation_modmenu(session, card)
        self.send_remote_menu(
            int(cid),
            menu_spec,
            [
                lambda a=low_step: _submit(a, 'transactional'),
                lambda a=fair_step: _submit(a, 'transactional'),
                lambda a=full_step: _submit(a, 'respectful'),
                _press,
                _walk,
            ],
        )

    def _talk_to_hq_npc(self, guest_entry, legend_rec, speech=''):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        if admission.service_blocked(self, gname):
            return None
        fid = legend_rec.get('faction_id')
        role = legend_rec.get('role')
        prec = self._ensure_player(gname)
        lvl = self._effective_level(guest_entry)
        self._set_conversation_partner(gname, legend_rec, time.monotonic())
        if role in ('greeter', 'messenger'):
            return self._dispatch_grounded_npc_dialogue(guest_entry, legend_rec, speech)
        came_because = ''
        if not speech and hasattr(self, '_lead_note_for_npc'):
            came_because = self._lead_note_for_npc(gname, legend_rec, guest_entry)
        if speech:
            if role == 'quest_broker' or dq_mod.looks_like_quest_inquiry(speech) or fid:
                return self._dispatch_grounded_npc_dialogue(guest_entry, legend_rec, speech)
        if role == 'quest_broker':
            cid = guest_entry.get('id')
            if cid is not None:
                self._open_job_board_menu(int(cid), gname, guest_entry)
            return dict(broker=True)
        if not fid:
            if role == 'bounty':
                return self._assign_or_turn_in_bounty(guest_entry)
            if role in ('jedi', 'sith'):
                target_f = 'jedi_order' if role == 'jedi' else 'sith_academy'
                spec_o = factions_mod.FACTION_BY_ID[target_f]
                self._say(f"[{legend_rec['name']}] "
                          + factions_mod.format_faction_lore_lead(spec_o, galaxy_mode=self.config.galaxy_mode))
                return dict(joined=False, reason='lore_gate_required', faction=target_f)
            return None

        spec = factions_mod.FACTION_BY_ID.get(fid)
        rep = int((prec.get('reputation') or {}).get(fid, 0))
        _, rtitle = factions_mod.rank_for_reputation(spec, rep)
        router = getattr(self, 'ai_router', None)
        if router is not None and hasattr(router, 'has_live_backend') and router.has_live_backend():
            ind_state = story_mod._induction_status_for_npc(self, legend_rec, gname, prec, lvl)
            self._dispatch_quest_beat_voice(
                gname, guest_entry, None,
                str(legend_rec['name']), str(legend_rec.get('title', role)), 'hq_greeting',
                npc_id=int(legend_rec.get('id') or 0),
                extra=dict(
                    faction_name=spec.name,
                    rank_title=rtitle,
                    rep=rep,
                    induction_status=ind_state.get('status'),
                    induction_detail=ind_state.get('detail'),
                    **(dict(came_because=came_because) if came_because else {}),
                ),
                live_only=True,
            )
        else:
            self._say(f"[{legend_rec['name']} — {legend_rec.get('title', role)}] {legend_rec.get('greeting', spec.join_blurb)}")
        if role == 'leader':
            cid = guest_entry.get('id')
            if cid is not None:
                self._open_faction_leader_menu(int(cid), gname, guest_entry, legend_rec, spec)
                return dict(leader_menu=True, faction=fid)
            return self._start_faction_induction(guest_entry, fid)
        if role == 'officer':
            return self._assign_or_turn_in_faction_quest(guest_entry, fid)
        if role == 'secret':
            return self._handle_hidden_quest(guest_entry, fid)
        if role == 'quartermaster':
            ok_qm, qm_msg = factions_mod.can_access_faction_feature(prec, fid, min_rep=100)
            if not ok_qm and 'Blocked by rival' in qm_msg:
                self._say(f"[{legend_rec['name']}] {qm_msg}")
                return dict(quartermaster=False, faction=fid, blocked=True, reason='rival_conflict')
            perks = factions_mod.unlocked_perks_for_rep(spec, rep)
            if fid in (prec.get('affiliations') or ()):
                self._sync_faction_rank_and_perks(guest_entry, spec, prec)
                self._save_players()
            self._say(f"[{legend_rec['name']}] {spec.name} Armory ({rtitle}): {len(perks)} rank tier(s) active.")
            return dict(quartermaster=True, faction=fid, tiers=len(perks))
        return None

    def _sync_player_dynamic_journals(self, pname: str, *, guest_entry=None, notify: bool = True):
        prec = self._ensure_player(pname)
        quests = list(prec.get('active_dynamic_quests') or [])
        if not quests:
            return 0
        tref = pname
        if isinstance(guest_entry, dict) and guest_entry.get('id') is not None:
            tref = str(int(guest_entry['id']))
        pushed = 0
        for q in quests:
            if not isinstance(q, dict):
                continue
            payload = dq_mod.format_dynamic_quest_journal(q, notify=notify)
            b64 = base64.b64encode(json.dumps(payload, separators=(',', ':')).encode('utf-8')).decode('ascii')
            try:
                self._sandbox_op('journal_to', tref, b64)
                pushed += 1
            except RuntimeError:
                pass
        return pushed

    def _check_quest_inventory_item(self, guest_entry, pname: str, resref: str) -> tuple[bool, int]:
        """Verify `resref` exists in player's live C++ engine inventory (never trust flags alone)."""
        tpl = str(resref or '').strip().lower()
        if not tpl:
            return True, 0
        cid = (guest_entry or {}).get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else str(pname)
        try:
            inv_res = self._sandbox_op('inventory', tref)
        except RuntimeError:
            return False, 0
        total = 0
        for it in (inv_res or {}).get('items') or ():
            if isinstance(it, dict) and not it.get('equipped') and str(it.get('resref') or '').strip().lower() == tpl:
                total += max(1, int(it.get('stack') or 1))
        return total > 0, total

    def _consume_quest_inventory_item(self, guest_entry, pname: str, resref: str, count: int = 1) -> bool:
        """Atomically verify and remove `count` of `resref` via `coopsandbox take_item`."""
        tpl = str(resref or '').strip().lower()
        if not tpl:
            return True
        ok_has, avail = self._check_quest_inventory_item(guest_entry, pname, tpl)
        if not ok_has or avail < int(count):
            return False
        cid = (guest_entry or {}).get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else str(pname)
        try:
            tres = self._sandbox_op('take_item', tref, tpl, int(count))
        except RuntimeError:
            return False
        return int((tres or {}).get('removed') or 0) >= int(count)

    def _despawn_dynamic_quest_props(self, qid: str):
        sp = self.dq_spawns.pop(str(qid), None)
        if not isinstance(sp, dict):
            return
        ids = []
        for k in (
            'corpse_id', 'clue_id', 'salvage_id', 'champion_id', 'thief_id',
            'drop_id', 'prop_id', 'nexus_id', 'vip_id', 'hostage_id',
            'extract_id', 'courier_id', 'patron_id',
        ):
            if sp.get(k):
                ids.append(int(sp[k]))
        for arr_k in ('suspect_ids', 'node_ids', 'disputant_ids'):
            for oid in (sp.get(arr_k) or ()):
                if oid:
                    ids.append(int(oid))
        for oid in ids:
            try:
                self._sandbox_op('remove_object', oid)
            except RuntimeError:
                try:
                    self._sandbox_op('kill', oid)
                except RuntimeError:
                    pass

    def _quest_spawn_spot(self, idx: int = 0):
        pool = list(getattr(self, 'outer_anchors', ()) or ())
        if not pool:
            pool = list(getattr(self, 'anchors', ()) or ())
        if not pool:
            hub = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
            return (hub[0] + 4.0 + idx * 1.6, hub[1] + 2.5, hub[2])
        pt = pool[idx % len(pool)]
        return self._safe_point((float(pt[0]) + (idx % 3) * 0.9, float(pt[1]) - (idx % 2) * 0.9, float(pt[2])), clearance=0.75)

    def _spawn_verified_quest_npc(self, tpl: str, spot, *, hostile: bool = False, hp_val: int = 120) -> int:
        faction_arg = 1 if hostile else 5
        candidates = (str(tpl or '').strip() or 'g_sithcomm01', 'g_sithcomm01', 'g_assaultdroid01', 'g_darkjedi01')
        for cand_tpl in candidates:
            try:
                s_res = self._sandbox_op(
                    'spawn', cand_tpl,
                    f'{float(spot[0]):.2f}', f'{float(spot[1]):.2f}', f'{float(spot[2]):.2f}',
                    faction_arg, str(max(40, int(hp_val))),
                )
            except RuntimeError:
                continue
            oid = int((s_res or {}).get('id') or 0)
            if oid > 0:
                try:
                    self._sandbox_op('set_faction', oid, faction_arg)
                except RuntimeError:
                    pass
                return oid
        return 0

    def _materialize_player_quests_for_zone(self, pname: str, *, guest_entry=None):
        prec = self._ensure_player(pname)
        quests = list(prec.get('active_dynamic_quests') or [])
        if not quests:
            return 0
        hub_pt = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
        owner_party = self._party_of(pname)
        owner_pid = int(owner_party['id']) if owner_party else 0
        made = 0
        for q in quests:
            if not isinstance(q, dict) or q.get('completed'):
                continue
            qid = str(q.get('qid') or q.get('id') or '')
            if not qid:
                continue
            arch = str(q.get('archetype') or '')
            st = dq_mod.current_stage(q)
            s_idx = int(q.get('stage_index') or 0)
            existing = self.dq_spawns.get(qid)
            if isinstance(existing, dict):
                if (
                    existing.get('zone_id') == self.zone.zone_id
                    and int(existing.get('stage_index', -1)) == s_idx
                ):
                    continue
                self._despawn_dynamic_quest_props(qid)

            st_kind = str((st or {}).get('kind') or '')
            if s_idx == 0 and st_kind == 'defeat_or_confront' and q.get('target_zone'):
                target_z = str(q.get('target_zone')).lower()
            else:
                target_z = str((st or {}).get('zone_id') or q.get('target_zone') or q.get('origin_zone') or '').lower()
            origin_z = str(q.get('origin_zone') or q.get('zone_id') or '').lower()

            if arch == 'murder_investigation':
                if self.zone.zone_id not in (origin_z, target_z):
                    continue
                scene_spot = self._quest_spawn_spot(0)
                clue_spot = self._safe_point((scene_spot[0] + 1.6, scene_spot[1] + 1.1, scene_spot[2]), clearance=0.7)
                sp_rec = dict(
                    zone_id=self.zone.zone_id, owner=pname, party_id=owner_pid,
                    stage_index=s_idx, corpse_id=0, clue_id=0, suspect_ids=[],
                )
                victim = str(q.get('victim_name') or q.get('victim') or 'Murdered Courier')[:36]
                try:
                    c_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_CORPSE, f'dq_corpse_{qid}', f'dq_corpse_{qid}',
                        f'{scene_spot[0]:.2f}', f'{scene_spot[1]:.2f}', f'{scene_spot[2]:.2f}',
                        '0.0', f'{victim} (Corpse)'
                    )
                    if c_res.get('id'):
                        sp_rec['corpse_id'] = int(c_res['id'])
                        self._sandbox_op('interact_register', int(c_res['id']), f'dq_corpse_{qid}')
                except RuntimeError:
                    pass
                try:
                    k_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_METAL_CASE, f'dq_clue_{qid}', f'dq_clue_{qid}',
                        f'{clue_spot[0]:.2f}', f'{clue_spot[1]:.2f}', f'{clue_spot[2]:.2f}',
                        '0.0', 'Encrypted Evidence Case'
                    )
                    if k_res.get('id'):
                        sp_rec['clue_id'] = int(k_res['id'])
                        self._sandbox_op('interact_register', int(k_res['id']), f'dq_clue_{qid}')
                except RuntimeError:
                    pass
                suspects = list(q.get('suspects') or ())
                for idx_s, sus in enumerate(suspects[:2]):
                    stpl = str(sus.get('tpl') or 'g_sithcomm01')
                    sspot = self._safe_point((hub_pt[0] - 2.6 + idx_s * 5.0, hub_pt[1] + 2.4, hub_pt[2]), clearance=0.75)
                    sid = self._spawn_verified_quest_npc(stpl, sspot, hostile=False, hp_val=120)
                    if sid:
                        try:
                            self._sandbox_op('interact_register', sid, f'dq_suspect_{qid}_{idx_s}')
                        except RuntimeError:
                            pass
                        sp_rec['suspect_ids'].append(sid)
                q['scene_pos'] = [round(scene_spot[0], 1), round(scene_spot[1], 1)]
                self.dq_spawns[qid] = sp_rec
                made += 1
                continue

            if st is None:
                continue
            if target_z and self.zone.zone_id != target_z:
                continue

            kind = str(st.get('kind') or '')
            meta = st.get('meta') or {}
            sp_rec = dict(zone_id=self.zone.zone_id, owner=pname, party_id=owner_pid, stage_index=s_idx)
            lvl = self._effective_level(guest_entry) if guest_entry else 4
            hp_val = (75 + lvl * 25) if lvl <= 3 else (120 + lvl * 30)

            if kind == 'defeat_or_confront':
                if arch == 'cull_hunt':
                    self.dq_spawns[qid] = sp_rec
                    made += 1
                elif meta.get('supports_confront') and not meta.get('thief_attacked'):
                    spot = self._safe_point((hub_pt[0] + 4.4, hub_pt[1] + 2.6, hub_pt[2]), clearance=0.75) if self._zone_is_safe() else self._quest_spawn_spot(1)
                    ttpl = str(meta.get('target_tpl') or q.get('target_tpl') or 'g_blkvulkgang01')
                    tid = self._spawn_verified_quest_npc(ttpl, spot, hostile=False, hp_val=max(110, hp_val // 2))
                    if tid:
                        try:
                            self._sandbox_op('interact_register', tid, f'dq_thief_{qid}')
                        except RuntimeError:
                            pass
                        sp_rec['thief_id'] = tid
                        self.dq_spawns[qid] = sp_rec
                        made += 1
                else:
                    if self._zone_is_safe():
                        spot = self._safe_point((hub_pt[0] + 5.2, hub_pt[1] + 2.8, hub_pt[2]), clearance=0.75)
                    else:
                        spot = self._quest_spawn_spot(3)
                    ctpl = str(meta.get('target_tpl') or q.get('target_tpl') or 'g_darkjedi01')
                    cid = self._spawn_verified_quest_npc(ctpl, spot, hostile=True, hp_val=hp_val)
                    if cid:
                        sp_rec['champion_id'] = cid
                        self.dq_spawns[qid] = sp_rec
                        made += 1
                        if q.get('faction_induction_id') and guest_entry is not None:
                            self._dispatch_quest_beat_voice(
                                pname, guest_entry, q,
                                str(meta.get('target_name') or q.get('target_name') or 'Challenger'),
                                'faction_challenger', 'confront_attack',
                                npc_id=cid, live_only=True,
                            )
            elif kind == 'loot_pickup':
                if not meta.get('drop_claimed'):
                    spot = self._safe_point((hub_pt[0] + 3.4, hub_pt[1] + 1.8, hub_pt[2]), clearance=0.7) if self._zone_is_safe() else self._quest_spawn_spot(1)
                    plc_id = dq_mod.PLC_FOOTLOCKER if arch == 'salvage_recovery' else dq_mod.PLC_METAL_CASE
                    lbl = dq_mod._clip(str(meta.get('drop_label') or q.get('required_item_label') or 'Recovered Pack'), 36)
                    try:
                        d_res = self._sandbox_op(
                            'spawn_placeable', plc_id, f'dq_drop_{qid}', f'dq_drop_{qid}',
                            f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                            '0.0', lbl,
                        )
                        if d_res.get('id'):
                            did = int(d_res['id'])
                            self._sandbox_op('interact_register', did, f'dq_drop_{qid}')
                            sp_rec['drop_id'] = did
                            self.dq_spawns[qid] = sp_rec
                            made += 1
                    except RuntimeError:
                        pass
            elif kind == 'interact_prop':
                if arch == 'sabotage_sweep':
                    cnt = max(1, min(4, int(st.get('target_count') or 2)))
                    nids = []
                    for ni in range(cnt):
                        spot = self._quest_spawn_spot(ni + 2)
                        try:
                            n_res = self._sandbox_op(
                                'spawn_placeable', dq_mod.PLC_COMP_PANEL, f'dq_node_{qid}_{ni}', f'dq_node_{qid}_{ni}',
                                f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                                '0.0', f'Hostile Relay #{ni + 1}',
                            )
                            if n_res.get('id'):
                                oid = int(n_res['id'])
                                self._sandbox_op('interact_register', oid, f'dq_node_{qid}_{ni}')
                                nids.append(oid)
                        except RuntimeError:
                            pass
                    if nids:
                        sp_rec['node_ids'] = nids
                        self.dq_spawns[qid] = sp_rec
                        made += 1
                else:
                    spot = self._safe_point((hub_pt[0] + 2.8, hub_pt[1] + 2.4, hub_pt[2]), clearance=0.7) if self._zone_is_safe() else self._quest_spawn_spot(0)
                    lbl = str(meta.get('droid_name') or 'Mission Terminal')[:36]
                    try:
                        p_res = self._sandbox_op(
                            'spawn_placeable', dq_mod.PLC_COMP_PANEL, f'dq_prop_{qid}', f'dq_prop_{qid}',
                            f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                            '0.0', lbl,
                        )
                        if p_res.get('id'):
                            pid = int(p_res['id'])
                            self._sandbox_op('interact_register', pid, f'dq_prop_{qid}')
                            sp_rec['prop_id'] = pid
                            self.dq_spawns[qid] = sp_rec
                            made += 1
                    except RuntimeError:
                        pass
            elif kind == 'moral_choice_nexus':
                spot = self._safe_point((hub_pt[0] + 3.0, hub_pt[1] - 2.2, hub_pt[2]), clearance=0.7) if self._zone_is_safe() else self._quest_spawn_spot(2)
                lbl = 'Code Pillar' if meta.get('role') == 'code_trial' else ('Dispute Arbitrator Console' if meta.get('role') == 'mediation_verdict' else 'Dark Force Nexus')
                plc_row = dq_mod.PLC_CRYSTAL if meta.get('role') in ('code_trial', 'force_nexus') else dq_mod.PLC_COMP_PANEL
                try:
                    n_res = self._sandbox_op(
                        'spawn_placeable', plc_row, f'dq_nexus_{qid}', f'dq_nexus_{qid}',
                        f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                        '0.0', lbl,
                    )
                    if n_res.get('id'):
                        nid = int(n_res['id'])
                        self._sandbox_op('interact_register', nid, f'dq_nexus_{qid}')
                        sp_rec['nexus_id'] = nid
                        self.dq_spawns[qid] = sp_rec
                        made += 1
                except RuntimeError:
                    pass
            elif kind == 'talk_npc':
                if arch == 'faction_diplomacy_mediation':
                    dids = []
                    for di in range(2):
                        spot = self._safe_point((hub_pt[0] - 2.4 + di * 4.4, hub_pt[1] + 2.0, hub_pt[2]), clearance=0.75)
                        did = self._spawn_verified_quest_npc('g_sithcomm01', spot, hostile=False, hp_val=120)
                        if did:
                            try:
                                self._sandbox_op('interact_register', did, f'dq_disp_{qid}_{di}')
                            except RuntimeError:
                                pass
                            dids.append(did)
                    if dids:
                        sp_rec['disputant_ids'] = dids
                        self.dq_spawns[qid] = sp_rec
                        made += 1
                else:
                    nrole = meta.get('npc_role') or 'vip'
                    tag_role = f'dq_hostage_{qid}' if nrole == 'hostage' else f'dq_vip_{qid}'
                    spot = self._quest_spawn_spot(1)
                    vid = self._spawn_verified_quest_npc('g_sithcomm01', spot, hostile=False, hp_val=120)
                    if vid:
                        try:
                            self._sandbox_op('interact_register', vid, tag_role)
                        except RuntimeError:
                            pass
                        sp_rec['hostage_id' if nrole == 'hostage' else 'vip_id'] = vid
                        self.dq_spawns[qid] = sp_rec
                        made += 1
            elif kind == 'escort_vip':
                spot = self._safe_point((hub_pt[0] + 1.5, hub_pt[1] - 1.5, hub_pt[2]), clearance=0.7) if self._zone_is_safe() else self._quest_spawn_spot(0)
                try:
                    e_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_COMP_PANEL, f'dq_extract_{qid}', f'dq_extract_{qid}',
                        f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                        '0.0', 'Extraction Beacon',
                    )
                    if e_res.get('id'):
                        eid = int(e_res['id'])
                        self._sandbox_op('interact_register', eid, f'dq_extract_{qid}')
                        sp_rec['extract_id'] = eid
                        self.dq_spawns[qid] = sp_rec
                        made += 1
                except RuntimeError:
                    pass
            elif kind == 'deliver_item':
                spot = self._safe_point((hub_pt[0] + 2.8, hub_pt[1] + 2.4, hub_pt[2]), clearance=0.7)
                role_tag = f'dq_prop_{qid}' if arch == 'droid_repair_fetch' else f'dq_courier_{qid}'
                lbl = str(meta.get('droid_name') or 'Starport Courier Drop')[:36]
                try:
                    r_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_COMP_PANEL, role_tag, role_tag,
                        f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                        '0.0', lbl,
                    )
                    if r_res.get('id'):
                        rid = int(r_res['id'])
                        self._sandbox_op('interact_register', rid, role_tag)
                        sp_rec['prop_id' if arch == 'droid_repair_fetch' else 'courier_id'] = rid
                        self.dq_spawns[qid] = sp_rec
                        made += 1
                except RuntimeError:
                    pass
            elif kind == 'return_turnin':
                # In addition to Quest Broker / HQ Leader turn-in, expose an in-world Patron Turn-In Contact for non-induction contracts
                if not q.get('faction_induction_id'):
                    spot = self._safe_point((hub_pt[0] + 1.8, hub_pt[1] - 1.8, hub_pt[2]), clearance=0.7)
                    lbl = dq_mod._clip(f"Turn In: {q.get('patron_name') or 'Patron'}", 36)
                    try:
                        pt_res = self._sandbox_op(
                            'spawn_placeable', dq_mod.PLC_COMP_PANEL, f'dq_patron_{qid}', f'dq_patron_{qid}',
                            f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                            '0.0', lbl,
                        )
                        if pt_res.get('id'):
                            ptid = int(pt_res['id'])
                            self._sandbox_op('interact_register', ptid, f'dq_patron_{qid}')
                            sp_rec['patron_id'] = ptid
                            self.dq_spawns[qid] = sp_rec
                            made += 1
                    except RuntimeError:
                        pass
                else:
                    self.dq_spawns[qid] = sp_rec
        return made

    def _advance_dynamic_quest_stage(self, pname: str, guest_entry: dict, quest: dict, *, detail: str = '', amount: int = 1):
        if admission.paused(self, pname):
            return False, False
        changed, all_done = dq_mod.advance_stage(quest, detail=detail, amount=amount)
        self._dirty_players.add(pname)
        if all_done:
            self._complete_dynamic_quest(pname, guest_entry, quest, resolution='standard')
            return True, True
        if changed:
            qid = str(quest.get('qid') or '')
            self._despawn_dynamic_quest_props(qid)
            self._materialize_player_quests_for_zone(pname, guest_entry=guest_entry)
            st_now = dq_mod.current_stage(quest) or {}
            self._say(f"[QUEST STEP] {pname} — '{quest['title']}': {st_now.get('label') or 'Next stage'}")
        self._sync_player_dynamic_journals(pname, guest_entry=guest_entry, notify=changed)
        self._schedule_tick_player_save(pname)
        return changed, False

    def _handle_dynamic_quest_turnin(self, pname: str, guest_entry: dict, quest: dict, *, resolution: str = 'standard') -> tuple[bool, str]:
        if admission.paused(self, pname):
            return False, "Resolve the pending save before turning in this contract."
        if not isinstance(quest, dict) or quest.get('completed'):
            return False, f"{pname}: contract is already closed."
        st = dq_mod.current_stage(quest)
        if st is not None and st.get('kind') not in ('return_turnin', 'deliver_item', 'moral_choice_nexus'):
            msg = f"[TURN-IN BLOCKED] {pname}: finish current objective first -> {st.get('label')}."
            self._say(msg)
            return False, msg
        req_tpl, req_lbl = dq_mod.quest_requires_item(quest)
        if req_tpl:
            ok_has, _ = self._check_quest_inventory_item(guest_entry, pname, req_tpl)
            if not ok_has:
                msg = f"[MISSING ITEM] {pname}: you haven't recovered {req_lbl or req_tpl} ({req_tpl}) yet."
                self._say(msg)
                return False, msg
            if not self._consume_quest_inventory_item(guest_entry, pname, req_tpl, 1):
                msg = f"[TURN-IN ERROR] {pname}: unable to verify & remove {req_lbl or req_tpl} from your inventory."
                self._say(msg)
                return False, msg
        if st is not None:
            st['done'] = True
        self._complete_dynamic_quest(pname, guest_entry, quest, resolution=resolution)
        return True, f"Turned in '{quest.get('title')}'."

    def _open_thief_confront_menu(self, cid: int, pname: str, guest_entry: dict, quest: dict, target_oid: int):
        st = dq_mod.current_stage(quest) or {}
        meta = st.get('meta') or {}
        tname = str(meta.get('target_name') or quest.get('target_name') or 'Thief')
        qid = str(quest.get('qid') or '')

        def _attack():
            if admission.paused(self, pname):
                return
            meta['thief_attacked'] = True
            quest['resolution_method'] = 'combat'
            sp = self.dq_spawns.get(qid)
            if isinstance(sp, dict):
                sp['champion_id'] = sp.pop('thief_id', target_oid)
            if target_oid > 0:
                try:
                    self._sandbox_op('set_faction', int(target_oid), 1)
                except RuntimeError:
                    pass
            self._dirty_players.add(pname)
            self._save_players()
            self._dispatch_quest_beat_voice(
                pname, guest_entry, quest, tname, 'challenger_or_thief', 'confront_attack', npc_id=target_oid,
            )

        def _persuade():
            if admission.paused(self, pname):
                return
            prec = self._ensure_player(pname, mark_dirty=True)
            prec['alignment'] = min(100, int(prec.get('alignment', 50)) + 4)
            quest['resolution_method'] = 'persuaded'
            story_mod.record_deed(
                prec, 'spared_thief', title=quest.get('title', ''),
                planet=self.zone.planet, faction_id=quest.get('faction_id', ''),
                summary=f"Persuaded {tname} to drop stolen gear without bloodshed.", rng=self.rng,
            )
            if (prec.get('destiny') or {}).get('id'):
                destiny_mod.sync_destiny_to_engine(self, pname, guest_entry)
            self._dispatch_quest_beat_voice(
                pname, guest_entry, quest, tname, 'challenger_or_thief', 'confront_persuade', npc_id=target_oid,
            )
            self._advance_dynamic_quest_stage(pname, guest_entry, quest, detail=f"Persuaded {tname} to yield stolen gear.")

        def _buyoff():
            if admission.paused(self, pname):
                return
            tref = str(int(cid))
            prec = self._ensure_player(pname, mark_dirty=True)
            try:
                inv = self._sandbox_op('inventory', tref)
                cr = int((inv or {}).get('credits') or 0)
            except RuntimeError:
                cr = int((guest_entry.get('guest') or {}).get('credits') or 0)
            if cr < 100:
                self._say(f"{pname}: {tname} demands 100 cr (you have {cr} cr).")
                return
            try:
                self._sandbox_op('grant', tref, 0, -100, '-')
            except RuntimeError:
                self._say(f"{pname}: credit payment failed.")
                return
            quest['resolution_method'] = 'buyoff'
            story_mod.record_deed(
                prec, 'buyoff_thief', title=quest.get('title', ''),
                planet=self.zone.planet, faction_id=quest.get('faction_id', ''),
                summary=f"Bought off {tname} for 100 cr.", rng=self.rng,
            )
            if (prec.get('destiny') or {}).get('id'):
                destiny_mod.sync_destiny_to_engine(self, pname, guest_entry)
            self._dispatch_quest_beat_voice(
                pname, guest_entry, quest, tname, 'challenger_or_thief', 'confront_buyoff', npc_id=target_oid,
            )
            self._advance_dynamic_quest_stage(pname, guest_entry, quest, detail=f"Paid {tname} 100 cr for the pack.")

        menu_spec = {
            'button': 'Confront',
            'title': settings_page._clip_utf8(f"CONFRONT: {tname}", 40),
            'text': settings_page._wrap_desc(
                [f"{tname} eyes you tensely over {quest.get('required_item_label') or 'stolen property'}."],
                width=44,
            )[:1990],
            'rows': [
                f"1. Attack {tname[:24]} (Combat)"[:62],
                '2. Persuade Return Without Bloodshed',
                '3. Pay 100 cr Quiet Buy-Back',
            ],
            'back': 'Back Off',
        }
        self.send_remote_menu(int(cid), menu_spec, [_attack, _persuade, _buyoff])

    def _open_nexus_choice_menu(self, cid: int, pname: str, guest_entry: dict, quest: dict):
        st = dq_mod.current_stage(quest) or {}
        meta = st.get('meta') or {}
        role = str(meta.get('role') or 'force_nexus')
        if role == 'code_trial':
            choices = list(meta.get('choices') or ())
            rows = [f"{i + 1}. {c[0]}"[:62] for i, c in enumerate(choices[:4])]
            actions = []
            for label, passes, feedback in choices[:4]:
                def _pick(ok_pass=passes, fb=feedback):
                    if admission.paused(self, pname):
                        return
                    self._say(fb)
                    if ok_pass:
                        self._advance_dynamic_quest_stage(pname, guest_entry, quest, detail=fb)
                actions.append(_pick)
            menu_spec = {
                'button': 'Code Trial',
                'title': settings_page._clip_utf8(quest.get('title') or 'CODE TRIAL', 40),
                'text': settings_page._wrap_desc([str(meta.get('prompt') or 'Recite the Order Code:')], width=44)[:1990],
                'rows': rows,
                'back': 'Meditate Later',
            }
            self.send_remote_menu(int(cid), menu_spec, actions)
            return

        if role == 'mediation_verdict':
            disps = list(quest.get('disputants') or ('Party A', 'Party B'))
            def _rule(mode, align_d, deed_k):
                if admission.paused(self, pname):
                    return
                if mode == 'bribed':
                    quest['credit_reward'] = int(quest.get('credit_reward', 200)) + 150
                prec = self._ensure_player(pname, mark_dirty=True)
                prec['alignment'] = max(0, min(100, int(prec.get('alignment', 50)) + align_d))
                quest['alignment_delta'] = align_d
                story_mod.record_deed(
                    prec, deed_k, title=quest.get('title', ''), planet=self.zone.planet,
                    faction_id=quest.get('faction_id', ''), alignment_delta=align_d,
                    summary=f"Ruled '{mode}' between {disps[0]} and {disps[1]}.", rng=self.rng,
                )
                if (prec.get('destiny') or {}).get('id'):
                    destiny_mod.sync_destiny_to_engine(self, pname, guest_entry)
                self._handle_dynamic_quest_turnin(pname, guest_entry, quest, resolution=mode)
            menu_spec = {
                'button': 'Mediate',
                'title': 'DISPUTE ARBITRATION RULING',
                'text': settings_page._wrap_desc([str(meta.get('prompt') or 'Issue your binding charter ruling:')], width=44)[:1990],
                'rows': [
                    '1. Broker Mutual Truce (+Light)',
                    f'2. Favor {disps[0][:24]} (+Rep)'[:62],
                    '3. Demand Split Tribute (+Dark, +150cr)',
                ],
                'back': 'Defer',
            }
            self.send_remote_menu(int(cid), menu_spec, [
                lambda: _rule('peace_brokered', 8, 'peace_brokered'),
                lambda: _rule('partisan_ruling', 0, 'meaningful_quest'),
                lambda: _rule('bribed', -10, 'bribed'),
            ])
            return

        # Default: Dark Force Nexus purification vs siphon
        def _nexus_pick(cleanse: bool):
            if admission.paused(self, pname):
                return
            prec = self._ensure_player(pname, mark_dirty=True)
            ad = 10 if cleanse else -10
            dk = 'light_cleanse' if cleanse else 'dark_siphon'
            prec['alignment'] = max(0, min(100, int(prec.get('alignment', 50)) + ad))
            quest['alignment_delta'] = ad
            if not cleanse:
                quest['credit_reward'] = int(quest.get('credit_reward', 200)) + 180
            story_mod.record_deed(
                prec, dk, title=quest.get('title', ''), planet=self.zone.planet,
                faction_id=quest.get('faction_id', ''), alignment_delta=ad,
                summary=f"{'Cleansed' if cleanse else 'Siphoned'} Force Nexus on {self.zone.planet}.", rng=self.rng,
            )
            if (prec.get('destiny') or {}).get('id'):
                destiny_mod.sync_destiny_to_engine(self, pname, guest_entry)
            self._advance_dynamic_quest_stage(pname, guest_entry, quest, detail=f"Nexus {'cleansed' if cleanse else 'siphoned'}.")

        menu_spec = {
            'button': 'Force Nexus',
            'title': 'FRACTURED FORCE NEXUS',
            'text': settings_page._wrap_desc(['A volatile Force echo resonates here. Choose how to shape it:'], width=44)[:1990],
            'rows': [
                '1. Purify the Anomaly (Light +10)',
                '2. Siphon Its Dark Resonance (Dark -10, +Credits)',
            ],
            'back': 'Step Back',
        }
        self.send_remote_menu(int(cid), menu_spec, [lambda: _nexus_pick(True), lambda: _nexus_pick(False)])

    def _accept_dynamic_quest(self, pname: str, guest_entry: dict, quest: dict):
        if admission.service_blocked(self, pname):
            return False
        prec = self._ensure_player(pname, mark_dirty=True)
        quests = list(prec.get('active_dynamic_quests') or [])
        orig_qid = str(quest.get('qid') or quest.get('id') or '')
        offer_id = str(quest.get('offer_id') or orig_qid)
        if any(
            (str(q.get('qid') or q.get('id') or '') == orig_qid)
            or (offer_id and not q.get('completed') and str(q.get('offer_id') or q.get('qid') or '') == offer_id)
            for q in quests
        ):
            self._say(f"{pname}: contract '{quest.get('title')}' is already active in your Journal (J).")
            return False
        active_incomplete = [q for q in quests if not q.get('completed')]
        if len(active_incomplete) >= 3:
            self._say(f"{pname}: max 3 active dynamic contracts — finish one first.")
            return False
        in_use = bool(orig_qid and orig_qid in self.dq_spawns)
        if not in_use and orig_qid:
            for oname, oprec in (self.players or {}).items():
                if oname == pname or not isinstance(oprec, dict):
                    continue
                if any(
                    str(oq.get('qid') or oq.get('id') or '') == orig_qid
                    for oq in (oprec.get('active_dynamic_quests') or ())
                    if isinstance(oq, dict)
                ):
                    in_use = True
                    break
        qcopy = json.loads(json.dumps(quest))
        if offer_id:
            qcopy['offer_id'] = offer_id
        if in_use or not orig_qid:
            qcopy['qid'] = uuid.uuid4().hex[:8]
        quests.append(qcopy)
        prec['active_dynamic_quests'] = quests
        self._dirty_players.add(pname)
        self._materialize_player_quests_for_zone(pname, guest_entry=guest_entry)
        self._sync_player_dynamic_journals(pname, guest_entry=guest_entry, notify=True)
        self._save_players()
        tz = str(qcopy.get('target_zone') or qcopy.get('origin_zone') or qcopy.get('zone_id') or '')
        brief = qcopy.get('briefing') or qcopy.get('objective') or ''
        self._say(
            f"[CONTRACT ACCEPTED] {pname}: '{qcopy['title']}' added to KotOR Journal [J] -> Sector {tz} ({brief})."
        )
        if qcopy.get('is_final_destiny'):
            fd = destiny_mod.begin_final(prec)
            if fd.get('ok'):
                self._dirty_players.add(pname)
                self._save_players(names=[pname])
                destiny_mod.sync_destiny_to_engine(self, pname, guest_entry)
                self._say(f"[FINAL DESTINY] {pname}: Climactic confrontation active - Destiny Point stays unspent this fight!")
        if hasattr(self, '_leads_on_progress') and not qcopy.get('faction_induction_id'):
            self._leads_on_progress(pname, guest_entry, quest=qcopy)
        ex_brief = {}
        if qcopy.get('archetype') == 'murder_investigation':
            ex_brief = dict(
                victim_name=qcopy.get('victim_name', ''),
                suspects=[s.get('name', '') for s in (qcopy.get('suspects') or ()) if isinstance(s, dict)],
                evidence_label=qcopy.get('evidence_label', ''),
            )
        elif qcopy.get('disputants'):
            ex_brief = dict(disputants=list(qcopy.get('disputants') or ()))
        elif qcopy.get('faction_induction_id'):
            ex_brief = dict(faction_name=qcopy.get('patron_label', ''), challenger=qcopy.get('target_name', ''))
        patron_nid = 0
        if isinstance(getattr(self, 'quest_broker', None), dict) and self.quest_broker.get('name') == qcopy.get('patron_name'):
            patron_nid = int(self.quest_broker.get('id') or 0)
        self._dispatch_quest_beat_voice(
            pname, guest_entry, qcopy,
            str(qcopy.get('patron_name') or 'Quest Broker'),
            str(qcopy.get('patron_label') or 'patron'),
            'quest_briefing',
            npc_id=patron_nid,
            extra=ex_brief,
            live_only=True,
        )
        return True

    def _complete_dynamic_quest(self, pname: str, guest_entry: dict, quest: dict, resolution: str = 'standard'):
        if quest.get('completed') or admission.paused(self, pname):
            return False
        prec = self._ensure_player(pname, mark_dirty=True)
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else pname
        rw = dict(quest.get('rewards') or {})
        xp_amt = max(50, int(quest.get('xp_reward') or rw.get('xp') or 450))
        cr_amt = max(25, int(quest.get('credit_reward') or rw.get('credits') or 250))
        rep_amt = int(quest.get('rep_reward') or rw.get('reputation') or 100)
        inf_amt = int(quest.get('influence_reward') or rw.get('influence') or 2)
        op_amt = int(quest.get('opinion_reward') or rw.get('opinion') or 8)
        align_d = int(quest.get('alignment_delta') or rw.get('alignment_delta') or 0)
        rpair = quest.get('reward_item') or ()
        item_tpl = str((rpair[0] if isinstance(rpair, (list, tuple)) and rpair else '') or rw.get('item_tpl') or 'g_i_medeqpmnt02')
        grant_item = True

        if resolution == 'bribe':
            cr_amt += max(300, int(quest.get('bribe_credits') or cr_amt // 2))
            rep_amt = max(20, rep_amt // 3)
            op_amt = -10
            align_d = -12
            quest['outcome'] = 'bribed'
        elif resolution == 'false_accuse':
            xp_amt = max(50, xp_amt // 4)
            cr_amt = 0
            rep_amt = -40
            inf_amt = -1
            op_amt = -20
            align_d = -8
            grant_item = False
            quest['outcome'] = 'false_verdict'
        else:
            quest['outcome'] = 'righteous_conviction' if quest.get('archetype') == 'murder_investigation' else 'completed'

        pfid = conquest_mod.player_primary_faction(prec)
        pdoc = factions_mod.doctrine_for_faction(pfid) if pfid else None
        if (
            pdoc is not None
            and resolution != 'false_accuse'
            and resolution in pdoc.favored_resolutions
            and not quest.get('doctrine_bonus_applied')
        ):
            quest['doctrine_bonus_applied'] = True
            if cr_amt > 0:
                cr_amt = int(round(cr_amt * 1.20))
            if rep_amt > 0:
                rep_amt = int(round(rep_amt * 1.20))

        award = rewards.Reward(xp_amt, cr_amt)
        item_note = ', No Bonus Gear'
        if guest_entry is not None:
            award = rewards.grant(self, guest_entry, xp_amt, cr_amt, expected=pname)
            if grant_item and item_tpl and not is_unique_item(item_tpl):
                delivered = self._give_item_to_guest(tref, item_tpl, expected_name=pname)
                item_note = f', Item={item_tpl}' if delivered else ', Gear delivery unconfirmed'
            if resolution != 'false_accuse' and getattr(self, 'craft_mgr', None) is not None:
                self.craft_mgr.grant_salvage_core(pname, 'salvage_core_t1', 1)
                planet = getattr(self.zone, 'planet', 'Dantooine') or 'Dantooine'
                sv = craft_mod.roll_planet_survey(self.craft_mgr.server_seed, planet, craft_mod.current_epoch_index())
                self.craft_mgr.add_material_lot(pname, 'ore', planet, sv, 1)
        else:
            prec['xp_granted'] = int(prec.get('xp_granted') or 0) + xp_amt
            prec['credits_granted'] = int(prec.get('credits_granted') or 0) + cr_amt

        fid = str(quest.get('faction_id') or rw.get('faction_id') or '').strip()
        if not fid:
            fid = dq_mod._default_faction_for_planet(self.zone.planet)[0]
        if fid and fid in factions_mod.FACTION_BY_ID:
            factions_mod.apply_reputation_delta(prec, fid, rep_amt)
            if guest_entry is not None:
                self._sync_faction_rank_and_perks(guest_entry, factions_mod.FACTION_BY_ID[fid], prec)
        if resolution != 'false_accuse' and getattr(self, 'bounty_mgr', None) is not None:
            self.bounty_mgr.record_progress(self, pname, 'contract', 1)

        prec['influence'] = int(prec.get('influence') or 0) + inf_amt
        patron = str(quest.get('patron_name') or quest.get('patron') or self.zone.planet)
        opinions = dict(prec.get('npc_opinions') or {})
        opinions[patron] = max(-100, min(100, int(opinions.get(patron, 0)) + op_amt))
        prec['npc_opinions'] = opinions

        cur_align = int(prec.get('alignment', 50))
        new_align = max(0, min(100, cur_align + align_d))
        prec['alignment'] = new_align

        quest['completed'] = True
        prec['quests_completed'] = int(prec.get('quests_completed') or 0) + 1
        prec['dynamic_quests_completed'] = int(prec.get('dynamic_quests_completed') or 0) + 1
        story_mod.record_archetype_seen(prec, str(quest.get('archetype') or ''))
        ind_fid = str(quest.get('faction_induction_id') or '').strip()
        destiny_update = None
        if ind_fid and ind_fid in factions_mod.FACTION_BY_ID and guest_entry is not None:
            self._complete_faction_induction(
                guest_entry, factions_mod.FACTION_BY_ID[ind_fid], prec,
                oath_line=str(quest.get('oath_complete_line') or ''),
            )
        else:
            deed_res = story_mod.record_deed(
                prec,
                str(quest.get('outcome') or quest.get('archetype') or 'quest_completed'),
                title=str(quest.get('title') or 'Contract'),
                planet=str(quest.get('planet') or self.zone.planet),
                faction_id=str(fid or ''),
                outcome=str(quest.get('outcome') or 'completed'),
                alignment_delta=align_d,
                summary=f"Completed '{quest.get('title')}' ({quest.get('outcome')}).",
                nemesis_id=str(quest.get('nemesis_id') or ''),
                rng=self.rng,
            )
            destiny_update = deed_res.get('destiny_update')
        ful = (destiny_update or {}).get('fulfilled') if isinstance(destiny_update, dict) else None
        if (
            not (ful and ful.get('applied_now'))
            and quest.get('is_final_destiny')
            and resolution not in ('false_accuse', 'abandon')
            and (prec.get('destiny') or {}).get('final')
            and not (prec.get('destiny') or {}).get('fulfilled')
        ):
            ful = destiny_mod.fulfil(prec)
        if ful and ful.get('applied_now') and ful.get('destiny') is not None:
            dspec = ful['destiny']
            self._say(f"[DESTINY FULFILLED] {pname}: {dspec.name} ({dspec.reward_summary})!")
        if (prec.get('destiny') or {}).get('id'):
            destiny_mod.sync_destiny_to_engine(self, pname, guest_entry)
        self._dirty_players.add(pname)
        self._despawn_dynamic_quest_props(str(quest.get('qid') or quest.get('id') or ''))
        self._sync_player_dynamic_journals(pname, guest_entry=guest_entry, notify=True)
        if guest_entry is not None and align_d and not (ind_fid and ind_fid in factions_mod.FACTION_BY_ID):
            alignment.commit(self, pname, guest_entry, prec)
        else:
            self._save_players()
        tag_lbl = '[BOTCHED ARBITRATION]' if resolution == 'false_accuse' else '[CONTRACT COMPLETE]'
        self._say(
            f"{tag_lbl} {pname} resolved '{quest.get('title')}': "
            f"{award.summary}{item_note}, {rep_amt:+d} Rep({fid or 'Local'}), "
            f"{inf_amt:+d} Influence, Opinion({patron})={opinions[patron]}, Align={new_align}."
        )
        self._dispatch_quest_beat_voice(
            pname, guest_entry, quest,
            patron,
            str(quest.get('patron_label') or 'patron'),
            'quest_complete',
            extra=dict(
                resolution=resolution,
                resolution_method=quest.get('resolution_method') or resolution,
                outcome=quest.get('outcome') or '',
                is_induction=bool(ind_fid),
                faction_name=(factions_mod.FACTION_BY_ID[ind_fid].name if ind_fid and ind_fid in factions_mod.FACTION_BY_ID else ''),
            ),
            live_only=True,
        )
        return True

    @staticmethod
    def _offer_is_dangerous(off: dict, level: int, galaxy_mode: str) -> bool:
        tz = str((off or {}).get('target_zone') or '').strip().lower()
        if not tz or tz not in sandbox_mod.ZONE_BY_ID:
            return False
        from . import leads as leads_mod
        return not leads_mod.zone_reachable(tz, level, galaxy_mode)

    def _offer_row(self, num: int, off: dict, level: int, galaxy_mode: str) -> str:
        """A job board row in words: the contract, where it is, and a warning if it is above the player's reach."""
        tz = str((off or {}).get('target_zone') or '').strip().lower()
        zs = sandbox_mod.ZONE_BY_ID.get(tz)
        where = ''
        if zs is not None:
            where = 'here' if tz == self.zone.zone_id else zs.label.split(' — ')[-1].split(' - ')[-1].strip()
        tail = (f' - {where}' if where else '') + (', dangerous' if self._offer_is_dangerous(off, level, galaxy_mode) else '')
        title = str(off.get('title') or 'Contract')
        room = max(12, 62 - len(f'{num}. ') - len(tail))
        if len(title) > room:
            title = title[:room - 1].rstrip() + '.'
        return f'{num}. {title}{tail}'

    def _open_job_board_menu(self, cid: int, pname: str, guest_entry: dict, *, refresh: bool = False):
        if admission.held(self, pname) or admission.service_blocked(self, pname):
            return False
        if hasattr(self, '_lead_note_for_npc') and isinstance(getattr(self, 'quest_broker', None), dict):
            self._lead_note_for_npc(pname, self.quest_broker, guest_entry)
        prec = self._ensure_player(pname)
        lvl = self._effective_level(guest_entry)
        gm = str(getattr(self.config, 'galaxy_mode', 'k1') or 'k1')
        cmgr = getattr(self, 'conquest_mgr', None)
        t_snap = cmgr.get_territory(self.zone.zone_id) if cmgr is not None else None
        if refresh or not self.board_offers:
            self.board_offers = story_mod.StoryDirector.compose_offers_for_player(
                prec,
                self.zone,
                player_name=pname,
                player_level=lvl,
                planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                rng=self.rng,
                zone_owner=str((t_snap or {}).get('owner') or ''),
                galaxy_mode=gm,
            )
        active = [q for q in (prec.get('active_dynamic_quests') or []) if not q.get('completed')]
        ready_ti = next(
            (q for q in active if (dq_mod.current_stage(q) or {}).get('kind') == 'return_turnin' and not q.get('faction_induction_id')),
            None,
        )
        rows = []
        actions = []
        offers_pool = list(self.board_offers)
        reachable = [o for o in offers_pool if not self._offer_is_dangerous(o, lvl, gm)]
        if not reachable and not refresh:
            player_offers = story_mod.StoryDirector.compose_offers_for_player(
                prec,
                self.zone,
                player_name=pname,
                player_level=lvl,
                planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                rng=self.rng,
                zone_owner=str((t_snap or {}).get('owner') or ''),
                galaxy_mode=gm,
            )
            reachable = [o for o in player_offers if not self._offer_is_dangerous(o, lvl, gm)]
            if reachable:
                offers_pool = player_offers
        shown = reachable[:3] if reachable else sorted(offers_pool, key=lambda o: self._offer_is_dangerous(o, lvl, gm))[:3]
        for idx, off in enumerate(shown):
            rows.append(self._offer_row(idx + 1, off, lvl, gm))
            actions.append(lambda p=pname, g=guest_entry, q=off: self._accept_dynamic_quest(p, g, q))
        if ready_ti is not None:
            rows.append(f"4. Turn In: {ready_ti['title']}"[:62])
            actions.append(lambda q=ready_ti, p=pname, g=guest_entry: self._handle_dynamic_quest_turnin(p, g, q))
        else:
            rows.append('4. New Murder Investigation (Arbiter)')
            def _spawn_murder(p=pname, g=guest_entry, l=lvl):
                m_q = dq_mod.generate_on_spot_quest(
                    self.ai_router,
                    self.zone,
                    'murder_investigation',
                    p,
                    l,
                    rng=self.rng,
                    planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                )
                self._accept_dynamic_quest(p, g, m_q)
            actions.append(_spawn_murder)
        if active:
            st_lbl = (dq_mod.current_stage(active[0]) or {}).get('label') or active[0].get('briefing') or ''
            rows.append(f"5. Inspect Active ({active[0]['title']})"[:62])
            actions.append(lambda q=active[0], p=pname, sl=st_lbl: self._say(f"[ACTIVE CASE] {p}: {q['title']} | {sl}"))
        else:
            rows.append('5. Refresh Story & Job Board')
            def _refresh(c=cid, p=pname, g=guest_entry):
                self._open_job_board_menu(c, p, g, refresh=True)
            actions.append(_refresh)
        spec = {
            'button': 'Job Board',
            'title': f'{self.zone.planet.upper()} JOB BOARD'[:40],
            'text': f'Active Dynamic Contracts: {len(active)}/3\nSelect a tailored storylet/contract or turn in completed gear (updates Journal [J]):',
            'rows': rows,
            'back': 'Close',
        }
        self.send_remote_menu(cid, spec, actions)

    def _apply_starting_world(self, pname: str, guest_entry: dict, raw_zone: str, *, allow_already_chosen: bool = False):
        if admission.service_blocked(self, pname):
            return False
        prec = self._ensure_player(pname, mark_dirty=True)
        if prec.get('origin_chosen') and not allow_already_chosen:
            return False
        mode = self.config.galaxy_mode
        default_zid = '301nar' if mode == 'k2' else 'tar_m02aa'
        txt = ' '.join(str(raw_zone or '').strip().split())
        if not txt or txt.lower() in ('choose', 'ask', 'menu'):
            zid = default_zid
        else:
            zid = sandbox_mod.resolve_starting_zone(txt)
            if not zid or zid == 'choose' or zid not in sandbox_mod.ZONE_BY_ID:
                self._say(f"[STARTING WORLD] {pname}: unknown starting world {txt!r}; keeping current hub.")
                return False
        zspec = sandbox_mod.ZONE_BY_ID[zid]
        if mode == 'k1' and zspec.game_id != 'k1':
            self._say(f"{pname}: {zspec.label} requires Combined or KotOR II server mode; starting on {default_zid}.")
            zspec = sandbox_mod.ZONE_BY_ID[default_zid]
        elif mode == 'k2' and zspec.game_id != 'k2':
            self._say(f"{pname}: {zspec.label} requires Combined or KotOR I server mode; starting on {default_zid}.")
            zspec = sandbox_mod.ZONE_BY_ID[default_zid]
        prec['origin_chosen'] = True
        prec['starting_zone'] = zspec.zone_id
        prec['ship_planet'] = sandbox_mod.PLANET_SPACEPORT.get(zspec.planet, zspec.zone_id)
        origins_mod.ensure_origin_fields(prec)
        self._dirty_players.add(pname)
        self._save_players()
        if zspec.zone_id != self.zone.zone_id:
            return self._travel_to_zone(
                pname,
                zspec.zone_id,
                guest_entry=guest_entry,
                bypass_cross_planet_check=True,
            )
        self._say(f"[STARTING WORLD] {pname} begins their journey on {zspec.label}.")
        cid_val = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        if isinstance(cid_val, int) and cid_val > 0 and not prec.get('background') and not prec.get('background_offered'):
            self._open_background_menu(cid_val, pname, guest_entry, page=0)
        return True

    def _apply_background(self, pname: str, guest_entry: dict, raw_bg: str, *, skill_pick: str = '', allow_change: bool = False):
        if admission.service_blocked(self, pname):
            return {'ok': False, 'reason': 'transit_blocked', 'message': ''}
        prec = self._ensure_player(pname, mark_dirty=True)
        res = origins_mod.apply_background(prec, raw_bg, skill_pick=skill_pick, allow_change=allow_change)
        if res.get('ok'):
            self._dirty_players.add(pname)
            self._save_players()
            res['engine_sync'] = origins_mod.sync_origin_to_engine(self, pname, guest_entry)
            self._say(f"[BACKGROUND] {pname}: {res['message']}")
        elif res.get('message'):
            self._say(f"[BACKGROUND] {pname}: {res['message']}")
        return res

    def _open_background_skill_pick_menu(self, cid: int, pname: str, guest_entry: dict, background_id: str, page: int = 0):
        if admission.service_blocked(self, pname):
            return False
        spec_bg = origins_mod.resolve_background(background_id)
        if spec_bg is None:
            return False
        if spec_bg.background_id == 'insurgent':
            candidates = ['stealth', 'computeruse']
        else:
            candidates = [sk for sk in origins_mod.KOTOR_SKILLS if sk not in spec_bg.skills]
        page_size = 4
        total_pages = max(1, (len(candidates) + page_size - 1) // page_size)
        cur_page = int(page) % total_pages
        chunk = candidates[cur_page * page_size:(cur_page + 1) * page_size]
        rows = []
        actions = []
        for idx, sk in enumerate(chunk, 1):
            label = origins_mod.SKILL_LABELS.get(sk, sk)
            rows.append(f"{idx}. {label} (+Proficiency)"[:64])
            actions.append(
                lambda p=pname, g=guest_entry, bid=spec_bg.background_id, pick=sk: self._apply_background(
                    p, g, bid, skill_pick=pick
                )
            )
        if total_pages > 1:
            next_page = (cur_page + 1) % total_pages
            rows.append(f"{len(rows) + 1}. More Skills ({next_page + 1}/{total_pages})"[:64])
            actions.append(
                lambda c=cid, p=pname, g=guest_entry, bid=spec_bg.background_id, np=next_page:
                self._open_background_skill_pick_menu(c, p, g, bid, page=np)
            )
        if len(rows) < 5:
            rows.append(f"{len(rows) + 1}. < Back to Backgrounds"[:64])
            actions.append(
                lambda c=cid, p=pname, g=guest_entry: self._open_background_menu(c, p, g, page=0)
            )
        base_txt = ' + '.join(origins_mod.SKILL_LABELS.get(s, s) for s in spec_bg.skills[:1]) if spec_bg.background_id == 'insurgent' else ' + '.join(origins_mod.SKILL_LABELS.get(s, s) for s in spec_bg.skills)
        desc_lines = [
            f"Background: {spec_bg.name} ({spec_bg.feature})",
            f"Included: {base_txt}.",
            "Choose your second proficient skill (+2 at Lv1 to +6 at Lv17+):",
        ]
        spec = settings_page._validate_spec({
            'button': 'Origin Skill',
            'title': f"{spec_bg.name.upper()}: PICK SKILL ({cur_page + 1}/{total_pages})"[:40],
            'text': settings_page._wrap_desc(desc_lines, width=44)[:1990],
            'rows': rows,
            'back': 'Later',
        })
        return self.send_remote_menu(cid, spec, actions)

    def _open_background_menu(self, cid: int, pname: str, guest_entry: dict, page: int = 0):
        if admission.service_blocked(self, pname):
            return False
        prec = self._ensure_player(pname, mark_dirty=True)
        origins_mod.ensure_origin_fields(prec)
        if not prec.get('background_offered'):
            prec['background_offered'] = True
            self._dirty_players.add(pname)
            self._save_players()
        bgs = list(origins_mod.BACKGROUNDS)
        page_size = 4
        total_pages = max(1, (len(bgs) + page_size - 1) // page_size)
        cur_page = int(page) % total_pages
        chunk = bgs[cur_page * page_size:(cur_page + 1) * page_size]
        rows = []
        actions = []
        for idx, bg in enumerate(chunk, 1):
            sk_txt = ' + '.join(origins_mod.SKILL_LABELS.get(s, s) for s in bg.skills)
            if bg.needs_free_pick:
                sk_txt = f"{sk_txt} + Pick"
            rows.append(f"{idx}. {bg.name} ({sk_txt})"[:64])
            if bg.needs_free_pick or bg.background_id == 'insurgent':
                actions.append(
                    lambda c=cid, p=pname, g=guest_entry, bid=bg.background_id:
                    self._open_background_skill_pick_menu(c, p, g, bid, page=0)
                )
            else:
                actions.append(
                    lambda p=pname, g=guest_entry, bid=bg.background_id: self._apply_background(p, g, bid)
                )
        next_page = (cur_page + 1) % total_pages
        rows.append(f"{len(chunk) + 1}. More Backgrounds ({next_page + 1}/{total_pages})"[:64])
        actions.append(lambda c=cid, p=pname, g=guest_entry, np=next_page: self._open_background_menu(c, p, g, page=np))
        spec = {
            'button': 'Origin BG',
            'title': f'CHOOSE BACKGROUND ({cur_page + 1}/{total_pages})'[:40],
            'text': 'Choose who your character was before this journey.\nGrants two skill proficiencies and initial standing (flavour only for Jedi/Sith):',
            'rows': rows,
            'back': 'Later',
        }
        return self.send_remote_menu(cid, spec, actions)

    def _maybe_offer_background_once(self, cid: int, pname: str, guest_entry: dict) -> bool:
        prec = self._ensure_player(pname)
        origins_mod.ensure_origin_fields(prec)
        if not prec.get('origin_chosen') or prec.get('background') or prec.get('background_offered'):
            return False
        return bool(self._open_background_menu(cid, pname, guest_entry, page=0))

    def _choose_destiny(self, pname: str, guest_entry: dict | None, destiny_id: str, *, secret: bool = False) -> dict:
        if admission.service_blocked(self, pname):
            return {'ok': False, 'reason': 'transit_blocked', 'message': ''}
        prec = self._ensure_player(pname, mark_dirty=True)
        lvl = self._effective_level(guest_entry) if guest_entry is not None else max(1, int(prec.get('last_level') or 1))
        if secret:
            res = destiny_mod.assign_secret_destiny(prec, level=lvl)
        else:
            res = destiny_mod.choose_destiny(prec, destiny_id, level=lvl, secret=False)
        if res.get('ok'):
            self._dirty_players.add(pname)
            self._save_players(names=[pname])
            res['engine_sync'] = destiny_mod.sync_destiny_to_engine(self, pname, guest_entry)
        if res.get('message'):
            if guest_entry is not None:
                self._say_to_player(pname, guest_entry, f"[DESTINY] {pname}: {res['message']}")
            else:
                self._say(f"[DESTINY] {pname}: {res['message']}")
        return res

    def _open_destiny_menu(self, cid: int, pname: str, guest_entry: dict, *, page: int = 0) -> bool:
        from . import mmo_comlink as comlink_mod
        prec = self._ensure_player(pname, refresh_from_disk=True)
        st = destiny_mod.ensure_destiny_fields(prec)
        lvl = self._effective_level(guest_entry) if guest_entry is not None else max(1, int(prec.get('last_level') or 1))

        if st.get('id'):
            spec_d = destiny_mod.resolve_destiny(st['id'])
            tag = destiny_mod.format_destiny_tag(prec)
            hidden_secret = bool(st.get('secret') and not st.get('revealed'))
            lines = [
                f"Destiny: {tag}",
                "Guided silently by your Story Director." if hidden_secret else (spec_d.blurb if spec_d else ''),
                f"Reward: {'Revealed at culmination' if hidden_secret else (spec_d.reward_summary if spec_d else '-')}",
                f"Point Ready: {'Yes' if st.get('point') else 'No'} | Enemy Edge: {'Yes' if st.get('enemy_point') else 'No'}",
            ]
            spec = settings_page._validate_spec({
                'button': 'Destiny',
                'title': ('DESTINY // SECRET ARC' if hidden_secret else f"DESTINY // {spec_d.name.upper() if spec_d else 'ACTIVE'}")[:40],
                'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
                'rows': [
                    '1. Print Story Chronicle',
                    '2. < Back to Story & Destiny',
                ],
                'back': 'Close',
            })
            return self.send_remote_menu(
                int(cid),
                spec,
                [
                    lambda p=pname, g=guest_entry: self._say_to_player(p, g, story_mod.format_story_chronicle(self._ensure_player(p))),
                    lambda c=int(cid), p=pname, g=guest_entry: comlink_mod.open_story_and_destiny_menu(self, c, p, g),
                ],
            )

        if lvl < destiny_mod.DESTINY_UNLOCK_LEVEL:
            lines = [
                f"Current Level: {lvl} (Requires Level {destiny_mod.DESTINY_UNLOCK_LEVEL}+).",
                'Characters need time on the frontier before binding a long-term SW5e Destiny.',
            ]
            spec = settings_page._validate_spec({
                'button': 'Destiny',
                'title': 'CHOOSE DESTINY (LEVEL 3+)'[:40],
                'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
                'rows': ['1. < Back to Story & Destiny'],
                'back': 'Close',
            })
            return self.send_remote_menu(
                int(cid),
                spec,
                [lambda c=int(cid), p=pname, g=guest_entry: comlink_mod.open_story_and_destiny_menu(self, c, p, g)],
            )

        pg = int(page) % 2
        if pg == 0:
            chunk = destiny_mod.ACTIVE_DESTINIES[:4]
            lines = ['Pick your SW5e Destiny (1 point max, fueled by deeds):']
            rows = []
            actions = []
            for idx, dspec in enumerate(chunk, 1):
                lines.append(f"{idx}. {dspec.name}: {dspec.reward_summary}")
                rows.append(f"{idx}. {dspec.name} ({dspec.reward_summary})"[:64])
                actions.append(lambda p=pname, g=guest_entry, did=dspec.destiny_id: self._choose_destiny(p, g, did, secret=False))
            rows.append('5. Next: Redemption & Secret (2/2) >')
            actions.append(lambda c=int(cid), p=pname, g=guest_entry: self._open_destiny_menu(c, p, g, page=1))
        else:
            red = destiny_mod.DESTINY_BY_ID['redemption']
            lines = [
                f"1. {red.name}: {red.reward_summary}",
                '2. Secret Destiny: Story Director binds one covertly.',
                '(Discovery, Liberation & Rescue await STORY-1 deeds.)',
            ]
            rows = [
                f"1. {red.name} ({red.reward_summary})"[:64],
                '2. Request Secret Destiny (Story Arc)',
                '3. < Back: Destinies (1/2)',
            ]
            actions = [
                lambda p=pname, g=guest_entry: self._choose_destiny(p, g, 'redemption', secret=False),
                lambda p=pname, g=guest_entry: self._choose_destiny(p, g, '', secret=True),
                lambda c=int(cid), p=pname, g=guest_entry: self._open_destiny_menu(c, p, g, page=0),
            ]
        spec = settings_page._validate_spec({
            'button': 'Destiny',
            'title': f'CHOOSE DESTINY ({pg + 1}/2)'[:40],
            'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
            'rows': rows,
            'back': 'Back',
        })
        return self.send_remote_menu(int(cid), spec, actions)

    def _open_starting_world_menu(self, cid: int, pname: str, guest_entry: dict, page: int = 0):
        worlds = list(sandbox_mod.starting_worlds_for_mode(self.config.galaxy_mode))
        if len(worlds) <= 5:
            rows = [f"{i + 1}. {w['planet']} ({w['zone_id']})"[:62] for i, w in enumerate(worlds)]
            actions = [
                lambda p=pname, g=guest_entry, z=w['zone_id']: self._apply_starting_world(p, g, z, allow_already_chosen=False)
                for w in worlds
            ]
            title = 'CHOOSE STARTING WORLD'
        else:
            page_size = 4
            total_pages = (len(worlds) + page_size - 1) // page_size
            cur_page = int(page) % total_pages
            chunk = worlds[cur_page * page_size:(cur_page + 1) * page_size]
            rows = [
                f"{i + 1}. [{w.get('game_id', 'k1').upper()}] {w['planet']} ({w['zone_id']})"[:62]
                for i, w in enumerate(chunk)
            ]
            actions = [
                lambda p=pname, g=guest_entry, z=w['zone_id']: self._apply_starting_world(p, g, z, allow_already_chosen=False)
                for w in chunk
            ]
            next_page = (cur_page + 1) % total_pages
            rows.append(f"{len(chunk) + 1}. More Worlds (Page {next_page + 1}/{total_pages})"[:62])
            actions.append(
                lambda c=cid, p=pname, g=guest_entry, np=next_page: self._open_starting_world_menu(c, p, g, page=np)
            )
            title = f'CHOOSE STARTING WORLD ({cur_page + 1}/{total_pages})'[:40]
        spec = {
            'button': 'Origin World',
            'title': title,
            'text': 'Pick the planet where your character begins.\nEach world pairs a Safe Hub with an adjacent Hunting Ground:',
            'rows': rows,
            'back': f'Stay ({self.zone.planet})'[:16],
        }
        self.send_remote_menu(cid, spec, actions)

    def _resolve_murder_verdict(self, pname: str, guest_entry: dict, quest: dict, suspect_idx: int, mode: str = 'accuse'):
        if admission.paused(self, pname):
            return False
        if quest.get('completed'):
            self._say(f"{pname}: case '{quest.get('title')}' is already closed.")
            return False
        suspects = list(quest.get('suspects') or ())
        if not (0 <= suspect_idx < len(suspects)):
            self._say(f"{pname}: no suspect #{suspect_idx + 1} in '{quest.get('title')}'.")
            return False
        suspect = suspects[suspect_idx]
        if not (quest.get('corpse_examined') and quest.get('evidence_examined')):
            self._say(
                f"[ARBITER] {pname}: inspect BOTH the Victim Corpse and Evidence Case at the crime scene before delivering a verdict!"
            )
            return False
        if mode == 'bribe':
            self._say(
                f"[CORRUPT VERDICT] {pname} pockets {quest.get('bribe_credits', 400)} hush-money credits from {suspect['name']} and buries the file!"
            )
            return self._complete_dynamic_quest(pname, guest_entry, quest, resolution='bribe')
        culprit_idx = int(quest.get('culprit_index', 0))
        if suspect_idx == culprit_idx:
            self._say(
                f"[JUSTICE SERVED] {pname} exposed {suspect['name']} with physical forensics!"
            )
            return self._complete_dynamic_quest(pname, guest_entry, quest, resolution='standard')
        self._say(
            f"[FALSE ACCUSATION] {pname} falsely condemned {suspect['name']}! The real killer slipped away."
        )
        return self._complete_dynamic_quest(pname, guest_entry, quest, resolution='false_accuse')

    def _open_murder_suspect_menu(self, cid: int, pname: str, guest_entry: dict, quest: dict, suspect_idx: int):
        suspects = list(quest.get('suspects') or ())
        if not (0 <= suspect_idx < len(suspects)):
            return
        sus = suspects[suspect_idx]
        bribe_amt = int(quest.get('bribe_credits') or 350)
        evidence_note = (
            'Scene Evidence: BODY + CLUE VERIFIED.'
            if (quest.get('corpse_examined') and quest.get('evidence_examined'))
            else 'Warning: Inspect victim corpse & evidence case before accusing!'
        )
        spec = {
            'button': 'Interrogate',
            'title': f"SUSPECT: {sus.get('name', 'Suspect')}"[:40],
            'text': f"Case: {quest.get('title')}\nRole: {sus.get('title', 'Witness')}\n{evidence_note}",
            'rows': [
                '1. Ask for Alibi (Statement)',
                '2. Press with Forensics (Testimony)',
                f"3. Accuse {sus.get('name', 'Suspect')} of Murder"[:62],
                f'4. Take Hush Money ({bribe_amt} cr, Dark)'[:62],
            ],
            'back': 'Leave',
        }
        def _ask(mode):
            interr = list(quest.get('interrogated') or [])
            if suspect_idx not in interr:
                interr.append(suspect_idx)
                quest['interrogated'] = interr
                self._dirty_players.add(pname)
                self._save_players()
            culprit_idx = int(quest.get('culprit_index', 0))
            sp_rec = self.dq_spawns.get(str(quest.get('qid') or '')) or {}
            s_ids = list(sp_rec.get('suspect_ids') or ())
            sus_nid = int(s_ids[suspect_idx]) if suspect_idx < len(s_ids) else 0
            self._dispatch_quest_beat_voice(
                pname, guest_entry, quest,
                str(sus.get('name') or 'Suspect'),
                str(sus.get('title') or 'Witness'),
                'suspect_confront' if mode == 'confront' else 'suspect_alibi',
                npc_id=sus_nid,
                extra=dict(
                    victim_name=str(quest.get('victim_name') or ''),
                    suspect_title=str(sus.get('title') or ''),
                    is_guilty=(suspect_idx == culprit_idx),
                    alibi=str(sus.get('alibi') or ''),
                    clues=list(quest.get('clues_found') or ()),
                ),
            )
        self.send_remote_menu(
            cid,
            spec,
            [
                lambda: _ask('alibi'),
                lambda: _ask('confront'),
                lambda p=pname, g=guest_entry, q=quest, idx=suspect_idx: self._resolve_murder_verdict(p, g, q, idx, mode='accuse'),
                lambda p=pname, g=guest_entry, q=quest, idx=suspect_idx: self._resolve_murder_verdict(p, g, q, idx, mode='bribe'),
            ],
        )

    def _assign_or_turn_in_bounty(self, guest_entry):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        if admission.service_blocked(self, gname):
            return dict(assigned=False, reason='transit_blocked')
        prec = self._ensure_player(gname)
        q = prec.get('active_quest')
        if q and q.get('kills', 0) >= q.get('target', 3):
            award = rewards.grant(self, guest_entry, 650, 300)
            prec['quests_completed'] += 1
            prec['active_quest'] = None
            if not prec.get('composed_title'):
                if not prec.get('awakened'):
                    prec['rank'] = f"Veteran Merc (T{min(5, prec['quests_completed'])})"
                elif prec['faction'] == 'jedi' and prec['quests_completed'] >= 4:
                    prec['rank'] = 'Jedi Knight'
                elif prec['faction'] == 'sith' and prec['quests_completed'] >= 4:
                    prec['rank'] = 'Sith Marauder'
            self._save_players()
            self._say(f"[BOUNTY COMPLETE] {gname} {award.summary} — Rank: {prec['rank']}!")
            return dict(completed=True, rank=prec['rank'])
        if q:
            self._say(f"{gname}, bounty active: {q['title']} ({q['kills']}/{q['target']} kills).")
            return dict(assigned=False, quest=q)
        lvl = self._effective_level(guest_entry)
        res = self.ai_router.generate_npc_interaction('bounty', gname, lvl, prec['rank'], 'Need a bounty contract.', self.zone.label)
        target = max(2, min(6, int(res.get('target_count') or 3)))
        title = res.get('quest_title') or 'Clear Wild Packs & Raiders'
        prec['active_quest'] = dict(title=title, target=target, kills=0)
        self._save_players()
        self._say(f"[NEW BOUNTY] {gname}: {title} ({target} camp kills). {res['reply']}")
        return dict(assigned=True, quest=prec['active_quest'])
