"""NPC damage, boss wards, Force casts, combat feats and Force combos."""
from __future__ import annotations

import time

from .catalog import (
    FORCE_PRIMER_SPELLS,
    LIGHTNING_DETONATOR_SPELLS,
    SABER_DETONATOR_SPELLS,
    TECH_DETONATOR_FEATS,
    TECH_DETONATOR_SPELLS,
    TECH_PRIMER_FEATS,
    TECH_PRIMER_SPELLS,
    WARD_BREAKING_ORDNANCE_SPELLS,
)


class ForceCombatMixin:
    """NPC damage, boss wards, Force casts, combat feats and Force combos."""

    def _apply_npc_damage(self, target_id, amount, *, cur_hp=None, max_hp=None):
        tid = int(target_id)
        try:
            res = self._sandbox_op('damage', tid, int(max(1, amount)))
            if isinstance(res, dict) and 'hp' in res:
                return int(res['hp'])
        except RuntimeError:
            pass
        return cur_hp

    def _clamp_boss_ward_hp(self, boss_id, ward_floor):
        bid = int(boss_id)
        try:
            self._sandbox_op('sethp', bid, int(max(1, ward_floor)))
            return
        except RuntimeError:
            pass

    def record_force_cast(self, caster_name, spell_id, target_id, now=None, *, clients=None, by_id=None):
        if now is None:
            now = time.monotonic()
        try:
            sid = int(spell_id)
            tid = int(target_id)
        except (TypeError, ValueError):
            return False
        if not caster_name or tid <= 0:
            return False
        if (
            sid in WARD_BREAKING_ORDNANCE_SPELLS
            and hasattr(self, 'holodeck_mgr')
            and self.holodeck_mgr is not None
            and self.holodeck_mgr.is_practice_mob(tid)
        ):
            return self.holodeck_mgr.on_ward_shattered(self, tid, 280, now)
        if (
            sid in WARD_BREAKING_ORDNANCE_SPELLS
            and self.boss
            and int(self.boss.get('id') or 0) == tid
            and self.boss.get('ward_active')
        ):
            self.boss['ward_active'] = False
            self.boss['ward_vulnerable_until'] = now + 10.0
            self.wards_shattered += 1
            try:
                self._sandbox_op('vfx', 4004, tid)
            except RuntimeError:
                pass
            burst = 280
            self._apply_npc_damage(tid, burst)
            actor_c = self._find_guest_by_name(clients, caster_name) if clients else None
            if actor_c is not None:
                self._grant_xp_and_credits(actor_c, 120, 40)
            ord_label = WARD_BREAKING_ORDNANCE_SPELLS[sid]
            self._callout(
                f"{caster_name}'s {ord_label} shatters {self.boss['name']}'s Force Ward!",
                f"[WARD SHATTERED!] [ORDNANCE BREACH!] {caster_name}'s {ord_label} shattered {self.boss['name']}'s Force Ward ({burst} dmg)!")
            return True
        if sid in FORCE_PRIMER_SPELLS:
            self._force_primers[tid] = dict(caster=caster_name, spell_id=sid, kind='force', expires_at=now + 8.0)
            return False
        if sid in TECH_PRIMER_SPELLS:
            self._force_primers[tid] = dict(caster=caster_name, spell_id=sid, kind='tech', expires_at=now + 8.0)
            return False
        detonators = SABER_DETONATOR_SPELLS | LIGHTNING_DETONATOR_SPELLS | set(TECH_DETONATOR_SPELLS)
        if sid not in detonators:
            return False
        primer = self._force_primers.get(tid)
        if not primer or now > float(primer.get('expires_at') or 0.0):
            return False
        # Negative rule: a single player cannot self-detonate their own primer
        if str(primer.get('caster') or '') == str(caster_name):
            return False
        # Must not be hostile enemies
        if not self._same_alignment_friendly(primer['caster'], caster_name):
            return False
        self._force_primers.pop(tid, None)
        return self._detonate_force_combo(primer['caster'], caster_name, sid, tid, now, clients=clients, by_id=by_id)

    def record_combat_feat(self, caster_name, feat_id, target_id, now=None, *, clients=None, by_id=None):
        if now is None:
            now = time.monotonic()
        try:
            fid = int(feat_id)
            tid = int(target_id)
        except (TypeError, ValueError):
            return False
        if not caster_name or tid <= 0:
            return False
        if fid in TECH_PRIMER_FEATS:
            self._force_primers[tid] = dict(caster=caster_name, feat_id=fid, kind='tech', expires_at=now + 8.0)
            return False
        if fid not in TECH_DETONATOR_FEATS:
            return False
        primer = self._force_primers.get(tid)
        if not primer or now > float(primer.get('expires_at') or 0.0):
            return False
        if str(primer.get('caster') or '') == str(caster_name):
            return False
        if not self._same_alignment_friendly(primer['caster'], caster_name):
            return False
        self._force_primers.pop(tid, None)
        return self._detonate_force_combo(
            primer['caster'], caster_name, 0, tid, now,
            clients=clients, by_id=by_id, combo_label='CONCUSSIVE BREACH!',
        )

    def _same_alignment_friendly(self, p1, p2):
        pa = self._party_of(p1)
        pb = self._party_of(p2)
        if pa and pb and pa['id'] == pb['id']:
            return True
        if hasattr(self, 'ops_mgr') and self.ops_mgr.same_ops(p1, p2):
            return True
        b1 = self._alignment_band(int(self._ensure_player(p1).get('alignment', 50)))
        b2 = self._alignment_band(int(self._ensure_player(p2).get('alignment', 50)))
        if (b1 == 'Dark' and b2 == 'Light') or (b1 == 'Light' and b2 == 'Dark'):
            return False
        return True

    def _detonate_force_combo(self, primer_name, det_name, spell_id, target_id, now, *, clients=None, by_id=None, combo_label=None):
        is_practice = bool(
            hasattr(self, 'holodeck_mgr')
            and self.holodeck_mgr is not None
            and self.holodeck_mgr.is_practice_mob(target_id)
        )
        if not combo_label:
            if spell_id in SABER_DETONATOR_SPELLS:
                combo_label = 'SHATTERPOINT!'
            elif spell_id in TECH_DETONATOR_SPELLS:
                combo_label = 'TECH BREACH!'
            else:
                combo_label = 'TEMPEST CHAIN!'
        if is_practice:
            try:
                self._sandbox_op('vfx', 4004, int(target_id))
            except RuntimeError:
                pass
            if self.holodeck_mgr.on_ward_shattered(self, int(target_id), 350, now):
                return True
            self._apply_npc_damage(target_id, 260)
            self._say(f"[HOLODECK] [FORCE COMBO: {combo_label}] {primer_name} + {det_name} dealt 260 practice dmg (0 XP/cr)!")
            return True
        self.force_combos_triggered += 1
        try:
            self._sandbox_op('vfx', 4004, int(target_id))
            det_c = self._find_guest_by_name(clients, det_name) if clients else None
            det_gid = (det_c or {}).get('guest', {}).get('id')
            if det_gid:
                self._sandbox_op('vfx', 2038, int(target_id), int(det_gid))
        except RuntimeError:
            pass
        ward_broken = False
        if self.boss and self.boss.get('id') == int(target_id) and self.boss.get('ward_active'):
            self.boss['ward_active'] = False
            self.boss['ward_vulnerable_until'] = now + 10.0
            self.wards_shattered += 1
            ward_broken = True
        burst = 350 if ward_broken else 260
        self._apply_npc_damage(target_id, burst)
        if clients:
            for pname in (primer_name, det_name):
                pc = self._find_guest_by_name(clients, pname)
                if pc:
                    self._grant_xp_and_credits(pc, 120, 40)
        together = f"{primer_name} and {det_name} strike as one ({str(combo_label).title()})"
        if ward_broken:
            self._callout(
                f"{together} and shatter {self.boss['name']}'s Force Ward!",
                f"[WARD SHATTERED!] [FORCE COMBO: {combo_label}] {primer_name} + {det_name} broke {self.boss['name']}'s Force Ward ({burst} dmg)!")
        else:
            self._callout(f"{together}!",
                          f"[FORCE COMBO: {combo_label}] {primer_name} + {det_name} unleashed {burst} resonance damage!")
        return True

    def _has_combat_entities(self) -> bool:
        return bool(
            (not self._zone_is_safe())
            or self.boss
            or self.camps
            or self.patrols
            or self.trials
            or self.hidden_spawns
            or self.relic_rift
            or (hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None and self.holodeck_mgr.has_active_session())
            or any(
                isinstance(sp, dict) and sp.get('champion_id')
                for sp in (self.dq_spawns or {}).values()
            )
        )

    def _poll_force_combos(self, living_guests, by_id, now, *, guest_actions=None):
        for k in [key for key, exp in self._seen_cast_keys.items() if now > exp]:
            del self._seen_cast_keys[k]
        for k in [tid for tid, pr in self._force_primers.items() if now > float(pr.get('expires_at') or 0.0)]:
            del self._force_primers[k]
        if not self._has_combat_entities():
            return
        for c in living_guests or ():
            g = c.get('guest') or {}
            gid = g.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            if guest_actions is not None:
                actions = guest_actions.get(str(int(gid))) or guest_actions.get(int(gid)) or ()
            else:
                try:
                    odump = self.host.state(f'dumpobject {int(gid)}')
                except Exception:
                    continue
                actions = (odump or {}).get('actions') or ()
            for act in actions:
                if not isinstance(act, dict):
                    continue
                atype = str(act.get('type') or '').strip().lower()
                if atype in ('use_talent_on_object', 'usetalentonobject') and isinstance(act.get('sub'), dict):
                    act = act['sub']
                    atype = str(act.get('type') or '').strip().lower()
                if atype in ('cast_spell_at_object', 'castspellatobject'):
                    sid = act.get('spell')
                    tid = act.get('target')
                    if sid is None or not tid:
                        continue
                    if int(sid) in (313, 314) and int(tid) == int(gid):
                        continue
                    dedup = ('spell', int(gid), int(sid), int(tid))
                    if dedup in self._seen_cast_keys:
                        continue
                    self._seen_cast_keys[dedup] = now + 2.5
                    self.record_force_cast(gname, sid, tid, now, clients=living_guests, by_id=by_id)
                elif atype in ('use_feat', 'usefeat'):
                    fid = act.get('feat')
                    tid = act.get('target')
                    if fid is None or not tid:
                        continue
                    dedup = ('feat', int(gid), int(fid), int(tid))
                    if dedup in self._seen_cast_keys:
                        continue
                    self._seen_cast_keys[dedup] = now + 2.0
                    self.record_combat_feat(gname, fid, tid, now, clients=living_guests, by_id=by_id)
