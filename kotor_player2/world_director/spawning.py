"""Spawning hostile creatures and tuning their combat AI to the zone."""
from __future__ import annotations

import math
from .. import sandbox as sandbox_mod
from .creature_traits import build_creature_trait_payload, encode_trait_payload


class SpawningMixin:
    """Spawning hostile creatures and tuning their combat AI to the zone."""

    @staticmethod
    def _is_force_blueprint(tpl):
        low = str(tpl or '').lower()
        return any(k in low for k in ('darkjedi', 'jedi', 'sithmaster', 'revan', 'malak', 'bandon', 'nihilu', 'sion', 'traya', 'kreia', 'darkpc', 'lightsaber'))

    @staticmethod
    def _is_ranged_blueprint(tpl):
        low = str(tpl or '').lower()
        return any(k in low for k in ('droid', 'trp', 'troop', 'mandalor', 'bounty', 'sithcomm'))

    def _effective_zone_target_level(self, target_level=None):
        if target_level is not None:
            lvl = int(target_level)
            return max(1, min(50, lvl)) if lvl > 0 else None
        gmode = str(getattr(getattr(self, 'config', None), 'galaxy_mode', 'k1') or 'k1').lower()
        if gmode not in ('combined', 'k2'):
            return None
        zid = getattr(getattr(self, 'zone', None), 'zone_id', '')
        if not zid:
            return None
        return sandbox_mod.zone_target_level(zid, gmode)

    def _tune_npc_combat_ai(self, cid, tpl, *, tier='mob', hp_override=None, player_count=1, target_level=None):
        force_tpl = self._is_force_blueprint(tpl)
        ranged_tpl = self._is_ranged_blueprint(tpl)
        feats_csv = self._RANGED_FEATS if ranged_tpl else self._MELEE_FEATS
        eff_level = self._effective_zone_target_level(target_level)
        lv_hp_mult = 1.0 + max(0, (eff_level or 0) - 20) * 0.12
        per_player = max(0.0, float(getattr(self.config, 'enemy_scaling_per_player', 0.0) or 0.0))
        sc_players = max(1, int(player_count))
        scale_mult = min(4.0, 1.0 + per_player * max(0, sc_players - 1))
        if tier == 'raid_boss' and eff_level is not None and eff_level >= 45:
            sc_players = max(4, sc_players)
        if tier == 'raid_boss':
            step_rate = max(0.25, per_player) if per_player > 0.0 else 0.25
            extra_players = max(0, sc_players - (1 if per_player > 0.0 else 2))
            cap_mult = 4.0 if per_player > 0.0 else 2.5
            extra_mult = min(cap_mult, 1.0 + step_rate * extra_players)
            if hp_override is not None:
                hp_spec = str(int(hp_override))
            else:
                hp_spec = str(max(2000, int(round(480 * float(self.config.boss_hp_multiplier) * extra_mult * lv_hp_mult))))
            ai_profile = 'raid_boss'
            fp_pool = (1400 if (eff_level or 0) >= 45 else 500) if force_tpl else 0
            spells_csv = self._FORCE_BOSS_SPELLS if force_tpl else '-'
        elif tier == 'champion':
            ai_profile = 'force_boss' if force_tpl else 'skirmisher'
            enemy_hp_mult = float(getattr(self.config, 'enemy_hp_multiplier', 1.0)) * scale_mult
            if hp_override is not None:
                hp_spec = str(int(hp_override))
            elif eff_level is not None and eff_level >= 25:
                hp_spec = str(max(900, int(round(120 * eff_level * 0.65 * enemy_hp_mult))))
            else:
                hp_spec = 'x2.0' if abs(enemy_hp_mult - 1.0) < 1e-6 else f'x{round(2.0 * enemy_hp_mult, 2):.2f}'
            fp_pool = (700 if (eff_level or 0) >= 45 else 260) if force_tpl else 0
            spells_csv = self._FORCE_BOSS_SPELLS if force_tpl else '-'
        else:
            ai_profile = 'force_adept' if force_tpl else 'skirmisher'
            enemy_hp_mult = float(getattr(self.config, 'enemy_hp_multiplier', 1.0)) * scale_mult
            if hp_override is not None:
                hp_spec = str(int(hp_override))
            elif eff_level is not None and eff_level >= 25:
                hp_spec = str(max(350, int(round(42 * eff_level * enemy_hp_mult))))
            else:
                hp_spec = '-' if abs(enemy_hp_mult - 1.0) < 1e-6 else f'x{enemy_hp_mult:.2f}'
            fp_pool = (450 if (eff_level or 0) >= 45 else 200) if force_tpl else 0
            spells_csv = self._FORCE_ADEPT_SPELLS if force_tpl else '-'
        try:
            args = [int(cid), hp_spec, fp_pool, ai_profile, spells_csv, feats_csv]
            if eff_level is not None:
                args.append(int(eff_level))
            dmg_fn = getattr(self, '_compute_npc_damage_multiplier', None)
            dmg_mult = dmg_fn(tier) if callable(dmg_fn) else SpawningMixin._compute_npc_damage_multiplier(self, tier)
            if abs(dmg_mult - 1.0) >= 1e-4:
                if eff_level is None:
                    args.append('-')
                args.append(f'{dmg_mult:.3f}')
            res = self._sandbox_op('tune_npc', *args)
            return int(res.get('maxhp') or 0) if isinstance(res, dict) else 0
        except RuntimeError:
            return 0

    def _compute_npc_damage_multiplier(self, tier='mob'):
        cfg = getattr(self, 'config', None)
        raw_dmg_mult = getattr(
            cfg,
            'boss_damage_multiplier' if tier == 'raid_boss' else 'enemy_damage_multiplier',
            1.0,
        )
        try:
            dmg_mult = float(1.0 if raw_dmg_mult is None else raw_dmg_mult)
        except (TypeError, ValueError):
            dmg_mult = 1.0
        if not math.isfinite(dmg_mult):
            dmg_mult = 1.0
        return max(0.25, min(5.0, dmg_mult))

    def _apply_creature_traits(self, cid, tpl, *, tier='mob', target_level=None):
        eff_level = self._effective_zone_target_level(target_level)
        payload = build_creature_trait_payload(tpl, target_level=eff_level)
        if not payload:
            return None
        try:
            res = self._sandbox_op('npc_trait', int(cid), encode_trait_payload(payload))
        except RuntimeError:
            return None
        if payload.get('half_damage_when_bloodied'):
            tracked = getattr(self, '_bloodied_tracked', None)
            if not isinstance(tracked, dict):
                tracked = {}
                self._bloodied_tracked = tracked
            tracked[int(cid)] = {
                'base_dmg_mult': self._compute_npc_damage_multiplier(tier),
                'bloodied': False,
                'missing_polls': 0,
            }
        return res if isinstance(res, dict) else None

    def _spawn_hostile_creature(self, templates, pos, *, boss_buff=False, tier='mob', player_count=1, target_level=None, allow_near_hub=False):
        tpl_list = (templates,) if isinstance(templates, str) else tuple(templates)
        actual_tier = 'raid_boss' if boss_buff else tier
        for tpl in tpl_list:
            try:
                res = self._sandbox_op(
                    'spawn', tpl,
                    f'{float(pos[0]):.2f}', f'{float(pos[1]):.2f}', f'{float(pos[2]):.2f}',
                    1, 0,
                )
            except RuntimeError:
                continue
            cid = int(res.get('id') or 0)
            mhp = int(res.get('maxhp') or 60)
            if cid:
                hub_pt = self.districts.get('hub_plaza')
                rx, ry = res.get('x'), res.get('y')
                if (not allow_near_hub) and self.zone.kind not in ('flashpoint', 'raid') and hub_pt and rx is not None and ry is not None:
                    if math.hypot(float(rx) - float(hub_pt[0]), float(ry) - float(hub_pt[1])) < 16.0:
                        try:
                            self._sandbox_op('remove_object', cid)
                        except RuntimeError:
                            pass
                        continue
                tuned_hp = self._tune_npc_combat_ai(
                    cid, tpl, tier=actual_tier, player_count=player_count, target_level=target_level,
                )
                if tuned_hp > 0:
                    mhp = tuned_hp
                self._apply_creature_traits(cid, tpl, tier=actual_tier, target_level=target_level)
                return cid, tpl, mhp
        return None
