"""What the panel shows of trust and regard (decided 2026-11-12): words and the last thing that moved
it. The numbers are behind a switch that is off."""
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_seat import Bridge, Mind  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import REGARD_BANDS, REGARD_SEEN, TRUST_BANDS, TRUST_SEEN, bond_seen  # noqa: E402
from kotor_player2.profile import BOND_START, LOW_TRUST, TRUST_TO_TELL, ProfileStore  # noqa: E402

PANEL = (Path(__file__).resolve().parents[1] / 'kotor_player2/ui.html').read_text(encoding='utf-8')


class InWords(unittest.TestCase):
    def test_the_words_change_where_what_they_are_told_changes(self):
        self.assertEqual([below for below, _ in TRUST_SEEN], [below for below, _ in TRUST_BANDS])
        self.assertEqual([below for below, _ in REGARD_SEEN], [below for below, _ in REGARD_BANDS])
        self.assertEqual((TRUST_SEEN[0][0], TRUST_SEEN[2][0]), (LOW_TRUST, TRUST_TO_TELL))

    def test_every_value_has_words_and_no_number_is_in_them(self):
        for value in range(101):
            seen = bond_seen(dict(trust=value, regard=value))
            self.assertFalse(re.search(r'\d', seen['trust'] + seen['regard']), seen)
        self.assertEqual(bond_seen(dict(trust=19, regard=19)), dict(trust='does not trust you', regard='cannot stand you'))
        self.assertEqual(bond_seen(dict(trust=20, regard=59)),
                         dict(trust='is not sure of you yet', regard='neither likes nor dislikes you yet'))
        self.assertEqual(bond_seen(dict(trust=100, regard=100)),
                         dict(trust='trusts you with their life', regard='cares about you a great deal'))

    def test_a_profile_with_no_record_has_none(self):
        for nothing in (None, {}, dict(trust='high', regard=50), dict(trust=50)):
            self.assertIsNone(bond_seen(nothing))


class OnThePanel(unittest.TestCase):
    def setUp(self):
        Mind.calls = []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(sheet())
        self.controller = Controller(self.temp.name, self.profile, bridge=Bridge(), client_factory=Mind)

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def test_the_panel_is_given_the_words_and_they_are_not_saved(self):
        self.assertEqual(self.controller.snapshot()['profile']['bond_words'], bond_seen(dict(BOND_START)))
        self.profile.add_played(3600)   # past the first hour, in which their trust does not fall that far
        while self.profile.snapshot()['bond']['trust'] >= LOW_TRUST:
            self.profile.move_bond('trust', -10, 'They lied to you.')
        self.assertEqual(self.controller.snapshot()['profile']['bond_words']['trust'], 'does not trust you')
        self.assertNotIn('bond_words', self.profile.snapshot())

    def test_the_numbers_are_behind_a_switch_that_starts_off(self):
        self.assertIn('<input id="numbers" type="checkbox">', PANEL)                    # not checked as written
        self.assertIn("localStorage.getItem('numbers')==='1'", PANEL)                   # on only if the player turned it on
        shown = PANEL[PANEL.index('let b=p.bond,w=p.bond_words;'):PANEL.index('if(p.nature)')]
        self.assertIn("let n=el('numbers').checked", shown)
        self.assertIn("w.trust+(n?' ('+b.trust+' of 100)':'')", shown)                   # each number only with the switch on
        self.assertIn("w.regard+(n?' ('+b.regard+' of 100)':'')", shown)
        self.assertIn("if(n)for(let m of moves.slice(-3))L.push('  '+m.what+' '+m.was+' to '+m.now+': '+m.cause)", shown)
        self.assertIn("'  Last, their '+m.what+' went '+(m.now>m.was?'up':'down')+': '+m.cause", shown)   # off: the last cause, in words


if __name__ == '__main__':
    unittest.main()
