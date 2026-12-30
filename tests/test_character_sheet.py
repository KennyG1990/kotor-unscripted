"""The companion's character sheet: creation choices, validation, storage, briefing, introduction."""
import copy
import io
import json
from pathlib import Path
import random
import re
import tempfile
import time
import unittest

from kotor_player2.controller import Controller
from kotor_player2.engine import CHAT_LINE_BYTES, chat_lines
from kotor_player2.persona import (INTRODUCTION, RESERVED_NAMES, briefing, creation_messages, random_name,
                                   resolve_creation, sheet_schema)
from kotor_player2.player2 import Player2Client, soften_decision, validate_decision
from kotor_player2.profile import CLASSES, NAME_PATTERN, TEMPERAMENTS, ProfileStore, fit_sheet, validate_sheet

GAME_ID = '12345678-1234-4234-8234-123456789abc'


def sheet(name='Dessa'):
    return dict(
        identity=dict(name=name, age=31, homeworld='Telos', occupation='Republic field medic',
                      appearance='Short dark hair, a burn scar along the left forearm, worn fleet jacket.',
                      voice='Quick and dry. "If you are going to bleed, do it somewhere I can reach."'),
        history=dict(summary='Patched up soldiers through the last year of the Mandalorian Wars and never went home.',
                     loss='Her brother, lost when Telos was bombed.',
                     secret='She left a wounded officer behind to save two privates and told no one.'),
        temperament=dict(humour='Jokes while stitching a wound, to keep the patient talking.',
                         honesty='Tells patients the truth about their chances, lies about her own sleep.',
                         temper='Slow to anger, but walks away mid-sentence when she is.',
                         loyalty='To whoever is hurt in front of her before any flag.'),
        convictions=[dict(belief='Nobody gets left behind while I can still carry them.', strength=4),
                     dict(belief='The Republic is worth saving even when its officers are not.', strength=3),
                     dict(belief='A debt is paid in full or not at all.', strength=2)],
        wants=[dict(want='Find out whether anyone from her brother\'s unit lived.', horizon='long'),
               dict(want='A proper medical kit instead of ship scraps.', horizon='short')],
        needs=['To be told the truth about what we are walking into.', 'To be useful, not carried.'],
        limits=['Will not harm a patient or a prisoner.'],
        opening='You pulled her out of the wreck, so she will see you to safety; after that she owes you nothing.')


def temp_dir():
    """A throwaway folder for one test, on the project's own drive (2026-11-13: nothing of this project is written to
    the system drive)."""
    home = Path(__file__).resolve().parents[1] / 'local/unit-tests'
    home.mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(dir=home, ignore_cleanup_errors=True)


def fought_lately(profile):
    """They have just come through a fight together, so the next one earns no point of trust by itself (test_rebalance):
    what a fight does through their own view of it is tested alone."""
    with profile.lock:
        profile.data['bond']['fought_at'] = int(profile.data.get('played') or 0)


def past_first_hour(profile):
    """The two have been together an hour. In the first hour their trust does not fall below a floor, and time
    together earns trust (test_rebalance); the rules for lies and hurts are tested as they stand after it, with
    nothing yet earned by time."""
    profile.add_played(3600)
    with profile.lock:
        profile.data['bond']['clean_from'] = 3600


class SheetValidation(unittest.TestCase):
    def test_a_complete_sheet_passes_and_is_copied(self):
        original = sheet()
        clean = validate_sheet(original)
        self.assertEqual(clean, original)
        clean['identity']['name'] = 'Changed'
        self.assertEqual(original['identity']['name'], 'Dessa')

    def test_broken_sheets_are_refused_with_a_reason(self):
        def broken(change):
            value = sheet()
            change(value)
            return value
        cases = [
            lambda s: s.pop('wants'),
            lambda s: s.update(extra='x'),
            lambda s: s['identity'].update(name='Has Space'),
            lambda s: s['identity'].update(age=12),
            lambda s: s['identity'].update(age='31'),
            lambda s: s['history'].update(secret=''),
            lambda s: s['history'].update(summary='x' * 501),
            lambda s: s['convictions'].append(dict(belief='Six is too strong.', strength=6)),
            lambda s: s.update(convictions=s['convictions'][:2]),
            lambda s: s['wants'][0].update(horizon='someday'),
            lambda s: s.update(wants=s['wants'][:1]),
            lambda s: s.update(needs=[]),
            lambda s: s.update(limits=['a', 'b', 'c', 'd']),
            lambda s: s['temperament'].pop('temper'),
            lambda s: s['identity'].update(occupation='Soldier'),
        ]
        for change in cases:
            with self.assertRaises(ValueError):
                validate_sheet(broken(change))


class SheetFitting(unittest.TestCase):
    def test_overlong_text_from_the_model_is_trimmed_at_a_sentence_end(self):
        long = sheet()
        long['identity']['appearance'] = 'Tall and broad. ' + 'Wears a patched fleet jacket with too many pockets. ' * 8
        long['convictions'][0]['belief'] = 'word ' * 60
        long['needs'][0] = 'x' * 400
        clean = validate_sheet(fit_sheet(long))
        self.assertLessEqual(len(clean['identity']['appearance']), 220)
        self.assertTrue(clean['identity']['appearance'].endswith('.'))
        self.assertLessEqual(len(clean['convictions'][0]['belief']), 140)
        self.assertLessEqual(len(clean['needs'][0]), 120)
        clipped = sheet()
        clipped['identity']['occupation'] = 'Quartermaster aboard the Endar Spire, trained in combat to defend the ship stores from boarders'
        self.assertEqual(validate_sheet(fit_sheet(clipped))['identity']['occupation'], 'Quartermaster aboard the Endar Spire')

    def test_fitting_does_not_repair_a_broken_sheet(self):
        broken = sheet()
        broken['convictions'][0]['strength'] = 9
        with self.assertRaises(ValueError):
            validate_sheet(fit_sheet(broken))
        with self.assertRaises(ValueError):
            validate_sheet(fit_sheet('not a sheet'))


class SheetStorage(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.path = Path(self.temp.name) / 'profile.json'

    def tearDown(self):
        self.temp.cleanup()

    def test_the_sheet_survives_a_reload_and_names_the_companion(self):
        ProfileStore(self.path).set_sheet(sheet('Dessa'))
        again = ProfileStore(self.path).snapshot()
        self.assertEqual(again['sheet'], sheet('Dessa'))
        self.assertEqual(again['name'], 'Dessa')
        self.assertFalse(again['introduced'])

    def test_a_profile_written_before_sheets_existed_still_loads(self):
        store = ProfileStore(self.path)
        store.configure({'name': 'Veya'})
        old = json.loads(self.path.read_text(encoding='utf-8'))
        del old['sheet'], old['introduced']
        self.path.write_text(json.dumps(old), encoding='utf-8')
        loaded = ProfileStore(self.path).snapshot()
        self.assertIsNone(loaded['sheet'])
        self.assertFalse(loaded['introduced'])

    def test_a_character_already_in_the_game_cannot_be_renamed_by_a_new_sheet(self):
        store = ProfileStore(self.path)
        store.record_actual(dict(source='test'))
        with self.assertRaises(ValueError):
            store.set_sheet(sheet('SomeoneElse'))
        store.set_sheet(sheet('Veya'))
        self.assertEqual(store.snapshot()['sheet']['identity']['name'], 'Veya')

    def test_renaming_before_joining_keeps_sheet_and_name_together(self):
        store = ProfileStore(self.path)
        store.set_sheet(sheet('Dessa'))
        store.configure({'name': 'Mara'})
        self.assertEqual(store.snapshot()['sheet']['identity']['name'], 'Mara')

    def test_introduction_is_remembered_and_reset_by_a_new_sheet(self):
        store = ProfileStore(self.path)
        store.set_sheet(sheet())
        store.mark_introduced()
        self.assertTrue(ProfileStore(self.path).snapshot()['introduced'])
        store.set_sheet(sheet())
        self.assertFalse(store.snapshot()['introduced'])


class CreationChoices(unittest.TestCase):
    def test_everything_random_is_rolled_once_and_is_legal(self):
        seen_classes, seen_genders = set(), set()
        for seed in range(40):
            result = resolve_creation({}, random.Random(seed))
            self.assertIn(result['class_name'], CLASSES)
            self.assertIn(result['gender'], ('male', 'female'))
            self.assertRegex(result['name'], '^' + NAME_PATTERN + '$')
            self.assertNotIn(result['name'].lower(), RESERVED_NAMES)
            self.assertEqual(set(result['sparks']), {'homeworld', 'background', 'temperament', 'flaw', 'drive',
                                                     'age', 'speech', 'humour', 'tie', 'habit', 'secret',
                                                     'look', 'escape', 'loss', 'temper'})
            seen_classes.add(result['class_name'])
            seen_genders.add(result['gender'])
        self.assertEqual(seen_classes, set(CLASSES))
        self.assertEqual(seen_genders, {'male', 'female'})

    def test_random_names_vary_and_never_borrow_a_known_character(self):
        names = {random_name(gender, random.Random(seed)) for seed in range(60) for gender in ('male', 'female')}
        self.assertGreater(len(names), 80)
        self.assertFalse({name.lower() for name in names} & RESERVED_NAMES)
        for name in names:
            self.assertRegex(name, '^[A-Z][a-z]{2,11}$')

    def test_the_same_roll_gives_the_same_person(self):
        self.assertEqual(resolve_creation({}, random.Random(7)), resolve_creation({}, random.Random(7)))

    def test_what_the_player_chose_is_kept(self):
        result = resolve_creation(dict(gender='female', class_name='soldier', name='Kira', notes='  Stubborn.  '),
                                  random.Random(1))
        self.assertEqual((result['gender'], result['class_name'], result['name'], result['notes']),
                         ('female', 'soldier', 'Kira', 'Stubborn.'))

    def test_a_temperament_is_the_players_pick_or_left_to_them_and_never_rolled(self):
        for seed in range(20):
            self.assertIsNone(resolve_creation({}, random.Random(seed))['temperament'])
        self.assertIsNone(resolve_creation(dict(temperament='own'), random.Random(1))['temperament'])
        for name in TEMPERAMENTS:
            self.assertEqual(resolve_creation(dict(temperament=name), random.Random(1))['temperament'], name)
        # The pick changes nothing else that was rolled.
        left, picked = resolve_creation({}, random.Random(5)), resolve_creation(dict(temperament='proud'), random.Random(5))
        self.assertEqual(dict(picked, temperament=None), left)

    def test_the_panel_offers_every_temperament_and_starts_on_their_own(self):
        panel = (Path(__file__).resolve().parents[1] / 'kotor_player2/ui.html').read_text(encoding='utf-8')
        offered = panel[panel.index('<select id="c-temperament">'):]
        offered = offered[:offered.index('</select>')]
        self.assertEqual(re.findall(r'<option value="([a-z_]+)">', offered), ['own'] + list(TEMPERAMENTS))   # 'own' first: the default
        self.assertIn("temperament:el('c-temperament').value", panel)
        self.assertIn("command('create',{}).catch(error)", panel)             # "Surprise me" leaves it to them

    def test_bad_choices_are_refused(self):
        for bad in (dict(gender='other'), dict(class_name='jedi'), dict(name='two words'), dict(name='x' * 21),
                    dict(temperament='angry'), dict(temperament=None), dict(temperament='random'), dict(temperament=['stoic']),
                    dict(notes='x' * 4001), dict(host_args='--quit'), 'random', dict(gender=None)):
            with self.assertRaises(ValueError):
                resolve_creation(bad, random.Random(1))


class WritingAndBriefing(unittest.TestCase):
    def test_the_schema_requires_every_section_and_allows_no_others(self):
        schema = sheet_schema()
        # Every section of the sheet, and where they stand between light and dark, which is kept beside it.
        self.assertEqual(set(schema['required']), set(sheet()) | {'alignment'})
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(set(schema['properties']['identity']['required']),
                         {'name', 'age', 'homeworld', 'occupation', 'appearance', 'voice'})

    def test_the_request_carries_the_choices_and_no_plot(self):
        seed = resolve_creation(dict(gender='male', class_name='scout'), random.Random(3))
        system, user = creation_messages(seed)
        request = json.loads(user['content'])
        self.assertEqual((request['gender'], request['starting_class'], request['name']), ('male', 'scout', seed['name']))
        self.assertEqual(request['sparks'], seed['sparks'])
        self.assertIn('Endar Spire', system['content'])
        for spoiler in ('Bastila', 'Star Forge', 'amnesia', 'Carth'):
            self.assertNotIn(spoiler, system['content'])
        self.assertNotIn('chosen_temperament', request)                       # left to them: nothing is said of it

    def test_how_they_came_to_travel_invents_nothing_of_the_meeting(self):
        """Seen 2026-11-18 on gpt-oss-120b: the opening had the player "clutch a broken holo-recorder", which the game
        never showed; she told it, the other companion overheard, and both took it for a real thing aboard."""
        system, _ = creation_messages(resolve_creation(dict(gender='female', class_name='scoundrel'), random.Random(5)))
        self.assertIn('nothing the stranger did, held, carried or said', system['content'])

    def test_a_chosen_temperament_is_put_to_the_writer_in_words(self):
        seed = resolve_creation(dict(temperament='hot_tempered'), random.Random(3))
        system, user = creation_messages(seed)
        self.assertEqual(json.loads(user['content'])['chosen_temperament'],
                         'hot-tempered: you flare at almost anything, and it is over as fast as it came')
        self.assertIn('If chosen_temperament is given, the player chose', system['content'])

    def test_the_briefing_lays_out_who_they_are(self):
        text = briefing(dict(name='Dessa', personality='unused', sheet=sheet()))
        for heading in ('WHO YOU ARE', 'YOUR PAST', 'YOUR NATURE', 'WHAT YOU BELIEVE', 'WHAT YOU WANT',
                        'WHAT YOU NEED FROM A TRAVELLING PARTNER', 'WHAT YOU WILL NOT DO', 'HOW YOU CAME TO BE HERE'):
            self.assertIn(heading, text)
        self.assertIn('(4) Nobody gets left behind', text)
        self.assertIn('which you do not volunteer', text)

    def test_without_a_sheet_the_old_personality_paragraph_is_used(self):
        self.assertEqual(briefing(dict(name='Veya', personality='Dry and practical.', sheet=None)),
                         'Your name is Veya. Dry and practical.')

    def test_the_body_the_game_gave_them_is_told_so_it_is_never_guessed_from_the_name(self):
        # Seen with Claude Haiku, 2026-11-15: "she" in its records, right only because of the name.
        text = briefing(dict(name='Dessa', personality='unused', sheet=sheet(), build=dict(gender='male')))
        self.assertIn('In the game you are a man: he and him', text.split('YOUR PAST')[0])
        self.assertIn('you are a woman: she and her',
                      briefing(dict(name='Veya', personality='Dry.', sheet=None, build=dict(gender='female'))))
        self.assertNotIn('In the game you are', briefing(dict(name='Dessa', personality='unused', sheet=sheet())))


class Player2Calls(unittest.TestCase):
    class Opener:
        def __init__(self, content):
            self.content = content

        def open(self, request, timeout):
            self.request = request
            return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(self.content)}}]}).encode())

    def test_a_request_the_provider_turns_away_is_written_again_from_fresh_sparks(self):
        """Seen 2026-11-16: one sheet request in three answered "user input rejected" on every retry of the same
        words, and written at once from another roll."""
        from urllib.error import HTTPError

        class Picky:
            def __init__(self):
                self.first, self.sent = None, []

            def open(self, request, timeout):
                words = json.loads(request.data)['messages'][-1]['content']
                self.sent.append(words)
                self.first = self.first or words
                if words == self.first:
                    raise HTTPError('local', 400, 'Bad Request', {}, io.BytesIO(b'{"message": "user input rejected (HTTP 400)"}'))
                return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(sheet('Kira'))}}]}).encode())
        opener = Picky()
        seed = resolve_creation(dict(name='Kira', gender='female', class_name='scout'), random.Random(2))
        written = Player2Client(GAME_ID, opener=opener).create_sheet(seed)
        self.assertEqual(written['identity']['name'], 'Kira')
        self.assertNotEqual(opener.sent[-1], opener.first)
        self.assertIn('"starting_class": "scout"', opener.sent[-1])     # the player's own choice kept

    def test_a_request_that_times_out_is_tried_again(self):
        class Slow:
            calls = 0

            def open(self, request, timeout):
                Slow.calls += 1
                if Slow.calls == 1:
                    raise TimeoutError('timed out')
                return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(sheet('Kira'))}}]}).encode())
        seed = resolve_creation(dict(name='Kira', gender='female', class_name='scout'), random.Random(2))
        self.assertEqual(Player2Client(GAME_ID, opener=Slow()).create_sheet(seed)['identity']['name'], 'Kira')

    def test_a_sheet_is_given_longer_to_arrive_than_a_reply(self):
        # Seen 2026-11-19 on a slow evening: sheets took 66 s to 236 s, past the 90 s a reply has and then past 180.
        class Patient:
            waits = []
            rooms = []

            def open(self, request, timeout):
                Patient.waits.append(timeout)
                Patient.rooms.append(json.loads(request.data)['max_tokens'])
                return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(sheet('Kira'))}}]}).encode())
        seed = resolve_creation(dict(name='Kira', gender='female', class_name='scout'), random.Random(2))
        Player2Client(GAME_ID, opener=Patient()).create_sheet(seed)
        self.assertEqual(Patient.waits, [300])
        # The same sheets used up to 1779 of 1800 tokens, thinking included.
        self.assertGreaterEqual(Patient.rooms[0], 3000)

    def test_the_sheet_is_written_as_this_game_under_its_own_feature_key(self):
        opener = self.Opener(sheet('Wrongname'))
        seed = resolve_creation(dict(name='Kira', gender='female', class_name='scout'), random.Random(2))
        written = Player2Client(GAME_ID, opener=opener).create_sheet(seed)
        headers = dict((k.lower(), v) for k, v in opener.request.header_items())
        self.assertEqual(headers['player2-game-key'], GAME_ID)
        self.assertEqual(headers['player2-resource'], 'companion-persona')
        payload = json.loads(opener.request.data)
        self.assertEqual(payload['response_format'], dict(type='json_object'))
        self.assertIn('"convictions"', payload['messages'][0]['content'])   # the shape is said in words
        # The player's name wins over whatever the model wrote.
        self.assertEqual(written['identity']['name'], 'Kira')

    def test_every_reply_is_asked_for_with_the_sheet_in_front_of_the_model(self):
        decision = dict(reply='Fine.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
        opener = self.Opener(decision)
        with temp_dir() as temp:
            store = ProfileStore(Path(temp) / 'p.json')
            store.set_sheet(sheet())
            Player2Client(GAME_ID, opener=opener).decide(store.snapshot(), 'Hello.', dict(connected=True))
        system = json.loads(opener.request.data)['messages'][0]['content']
        self.assertIn('WHAT YOU BELIEVE', system)
        self.assertIn('not their echo', system)
        self.assertIn('OBSERVED NOW', system)


class SpeechSurvivesABadAction(unittest.TestCase):
    def answer(self, **intent):
        full = dict(kind='keep', target_id=None, skill=None)
        full.update(intent)
        return dict(reply='I heard you.', intent=full, build=None, remember=[])

    def test_a_stray_skill_or_target_on_a_plain_reply_is_ignored(self):
        clean = validate_decision(soften_decision(self.answer(skill='persuade', target_id=77)))
        self.assertEqual(clean['intent'], dict(kind='keep', target_id=None, skill=None))
        self.assertEqual(clean['reply'], 'I heard you.')

    def test_an_action_that_cannot_be_taken_becomes_no_action(self):
        for bad in (dict(kind='attack'), dict(kind='attack', target_id='2; quit'), dict(kind='attack', target_id=True),
                    dict(kind='use_skill', target_id=4, skill='persuade'), dict(kind='dance'),
                    dict(kind='interact', target_id=-1)):
            clean = validate_decision(soften_decision(self.answer(**bad)))
            self.assertEqual(clean['intent']['kind'], 'keep')
            self.assertEqual(clean['reply'], 'I heard you.')

    def test_a_valid_action_is_left_alone(self):
        clean = validate_decision(soften_decision(self.answer(kind='attack', target_id=12, skill='repair')))
        self.assertEqual(clean['intent'], dict(kind='attack', target_id=12, skill=None))
        clean = validate_decision(soften_decision(self.answer(kind='use_skill', target_id=12, skill='security')))
        self.assertEqual(clean['intent'], dict(kind='use_skill', target_id=12, skill='security'))

    def test_a_bad_build_or_memory_is_dropped_and_a_long_reply_is_cut(self):
        value = self.answer()
        value['build'] = dict(class_name='jedi')
        value['remember'] = ['x' * 400, 7, '', 'kept']
        value['reply'] = 'One sentence here. ' * 80
        clean = validate_decision(soften_decision(value))
        self.assertIsNone(clean['build'])
        self.assertEqual(clean['remember'], ['x' * 160, 'kept'])
        self.assertLessEqual(len(clean['reply']), 800)
        self.assertTrue(clean['reply'].endswith('.'))

    def test_an_answer_with_no_words_is_still_refused(self):
        for broken in ('text', dict(reply='', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[]),
                       dict(intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])):
            with self.assertRaises(ValueError):
                validate_decision(soften_decision(broken))


class ChatLines(unittest.TestCase):
    def test_a_short_reply_is_one_line(self):
        self.assertEqual(chat_lines('Stay close.'), ['Stay close.'])

    def test_a_long_reply_is_split_at_sentence_ends_within_the_hosts_limit(self):
        reply = ('I was a medic on the Endar Spire. I do not know you, but you pulled me out of that wreck. '
                 'That counts for something where I come from. So I will see you to safety, and then we will '
                 'talk about what comes after. What were you doing on that ship in the first place?')
        lines = chat_lines(reply)
        self.assertGreater(len(lines), 1)
        self.assertEqual(' '.join(lines), reply)
        for line in lines:
            self.assertLessEqual(len(line.encode('utf-8')), CHAT_LINE_BYTES)
            self.assertTrue(line.endswith(('.', '?', '!')))

    def test_more_than_the_host_allows_is_cut_and_marked(self):
        lines = chat_lines('word ' * 400)
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[-1].endswith('...'))
        for line in lines:
            self.assertLessEqual(len(line.encode('utf-8')), CHAT_LINE_BYTES)

    def test_control_characters_and_separators_never_reach_the_console(self):
        lines = chat_lines('Hello\nquit;warp somewhere\x00')
        self.assertEqual(lines, ['Hello quit warp somewhere'])

    def test_typographic_characters_become_plain_ones(self):
        self.assertEqual(chat_lines('“Wait” — she said… it’s a non‑starter'),
                         ["\"Wait\" - she said... it's a non-starter"])

    def test_text_outside_ascii_is_never_cut_inside_a_character(self):
        for line in chat_lines('é' * 300):
            self.assertLessEqual(len(line.encode('utf-8')), CHAT_LINE_BYTES)
            line.encode('utf-8').decode('utf-8')


class Guest:
    def __init__(self):
        self.commands = []

    def cmd(self, command):
        self.commands.append(command)
        return dict(ok=True, output=[])


class Bridge:
    """A connected companion standing beside the player."""
    def __init__(self, connected=True):
        self.host = object() if connected else None
        self.guest = Guest() if connected else None
        self.applied = []

    def observe(self):
        return dict(connected=True, actions_allowed=True)

    def ready(self):
        return False

    def follow(self):
        pass

    def intent(self, intent):
        self.applied.append(intent)
        return 'queued'

    def close(self):
        pass


class Client:
    """Stands in for Player2: counts calls, returns a fixed sheet and a fixed reply."""
    calls = []

    def __init__(self, game_id):
        self.game_id = game_id

    def create_sheet(self, seed):
        Client.calls.append(('create', copy.deepcopy(seed)))
        return sheet(seed['name'] or 'Dessa')

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def decide(self, profile, message, context, memory=None):
        Client.calls.append(('decide', message))
        return dict(reply='I am Dessa. I was the medic on that ship. Who are you?',
                    intent=dict(kind='follow', target_id=None, skill=None), build=None, remember=[])


class CreationAndIntroduction(unittest.TestCase):
    def setUp(self):
        Client.calls = []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})

    def tearDown(self):
        self.controller.executor.shutdown(wait=True, cancel_futures=True)
        self.controller.health_executor.shutdown(wait=True, cancel_futures=True)
        self.controller.memory_executor.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def controller_with(self, bridge):
        self.controller = Controller(self.temp.name, self.profile, bridge=bridge, client_factory=Client)
        return self.controller

    def settle(self, controller):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            controller.tick()
            if not controller.pending:
                return
            time.sleep(0.01)
        self.fail('The background call did not finish.')

    def test_surprise_me_writes_and_saves_a_whole_person(self):
        controller = self.controller_with(Bridge(connected=False))
        controller.submit('create', {})
        self.settle(controller)
        self.assertFalse(controller.snapshot()['busy'])
        saved = self.profile.snapshot()
        self.assertEqual(saved['sheet']['identity']['name'], saved['name'])
        self.assertNotEqual(saved['name'], 'Veya')
        kind, seed = Client.calls[0]
        self.assertEqual(kind, 'create')
        self.assertEqual((saved['build']['class_name'], saved['build']['gender']), (seed['class_name'], seed['gender']))
        self.assertIn(saved['name'] + ' has been written', controller.snapshot()['last_action'])

    def test_chosen_class_gender_and_name_are_used(self):
        controller = self.controller_with(Bridge(connected=False))
        controller.submit('create', dict(gender='male', class_name='soldier', name='Joral', notes=''))
        self.settle(controller)
        saved = self.profile.snapshot()
        self.assertEqual((saved['name'], saved['build']['class_name'], saved['build']['gender']), ('Joral', 'soldier', 'male'))

    def test_a_chosen_temperament_is_theirs_from_the_start_and_is_never_asked_for(self):
        controller = self.controller_with(Bridge(connected=False))
        controller.submit('create', dict(temperament='brooding'))
        self.settle(controller)
        self.assertEqual(self.profile.snapshot()['nature'],
                         dict(temperament='brooding', moved='sometimes', holds='for_long', why=''))
        self.assertIn('Their temperament is the one you chose: brooding.', controller.snapshot()['last_action'])
        controller._set(mode='player2')
        controller._maybe_nature(time.monotonic() + 1000)                     # nothing is asked: it is already stated
        self.assertIsNone(controller.pending)
        self.assertIn('HOW YOU TAKE THINGS\nYou are brooding: you say little when something gets to you',
                      briefing(self.profile.snapshot()))

    def test_left_to_them_nothing_is_set_at_creation(self):
        controller = self.controller_with(Bridge(connected=False))
        controller.submit('create', dict(temperament='own'))
        self.settle(controller)
        self.assertIsNone(self.profile.snapshot()['nature'])
        self.assertNotIn('temperament', controller.snapshot()['last_action'])

    def test_a_character_already_in_the_game_keeps_its_body(self):
        self.profile.record_actual(dict(source='test'))
        controller = self.controller_with(Bridge(connected=False))
        controller.submit('create', dict(gender='male', class_name='soldier', name='Other'))
        self.settle(controller)
        _, seed = Client.calls[0]
        self.assertEqual((seed['name'], seed['class_name'], seed['gender']), ('Veya', 'scout', 'female'))
        self.assertIn('already exist in the game', controller.snapshot()['last_action'])

    def test_they_introduce_themselves_once_when_they_stand_beside_the_player(self):
        self.profile.set_sheet(sheet())
        bridge = Bridge()
        controller = self.controller_with(bridge)
        controller._set(mode='player2')
        controller.tick()
        self.settle(controller)
        self.assertEqual(Client.calls, [('decide', INTRODUCTION)])
        spoken = [c for c in bridge.guest.commands if c.startswith('coopsay ')]
        self.assertEqual(len(spoken), 1)
        self.assertIn('I am Dessa', spoken[0])
        self.assertTrue(self.profile.snapshot()['introduced'])
        controller.last_observe = 0
        controller.last_think = 0
        controller.tick()
        self.settle(controller)
        self.assertEqual(len(Client.calls), 1)

    def test_no_introduction_without_a_sheet_or_outside_player2_mode(self):
        bridge = Bridge()
        controller = self.controller_with(bridge)
        controller._set(mode='player2')
        controller.tick()
        self.assertEqual(Client.calls, [])
        self.profile.set_sheet(sheet())
        controller._set(mode='scripted')
        controller.last_observe = 0
        controller.tick()
        self.assertEqual(Client.calls, [])


if __name__ == '__main__':
    unittest.main()
