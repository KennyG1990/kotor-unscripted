"""What you tell them, and whether they believe it. With each reply they say whether they believed what they
were just told: yes, unsure, or no. "No" is for something that goes against what they saw or were told before,
and they say what. Code does the rest: a statement they did not believe costs trust by a fixed step, once, with
what it went against kept as the cause and written into their record so it can be brought up again.

The rules for lies: the first one caught costs 6 trust, the second 8, each one after that 10. Owning up
to a lie they had already caught gives back 3, once for each lie. Below trust 20 they start no conversations
(test_speak_first), keep what they tell only to the trusted to themselves, and may refuse favours that cost them."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID, Bridge, sheet, temp_dir  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import bond_lines  # noqa: E402
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client, decision_schema  # noqa: E402
from kotor_player2.profile import (BELIEF_WORDS, BOND_START, DOUBT_LENGTH, LIE_STEPS, LIES_KEPT, LOW_TRUST,  # noqa: E402
                                   NOT_BELIEVED_STEP, OWNED_UP_STEP, TRUST_STEP, ProfileStore, clean_inner)

LIE = 'I never fired on that deserter. He ran off and I let him go.'
AGAINST = 'I watched her shoot him where he knelt'


def said(**private):
    return dict(private, reply='Fine.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])


def who(**more):
    return dict(dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None,
                     build=dict(class_name='scout', gender='female', skill_priority=[])), **more)


def system(profile, answer=None, attempt='tell', claim=True, held=None):
    """The reply's request for a line their first reading took as `attempt`, a claim or not (attempt None: the
    line was not read first). A claim is first set against what they know (held: the verdict that call gives)."""
    asked_first = bool(attempt and claim)
    if held is None:   # the verdict a lie or a plain line would get
        held = ('goes_against', AGAINST) if (answer or {}).get('believed') == 'no' else ('cannot_tell', '')
    first = [reply(json.dumps(dict(between_you='no', in_the_record='not_asked', held=held[0], what=held[1])))] if asked_first else []
    line = Line(*first, reply(json.dumps(answer or said())))
    memory = attempt and dict(recent=[], recalled=[], unknown=[], places=[], reading=a_reading(
        reading='The partner says they never fired on the deserter.', attempt=attempt, claim=claim, needs_memory=True,
        places=[], search=['the deserter at the docks']))
    got = Player2Client(GAME_ID, opener=line).decide(profile, LIE, {}, memory=memory)
    return line.sent[-1]['payload']['messages'][0]['content'], got


class TheReaderSaysWhetherALineIsAClaim(unittest.TestCase):
    def test_it_is_asked_with_the_reading_and_kept_only_when_plainly_true(self):
        from kotor_player2.reader import READING_SCHEMA, check_reading, reading_fields
        self.assertIn('claim', READING_SCHEMA['required'])
        self.assertIn('claim: true when the line states or takes for granted, as plain fact', reading_fields('Dessa'))
        self.assertIn('still typed by the partner', reading_fields('Dessa'))
        self.assertIn('False for feelings, opinions, complaints and remarks about the present', reading_fields('Dessa'))
        self.assertIs(check_reading(a_reading(claim=True))['claim'], True)
        for value in (False, None, 'true', 1):
            self.assertIs(check_reading(a_reading(claim=value))['claim'], False, value)
        self.assertIs(check_reading(a_reading())['claim'], False)       # a model that leaves it out: not a claim


class WhetherTheyBelievedIt(unittest.TestCase):
    def test_a_line_read_as_a_claim_is_asked_about_before_the_reply_with_or_without_the_thought(self):
        for thoughts in (True, False):
            text, _ = system(who(thoughts=thoughts))
            shape = text.split('Answer with one JSON object')[1]
            self.assertIn('"believed": one of "yes", "unsure", "no"; "doubt": string', shape)
            self.assertLess(shape.index('"doubt"'), shape.index('"reply"'))
            # The verdict call has set it against what they know: the reply is given the short rule.
            self.assertIn('When WHAT YOU KNOW OF WHAT THEY JUST TOLD YOU is set down, it decides.', text)
            self.assertIn('never no', text)
            self.assertIn('Believing is not approving', text)
        from kotor_player2.persona import HOW_FAR_BELIEVED   # the long rule, for a reply with no verdict in hand
        self.assertIn('What you cannot check is unsure, never no.', HOW_FAR_BELIEVED)
        self.assertIn('Say no only when it goes against something you saw yourself or something they told you before', HOW_FAR_BELIEVED)
        self.assertIn('is what you saw and heard yourself', HOW_FAR_BELIEVED)
        self.assertTrue({'believed', 'doubt'} <= set(DECISION_SCHEMA['required']))
        self.assertTrue({'believed', 'doubt'} <= set(decision_schema(False, True)['required']))

    def test_a_question_an_order_a_remark_or_a_line_not_read_first_is_not(self):
        # It costs time on every reply it is asked on, and there is nothing in "this place stinks" to believe or not.
        for attempt in ('ask', 'direct', 'social', 'pressure', 'persuade', 'offer', 'unclear', None):
            text, _ = system(who(), attempt=attempt, claim=False)
            self.assertNotIn('"believed"', text, attempt)
            self.assertNotIn('"doubt"', text.split('Answer with one JSON object')[1], attempt)
        self.assertFalse({'believed', 'doubt'} & set(decision_schema(False)['properties']))
        self.assertFalse({'believed', 'doubt'} & set(decision_schema(True)['properties']))

    def test_a_line_read_as_telling_them_something_is_asked_whether_or_not_it_was_marked_a_claim(self):
        # Measured in a hidden game on the free model: "I have no family. Never had a sister, never had anyone." was
        # read as telling, and as "contradicting their earlier claim", and marked not a claim. They thought "they are
        # pulling a fast one" and were never asked whether they believed it, so the lie cost nothing.
        text, _ = system(who(), attempt='tell', claim=False)
        self.assertIn('"believed": whether you believe what they have just told you', text)
        self.assertIn('"believed": one of "yes", "unsure", "no"', text.split('Answer with one JSON object')[1])
        text, _ = system(who(), attempt='ask', claim=True)                       # and what was marked a claim still is
        self.assertIn('"believed": whether you believe', text)

    def test_a_statement_is_looked_up_even_when_it_does_not_point_at_the_past(self):
        temp = temp_dir()
        try:
            from kotor_player2.reader import plan_from_reading
            from kotor_player2.record import Record
            record = Record(Path(temp.name) / 'record.sqlite')
            record.append('said_player', '"My sister Liane is waiting for me on Dantooine."', how='told')
            telling = a_reading(reading='The partner says they have no family.', attempt='tell', claim=True, needs_memory=False,
                                places=[], people=[], search=[])
            plan = plan_from_reading(record, telling, 'I have no family. Never had a sister.', 0)
            self.assertFalse(plan.get('skip'))
            self.assertEqual(plan['queries'], ['The partner says they have no family.', 'I have no family. Never had a sister.'])
            remark = dict(telling, claim=False)                    # "ugh. this place stinks." tells them something too
            self.assertTrue(plan_from_reading(record, remark, 'ugh. this place stinks.', 0).get('skip'))
            self.assertTrue(plan_from_reading(record, a_reading(attempt='ask', needs_memory=False, places=[], search=[]),
                                              'Which way?', 0).get('skip'))
            record.close()
        finally:
            temp.cleanup()

    def test_it_comes_back_with_the_private_part(self):
        _, got = system(who(), said(landed='uneasy', trust='less', believed='no', doubt='  ' + AGAINST + '. '))
        self.assertEqual(got['inner'], dict(thought='', landed='uneasy', trust='less', believed='no', doubt=AGAINST + '.'))

    def test_what_it_went_against_is_kept_only_when_they_did_not_believe_it(self):
        self.assertEqual(clean_inner(dict(believed='yes', doubt='nothing')), dict(thought='', landed=None, believed='yes'))
        self.assertEqual(clean_inner(dict(believed='unsure', doubt='who knows')), dict(thought='', landed=None, believed='unsure'))
        self.assertEqual(clean_inner(dict(believed='no')), dict(thought='', landed=None, believed='no'))
        self.assertLessEqual(len(clean_inner(dict(believed='no', doubt='x' * 500))['doubt']), DOUBT_LENGTH)

    def test_a_bad_one_never_costs_the_reply_and_is_never_read_as_disbelief(self):
        for bad in ('never', ['no'], 7, None):
            _, got = system(who(), said(landed='unmoved', believed=bad, doubt='x'))
            self.assertEqual((got['inner'], got['reply']), (dict(thought='', landed='unmoved'), 'Fine.'))
        self.assertEqual(BELIEF_WORDS, ('yes', 'unsure', 'no'))


class Mind:
    """Stands in for Player2: the next reply's private part is set by the test."""
    inner = None

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None):
        return dict(said(), **(dict(inner=dict(Mind.inner)) if Mind.inner else {}))


class Here(Bridge):
    def observe(self):
        return dict(super().observe(), leader=dict(id=2, name='Kaela'))


class InPlay(unittest.TestCase):
    def setUp(self):
        Mind.inner = None
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        self.profile.set_sheet(sheet())
        __import__('test_character_sheet').past_first_hour(self.profile)
        self.profile.mark_introduced()
        self.controller = Controller(self.temp.name, self.profile, bridge=Here(), client_factory=Mind)
        self.controller._set(mode='player2')
        self.controller.tick()                      # they have looked round: they know who they travel with

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def say(self, line, **inner):
        Mind.inner = inner or None
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)
        return self.profile.snapshot()['bond']

    def noted(self):
        self.controller.memory_executor.submit(lambda: None).result(timeout=5)
        return [e['text'] for e in self.controller._memory().select(kinds=('noted',), newest_first=False)]

    def test_a_statement_they_did_not_believe_costs_trust_once_with_what_it_went_against(self):
        bond = self.say(LIE, thought='', landed='uneasy', trust='less', believed='no', doubt=AGAINST + '.')
        self.assertEqual(bond['trust'], BOND_START['trust'] + NOT_BELIEVED_STEP)          # not the step for "less" as well
        self.assertLess(NOT_BELIEVED_STEP, TRUST_STEP['less'])
        causes = [m['cause'] for m in bond['moves'] if m['what'] == 'trust']
        self.assertEqual(causes, ['They told you "' + LIE + '" and you did not believe it: ' + AGAINST + '.'])
        self.assertEqual(self.controller.snapshot()['error'], '')

    def test_it_goes_into_their_record_so_it_can_be_brought_up_again(self):
        self.say(LIE, thought='', landed='uneasy', trust='less', believed='no', doubt=AGAINST)
        self.assertIn('Dessa did not believe Kaela, who said: "' + LIE + '". It went against: ' + AGAINST + '.', self.noted())

    def test_without_saying_what_it_went_against_it_still_counts(self):
        bond = self.say(LIE, thought='', landed='uneasy', believed='no')
        self.assertEqual(bond['moves'][-1]['cause'], 'They told you "' + LIE + '" and you did not believe it.')
        self.assertIn('Dessa did not believe Kaela, who said: "' + LIE + '".', self.noted())

    def test_being_unsure_or_believing_it_costs_nothing_of_itself(self):
        self.assertEqual(self.say('I grew up on Alderaan.', thought='', landed='unmoved', trust='same', believed='unsure')['moves'], [])
        bond = self.say('I paid him forty credits.', thought='', landed='pleased', trust='more', believed='yes')
        self.assertEqual((bond['trust'], self.noted()), (BOND_START['trust'] + TRUST_STEP['more'], []))

    def test_what_the_world_does_is_never_a_lie_of_the_players(self):
        bond = self.say('[A voice on the comm claims the docks are clear.]', thought='', landed='uneasy', believed='no', doubt='x')
        self.assertEqual((bond['moves'], self.noted()), ([], []))

    def test_the_next_reply_is_told_they_were_not_believed_last_time(self):
        self.say(LIE, thought='', landed='uneasy', believed='no', doubt=AGAINST)
        seen, usual = [], Mind.decide
        Mind.decide = lambda self_, profile, message, context, memory=None: (seen.append(copy.deepcopy(profile['bond'])), said())[1]
        try:
            self.say('Which way?')
        finally:
            Mind.decide = usual
        self.assertIn('you did not believe it', seen[0]['moves'][-1]['cause'])

    def lie(self, words=LIE):
        return self.say(words, thought='', landed='uneasy', believed='no', doubt=AGAINST)

    def test_each_lie_they_catch_costs_more_than_the_last(self):
        self.assertEqual((LIE_STEPS, -NOT_BELIEVED_STEP), ((6, 8, 10), 6))
        self.profile.move_bond('trust', 10, 'They stood by you.')
        self.profile.move_bond('trust', 10, 'They stood by you again.')
        trust = [self.profile.snapshot()['bond']['trust']] + [self.lie('Lie number %d.' % n)['trust'] for n in (1, 2, 3, 4)]
        self.assertEqual([a - b for a, b in zip(trust, trust[1:])], [6, 8, 10, 10])
        bond = self.profile.snapshot()['bond']
        self.assertEqual(bond['caught'], [dict(line='Lie number %d.' % n, owned=False) for n in (1, 2, 3, 4)])
        self.assertLess(bond['trust'], LOW_TRUST)

    def test_owning_up_to_a_lie_they_had_caught_gives_some_of_it_back_once(self):
        caught = self.lie()['trust']
        bond = self.say('About the deserter. I lied to you. I shot him.', thought='', landed='unmoved', trust='same',
                        believed='yes', owns_up=True)
        self.assertEqual((bond['trust'], OWNED_UP_STEP), (caught + 3, 3))
        self.assertEqual(bond['moves'][-1]['cause'], 'They owned up to having lied when they said "' + LIE + '".')
        self.assertEqual(bond['caught'], [dict(line=LIE, owned=True)])
        again = self.say('I did lie, you know.', thought='', landed='unmoved', trust='same', believed='yes', owns_up=True)
        self.assertEqual((again['trust'], len(again['moves'])), (bond['trust'], len(bond['moves'])))   # once for each lie

    def test_owning_up_is_not_charged_for_as_well(self):
        # Measured live: both people credited the owning up and said they trusted the player less for it, in one breath.
        caught = self.lie()['trust']
        bond = self.say('I lied to you about the deserter.', thought='', landed='unmoved', trust='less', believed='yes', owns_up=True)
        self.assertEqual(bond['trust'], caught + OWNED_UP_STEP)
        caught = self.lie('And I was never on Taris.')['trust']
        bond = self.say('That was a lie as well.', thought='', landed='pleased', trust='more', believed='yes', owns_up=True)
        self.assertEqual(bond['trust'], caught + TRUST_STEP['more'] + OWNED_UP_STEP)    # trusting them more for it still counts
        bond = self.say('I do not like you.', thought='', landed='unmoved', trust='less', believed='yes', owns_up=True)
        self.assertEqual(bond['trust'], caught + TRUST_STEP['more'] + OWNED_UP_STEP + TRUST_STEP['less'])   # nothing left to own up to

    def test_an_admission_they_mark_not_believed_is_still_an_admission_and_not_another_lie(self):
        # Measured live: "I lied to you about that deserter" came back believed no, owns_up true, and cost 10 as a third lie.
        caught = self.lie()['trust']
        bond = self.say('I lied to you about that deserter.', thought='', landed='uneasy', trust='less', believed='no', owns_up=True)
        self.assertEqual((bond['trust'], bond['caught']), (caught + OWNED_UP_STEP, [dict(line=LIE, owned=True)]))
        again = self.say('No, wait. He ran. I lied about lying.', thought='', landed='uneasy', believed='no', owns_up=True)
        self.assertEqual(again['trust'], bond['trust'] - LIE_STEPS[1])                  # with nothing left to own up to, it is a lie
        self.assertEqual(len(again['caught']), 2)

    def test_owning_up_to_the_latest_lie_leaves_the_earlier_one_still_owed(self):
        self.lie('I never met him.')
        self.lie('I was never on Taris.')
        bond = self.say('I lied.', thought='', landed='unmoved', believed='yes', owns_up=True)
        self.assertEqual([c['owned'] for c in bond['caught']], [False, True])
        self.assertEqual(bond['moves'][-1]['cause'], 'They owned up to one of the lies you had caught them in.')   # which, they did not say
        self.assertEqual(self.say('And the other time.', thought='', landed='unmoved', believed='yes', owns_up=True)['caught'][0]['owned'], True)
        third = self.lie('A third.')['moves'][-1]
        self.assertEqual(third['was'] - third['now'], 10)                               # owning up does not wipe the count

    def test_admitting_to_a_lie_they_never_caught_gives_nothing_back(self):
        bond = self.say('I lied to you once, long ago.', thought='', landed='unmoved', trust='same', believed='yes', owns_up=True)
        self.assertEqual((bond['trust'], bond['moves'], bond['caught']), (BOND_START['trust'], [], []))

    def test_it_is_asked_only_with_whether_they_believed_it_and_only_true_is_kept(self):
        self.assertEqual(list(DECISION_SCHEMA['properties'])[4:7], ['believed', 'doubt', 'owns_up'])
        self.assertNotIn('owns_up', decision_schema(True)['properties'])
        self.assertIn('"owns_up": true only when they are now admitting', system(who())[0])
        self.assertNotIn('owns_up', system(who(), attempt='ask', claim=False)[0])
        self.assertIs(clean_inner(dict(landed='unmoved', believed='yes', owns_up=True))['owns_up'], True)
        for other in (False, None, 'true', 1):
            self.assertNotIn('owns_up', clean_inner(dict(landed='unmoved', believed='yes', owns_up=other)))
        _, got = system(who(), said(thought='', landed='unmoved', depth=1, trust='same', believed='yes', doubt='', owns_up=True))
        self.assertEqual((got['inner'].get('owns_up'), 'owns_up' in got), (True, False))

    def test_only_the_last_dozen_lies_are_kept_and_an_older_profile_has_none(self):
        for n in range(LIES_KEPT + 3):
            self.profile.lie_caught('Lie %d.' % n)
        self.assertEqual(len(self.profile.snapshot()['bond']['caught']), LIES_KEPT)
        data = json.loads(self.profile.path.read_text(encoding='utf-8'))
        del data['bond']['caught']
        self.profile.path.write_text(json.dumps(data), encoding='utf-8')
        self.assertEqual(ProfileStore(self.profile.path).snapshot()['bond']['caught'], [])

    def test_someone_who_does_not_trust_the_player_is_told_they_may_refuse(self):
        low = bond_lines(dict(bond=dict(BOND_START, trust=LOW_TRUST - 1, moves=[], caught=[])))
        self.assertIn('You do them no favours that cost you: asked for one, you may refuse.', low)
        self.assertNotIn('you may refuse', bond_lines(dict(bond=dict(BOND_START, moves=[], caught=[]))))


class HeldAgainstWhatTheyKnow(unittest.TestCase):
    """A claim is set against what they know for certain in a call of its own before the reply (seen on gpt-oss-120b,
    2026-11-22: every one of three false claims was read as a claim and still marked believed)."""

    def test_the_verdict_goes_to_the_reply_and_the_belief_word_is_held_to_it(self):
        text, got = system(who(thoughts=True), answer=said(believed='yes', doubt=''), held=('goes_against', 'no credits passed'))
        self.assertIn('WHAT YOU KNOW OF WHAT THEY JUST TOLD YOU', text)
        self.assertIn('no credits passed', text)
        self.assertEqual((got['inner']['believed'], got['inner']['doubt']), ('no', 'no credits passed'))

    def test_borne_out_is_never_disbelieved_and_cannot_tell_leaves_it_to_them(self):
        _, got = system(who(thoughts=True), answer=said(believed='no', doubt='x'), held=('borne_out', ''))
        self.assertEqual(got['inner']['believed'], 'yes')
        for verdict in ('cannot_tell', 'nothing_told'):   # can tell nothing: the reply's own no stands (a lie they saw)
            _, got = system(who(thoughts=True), answer=said(believed='no', doubt='I saw her shoot'), held=(verdict, ''))
            self.assertEqual(got['inner']['believed'], 'no')
        text, got = system(who(thoughts=True), answer=said(believed='unsure', doubt=''), held=('cannot_tell', ''))
        self.assertNotIn('\nWHAT YOU KNOW OF WHAT THEY JUST TOLD YOU\n', text)   # no section; the rule only names it
        self.assertEqual(got['inner']['believed'], 'unsure')

    def test_it_is_asked_with_what_passed_and_what_was_said_and_only_for_a_claim(self):
        profile = who(thoughts=True, history=[dict(role='user', content='Here, take this.'),
                                              dict(role='assistant', content='Thanks.')],
                      passed=[dict(way='to_them', how='handed', what='a Blaster Pistol', credits=0)])
        line = Line(reply(json.dumps(dict(between_you='yes', in_the_record='no', held='cannot_tell', what=''))),
                    reply(json.dumps(said(believed='yes'))))
        memory = dict(recent=[], recalled=['You saw them hand you a pistol.'], unknown=[], places=[],
                      reading=a_reading(claim=True, attempt='social'))
        Player2Client(GAME_ID, opener=line).decide(profile, '(They hand you 500 credits.)', dict(leader=dict(id=2, name='Kaela')),
                                                   memory=memory)
        asked = line.sent[0]['payload']['messages']
        self.assertIn('narrator', asked[0]['content'])
        self.assertIn('"I" and "me" are your partner, Kaela,', asked[0]['content'])
        for words in ('WHAT THEY JUST SAID\n(They hand you 500 credits.)', 'a Blaster Pistol', 'You saw them hand you a pistol.',
                      'Kaela: Here, take this.', 'You: Thanks.'):
            self.assertIn(words, asked[1]['content'])
        # What just happened goes to the verdict as it goes to the reply: the short belief rule leaves it to the verdict.
        line = Line(reply(json.dumps(dict(between_you='no', in_the_record='not_asked', held='goes_against', what='you saw it'))),
                    reply(json.dumps(said(believed='yes'))))
        Player2Client(GAME_ID, opener=line).decide(profile, 'I never shot him.', {}, memory=dict(
            memory, recent=['(saw) Kaela shot the wounded Sith deserter.'], recalled=[]))
        self.assertIn('WHAT JUST HAPPENED (oldest first; what you saw outweighs what you concluded)\n- (saw) Kaela shot the '
                      'wounded Sith deserter.', line.sent[0]['payload']['messages'][1]['content'])
        self.assertIn('set the line against what just happened', line.sent[0]['payload']['messages'][0]['content'])
        for reading in (a_reading(claim=False), a_reading(claim=True, in_play=True)):
            line = Line(reply(json.dumps(said())))
            Player2Client(GAME_ID, opener=line).decide(profile, 'Hello.', {}, memory=dict(memory, reading=reading))
            self.assertEqual(len(line.sent), 1)

    def test_a_claim_the_reading_missed_is_caught_by_the_verdict_begun_beside_it(self):
        from concurrent.futures import Future
        def done(value=None, error=None):
            f = Future()
            f.set_exception(error) if error else f.set_result(value)
            return f
        missed = Controller._missed_claim
        plain = a_reading(claim=False, attempt='social')
        self.assertTrue(missed(None, plain, done(('goes_against', 'no credits passed'))))
        for verdict in (('cannot_tell', ''), ('borne_out', ''), ('nothing_told', ''), None):
            self.assertFalse(missed(None, plain, done(verdict)), verdict)
        self.assertFalse(missed(None, plain, done(error=RuntimeError('down'))))
        self.assertFalse(missed(None, plain, None))
        self.assertFalse(missed(None, None, done(('goes_against', 'x'))))
        # Already a claim, or said in play: the verdict begun beside it is not what decides.
        for reading in (a_reading(claim=True), a_reading(claim=False, in_play=True)):
            self.assertFalse(missed(None, reading, done(('goes_against', 'x'))))

    def test_a_passing_between_them_goes_by_the_record_and_anything_else_by_memory(self):
        # Seen 2026-11-22 on gpt-oss-120b: a payment to a trader, with nothing between the two of them on record, was
        # called a lie by a single judgement; asked as three questions, code puts it together.
        from kotor_player2.player2 import held_verdict
        self.assertEqual(held_verdict(dict(between_you='yes', in_the_record='no', held='cannot_tell')),
                         ('goes_against', 'nothing like it has passed between you', True))
        self.assertEqual(held_verdict(dict(between_you='yes', in_the_record='yes', held='goes_against', what='x')),
                         ('borne_out', '', True))
        self.assertEqual(held_verdict(dict(between_you='no', in_the_record='not_asked', held='cannot_tell', what='x')),
                         ('cannot_tell', '', False))
        self.assertEqual(held_verdict(dict(between_you='no', in_the_record='no', held='goes_against', what='I saw her shoot')),
                         ('goes_against', 'I saw her shoot', False))

    def test_a_verdict_the_record_settled_is_given_to_the_reply_and_no_other_is(self):
        from concurrent.futures import Future
        def done(value):
            f = Future()
            f.set_result(value)
            return f
        settled = Controller._held_settled
        claim = a_reading(claim=True)
        recalled = ['You saw her shoot the deserter.']
        self.assertEqual(settled(None, claim, done(('goes_against', 'nothing like it', True)), recalled),
                         ('goes_against', 'nothing like it', True))
        self.assertIsNone(settled(None, claim, done(('goes_against', 'I saw her', False)), recalled))   # memory still to be asked
        self.assertIsNone(settled(None, a_reading(claim=False), done(('borne_out', '', True)), recalled))
        self.assertIsNone(settled(None, claim, Future(), recalled))                                    # not back yet: not waited for
        self.assertIsNone(settled(None, claim, None, recalled))

    def test_with_nothing_recalled_the_verdict_begun_beside_the_reading_stands(self):
        # Asked with the very same things, so the reply does not ask a second time (2026-11-22: claim lines slow).
        from concurrent.futures import Future
        import threading
        settled = Controller._held_settled
        claim = a_reading(claim=True)
        for verdict in (('cannot_tell', '', False), ('goes_against', 'I saw her', False), ('borne_out', '', False)):
            got = Future()
            got.set_result(verdict)
            self.assertEqual(settled(None, claim, got, []), verdict)
        late = Future()
        threading.Timer(0.05, late.set_result, [('borne_out', '', False)]).start()
        self.assertEqual(settled(None, claim, late, []), ('borne_out', '', False))                # waited for: it was begun first
        failed = Future()
        failed.set_exception(RuntimeError('down'))
        self.assertIsNone(settled(None, claim, failed, []))                                       # the reply asks again
        empty = Future()
        empty.set_result(None)
        self.assertIsNone(settled(None, claim, empty, []))

    def test_with_a_verdict_in_hand_the_reply_gets_the_short_belief_rule(self):
        # Measured on gpt-oss-120b, 2026-11-22: the long rule cost each reply to a claim about 3.4 s.
        from kotor_player2.persona import HOW_FAR_BELIEVED, HOW_FAR_BELIEVED_WEIGHED
        for verdict in (('cannot_tell', ''), ('goes_against', 'no credits passed'), ('borne_out', '')):
            text, _ = system(who(thoughts=True), answer=said(believed='yes', doubt=''), held=verdict)
            self.assertIn(HOW_FAR_BELIEVED_WEIGHED, text)
            self.assertNotIn(HOW_FAR_BELIEVED, text)
        self.assertLess(len(HOW_FAR_BELIEVED_WEIGHED), len(HOW_FAR_BELIEVED) * 0.75)
        # The verdict failed: the reply weighs it all itself, as before.
        line = Line(reply('not json at all'), reply('still not'), reply('nope'), reply(json.dumps(said(believed='yes'))))
        memory = dict(recent=[], recalled=[], unknown=[], places=[], reading=a_reading(claim=True, attempt='tell'))
        Player2Client(GAME_ID, opener=line).decide(who(thoughts=True), LIE, {}, memory=memory)
        self.assertIn(HOW_FAR_BELIEVED, line.sent[-1]['payload']['messages'][0]['content'])

    def test_a_failed_verdict_never_costs_the_reply(self):
        line = Line(reply('not json at all'), reply('still not'), reply('nope'), reply(json.dumps(said(believed='yes'))))
        memory = dict(recent=[], recalled=[], unknown=[], places=[], reading=a_reading(claim=True, attempt='tell'))
        got = Player2Client(GAME_ID, opener=line).decide(who(thoughts=True), LIE, {}, memory=memory)
        self.assertEqual(got['reply'], 'Fine.')
        self.assertNotIn('WHAT YOU KNOW OF WHAT THEY JUST TOLD YOU', line.sent[-1]['payload']['messages'][0]['content'])


if __name__ == '__main__':
    unittest.main()
