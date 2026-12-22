"""Unit & integration tests for CRAFT-8 (SW5e Forge Affixes, Crystal Grades, Phase 2 Soft Riders & Reactive Armor)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import (
    mmo_crafting as craft_mod,
    sandbox_server as srv_mod,
)

ROOT = Path(__file__).resolve().parents[1]


class _Craft8Host:
    def __init__(self):
        self.commands: list[str] = []
        self.clients = [
            {
                'id': 1,
                'name': 'Revan',
                'guest': {
                    'id': 101,
                    'name': 'Revan',
                    'level': 14,
                    'credits': 5000,
                    'classes': [{'class': 3, 'level': 14}],
                },
            }
        ]
        self.bags: dict[str, list[dict]] = {'Revan': []}
        self.credits = {'Revan': 5000}

    def cmd(self, text: str) -> dict:
        s = str(text)
        self.commands.append(s)
        parts = s.split()
        if parts[:2] == ['coopsandbox', 'inventory']:
            return {'ok': True, 'output': [json.dumps({'ok': True, 'credits': self.credits['Revan'], 'items': list(self.bags['Revan'])})]}
        if parts[:2] == ['coopsandbox', 'grant']:
            self.credits['Revan'] = max(0, self.credits['Revan'] + int(parts[4]))
            return {'ok': True, 'output': [json.dumps({'ok': True, 'credits': self.credits['Revan']})]}
        if parts[:2] == ['coopsandbox', 'take_item']:
            rr = parts[3].lower()
            self.bags['Revan'] = [it for it in self.bags['Revan'] if it.get('resref') != rr][:len(self.bags['Revan']) - 1]
            return {'ok': True, 'output': [json.dumps({'ok': True, 'removed': 1})]}
        if parts[:2] == ['coopsandbox', 'forge_item']:
            spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
            self.bags['Revan'].append({'resref': spec['resref'], 'craftId': spec['craft_id'], 'name': spec['name'], 'props': spec['props'], 'flags': spec['flags'], 'equipped': False})
            return {'ok': True, 'output': [json.dumps({'ok': True, 'craftId': spec['craft_id']})]}
        return {'ok': True, 'output': [json.dumps({'ok': True})]}

    def state(self, what: str) -> dict:
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        return {}


class Craft8CrystalGradesTests(unittest.TestCase):
    def test_crystal_grade_ladder_and_degraded_corrupted_exclusions(self) -> None:
        self.assertEqual(craft_mod.derive_crystal_grade(400, 'Standard'), ('Novice', 13))
        self.assertEqual(craft_mod.derive_crystal_grade(600, 'Fine'), ('Apprentice', 14))
        self.assertEqual(craft_mod.derive_crystal_grade(760, 'Superior'), ('Journeyman', 15))
        self.assertEqual(craft_mod.derive_crystal_grade(860, 'Masterwork'), ('Adept', 16))
        # Top band without catalyst is ALWAYS Master (17) — never Ancient!
        self.assertEqual(craft_mod.derive_crystal_grade(950, 'Masterwork', catalyst_id=None), ('Master', 17))
        # Ancient (18) appears ONLY when a catalyst reaches top band
        self.assertEqual(craft_mod.derive_crystal_grade(910, 'Masterwork', catalyst_id='star_forge_alloy'), ('Ancient', 18))
        self.assertEqual(craft_mod.derive_crystal_grade(830, 'Superior', catalyst_id='star_forge_alloy'), ('Ancient', 18))
        # Degraded and Corrupted carry no crystal grade
        self.assertEqual(craft_mod.derive_crystal_grade(860, 'Degraded'), ('', 0))
        self.assertEqual(craft_mod.derive_crystal_grade(860, 'Corrupted'), ('', 0))
        self.assertEqual(craft_mod.derive_crystal_grade(950, 'Corrupted', catalyst_id='nihilus_void_essence'), ('', 0))

    def test_masterwork_bright_biting_corruption_shocking_and_rider_validation(self) -> None:
        subs = [{'stats': {'conductivity': 650, 'density': 650, 'resonance': 650, 'stability': 700}} for _ in range(3)]

        # Acceptance #1: Masterwork Bright lightsaber -> Adept Bright Lightsaber, fire dmg, on_hit burn DC 16
        props, flags, tier = craft_mod.derive_forged_properties(
            frame_key='lightsaber',
            quality=860,
            stability=45,
            subcomponents=subs,
            essence_id='bright_crystal',
            gear_attunement_enabled=True,
        )
        self.assertEqual(tier, 'Masterwork')
        self.assertEqual(
            craft_mod.format_graded_saber_name('lightsaber', tier, 860, essence_id='bright_crystal'),
            'Adept Bright Lightsaber',
        )
        self.assertTrue(any(p.get('kind') == 'damage_bonus' and p.get('subtype') == 'fire' for p in props))
        burn = next(p for p in props if p.get('kind') == 'on_hit')
        self.assertEqual((burn['subtype'], burn['value'], burn['chance']), ('burn', 16, 50))
        self.assertTrue(craft_mod.validate_on_hit_rider(burn)[0])
        self.assertEqual(flags & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT, craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT)

        # Biting -> acid + attack_disadvantage DC 18 with catalyst Ancient guard saber
        b_props, _, _ = craft_mod.derive_forged_properties(
            frame_key='shortsaber',
            quality=920,
            stability=40,
            subcomponents=subs,
            catalyst_id='star_forge_alloy',
            essence_id='biting_crystal',
        )
        self.assertEqual(
            craft_mod.format_graded_saber_name('shortsaber', 'Masterwork', 920, catalyst_id='star_forge_alloy', essence_id='biting_crystal'),
            'Ancient Biting Guard Saber',
        )
        self.assertTrue(any(p.get('kind') == 'damage_bonus' and p.get('subtype') == 'acid' for p in b_props))
        biting = next(p for p in b_props if p.get('kind') == 'on_hit')
        self.assertEqual((biting['subtype'], biting['value'], biting['chance']), ('attack_disadvantage', 18, 50))

        # Corruption -> darkside + heal_block DC 15 at Superior/Journeyman
        c_props, c_flags, _ = craft_mod.derive_forged_properties(
            frame_key='lightsaber',
            quality=760,
            stability=40,
            subcomponents=subs,
            essence_id='corruption_crystal',
            gear_attunement_enabled=True,
        )
        self.assertTrue(any(p.get('kind') == 'damage_bonus' and p.get('subtype') == 'darkside' for p in c_props))
        corr_oh = next(p for p in c_props if p.get('kind') == 'on_hit')
        self.assertEqual((corr_oh['subtype'], corr_oh['value'], corr_oh['chance']), ('heal_block', 15, 50))
        self.assertEqual(c_flags & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT, craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT)

        # Novice/Apprentice saber without bonus_feat does NOT require GEAR-3 keying
        _, low_flags, _ = craft_mod.derive_forged_properties(
            frame_key='lightsaber',
            quality=600,
            stability=40,
            subcomponents=subs,
            essence_id='bright_crystal',
            gear_attunement_enabled=True,
        )
        self.assertEqual(low_flags & craft_mod.CRAFT_FLAG_REQUIRES_ATTUNEMENT, 0)

        # Shocking composite essence adds BOTH electrical 1d4 and on_hit shocked atomically
        s_props, _, _ = craft_mod.derive_forged_properties(
            frame_key='lightsaber',
            quality=950,
            stability=50,
            subcomponents=subs,
            essence_id='shocking_essence',
        )
        self.assertTrue(any(p.get('kind') == 'damage_bonus' and p.get('subtype') == 'electrical' and p.get('value') == '1d4' for p in s_props))
        shk = next(p for p in s_props if p.get('kind') == 'on_hit')
        self.assertEqual((shk['subtype'], shk['value'], shk['chance']), ('shocked', 17, 50))

        # Rider validation negatives
        self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': 'burn', 'value': 19, 'chance': 50})[0])
        self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': 'burn', 'value': 15, 'chance': 51})[0])
        self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': 'stun', 'value': 15, 'chance': 20})[0])
        self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': 'disintegrate', 'value': 14, 'chance': 25})[0])

    def test_composite_essence_5_prop_cap_refusal_and_re_safety(self) -> None:
        # 4 existing properties + 2-prop Shocking composite essence = 6 > 5 max -> atomic refusal
        four_props = [
            {'kind': 'attack_bonus', 'value': 3},
            {'kind': 'damage_bonus', 'subtype': 'energy', 'value': '1d6'},
            {'kind': 'blaster_deflect', 'value': 2},
            {'kind': 'save_bonus', 'subtype': 'all', 'value': 2},
        ]
        ok_fit, err_fit, to_add = craft_mod.check_essence_fit_cap(
            four_props, 'shocking_essence', frame_key='lightsaber', grade_dc=16, max_props=5,
        )
        self.assertFalse(ok_fit)
        self.assertEqual(to_add, [])
        self.assertIn('> 5 max', err_fit)
        self.assertIn('Shocking Composite Essence', err_fit)

        with tempfile.TemporaryDirectory() as td:
            host = _Craft8Host()
            cfg = srv_mod.SandboxServerConfig(
                zone_id='danm14aa', server_name='Craft8Test', galaxy_mode='combined', bot_count=0,
            ).clean()
            daemon = srv_mod.SandboxServerDaemon(ROOT, host, Path(td), cfg, seed=31)
            daemon._say = lambda msg: None
            mgr = daemon.craft_mgr

            # Phase 2 unlocked crystal essences; live RE must still never drop boss-check wards.
            for idx in range(25):
                host.bags['Revan'] = [{'resref': 'g_w_lghtsbr01', 'name': f'Saber {idx}', 'stack': 1, 'equipped': False}]
                ok_re, msg_re = mgr.reverse_engineer_item(daemon, host.clients[0], 'Revan', 'g_w_lghtsbr01', skill_bonus=20)
                self.assertTrue(ok_re, msg_re)
            with mgr.lock:
                mgr._load_unlocked()
                ess_bag = mgr._ensure_crafter_unlocked('Revan')['essences']
            for k, v in craft_mod.AUGMENT_ESSENCES.items():
                if v.get('ward'):
                    self.assertEqual(int(ess_bag.get(k) or 0), 0)

            # End-to-end _finalize_forged_item with Bright Crystal Essence produces graded saber + ledger metadata
            with mgr.lock:
                mgr._load_unlocked()
                rec = mgr._ensure_crafter_unlocked('Revan')
                rec['essences']['bright_crystal'] = 1
                for i in range(3):
                    rec['subcomponents'].append({
                        'sub_id': f'sub{i}',
                        'kind': ('emitter_matrix', 'focusing_chamber', 'power_core')[i],
                        'family': 'lightsaber',
                        'planet': 'Dantooine',
                        'quality': 860,
                        'stats': {'conductivity': 720, 'density': 700, 'resonance': 720, 'stability': 700},
                    })
                mgr._save_unlocked()
            sess = {
                'frame_key': 'lightsaber',
                'quality': 860,
                'stability': 40,
                'sub_ids': ['sub0', 'sub1', 'sub2'],
                'subcomponents': [dict(stats={'conductivity': 720, 'density': 700, 'resonance': 720, 'stability': 700}) for _ in range(3)],
                'essence_id': 'bright_crystal',
            }
            ok_fin, msg_fin, led = mgr._finalize_forged_item(daemon, host.clients[0], 'Revan', sess)
            self.assertTrue(ok_fin, msg_fin)
            self.assertEqual(led['name'], 'Adept Bright Lightsaber')
            self.assertEqual(led['crystal_grade'], 'Adept')
            self.assertEqual(led['crystal_dc'], 16)
            self.assertEqual(led['essence_id'], 'bright_crystal')

    def test_phase2_essences_unlocked_reactive_plating_and_rider_bounds(self) -> None:
        from kotor_player2.crafting.catalog import ALLOWLISTED_PROP_LIMITS, AUGMENT_ESSENCES

        unlocked = ('biting_crystal', 'bright_crystal', 'corruption_crystal', 'shocking_essence', 'reactive_plating')
        for eid in unlocked:
            self.assertIn(eid, AUGMENT_ESSENCES)
            self.assertFalse(AUGMENT_ESSENCES[eid].get('requires_engine_riders'))

        rp = AUGMENT_ESSENCES['reactive_plating']
        self.assertEqual(rp['families'], ('armor', 'robe'))
        self.assertEqual(rp['prop'], {'kind': 'reactive_armor', 'value': 2})
        self.assertEqual(ALLOWLISTED_PROP_LIMITS['reactive_armor'], (1, 3))

        subs = [{'stats': {'conductivity': 650, 'density': 700, 'resonance': 650, 'stability': 700}} for _ in range(3)]
        for fam in ('armor', 'robe'):
            props, _, tier = craft_mod.derive_forged_properties(
                frame_key=fam, quality=860, stability=40, subcomponents=subs, essence_id='reactive_plating',
            )
            self.assertEqual(tier, 'Masterwork')
            self.assertIn({'kind': 'reactive_armor', 'value': 2}, props)

        ok_saber, err_saber, _ = craft_mod.check_essence_fit_cap([], 'reactive_plating', frame_key='lightsaber')
        self.assertFalse(ok_saber)
        self.assertIn('lightsaber', err_saber)

        for sub in ('attack_disadvantage', 'burn', 'heal_block', 'shocked'):
            self.assertTrue(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': sub, 'value': 10, 'chance': 1})[0])
            self.assertTrue(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': sub, 'value': 18, 'chance': 50})[0])
            self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': sub, 'value': 9, 'chance': 50})[0])
            self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': sub, 'value': 19, 'chance': 50})[0])
            self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': sub, 'value': 16, 'chance': 0})[0])
            self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': sub, 'value': 16, 'chance': 51})[0])

        self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': 'stun', 'value': 15, 'chance': 25})[0])
        self.assertFalse(craft_mod.validate_on_hit_rider({'kind': 'on_hit', 'subtype': 'stun', 'value': 14, 'chance': 26})[0])


if __name__ == '__main__':
    unittest.main()
