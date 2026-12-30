"""The guided OpenRouter setup a player runs from "Set up OpenRouter.cmd" (2026-11-22: OpenRouter ships from the
start, explained, with the player guided through setting it up)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2 import backend  # noqa: E402
from kotor_player2 import openrouter_setup as guide  # noqa: E402
from kotor_player2.locker import Locker  # noqa: E402
from kotor_player2.player2 import Player2Error  # noqa: E402

KEY = 'sk-or-v1-test-key-abcd1234'


class Session:
    """A player at the keyboard: answers given in order; what was said and opened is kept."""

    def __init__(self, answers, keys=(KEY,), accepted=True):
        self.answers, self.keys, self.accepted = list(answers), list(keys), accepted
        self.said, self.opened, self.checked = [], [], 0

    def ask(self, prompt):
        return self.answers.pop(0)

    def say(self, text=''):
        self.said.append(str(text))

    def read_key(self, prompt):
        return self.keys.pop(0)

    def open_page(self, url):
        self.opened.append(url)

    def check(self, root):
        self.checked += 1
        if self.accepted is not True and not self.accepted.pop(0):
            raise Player2Error('OpenRouter HTTP 401. OpenRouter refused the key.')
        return 'OpenRouter reachable, key accepted.'

    def run(self, root):
        return guide.run(root, ask=self.ask, say=self.say, read_key=self.read_key, open_page=self.open_page,
                         check=self.check)

    def text(self):
        return '\n'.join(self.said)


def choice(root):
    return json.loads((Path(root) / backend.OPENROUTER_FILE).read_text(encoding='utf-8'))


@unittest.skipUnless(sys.platform == 'win32', 'the key locker uses Windows Data Protection')
class FirstTime(unittest.TestCase):
    def test_from_nothing_to_openrouter_with_the_recommended_model(self):
        with tempfile.TemporaryDirectory() as root:
            s = Session(['1', '', ''])                # set up; open the key page; Enter for the first model
            self.assertEqual(s.run(root), 0)
            self.assertEqual(s.opened, [guide.KEYS_PAGE])
            self.assertEqual(choice(root), dict(use=True, model='anthropic/claude-haiku-5.5'))
            self.assertEqual(Locker(root).held()['openrouter']['ends'], KEY[-4:])
            self.assertEqual(backend.provider(root), 'openrouter')
            self.assertNotIn(KEY, s.text())                       # never shown
            self.assertNotIn(KEY, (Path(root) / backend.OPENROUTER_FILE).read_text(encoding='utf-8'))
            for words in ('pay OpenRouter', 'Step 1 of 3', 'Step 2 of 3', 'Step 3 of 3', 'Key accepted', 'Play KotOR'):
                self.assertIn(words, s.text())

    def test_a_refused_key_is_asked_for_again_and_three_refusals_change_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            s = Session(['1', 's', '2'], keys=['bad-key-000000', KEY], accepted=[False, True])
            self.assertEqual(s.run(root), 0)
            self.assertEqual(s.opened, [])                         # skipped
            self.assertIn('did not accept it', s.text())
            self.assertEqual(choice(root)['model'], 'openai/gpt-6-luna')
        with tempfile.TemporaryDirectory() as root:
            s = Session(['1', 's'], keys=['bad-key-000001'] * 3, accepted=[False] * 3)
            self.assertEqual(s.run(root), 1)
            self.assertFalse((Path(root) / backend.OPENROUTER_FILE).exists())
            self.assertEqual(backend.provider(root), 'player2')

    def test_a_model_of_their_own(self):
        with tempfile.TemporaryDirectory() as root:
            s = Session(['1', 's', '5', 'not a model', 'mistralai/mistral-small-3.2'])
            s.answers.insert(4, '5')                               # asked again after the bad name
            self.assertEqual(s.run(root), 0)
            self.assertIn('not a model name', s.text())
            self.assertEqual(choice(root)['model'], 'mistralai/mistral-small-3.2')


@unittest.skipUnless(sys.platform == 'win32', 'the key locker uses Windows Data Protection')
class RunAgain(unittest.TestCase):
    def ready(self, root):
        Session(['1', 's', '']).run(root)

    def test_back_to_player2_keeps_the_key(self):
        with tempfile.TemporaryDirectory() as root:
            self.ready(root)
            s = Session(['3'])
            self.assertEqual(s.run(root), 0)
            self.assertIn('OpenRouter, model anthropic/claude-haiku-5.5', s.text())
            self.assertEqual(backend.provider(root), 'player2')
            self.assertTrue(Locker(root).has('openrouter'))
            s = Session(['3'])                                     # and back to OpenRouter, same model
            s.run(root)
            self.assertEqual(choice(root), dict(use=True, model='anthropic/claude-haiku-5.5'))

    def test_another_model_and_quitting(self):
        with tempfile.TemporaryDirectory() as root:
            self.ready(root)
            Session(['2', '3']).run(root)
            self.assertEqual(choice(root)['model'], 'google/gemini-2.5-flash')
            s = Session(['q'])
            s.run(root)
            self.assertIn('Nothing was changed', s.text())

    def test_a_key_once_kept_in_plain_text_is_taken_out(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / backend.OPENROUTER_FILE
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(use=False, key='sk-or-old-plain-key')), encoding='utf-8')
            Session(['1', 's', '']).run(root)
            self.assertNotIn('key', choice(root))


class Models(unittest.TestCase):
    def test_the_listed_models_are_names_openrouter_takes(self):
        for name, why, price in guide.MODELS:
            self.assertTrue(backend.MODEL_NAME.fullmatch(name))
        self.assertIn('recommended', guide.MODELS[0][1])


if __name__ == '__main__':
    unittest.main()
