"""What goes into each Player2 call, traced (compiler.py, stage 1 of SPEC-912 for the companion)."""
import io
import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import compiler
from kotor_player2.player2 import Player2Client

GAME_ID = '12345678-1234-4234-8234-123456789abc'


class Sections(unittest.TestCase):
    def test_a_call_is_cut_at_the_headings_its_prompts_already_use(self):
        messages = [dict(role='system', content='HARD RULES\n- one\n- two\n\nWHO YOU ARE\nDessa.\n\nOBSERVED NOW (the game is the '
                                                  'only authority on the present)\n{"nearby": []}'),
                    dict(role='user', content='Hello there.\nWHAT YOUR PARTNER SAYS TO YOU NOW (the line to read):\nHi.')]
        got = compiler.sections(messages)
        self.assertEqual([name for name, _ in got], ['system: HARD RULES', 'system: WHO YOU ARE', 'system: OBSERVED NOW',
                                                     'user: opening', 'user: WHAT YOUR PARTNER SAYS TO YOU NOW'])
        self.assertEqual(sum(size for _, size in got), sum(len(m['content']) + 1 for m in messages))

    def test_ordinary_lines_and_json_are_not_headings(self):
        for line in ('- "nearby" lists what is around you.', '{"OK": true}', 'Host: WE GO NOW, said loudly enough to', 'A',
                     'I am fine.'):
            self.assertIsNone(compiler.heading(line), line)
        self.assertEqual(compiler.heading("WHAT YOU KNOW OF WHAT THEY JUST TOLD YOU"), "WHAT YOU KNOW OF WHAT THEY JUST TOLD YOU")
        self.assertEqual(compiler.heading('YOUR LAST ENTRY'), 'YOUR LAST ENTRY')


class Packets(unittest.TestCase):
    def test_sections_render_in_order_and_what_is_left_out_is_said_with_why(self):
        packet = compiler.Packet('companion_x')
        packet.add('rules', 'R\n').add('sheet', '').add('observed', 'O\n')
        self.assertEqual(packet.render(), 'R\nO\n')
        self.assertEqual(packet.trace(), dict(packet=[['rules', 2], ['observed', 2]], skipped=[['sheet', 'empty']], budget=None))

    def test_over_the_allowance_flavour_goes_before_memories_and_kept_sections_never_go(self):
        packet = compiler.Packet('companion_x', budget=25)
        packet.add('rules', 'r' * 10).add('memory', 'm' * 10, keep=False, rank=2).add('flavour', 'f' * 10, keep=False, rank=1)
        packet.add('observed', 'o' * 10)
        self.assertEqual(packet.render(), 'r' * 10 + 'o' * 10)
        self.assertEqual(packet.trace()['skipped'], [['flavour', 'over the allowance'], ['memory', 'over the allowance']])
        tight = compiler.Packet('companion_x', budget=5).add('rules', 'r' * 10).add('memory', 'm', keep=False)
        self.assertEqual(tight.render(), 'r' * 10)                      # kept sections stay even past the allowance

    def test_reply_packets_carry_their_allowance_and_leave_life_out_until_it_bears_on_the_turn(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_life import BONES, CHAPTER, who
        from kotor_player2.persona import INTRODUCTION
        covered = dict(BONES, chapters=dict(home=dict(CHAPTER, public='We ran a freight office.')),
                       told=dict(home=[dict(said='We ran a freight office.', cover=True)]))
        person = who(life=covered, bond=dict(trust=35, regard=50, moves=[]))
        client = Player2Client(GAME_ID, opener=object())
        small = client._decision_request(person, 'How are you holding up?', dict(_focus=[]))[0][0]['content']
        self.assertNotIn('YOUR LIFE, IN SHORT', small)
        self.assertIn('You have already given them the other version of:', small)   # cover-story honesty never drops out
        self.assertEqual(client.trace_extra['budget'], compiler.allowance('companion_decision'))
        self.assertIn(['life', 'not about their past'], client.trace_extra['skipped'])
        for turn in (
            client._decision_request(person, 'Where did you grow up?', dict(_focus=['life']))[0][0]['content'],
            client._decision_request(person, INTRODUCTION, dict(_focus=[]))[0][0]['content'],
            client._decision_request(person, 'Wait.', dict(_focus=[]),
                                     memory=dict(recent=[], recalled=['[freely] Home: Telos.']))[0][0]['content'],
            client._decision_request(person, 'I knew your brother.', dict(_focus=[]),
                                     memory=dict(recent=[], recalled=[],
                                                 reading=dict(claim=True, reading='They say they knew him.')))[0][0]['content'],
        ):
            self.assertIn('YOUR LIFE, IN SHORT', turn)
        client.read_and_answer.__func__  # sanity: read_and_answer uses its own allowance
        client._decision_request(person, 'Wait.', dict(_focus=[]), _call='companion_read_and_answer')
        self.assertEqual(client.trace_extra['budget'], compiler.allowance('companion_read_and_answer'))


class Traced(unittest.TestCase):
    def test_every_call_of_a_real_client_is_logged_by_section_with_no_words(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / 'local') as folder:
            client = Player2Client(GAME_ID, root=folder)
            self.assertEqual(client.trace_path, Path(folder) / 'local/player2' / compiler.TRACE_NAME)

            class Line:
                def open(line, request, timeout):
                    return io.BytesIO(json.dumps(dict(model='m', usage=dict(prompt_tokens=50, completion_tokens=5), choices=[
                        dict(message=dict(content='{"verdict": "yes"}'))])).encode())
            client.opener = Line()
            schema = dict(type='object', properties=dict(verdict=dict(type='string')))
            client.trace_extra = dict(note=1)
            client._structured([dict(role='system', content='WHO YOU ARE\nDessa, who keeps a secret.')], 'companion_test',
                               schema, 'r', lambda v: v, temperature=0, max_tokens=10, failed='No.')
            with self.assertRaises(Exception):
                client._structured([dict(role='user', content='x')], 'companion_test', schema, 'r',
                                   lambda v: (_ for _ in ()).throw(ValueError('bad')), temperature=0, max_tokens=10,
                                   failed='No.')
            rows = compiler.read(client.trace_path)
            self.assertEqual([(r['call'], r['ok']) for r in rows], [('companion_test', True), ('companion_test', False)])
            self.assertEqual((rows[0]['prompt_tokens'], rows[0]['model'], rows[0]['note']), (50, 'm', 1))
            self.assertNotIn('note', rows[1])                          # what one call carried is not the next one's
            self.assertIn(['system: ANSWER SHAPE', rows[0]['sections'][-1][1]], rows[0]['sections'])
            self.assertNotIn('secret', client.trace_path.read_text(encoding='utf-8'))

    def test_what_one_thread_adds_to_its_next_call_is_not_taken_by_another(self):
        # Seen 2026-11-23 in the trace: the belief verdict, on the same client beside the reply, took the reply's.
        import threading
        client = Player2Client(GAME_ID, opener=object())
        client.trace_extra = dict(rules_in=['nearby'])
        seen = []
        other = threading.Thread(target=lambda: seen.append(client.trace_extra))
        other.start()
        other.join()
        self.assertEqual((seen, client.trace_extra), ([None], dict(rules_in=['nearby'])))

    def test_a_test_client_logs_nothing(self):
        self.assertIsNone(Player2Client(GAME_ID, opener=object()).trace_path)
        self.assertIsNone(compiler.trace_path(None))

    def test_the_log_is_moved_aside_past_its_limit(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / 'local') as folder:
            path = Path(folder) / compiler.TRACE_NAME
            path.write_text('x' * (compiler.TRACE_LIMIT + 1), encoding='utf-8')
            compiler.write(path, dict(call='a'))
            self.assertTrue(path.with_suffix('.jsonl.old').exists())
            self.assertEqual(compiler.read(path), [dict(call='a')])


if __name__ == '__main__':
    unittest.main()
