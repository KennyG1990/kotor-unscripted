"""What has passed between the companion and their partner, as the game recorded it, set against a claim
(2026-11-22). Seen 2026-11-18: told "I gave you 500 credits" with no gift ever made, they believed it and said thanks."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kotor_player2.persona import HOW_FAR_BELIEVED, passed_lines  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import PASSED_KEPT, ProfileStore, clean_passed  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
import test_duel  # noqa: E402

GAME_ID = '01234567-89ab-cdef-0123-456789abcdef'


class Kept(unittest.TestCase):
    def test_kept_checked_and_read_back(self):
        with tempfile.TemporaryDirectory() as folder:
            store = ProfileStore(Path(folder) / 'p.json')
            self.assertEqual(store.snapshot()['passed'], [])
            store.passed_over('to_them', what='a medpac', how='handed')
            store.passed_over('to_partner', credits=50, how='pazaak')
            for bad in (dict(way='sideways', what='x'), dict(way='to_them'), dict(way='to_them', credits=-5),
                        dict(way='to_them', what='x', how='stolen')):
                with self.assertRaises(ValueError):
                    store.passed_over(bad.pop('way'), **bad)
            again = ProfileStore(Path(folder) / 'p.json').snapshot()['passed']
            self.assertEqual([(e['way'], e['what'], e['credits'], e['how']) for e in again],
                             [('to_them', 'a medpac', 0, 'handed'), ('to_partner', '', 50, 'pazaak')])
            for _ in range(PASSED_KEPT + 5):
                store.passed_over('to_them', what='a stim', how='handed')
            self.assertEqual(len(store.snapshot()['passed']), PASSED_KEPT)

    def test_junk_is_left_out(self):
        self.assertEqual(clean_passed('nonsense'), [])
        self.assertEqual(clean_passed([dict(way='to_them', how='handed', what='x', credits=True), 5,
                                       dict(way='to_them', how='handed', what='ok')])[0]['what'], 'ok')


class Shown(unittest.TestCase):
    def test_nothing_yet_is_said_plainly(self):
        text = passed_lines(dict(passed=[]))
        self.assertIn('What is not set down here did not pass between you, and what is set down here did', text)
        # Seen 2026-11-22 on gpt-oss-120b: a conclusion of their own that said the opposite cancelled the pistol.
        self.assertIn('whatever you concluded or were told otherwise', text)
        self.assertIn('Nothing has passed between you yet', text)
        self.assertIn('only in a game of pazaak', text)

    def test_each_way_with_when_and_the_credits_in_all(self):
        text = passed_lines(dict(passed=[dict(way='to_them', how='handed', what='a medpac', credits=0, played=3720),
                                         dict(way='to_partner', how='gave', what='a vibroblade', credits=0, played=4000),
                                         dict(way='to_them', how='pazaak', what='', credits=40, played=5000),
                                         dict(way='to_partner', how='pazaak', what='', credits=15, played=5100)]))
        for words in ('1:02 into the journey: your partner handed you a medpac', 'you gave a vibroblade to your partner',
                      'your partner paid you 40 credits, lost at pazaak', 'you paid your partner 15 credits',
                      'your partner has paid you 40; you have paid them 15'):
            self.assertIn(words, text)

    def test_a_long_record_shows_the_newest(self):
        many = [dict(way='to_them', how='handed', what=f'thing {n}', credits=0) for n in range(20)]
        text = passed_lines(dict(passed=many))
        self.assertIn('thing 19', text)
        self.assertNotIn('thing 4\n', text)
        self.assertIn('and 5 earlier', text)


class WithTheReply(unittest.TestCase):
    def rules(self, reading):
        store = ProfileStore(Path(tempfile.mkdtemp()) / 'p.json')
        store.set_sheet(sheet())
        memory = dict(unsearched=True, recent=[], recalled=[], unknown=[], places=[], reading=reading)
        return Player2Client(GAME_ID)._decision_request(store.snapshot(), 'I gave you 500 credits back on Taris.',
                                                        dict(nearby=[]), memory=memory)[0][0]['content']

    def test_sent_with_every_reply_and_the_belief_rule_only_with_a_claim(self):
        claim = self.rules(dict(reading='They say they gave her 500 credits.', claim=True, attempt='tell'))
        self.assertIn('WHAT HAS PASSED BETWEEN YOU, AS THE GAME RECORDED IT', claim)
        for reading in (dict(reading='They ask what changed hands.', claim=False, attempt='ask'),
                        dict(reading='Partner handed me 500 credits.', claim=False, attempt='social')):
            self.assertIn('WHAT HAS PASSED BETWEEN YOU, AS THE GAME RECORDED IT', self.rules(reading))

    def test_the_belief_rule_leaves_the_record_to_the_verdict(self):
        # Seen 2026-11-22 on gpt-oss-120b: told by it that what is not on the record did not happen, a payment to a
        # trader was called a lie. The verdict call weighs the record (persona.held_messages).
        self.assertNotIn('what is not there did not happen', HOW_FAR_BELIEVED)


class WrittenWhenItHappens(test_duel.TwoInADuel):
    def test_a_gift_to_the_partner_is_kept_and_one_to_the_other_companion_is_not(self):
        dessa, _ = self.controllers
        dessa.bridge.last_gift = dict(tpl='g_i_medeqpmnt01', name='a medpac', to='Kaela', to_id=2)
        dessa._watch_gift(dessa.state['context'])
        dessa.bridge.last_gift = dict(tpl='g_i_medeqpmnt01', name='a medpac', to='Veya', to_id=12, peer=True)
        dessa._watch_gift(dessa.state['context'])
        self.assertEqual([(e['way'], e['what'], e['how']) for e in dessa.profile.snapshot()['passed']],
                         [('to_partner', 'a medpac', 'gave')])

    def test_pazaak_credits_go_the_way_the_game_moved_them(self):
        dessa, _ = self.controllers
        game = dict(partner='Kaela', moves=3, calls=3, refused=0, said=0)
        dessa._pazaak_over(game, dict(result='companion_won', moved=40, wager=40))
        dessa._pazaak_over(game, dict(result='player_won', moved=15, wager=15))
        dessa._pazaak_over(game, dict(result='player_won', moved=0, wager=0))      # for fun: nothing moved
        self.assertEqual([(e['way'], e['credits']) for e in dessa.profile.snapshot()['passed']],
                         [('to_them', 40), ('to_partner', 15)])


if __name__ == '__main__':
    unittest.main()
