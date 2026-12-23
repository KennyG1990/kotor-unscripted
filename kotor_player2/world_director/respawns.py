"""Camp and patrol respawns, patrol movement, ambient and HQ NPCs."""
from __future__ import annotations

import math
from .. import factions as factions_mod
from .. import sandbox as sandbox_mod


class RespawnsMixin:
    """Camp and patrol respawns, patrol movement, ambient and HQ NPCs."""

    def _player_near_point(self, pos, living_guests, radius=8.0):
        for c in (living_guests or ()):
            gpos = (c.get('guest') or {}).get('position')
            if isinstance(gpos, (list, tuple)) and len(gpos) >= 2:
                if math.hypot(float(gpos[0]) - float(pos[0]), float(gpos[1]) - float(pos[1])) <= radius:
                    return True
        return False

    def _respawn_due_camps(self, now, living_guests=None):
        for camp in self.camps:
            slots = camp.get('slots')
            if slots is None:
                if camp['mobs'] or now < camp['respawn_at']:
                    continue
                for m_idx in range(2):
                    off = (camp['anchor'][0] + m_idx * 1.8, camp['anchor'][1] - m_idx * 1.4, camp['anchor'][2])
                    res = self._spawn_hostile_creature(camp['templates'], off, tier='mob')
                    if res:
                        cid, tpl, mhp = res
                        camp['mobs'][cid] = dict(id=cid, tpl=tpl, maxhp=mhp, xp=camp['xp'], credits=camp['credits'])
                continue
            for slot in slots:
                if slot['mob_id'] is not None or now < slot['respawn_at']:
                    continue
                if living_guests and self._player_near_point(slot['pos'], living_guests, radius=8.0) and slot['defer_count'] < 3:
                    slot['defer_count'] += 1
                    slot['respawn_at'] = now + 10.0
                    continue
                res = self._spawn_hostile_creature(camp['templates'], slot['pos'], tier='mob')
                if res:
                    cid, tpl, mhp = res
                    slot['mob_id'] = cid
                    slot['tpl'] = tpl
                    slot['maxhp'] = mhp
                    slot['defer_count'] = 0
                    camp['mobs'][cid] = dict(
                        id=cid, tpl=tpl, maxhp=mhp, xp=slot['xp'], credits=slot['credits'], slot_idx=slot['slot_idx'],
                    )

    def _respawn_due_patrols(self, now, living_guests=None):
        for pat in self.patrols:
            if pat['mob_id'] is not None or now < pat['respawn_at']:
                continue
            wps = pat.get('waypoints') or ()
            if not wps:
                continue
            pos = wps[pat['wp_idx'] % len(wps)]
            if living_guests and self._player_near_point(pos, living_guests, radius=8.0) and pat['defer_count'] < 3:
                pat['defer_count'] += 1
                pat['respawn_at'] = now + 10.0
                continue
            res = self._spawn_hostile_creature(pat['templates'], pos, tier='mob')
            if res:
                cid, tpl, mhp = res
                pat['mob_id'] = cid
                pat['tpl'] = tpl
                pat['maxhp'] = mhp
                pat['defer_count'] = 0
                pat['next_move_at'] = now + 4.0

    def _tick_patrols(self, now, by_id):
        sim = getattr(self, 'society_sim', None)
        for pat in self.patrols:
            mid = pat.get('mob_id')
            if mid is None or now < pat.get('next_move_at', 0.0):
                continue
            if sim is not None and sim.owns_mob(mid):
                continue
            obj = by_id.get(mid)
            if obj is not None and (obj.get('dead') or obj.get('inCombat') or obj.get('target')):
                pat['next_move_at'] = now + 6.0
                continue
            wps = pat.get('waypoints') or ()
            if wps:
                pat['wp_idx'] = (pat['wp_idx'] + 1) % len(wps)
                wp = wps[pat['wp_idx']]
                try:
                    self.host.cmd(f"moveto {float(wp[0]):.2f} {float(wp[1]):.2f} run=0 @{int(mid)}")
                except RuntimeError:
                    pass
            pat['next_move_at'] = now + 6.0

    def _maintain_ambient_and_hq_npcs(self, now, by_id):
        if now - self.last_npc_check < 5.0:
            return
        self.last_npc_check = now
        hq_spec, _ = factions_mod.hq_npcs_for_zone(self.zone.zone_id, galaxy_mode=self.config.galaxy_mode)
        for tag, rec in list(self.hub_legends.items()):
            if rec.get('role') == 'messenger':
                continue  # an envoy or courier leaves when done; it is never brought back
            nid = rec.get('id')
            obj = by_id.get(nid) if nid else None
            missing_or_dead = (obj is None or bool(obj.get('dead')))
            if not missing_or_dead:
                rec.pop('down_until', None)
                continue
            du = float(rec.get('down_until') or 0.0)
            if du <= 0.0:
                rec['down_until'] = now + float(self.config.npc_respawn_sec)
                continue
            if now < du:
                continue
            if rec.get('role') == 'greeter':
                nid = self._spawn_greeter_body(rec, rec.get('pos') or (0.0, 0.0, 0.0))
                if nid > 0:
                    rec['id'] = nid
                    rec.pop('down_until', None)
                continue
            class_key = rec.get('class_key') or ('guardian' if rec.get('role') != 'bounty' else 'soldier')
            faction_arg = hq_spec.faction_id if hq_spec else (rec.get('faction_id') or rec.get('role') or 'neutral')
            info = sandbox_mod.spawn_and_equip_bot(
                self.host,
                dict(name=rec['name'], tag=tag, class_key=class_key, faction=faction_arg),
            )
            spot = rec.get('pos')
            if isinstance(spot, (list, tuple)) and len(spot) >= 2:
                try:
                    self.host.cmd(f"moveto {float(spot[0]):.2f} {float(spot[1]):.2f} run=0 @{tag}")
                except RuntimeError:
                    pass
            try:
                self._sandbox_op('set_faction', int(info['id']), 5)
            except RuntimeError:
                pass
            rec['id'] = info['id']
            rec.pop('down_until', None)

        for tag, bot in list(self.roaming_bots.items()):
            bid = bot.get('id')
            obj = by_id.get(bid) if bid else None
            missing_or_dead = (obj is None or bool(obj.get('dead')))
            if not missing_or_dead:
                bot.pop('down_until', None)
                continue
            du = float(bot.get('down_until') or 0.0)
            if du <= 0.0:
                bot['down_until'] = now + float(self.config.npc_respawn_sec)
                continue
            if now < du:
                continue
            info = sandbox_mod.spawn_and_equip_bot(
                self.host,
                dict(name=bot['name'], tag=tag, class_key=bot.get('class_key') or 'scoundrel'),
            )
            try:
                self._sandbox_op('set_faction', int(info['id']), 5)
            except RuntimeError:
                pass
            bot['id'] = info['id']
            bot['pos'] = info.get('position') or bot.get('pos')
            bot.pop('down_until', None)
