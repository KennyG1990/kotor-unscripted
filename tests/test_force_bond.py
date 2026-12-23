"""Unit and controller integration tests for BOND-1 Phase 1 (cleared Tiers 1-3: kotor_player2/force_bond.py)."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet  # noqa: E402

from kotor_player2 import force_bond  # noqa: E402
from kotor_player2 import talk as talking  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import FORCED_MIND_STEP, ProfileStore  # noqa: E402
from kotor_player2.timeline import Timeline  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT.parent / '.scratch'


def _jedi_companion_sheet(*, level=6, wisdom=14, will=None, jedi=True):
    classes = [dict(id=(4 if jedi else 1), name=('Jedi Consular' if jedi else 'Scout'), level=level)]
    out = dict(
        level=level,
        classes=classes,
        abilities=[dict(name='Wisdom', score=wisdom), dict(name='Charisma', score=12)],
    )
    if will is not None:
        out['saves'] = dict(will=will)
    return out


def _jedi_place(*, jedi=True, level=6, align=75):
    cid = 4 if jedi else 1
    cname = 'Jedi Consular' if jedi else 'Scout'
    return dict(
        module='danm13',
        areaName='Jedi Enclave Courtyard',
        playerClasses=[dict(id=cid, name=cname, level=level)],
        playerAlignment=align,
    )


class _StubBridge:
    def __init__(self, *, place=None, own_sheet=None, stats=None):
        self.host = MagicMock()
        self.guest = MagicMock()
        self.guest.chat_fit = None
        self.last_place = place or _jedi_place()
        self.own_sheet = own_sheet or _jedi_companion_sheet()
        self._stats = stats or dict(tag='REVAN', level=6, wisdom=16, charisma=14, alignment=75)
        self.talk_specs = []
        self.said = []
        self.align_shifts = []
        self.last_host_state = {}

    def player_stats(self):
        return dict(self._stats)

    def talk_open(self, spec_word):
        raw = talking.decode(spec_word) if hasattr(talking, 'decode') else None
        opened = len(self.talk_specs) + 1
        self.talk_specs.append((spec_word, raw))
        return dict(opened=opened, running=True, node='entry')

    def talk_close(self):
        return True

    def talk_mark(self, on):
        return True

    def talk_requests(self):
        return 0

    def shift_player_alignment(self, delta):
        was = int(self._stats.get('alignment', 50))
        now = max(0, min(100, was + int(delta)))
        self._stats['alignment'] = now
        self.last_place['playerAlignment'] = now
        self.align_shifts.append((was, now, int(delta)))
        return dict(was=was, now=now, applied=True, method='stub')

    def intent(self, intent):
        return 'ok'


class _FixedBondClient:
    willing = True
    checkin_willing = True
    last_decisions = []

    def __init__(self, game_id):
        pass

    def force_bond_offer(self, profile, own=None, partner=''):
        return dict(
            willing=self.willing,
            reply=('Let us open the bond between us.' if self.willing else 'Stay out of my head.'),
            thought='Measured carefully.',
        )

    def force_bond_checkin(self, profile, own=None, partner=''):
        return dict(
            willing=self.checkin_willing,
            reply=('I am fine keeping the bond.' if self.checkin_willing else 'I want my mind to myself again.'),
            thought='Honest checkin.',
        )

    def decide(self, profile, message, context, memory=None, talk=False):
        _FixedBondClient.last_decisions.append((copy.deepcopy(profile.get('force_bond')), copy.deepcopy(context)))
        return dict(reply='Right beside you.', intent=dict(kind='follow', target_id=None, skill=None), build=None, remember=[])


class ForceBondPhase1Tests(unittest.TestCase):
    def test_eligibility_persistence_timeline_and_peer_exclusivity(self):
        j_place = _jedi_place(jedi=True)
        n_place = _jedi_place(jedi=False)
        j_sheet = _jedi_companion_sheet(jedi=True)
        n_sheet = _jedi_companion_sheet(jedi=False)
        prof = dict(force_bond=force_bond.default_state())

        self.assertFalse(force_bond.can_offer_bond(prof, n_sheet, j_place))
        self.assertFalse(force_bond.can_offer_bond(prof, j_sheet, n_place))
        self.assertTrue(force_bond.can_offer_bond(prof, j_sheet, j_place))
        self.assertFalse(force_bond.can_offer_bond(prof, j_sheet, j_place, active_peer_bond=True))

        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            root = Path(tmp)
            store = ProfileStore(root / 'profile.json')
            store.configure({'game_client_id': GAME_ID})
            store.set_sheet(sheet('Juhani'))
            tl = Timeline(root / 'profile.timeline.sqlite')
            try:
                store.timeline = tl
                store.place(0, 100)
                store._save()

                bonded = force_bond.form_bond(store.snapshot()['force_bond'], willing=True, played=120, partner_align=75)
                store.place(0, 120)
                store.set_force_bond(bonded)

                reloaded = ProfileStore(root / 'profile.json')
                self.assertEqual(reloaded.snapshot()['force_bond']['status'], 'active')
                self.assertEqual(reloaded.snapshot()['force_bond']['tier'], 1)

                # Timeline restore back to t=100 rewinds Force-Bond cleanly to unbonded
                snap_before = tl.at([(0, None)], 100)[0]
                reloaded.restore(snap_before, clock=5)
                self.assertEqual(reloaded.snapshot()['force_bond']['status'], 'none')
                self.assertEqual(reloaded.snapshot()['force_bond']['tier'], 0)
            finally:
                store.timeline = None
                tl.close()

    def test_growth_thresholds_phase1_cap_and_low_loyalty_distance_pauses(self):
        st = force_bond.form_bond(force_bond.default_state(), willing=True)
        self.assertEqual(st['tier'], 1)

        # Low loyalty pauses growth even inside distance
        st_low, out_low = force_bond.progress(st, 150.0, 'low', within_distance=True)
        self.assertFalse(out_low['advanced'])
        self.assertEqual(out_low['paused_reason'], 'low_loyalty')
        self.assertEqual(st_low['tier'], 1)
        self.assertEqual(st_low['minutes_together'], 0.0)

        # Outside distance pauses growth even at high loyalty
        st_far, out_far = force_bond.progress(st, 150.0, 'high', within_distance=False)
        self.assertFalse(out_far['advanced'])
        self.assertEqual(out_far['paused_reason'], 'out_of_range')
        self.assertEqual(st_far['tier'], 1)

        # Tier 1 -> 2 requires 120 min (2 * 60), Tier 2 -> 3 requires 180 min more
        st_t2, out_t2 = force_bond.progress(st, 120.0, 'middle', within_distance=True)
        self.assertTrue(out_t2['advanced'])
        self.assertEqual(st_t2['tier'], 2)
        self.assertEqual(st_t2['minutes_together'], 0.0)

        st_t3, out_t3 = force_bond.progress(st_t2, 180.0, 'high', within_distance=True)
        self.assertTrue(out_t3['advanced'])
        self.assertEqual(st_t3['tier'], 3)
        self.assertEqual(st_t3['minutes_together'], 0.0)

        # Hard capped at Phase 1 MAX_CLEARED_TIER = 3 and empty combat boons
        st_cap, out_cap = force_bond.progress(st_t3, 600.0, 'high', within_distance=True)
        self.assertFalse(out_cap['advanced'])
        self.assertEqual(st_cap['tier'], force_bond.MAX_CLEARED_TIER)
        self.assertEqual(force_bond.tier_effects(3)['combat_boons'], ())

        # Distance rules: 3m (T1), 9m (T2), 90m (T3)
        self.assertTrue(force_bond.within_bond_distance(1, 2.9))
        self.assertFalse(force_bond.within_bond_distance(1, 3.1))
        self.assertTrue(force_bond.within_bond_distance(2, 8.9))
        self.assertFalse(force_bond.within_bond_distance(2, 9.1))
        self.assertTrue(force_bond.within_bond_distance(3, 89.5))
        self.assertFalse(force_bond.within_bond_distance(3, 90.5))
        self.assertFalse(force_bond.within_bond_distance(3, 10.0, same_area=False))

    def test_forced_save_break_save_and_menu_row_limits(self):
        # Player DC = 10 + 6//2 + max(mod(18)=+4, mod(14)=+2) = 17
        dc = force_bond.player_force_dc(dict(level=6, wisdom=18, charisma=14))
        self.assertEqual(dc, 17)
        own = _jedi_companion_sheet(level=6, wisdom=12, will=4)

        hi_rng = MagicMock()
        hi_rng.randint.return_value = 15  # 15 + 4 = 19 >= 17 -> resists
        self.assertTrue(force_bond.roll_forced_bond(dc, own, rng=hi_rng)['resisted'])

        lo_rng = MagicMock()
        lo_rng.randint.return_value = 10  # 10 + 4 = 14 < 17 -> forced open
        self.assertFalse(force_bond.roll_forced_bond(dc, own, rng=lo_rng)['resisted'])

        # Break DC at Tier 3 is 15; Tier 3 -> Tier 2 -> Tier 1 -> broken
        self.assertEqual(force_bond.BREAK_DCS[3], 15)
        self.assertTrue(force_bond.roll_break_save(3, own, rng=hi_rng)['broke'])
        self.assertFalse(force_bond.roll_break_save(3, own, rng=lo_rng)['broke'])

        st3 = dict(force_bond.default_state(), status='active', tier=3)
        st2, r2 = force_bond.weaken_or_break(st3)
        self.assertEqual((st2['tier'], st2['status'], r2['broken']), (2, 'active', False))
        st1, r1 = force_bond.weaken_or_break(st2)
        self.assertEqual((st1['tier'], st1['status'], r1['broken']), (1, 'active', False))
        st0, r0 = force_bond.weaken_or_break(st1)
        self.assertEqual((st0['tier'], st0['status'], r0['broken']), (0, 'broken', True))

        # Trust floor forces willing=False on offer
        ans = force_bond.check_bond_answer(dict(willing=True, reply='Fine.', thought='No.'), trust=12, is_offer=True)
        self.assertFalse(ans['willing'])

        # Talk submenus stay within 7 rows and every non-ending option carries non-empty line
        for fn_spec, fn_rows in (
            force_bond.insist_exchange('Kaelen', 'No.'),
            force_bond.manage_exchange('Kaelen', st3),
        ):
            self.assertLessEqual(len(fn_spec['options']), talking.ROWS)
            self.assertEqual(len(fn_spec['options']), len(fn_rows))
            for opt in fn_spec['options']:
                if not opt.get('end'):
                    self.assertTrue(opt['label'].strip())
                    self.assertTrue(opt['line'].strip())

        # Full exchange stays <= 7 rows with bond row + give + journal
        spec, rows = talking.exchange(
            'Calm evening.',
            [dict(label='Ask her view', line='What do you think?', attempt='none', hard='easy'),
             dict(label='Watch ahead', line='Keep your eyes open.', attempt='none', hard='easy')],
            give=True,
            journal=False,
            extra=[(dict(label=force_bond.OFFER_LABEL, line=force_bond.OFFER_SAID), dict(kind='bond_offer', line=force_bond.OFFER_SAID))],
        )
        self.assertLessEqual(len(spec['options']), talking.ROWS)

    def test_bond_brief_distant_voice_and_unbonded_prompt_parity(self):
        unbonded = dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None, thoughts=True,
                        build=dict(class_name='scout', gender='female', skill_priority=[]), force_bond=force_bond.default_state())
        self.assertEqual(force_bond.bond_brief(unbonded), '')
        self.assertEqual(force_bond.distant_voice_note(unbonded, dict(own=dict(pos=[0, 0, 0]), leader=dict(pos=[5, 0, 0]))), '')

        # Byte-for-byte parity on unbonded prompt vs without force_bond key
        unbonded_no_key = copy.deepcopy(unbonded)
        unbonded_no_key.pop('force_bond')
        c = Player2Client(GAME_ID)
        m1 = c._decision_request(unbonded, 'Look ahead.', dict(module='danm13'))[0]
        m2 = c._decision_request(unbonded_no_key, 'Look ahead.', dict(module='danm13'))[0]
        self.assertEqual(m1, m2)

        # Tier 1 inside 3m works, outside 3m suppresses
        st1 = force_bond.form_bond(force_bond.default_state(), willing=True)
        bonded = dict(unbonded, force_bond=st1)
        near_ctx = dict(own=dict(id=2, pos=[0.0, 0.0, 0.0]), leader=dict(id=1, name='Revan', pos=[2.0, 2.0, 0.0]))
        far_ctx = dict(own=dict(id=2, pos=[0.0, 0.0, 0.0]), leader=dict(id=1, name='Revan', pos=[6.0, 0.0, 0.0]))
        b1 = force_bond.bond_brief(bonded, near_ctx)
        self.assertIn('FORCE-BOND', b1)
        self.assertIn('northeast', b1.lower())
        self.assertNotIn('2.0', b1)
        self.assertNotIn('Distant voice', b1)
        self.assertEqual(force_bond.bond_brief(bonded, far_ctx), '')

        # Tier 2 adds distant voice when >3m and <=9m
        bonded['force_bond'] = dict(st1, tier=2)
        b2 = force_bond.bond_brief(bonded, far_ctx)
        self.assertIn('Distant voice', b2)
        self.assertNotIn('Emotional current', b2)
        v2 = force_bond.distant_voice_note(bonded, far_ctx)
        self.assertIn('carries clearly across the bond', v2)
        # No distant voice note when right next to each other (<=3m) or >9m
        self.assertEqual(force_bond.distant_voice_note(bonded, near_ctx), '')
        self.assertEqual(force_bond.distant_voice_note(bonded, dict(own=dict(pos=[0, 0, 0]), leader=dict(name='Revan', pos=[12, 0, 0]))), '')

        # Tier 3 adds HP condition, alignment drift, and recent losses; zero coordinate leaks
        bonded['force_bond'] = dict(st1, tier=3, last_partner_align=80)
        ctx3 = dict(
            own=dict(id=2, pos=[0.0, 0.0, 0.0]),
            leader=dict(id=1, name='Revan', pos=[0.0, 20.0, 0.0], hp=4, maxhp=40),
            partner_alignment=dict(value=62, side='light'),
            _bond_losses=['Revan went down against the Terentatek.'],
        )
        req_msgs = c._decision_request(bonded, 'Hold on.', ctx3)[0]
        sys_txt = req_msgs[0]['content']
        usr_txt = req_msgs[-1]['content']
        self.assertIn('Emotional current:', sys_txt)
        self.assertIn('barely standing', sys_txt)
        self.assertIn('drifting darker', sys_txt)
        self.assertIn('Terentatek', sys_txt)
        self.assertNotIn('_bond_losses', sys_txt)
        self.assertIn('carries clearly across the bond', usr_txt)

    def test_engine_shift_player_alignment_host_commands(self):
        host = MagicMock()
        bridge = GameBridge(ROOT, MagicMock(), host_port=28111, visible=False)
        bridge.host = host
        bridge.last_context = dict(leader=dict(id=42))
        bridge.last_place = dict(playerAlignment=65)
        host.state.return_value = dict(tag='REVAN', alignment=65)

        res = bridge.shift_player_alignment(-10)
        self.assertEqual(res, dict(was=65, now=55, applied=True, method='setalign'))
        host.cmd.assert_called_with('setalign 55 @42')

        # Clamp >= 0 and fallback to k_act_darkmed if setalign raises
        host.reset_mock()
        host.state.return_value = dict(tag='HERO', alignment=5)
        host.cmd.side_effect = [RuntimeError('no setalign'), dict(output=[])]
        bridge.last_context = {}
        res2 = bridge.shift_player_alignment(-10)
        self.assertEqual(res2['method'], 'k_act_darkmed')
        self.assertEqual(res2['now'], 0)

    def test_controller_offer_insist_growth_and_sever_flow(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            root = Path(tmp)
            store = ProfileStore(root / 'profile.json')
            store.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
            store.set_sheet(sheet('Dessa'))
            store.add_played(3700)
            store.mark_introduced()

            bridge = _StubBridge()
            _FixedBondClient.willing = False
            _FixedBondClient.checkin_willing = False
            _FixedBondClient.last_decisions = []
            ctrl = Controller(root, store, bridge=bridge, client_factory=_FixedBondClient)
            ctrl._set(mode='player2')
            ctrl._set(context=dict(
                connected=True,
                module='danm13',
                own_sheet=bridge.own_sheet,
                own=dict(id=2, name='Dessa', pos=[0.0, 0.0, 0.0], hp=40, maxhp=40),
                leader=dict(id=1, name='Revan', pos=[1.5, 0.0, 0.0], hp=40, maxhp=40),
                partner_alignment=dict(value=75, side='light'),
            ))
            try:
                rows = force_bond.extra_talk_rows(ctrl)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0][1]['kind'], 'bond_offer')

                # 1) Offer -> companion refuses -> opens insist_exchange
                ctrl.talk = dict(phase='choosing', rows=[], opened=1)
                self.assertTrue(force_bond.handle_talk_choice(ctrl, dict(kind='bond_offer', row=rows[0][1]), ctrl.state['context']))
                deadline = time.monotonic() + 5
                while ctrl.pending and time.monotonic() < deadline:
                    ctrl._finish()
                    time.sleep(0.01)
                self.assertEqual(ctrl.profile.snapshot()['force_bond']['status'], 'none')
                self.assertEqual(ctrl.talk['phase'], 'choosing')
                self.assertEqual(ctrl.talk['rows'][0]['kind'], 'bond_insist')

                # 2) Player insists once -> low Will roll forces Tier 1 bond, -10 dark shift, -FORCED_MIND_STEP trust & score
                lo_rng = MagicMock()
                lo_rng.randint.return_value = 2
                ctrl.bond_rng = lo_rng
                trust_before = ctrl.profile.snapshot()['bond']['trust']
                self.assertTrue(force_bond.handle_talk_choice(ctrl, dict(kind='bond_insist', row={}), ctrl.state['context']))
                snap = ctrl.profile.snapshot()
                self.assertEqual(snap['force_bond']['status'], 'active')
                self.assertEqual(snap['force_bond']['tier'], 1)
                self.assertFalse(snap['force_bond']['willing'])
                self.assertTrue(snap['force_bond']['forced_attempted'])
                self.assertEqual(snap['bond']['trust'], max(0, trust_before - FORCED_MIND_STEP))
                self.assertIsNotNone(ctrl.profile.open_score())
                self.assertEqual(bridge.align_shifts[-1], (75, 65, -10))

                # Second insist refused cleanly without extra alignment hit
                shifts_len = len(bridge.align_shifts)
                self.assertTrue(force_bond.handle_talk_choice(ctrl, dict(kind='bond_insist', row={}), ctrl.state['context']))
                self.assertEqual(len(bridge.align_shifts), shifts_len)

                # Raise trust out of low band so _play_clock / tick_bond_progress advances Tier 1 -> 2 -> 3
                ctrl.profile.move_bond('trust', 10, 'Restored confidence.')
                ctrl.profile.move_bond('trust', 10, 'More confidence.')
                ctrl.profile.move_bond('trust', 10, 'Shared battle.')
                res = force_bond.tick_bond_progress(ctrl, 300 * 60, ctrl.state['context'])
                self.assertTrue(res['advanced'])
                self.assertEqual(ctrl.profile.snapshot()['force_bond']['tier'], 3)
                self.assertEqual(ctrl.snapshot()['profile']['force_bond']['tier'], 3)

                # Controller _think forwards Tier-3 _bond_losses & active bond state into client.decide
                ctrl._memory().append('fell', 'Revan went down against the Terentatek.', how='saw', module='danm13')
                ctrl._chat('Where are you?')
                deadline = time.monotonic() + 5
                while ctrl.pending and time.monotonic() < deadline:
                    ctrl._finish()
                    time.sleep(0.01)
                self.assertTrue(_FixedBondClient.last_decisions)
                seen_fb, seen_ctx = _FixedBondClient.last_decisions[-1]
                self.assertEqual(seen_fb['tier'], 3)
                self.assertIn('Terentatek', ' '.join(seen_ctx.get('_bond_losses') or ()))

                # Check-in refuses + high Will save weakens Tier 3 -> 2
                hi_rng = MagicMock()
                hi_rng.randint.return_value = 18
                ctrl.bond_rng = hi_rng
                ctrl.talk = dict(phase='choosing', rows=[], opened=2)
                self.assertTrue(force_bond.handle_talk_choice(ctrl, dict(kind='bond_checkin', row={}), ctrl.state['context']))
                deadline = time.monotonic() + 5
                while ctrl.pending and time.monotonic() < deadline:
                    ctrl._finish()
                    time.sleep(0.01)
                self.assertEqual(ctrl.profile.snapshot()['force_bond']['tier'], 2)

                # Voluntary sever breaks bond completely
                self.assertTrue(force_bond.handle_talk_choice(ctrl, dict(kind='bond_sever', row={}), ctrl.state['context']))
                self.assertEqual(ctrl.profile.snapshot()['force_bond']['status'], 'broken')
                self.assertEqual(ctrl.profile.snapshot()['force_bond']['tier'], 0)
            finally:
                for pool in (ctrl.executor, ctrl.early_executor, ctrl.health_executor, ctrl.memory_executor, ctrl.life_executor):
                    pool.shutdown(wait=True, cancel_futures=True)
                ctrl.close_memory()

    def test_nonfinite_minutes_zero_rate_and_corrupt_coords_hardening(self):
        # 1. clean_state drops inf/NaN minutes_together and passes allow_nan=False
        for bad_m in (float('inf'), float('nan'), -5.0, True):
            st = force_bond.clean_state({'status': 'active', 'tier': 1, 'minutes_together': bad_m})
            self.assertEqual(st['minutes_together'], 0.0, bad_m)
            json.dumps(st, allow_nan=False)

        # 2. progress ignores inf/NaN/bool minutes_together and never loops on minutes_per_week <= 0 or NaN
        active = {'status': 'active', 'tier': 1, 'minutes_together': 0.0}
        for bad_gain in (float('inf'), float('nan'), True):
            nxt, res = force_bond.progress(active, bad_gain, 'high', within_distance=True)
            self.assertEqual(nxt['tier'], 1, bad_gain)
            self.assertEqual(nxt['minutes_together'], 0.0, bad_gain)
            self.assertFalse(res['advanced'], bad_gain)
        for bad_mpw in (0, -10.0, float('nan'), float('inf')):
            nxt2, res2 = force_bond.progress(active, 5.0, 'high', within_distance=True, minutes_per_week=bad_mpw)
            self.assertEqual(nxt2['tier'], 1, bad_mpw)
            self.assertEqual(nxt2['minutes_together'], 5.0, bad_mpw)
            self.assertFalse(res2['advanced'], bad_mpw)

        # 3. compass_direction & context_distance ignore NaN/Inf/bool positions gracefully
        self.assertEqual(force_bond.compass_direction([float('nan'), 0.0], [1.0, 2.0]), '')
        self.assertEqual(force_bond.compass_direction([0.0, float('inf')], [1.0, 2.0]), '')
        self.assertEqual(
            force_bond.context_distance({'own': {'pos': [float('nan'), 0.0]}, 'leader': {'pos': [1.0, 2.0]}}),
            (True, None),
        )
        self.assertEqual(
            force_bond.context_distance({'own': {'pos': [0.0, 0.0]}, 'leader': {'id': 9}, 'nearby': [{'id': 9, 'dist': float('nan')}]}),
            (True, None),
        )
        self.assertFalse(force_bond.within_bond_distance(1, float('nan')))
        self.assertFalse(force_bond.within_bond_distance(1, True))

        # 4. tick_bond_progress ignores inf/NaN/bool delta_seconds and tolerates prof['bond'] == {}
        fake_ctrl = MagicMock()
        fake_ctrl.profile.snapshot.return_value = {
            'name': 'Juhani',
            'played': float('nan'),
            'bond': {},
            'force_bond': {'status': 'active', 'tier': 1, 'minutes_together': 0.0},
        }
        for bad_dt in (float('inf'), float('nan'), True, -1.0):
            self.assertIsNone(force_bond.tick_bond_progress(fake_ctrl, bad_dt, {}))
        res_ok = force_bond.tick_bond_progress(fake_ctrl, 60.0, {})
        self.assertIsNotNone(res_ok)
        self.assertEqual(res_ok['tier'], 1)

    def test_phase1_defaults_stay_capped_at_tier3_while_hired_companion_unlocks_tier10(self) -> None:
        self.assertEqual(force_bond.MAX_CLEARED_TIER, 3)
        self.assertEqual(force_bond.HIRED_COMPANION_MAX_TIER, 10)

        # Single-player defaults still clamp at Tier 3 and grant no combat boons
        sp_clean = force_bond.clean_state({'status': 'active', 'tier': 10, 'willing': True})
        self.assertEqual(sp_clean['tier'], 3)
        self.assertEqual(force_bond.tier_effects(10)['combat_boons'], ())
        sp_nxt, sp_res = force_bond.progress(sp_clean, 600.0, 'high', within_distance=True)
        self.assertEqual(sp_nxt['tier'], 3)
        self.assertFalse(sp_res['advanced'])

        # Hired-companion helpers unlock Tiers 1..10 & exact combat boons (5, 7, 8, 10)
        hc_clean = force_bond.clean_state(
            {'status': 'active', 'tier': 10, 'willing': True},
            max_tier=force_bond.HIRED_COMPANION_MAX_TIER,
        )
        self.assertEqual(hc_clean['tier'], 10)
        self.assertEqual(force_bond.tier_effects(4, hired_companion=True)['combat_boons'], ())
        self.assertEqual(force_bond.tier_effects(5, hired_companion=True)['combat_boons'], ('coordinated_reroll',))
        self.assertEqual(
            force_bond.tier_effects(7, hired_companion=True)['combat_boons'],
            ('coordinated_reroll', 'shared_self_force_power'),
        )
        self.assertEqual(
            force_bond.tier_effects(8, hired_companion=True)['combat_boons'],
            ('coordinated_reroll', 'shared_self_force_power', 'bond_cheat_death'),
        )
        self.assertEqual(
            force_bond.tier_effects(10, hired_companion=True)['combat_boons'],
            ('coordinated_reroll', 'shared_self_force_power', 'bond_cheat_death', 'bond_damage_heal_share'),
        )

        # Step hired companion bond all the way from Tier 1 to Tier 10
        cur = force_bond.form_bond(force_bond.default_state(), willing=True)
        for expected_next in range(2, 11):
            needed = force_bond.minutes_for_next_tier(
                cur['tier'], minutes_per_week=60.0, max_tier=force_bond.HIRED_COMPANION_MAX_TIER,
            )
            self.assertEqual(needed, expected_next * 60.0)
            cur, res = force_bond.progress(
                cur,
                needed,
                'high',
                within_distance=True,
                minutes_per_week=60.0,
                max_tier=force_bond.HIRED_COMPANION_MAX_TIER,
            )
            self.assertTrue(res['advanced'])
            self.assertEqual(cur['tier'], expected_next)

        self.assertIsNone(
            force_bond.minutes_for_next_tier(10, minutes_per_week=60.0, max_tier=force_bond.HIRED_COMPANION_MAX_TIER),
        )
        summary = force_bond.hired_companion_bond_summary(cur, minutes_per_week=60.0)
        self.assertEqual(summary['status'], 'active')
        self.assertEqual(summary['tier'], 10)
        self.assertEqual(summary['max_tier'], 10)
        self.assertIsNone(summary['next_tier_minutes'])
        self.assertEqual(len(summary['combat_boons']), 4)


if __name__ == '__main__':
    unittest.main()
