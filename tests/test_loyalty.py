"""Loyalty moments (approved idea 7): at high trust they settle whether they would put themselves in harm's way for
their partner; at low trust, whether they keep their distance until it is earned back. Theirs to say, and it shows in
what they say. The mod does not steer who fights whom (decided 2026-11-17): nothing here touches a fight
(loyalty.py, Controller._maybe_loyalty)."""
from concurrent.futures import Future
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kotor_player2 import loyalty  # noqa: E402
from kotor_player2.budget import BACKGROUND  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.profile import LOW_TRUST, TRUST_TO_TELL, ProfileStore  # noqa: E402
from test_character_sheet import sheet  # noqa: E402


class Rules(unittest.TestCase):
    def test_bands_of_trust(self):
        self.assertEqual(loyalty.band(TRUST_TO_TELL), 'high')
        self.assertEqual(loyalty.band(TRUST_TO_TELL - 1), 'middle')
        self.assertEqual(loyalty.band(LOW_TRUST), 'middle')
        self.assertEqual(loyalty.band(LOW_TRUST - 1), 'low')
        self.assertEqual(loyalty.band(None), 'middle')

    def test_the_question_and_the_answer(self):
        high = loyalty.stance_messages('WHO YOU ARE', 'high', 'Host', 70)[0]['content']
        self.assertIn("put yourself in harm's way", high)
        low = loyalty.stance_messages('WHO YOU ARE', 'low', 'Host', 10)[0]['content']
        self.assertIn('keep your distance', low)
        self.assertIn('you fight at their side', low)                # the rule: they fight whatever they think
        self.assertIn('you do not leave them', low)                 # and they never leave the party
        self.assertEqual(loyalty.check_stance(dict(yes=True, why='  Because.  ')), dict(yes=True, why='Because.'))
        for bad in (dict(yes='yes'), dict(why='x'), None):
            with self.assertRaises(ValueError):
                loyalty.check_stance(bad)
        self.assertIn('companion_loyalty', BACKGROUND)

    def test_nothing_of_a_fight_is_left_to_steer(self):
        for gone in ('on_partner', 'badly_hurt', 'guard_record', 'hang_back_record', 'HANG_BACK', 'GUARD_AGAIN'):
            self.assertFalse(hasattr(loyalty, gone), gone)
        from kotor_player2.controller import Controller
        self.assertFalse(hasattr(Controller, '_loyal_in_fight'))
        self.assertFalse(hasattr(Controller, '_brain_off'))


def store_in(folder, trust):
    store = ProfileStore(Path(folder) / 'profile.json')
    store.set_sheet(sheet('Dessa'))
    store.mark_introduced()
    store.data['game_client_id'] = 'x'
    store.data['bond']['trust'] = trust
    return store


class Kept(unittest.TestCase):
    def test_a_stance_is_kept_and_read_before_every_reply_only_in_its_band(self):
        with tempfile.TemporaryDirectory() as folder:
            store = store_in(folder, 70)
            store.set_loyalty('high', True, 'They kept me alive on Taris.')
            said = briefing(store.snapshot())
            self.assertIn("You would put yourself in harm's way for your partner.", said)
            self.assertIn('They kept me alive on Taris.', said)
            self.assertIn('you fight at their side', said)
            store.data['bond']['trust'] = 40                         # not that far any more
            self.assertNotIn('HOW FAR YOU WOULD GO', briefing(store.snapshot()))
            store.set_loyalty(None, None)
            self.assertIsNone(store.snapshot()['loyalty'])
            with self.assertRaises(ValueError):
                store.set_loyalty('middle', True)

    def test_distrust_still_says_they_fight_at_their_side(self):
        with tempfile.TemporaryDirectory() as folder:
            store = store_in(folder, 10)
            store.set_loyalty('low', True, 'Not yet.')
            said = briefing(store.snapshot())
            self.assertIn('You keep your distance from your partner until they earn it back.', said)
            self.assertIn('you fight at their side', said)


class Record:
    def __init__(self):
        self.appended = []

    def append(self, kind, text, **more):
        self.appended.append((kind, text, more))


class Now:
    def submit(self, fn, *args, **kw):
        f = Future()
        try:
            f.set_result(fn(*args, **kw))
        except Exception as error:
            f.set_exception(error)
        return f


class Client:
    def __init__(self, yes=True):
        self.asked, self.yes = [], yes

    def loyalty_stance(self, profile, which, partner='', trust=0):
        self.asked.append((which, partner, trust))
        return dict(yes=self.yes, why='It is who I am.')


class TheController(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def make(self, trust, yes=True):
        from kotor_player2.controller import Controller
        store = store_in(self.folder.name, trust)
        c = Controller.__new__(Controller)
        client = Client(yes)
        c.profile, c.client_factory, c.life_executor = store, (lambda key: client), Now()
        c.state = dict(mode='player2', context=dict(leader=dict(name='Host')))
        c.epoch = 0
        c.loyalty_pending, c.loyalty_tried = None, float('-inf')
        record = Record()
        c._memory = lambda: record
        c.said = []
        c._set = lambda **kw: c.said.append(kw.get('last_action'))
        context = dict(connected=True, actions_allowed=True, module='tar_m03ae')
        return c, client, record, context

    def test_coming_into_a_band_they_settle_it_once_and_their_record_says_so(self):
        c, client, record, context = self.make(70)
        c._maybe_loyalty(context, 100.0)
        c._maybe_loyalty(context, 101.0)
        self.assertEqual(client.asked, [('high', 'Host', 70)])
        self.assertEqual(c.profile.snapshot()['loyalty']['band'], 'high')
        self.assertIn("put themselves in harm's way for them", record.appended[-1][1])
        c._maybe_loyalty(context, 102.0)
        self.assertEqual(len(client.asked), 1)

    def test_won_back_from_the_low_band_they_no_longer_keep_their_distance(self):
        c, client, record, context = self.make(10)
        c._maybe_loyalty(context, 100.0)
        c._maybe_loyalty(context, 100.5)                            # the answer is taken at the next look
        self.assertEqual(c.profile.snapshot()['loyalty']['band'], 'low')
        c.profile.data['bond']['trust'] = 30
        c._maybe_loyalty(context, 101.0)
        self.assertIsNone(c.profile.snapshot()['loyalty'])
        self.assertIn('no longer keeps their distance', record.appended[-1][1])
        self.assertIn('earned back', record.appended[-1][1])

    def test_no_longer_trusted_as_far_their_record_says_so(self):
        c, client, record, context = self.make(70)
        c._maybe_loyalty(context, 100.0)
        c._maybe_loyalty(context, 100.5)
        c.profile.data['bond']['trust'] = 40
        c._maybe_loyalty(context, 101.0)
        self.assertIn('no longer trusts Host as far as they did', record.appended[-1][1])

    def test_in_the_middle_nothing_is_asked(self):
        c, client, _, context = self.make(40)
        c._maybe_loyalty(context, 100.0)
        self.assertEqual(client.asked, [])


if __name__ == '__main__':
    unittest.main()
