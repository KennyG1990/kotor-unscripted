"""Their own quest (approved idea 8): once a piece of the hidden answer has come and there is more to it, they may go
after the rest by leads the game can prove (an area they have stood in, a world not yet reached, an enemy fought). Each
lead done brings the next piece; the last settles it; then they say what it changed in them (quest.py,
Controller._quest_offer, _maybe_quest and _quest_event)."""
from concurrent.futures import Future
from pathlib import Path
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kotor_player2 import quest  # noqa: E402
from kotor_player2.budget import BACKGROUND  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.profile import ProfileStore, debt  # noqa: E402
from test_character_sheet import sheet  # noqa: E402

ARRIVALS = [dict(module='tar_m03ae', area='Lower City Cantina', planet='Taris'),
            dict(module='tar_m02ac', area='Upper City South', planet='Taris'),
            dict(module='tar_m02ac', area='Upper City South', planet='Taris'),       # the same place twice
            dict(module='end_m01aa', area='Command Module', planet='the Endar Spire'),
            dict(module='ebo_m12aa', area='Ebon Hawk', planet='the Ebon Hawk'),
            dict(module='tar_m10aa', area='', planet='Taris')]                         # no name the game gave
THREAD = dict(about='the fate of the Telos garrison', pieces=[
    'The garrison was not on Telos when the bombardment came.',
    'A transfer order moved half of it to a supply depot a week before.',
    'The depot was lost to a Sith raid, and none of those sent there came home.'])


class Leads(unittest.TestCase):
    def test_only_what_the_game_has_shown_and_a_journey_can_reach(self):
        got = quest.offers(ARRIVALS, 'Taris', 'tar_m03ae', ['Taris'], {'Sith Soldier': 4, 'Rakghoul': 9, '': 3})
        places = [l for l in got if l['kind'] == 'place']
        self.assertEqual([l['area'] for l in places], ['Upper City South'])   # not here, not twice, not the Spire or the ship
        self.assertEqual(len([l for l in got if l['kind'] == 'world']), quest.WORLDS_OFFERED)
        self.assertEqual([l['name'] for l in got if l['kind'] == 'foe'], ['Rakghoul', 'Sith Soldier'])
        self.assertEqual(len({l['id'] for l in got}), len(got))
        elsewhere = quest.offers(ARRIVALS, 'Dantooine', 'danm13', ['Taris', 'Dantooine'], {})
        self.assertEqual([l for l in elsewhere if l['kind'] == 'place'], [])            # Taris is behind them
        self.assertNotIn('Dantooine', [l['planet'] for l in elsewhere if l['kind'] == 'world'])

    def test_they_choose_among_those_offered_and_no_more_than_pieces_are_left(self):
        offered = quest.offers(ARRIVALS, 'Taris', 'tar_m03ae', ['Taris'], {'Rakghoul': 9}, random.Random(1))
        ids = [l['id'] for l in offered]
        chose = quest.check_quest(dict(title='What became of them', leads=[
            dict(id=ids[0], why='Someone there may remember.'), dict(id='L99', why='made up'),
            dict(id=ids[0], why='twice'), dict(id=ids[-1], why='They carry orders.'), dict(id=ids[1], why='x')]), offered, 2)
        self.assertEqual([l['id'] for l in chose['leads']], [ids[0], ids[-1]])
        self.assertEqual(chose['leads'][0]['why'], 'Someone there may remember.')
        self.assertEqual(chose['leads'][0]['area'], offered[0]['area'])                  # the game's name, not theirs
        for bad in (dict(title='T', leads=[dict(id='L99', why='x')]), dict(title='', leads=[dict(id=ids[0], why='x')]), None):
            with self.assertRaises(ValueError):
                quest.check_quest(bad, offered, 2)
        self.assertIn('companion_quest', BACKGROUND)
        self.assertIn('companion_quest_change', BACKGROUND)
        asked = quest.quest_messages('WHO YOU ARE', dict(THREAD, found=1), offered, 'Host')[0]['content']
        self.assertIn('one to 2', asked)
        self.assertIn('You do not know what you will find there', asked)

    def test_the_game_proves_each_lead(self):
        q = quest.clean_quest(dict(about='x', title='T', leads=[
            dict(id='L1', kind='place', module='tar_m02ac', area='Upper City South', planet='Taris'),
            dict(id='L2', kind='world', planet='Tatooine'),
            dict(id='L3', kind='foe', name='Rakghoul', count=3)]))
        self.assertEqual(quest.advance(q, 'look', dict(module='tar_m03ae', planet='Taris')), [])
        self.assertEqual(quest.advance(q, 'look', dict(module='tar_m02ac', planet='Taris'))[0][0], 0)
        self.assertEqual(quest.advance(q, 'look', dict(module='tat_m17aa', planet='Tatooine'))[0][0], 1)
        moved = quest.advance(q, 'fight', dict(beaten={'Rakghoul': 2}))
        self.assertEqual((moved[0][1]['progress'], moved[0][1]['done']), (2, False))
        self.assertTrue(quest.advance(q, 'fight', dict(beaten={'Rakghoul': 5}))[0][1]['done'])
        self.assertTrue(quest.lapsed(dict(q, begun=0, last=0), quest.LAPSE_MINUTES * 60))
        self.assertFalse(quest.lapsed(dict(q, begun=0, last=100), quest.LAPSE_MINUTES * 60))


def store_in(folder):
    store = ProfileStore(Path(folder) / 'profile.json')
    store.set_sheet(sheet('Dessa'))
    store.mark_introduced()
    store.data['game_client_id'] = 'x'
    store.set_thread(THREAD)
    return store


class Kept(unittest.TestCase):
    def test_kept_read_before_every_reply_and_gone_with_a_new_companion(self):
        with tempfile.TemporaryDirectory() as folder:
            store = store_in(folder)
            lead = dict(id='L1', kind='world', planet='Tatooine', why='Old manifests end up there.', progress=0, done=False)
            kept = store.set_quest(dict(about=THREAD['about'], title='What became of them', leads=[lead]))
            self.assertEqual(kept['leads'][0]['planet'], 'Tatooine')
            self.assertIsNone(store.set_quest(dict(about='y', title='Another', leads=[lead])))   # one open at a time
            said = briefing(store.snapshot())
            self.assertIn('YOUR OWN QUEST: What became of them', said)
            self.assertIn('Set foot on Tatooine. Old manifests end up there.', said)
            store.quest_update(done=True, changed='I stop waiting for them to come home.')
            said = briefing(store.snapshot())
            self.assertNotIn('YOUR OWN QUEST', said)
            self.assertIn('I stop waiting for them to come home.', said)
            store.add_diary('Day one', 'An entry long enough to be one, about the road and the rain.')
            store.set_loyalty('low', True, 'Not yet.')
            store.set_sheet(sheet('Renlax'))                                                     # someone new
            fresh = store.snapshot()
            self.assertEqual((fresh['quest'], fresh['loyalty'], fresh['diary'], fresh['diary_count']), (None, None, [], 0))


class Record:
    def __init__(self):
        self.appended = []

    def append(self, kind, text, **more):
        self.appended.append((kind, text, more))

    def select(self, kinds=(), limit=50, **_):
        if 'arrival' in kinds:
            return ARRIVALS
        if 'fight' in kinds:
            return [dict(id=1, source=dict(beaten={'Rakghoul': 4}))]
        return []

    def planets_visited(self):
        return ['Taris']


class Now:
    def submit(self, fn, *args, **kw):
        f = Future()
        try:
            f.set_result(fn(*args, **kw))
        except Exception as error:
            f.set_exception(error)
        return f


class Client:
    def __init__(self, pick=('place', 'foe')):
        self.pick, self.offered, self.changes = pick, None, 0

    def start_quest(self, profile, thread, offered, partner=''):
        self.offered = offered
        leads = [dict(id=next(l['id'] for l in offered if l['kind'] == kind), why='It might hold something.') for kind in self.pick]
        return quest.check_quest(dict(title='What became of them', leads=leads), offered, len(thread['pieces']) - thread['found'])

    def quest_change(self, profile, q, thread, partner=''):
        self.changes += 1
        return 'I stop waiting for them to come home.'


class Roll:
    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value

    def shuffle(self, items):
        pass


class TheController(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def make(self, pick=('place', 'foe'), roll=0.1):
        from kotor_player2.controller import Controller
        store = store_in(self.folder.name)
        store.data['played'] = 3600.0
        c = Controller.__new__(Controller)
        client = Client(pick)
        c.profile, c.client_factory, c.life_executor = store, (lambda key: client), Now()
        c.state = dict(mode='player2', context=dict(leader=dict(name='Host')))
        c.epoch, c.witness = 0, None
        c.quest_due = c.quest_pending = c.change_pending = None
        c.quest_rng, c.thread_rng = Roll(roll), Roll(0.0)
        c.goal_to_say, c.to_tell = [], []
        record = Record()
        c._memory = lambda: record
        c.said = []
        c._set = lambda **kw: c.said.append(kw.get('last_action'))
        context = dict(connected=True, actions_allowed=True, module='tar_m03ae', leader=dict(name='Host'))
        return c, client, record, context

    def begin(self, c, context):
        c._thread_event('arrival', context, 100.0, {})                 # a piece comes at a moment of the game
        self.assertEqual(c.profile.snapshot()['thread']['found'], 1)
        self.assertIsNotNone(c.quest_due)
        c._maybe_quest(context, 101.0)
        c._maybe_quest(context, 102.0)                                  # the answer is taken at the next look
        return c.profile.snapshot()['quest']

    def test_a_piece_with_more_to_come_becomes_a_quest_of_their_own(self):
        c, client, record, context = self.make()
        q = self.begin(c, context)
        self.assertEqual(q['title'], 'What became of them')
        self.assertEqual([l['kind'] for l in q['leads']], ['place', 'foe'])
        self.assertEqual(q['leads'][0]['area'], 'Upper City South')
        self.assertIn('means to find out the rest', c.to_tell[-1])
        self.assertIn('decided to find out the rest about the fate of the Telos garrison', record.appended[-1][1])
        self.assertEqual(c.goal_to_say[-1]['kind'], 'quest')

    def test_not_every_piece_brings_the_decision(self):
        c, _, _, context = self.make(roll=0.95)
        c._thread_event('arrival', context, 100.0, {})
        self.assertIsNone(c.quest_due)

    def test_each_lead_brings_a_piece_found_there_and_the_last_settles_it(self):
        c, client, record, context = self.make()
        self.begin(c, context)
        c.thread_rng = Roll(0.0)
        c._thread_event('arrival', context, 200.0, {})                 # while it is open, the game's moments bring nothing
        self.assertEqual(c.profile.snapshot()['thread']['found'], 1)
        c._quest_event('look', dict(context, module='tar_m02ac'), 300.0, {})
        thread = c.profile.snapshot()['thread']
        self.assertEqual(thread['found'], 2)
        self.assertIn('on going back, as you meant to, to Upper City South on Taris', thread['how'][1])
        self.assertIn('found something, as they meant to, when you went back to Upper City South', c.to_tell[-1])
        c._quest_event('fight', context, 400.0, dict(beaten={'Rakghoul': 2}))
        self.assertEqual(c.profile.snapshot()['quest']['leads'][1]['progress'], 2)
        c._quest_event('fight', context, 500.0, dict(beaten={'Rakghoul': 1}))
        snap = c.profile.snapshot()
        self.assertEqual(snap['thread']['found'], 3)
        self.assertTrue(snap['quest']['done'])
        self.assertIn('went where their own questions led', debt(snap['bond'])['to_partner'][-1])
        self.assertEqual(client.changes, 1)
        c._maybe_quest(context, 501.0)
        snap = c.profile.snapshot()
        self.assertEqual(snap['quest']['changed'], 'I stop waiting for them to come home.')
        self.assertIn('I stop waiting for them to come home.', briefing(snap))
        self.assertIn('is not the same since learning what happened', c.to_tell[-1])

    def test_one_lead_left_for_the_rest_of_it_brings_all_of_it(self):
        c, client, record, context = self.make(pick=('place',))
        self.begin(c, context)
        c._quest_event('look', dict(context, module='tar_m02ac'), 300.0, {})
        snap = c.profile.snapshot()
        self.assertEqual(snap['thread']['found'], 3)
        self.assertTrue(snap['quest']['done'])
        # one discovery, one opening: the first piece's and the begun one, then the one holding the rest of it
        self.assertEqual([o['kind'] for o in c.goal_to_say], ['thread', 'quest', 'thread'])
        self.assertIn('That settles it', c.goal_to_say[-1]['occasion'])

    def test_turned_away_for_the_minute_they_choose_once_there_is_room(self):
        from kotor_player2.budget import OverBudget
        c, client, record, context = self.make()
        real, turns = client.start_quest, []

        def busy(*args, **kw):
            turns.append(1)
            if len(turns) == 1:
                raise OverBudget('the minute is full', minute=True)
            return real(*args, **kw)
        client.start_quest = busy
        c._thread_event('arrival', context, 100.0, {})
        c._maybe_quest(context, 101.0)
        c._maybe_quest(context, 102.0)
        self.assertIsNone(c.profile.snapshot()['quest'])
        self.assertIsNotNone(c.quest_due)                               # kept, with the time it had
        c._maybe_quest(context, 103.0)                                  # not at once: the minute is still full
        self.assertEqual(len(turns), 1)
        from kotor_player2.controller import QUEST_AGAIN_SECONDS
        c._maybe_quest(context, 102.0 + QUEST_AGAIN_SECONDS)
        c._maybe_quest(context, 103.0 + QUEST_AGAIN_SECONDS)
        self.assertEqual(len(turns), 2)
        self.assertTrue(quest.is_open(c.profile.snapshot()['quest']))

    def test_turned_away_for_the_day_the_thought_goes(self):
        from kotor_player2.budget import OverBudget
        c, client, record, context = self.make()

        def spent(*args, **kw):
            raise OverBudget('the day is spent')
        client.start_quest = spent
        c._thread_event('arrival', context, 100.0, {})
        c._maybe_quest(context, 101.0)
        c._maybe_quest(context, 102.0)
        self.assertIsNone(c.quest_due)
        self.assertIsNone(c.profile.snapshot()['quest'])

    def test_what_it_changed_turned_away_for_the_minute_is_asked_again(self):
        from kotor_player2.budget import OverBudget
        from kotor_player2.controller import QUEST_AGAIN_SECONDS
        c, client, record, context = self.make(pick=('place',))
        real = client.quest_change

        def busy(*args, **kw):
            client.quest_change = real
            raise OverBudget('the minute is full', minute=True)
        client.quest_change = busy
        self.begin(c, context)
        c._quest_event('look', dict(context, module='tar_m02ac'), 300.0, {})
        c._maybe_quest(context, 301.0)
        self.assertEqual(c.profile.snapshot()['quest']['changed'], '')
        c._maybe_quest(context, 302.0)                                  # not yet
        self.assertIsNone(c.change_pending)
        c._maybe_quest(context, 301.0 + QUEST_AGAIN_SECONDS)
        c._maybe_quest(context, 302.0 + QUEST_AGAIN_SECONDS)
        self.assertEqual(c.profile.snapshot()['quest']['changed'], 'I stop waiting for them to come home.')

    def test_every_kind_of_opening_they_are_given_is_kept_with_what_it_was_about(self):
        """Seen 2026-11-18 on gpt-oss-120b: the quest decided on was said aloud, then KeyError('quest')."""
        import re
        from kotor_player2.controller import OPENED_ABOUT
        package = Path(__file__).resolve().parents[1] / 'kotor_player2'
        sources = [package / 'controller.py', *package.glob('companion_*.py')]
        source = '\n'.join(path.read_text(encoding='utf-8') for path in sources)
        given = set(re.findall(r"goal_to_say\.append\(dict\(.*?kind='([a-z_]+)'", source))
        self.assertIn('quest', given)
        self.assertEqual(given - set(OPENED_ABOUT), set())

    def test_a_cold_trail_lapses_and_the_game_brings_pieces_again(self):
        c, _, record, context = self.make()
        self.begin(c, context)
        c.profile.data['played'] = 3600.0 + quest.LAPSE_MINUTES * 60 + 1
        c._quest_event('look', context, 600.0, {})
        snap = c.profile.snapshot()
        self.assertTrue(snap['quest']['lapsed'])
        self.assertIn('let the trail go cold', record.appended[-1][1])
        self.assertNotIn('YOUR OWN QUEST', briefing(snap))
        c.profile.data['thread']['last'] = 0
        c._thread_event('arrival', context, 700.0, {})
        self.assertEqual(c.profile.snapshot()['thread']['found'], 2)


if __name__ == '__main__':
    unittest.main()
