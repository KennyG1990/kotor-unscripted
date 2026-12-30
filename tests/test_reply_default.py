"""How a reply is made unless the player chooses otherwise: one call that reads the line and answers it when it
can (decided 2026-11-12, after it was measured). A profile saved while "read first, then answer"
was the default is moved to the new default once; a choice the player makes after that is theirs and is kept."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import sheet, temp_dir  # noqa: E402

from kotor_player2.profile import ANSWERS_DEFAULT, ProfileStore  # noqa: E402


class TheUsualWayAReplyIsMade(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.path = Path(self.temp.name) / 'profile.json'

    def tearDown(self):
        self.temp.cleanup()

    def saved_before(self, **changes):
        """A profile file as it was written before the default changed."""
        store = ProfileStore(self.path)
        store.set_sheet(sheet())
        old = json.loads(self.path.read_text(encoding='utf-8'))
        del old['answers_moved']
        old.update(changes)
        for key in [k for k, v in old.items() if v is None and k in changes]:
            del old[key]
        self.path.write_text(json.dumps(old), encoding='utf-8')

    def test_a_new_profile_reads_and_answers_in_one_call(self):
        self.assertEqual(ANSWERS_DEFAULT, 'together')
        self.assertEqual(ProfileStore(self.path).snapshot()['answers'], 'together')

    def test_a_profile_saved_under_the_old_default_is_moved_to_the_new_one(self):
        self.saved_before(answers='careful')
        self.assertEqual(ProfileStore(self.path).snapshot()['answers'], 'together')

    def test_a_profile_from_before_the_setting_existed_gets_the_new_default(self):
        self.saved_before(answers=None)
        self.assertEqual(ProfileStore(self.path).snapshot()['answers'], 'together')

    def test_a_setting_the_player_had_already_changed_is_left_alone(self):
        self.saved_before(answers='quick')
        self.assertEqual(ProfileStore(self.path).snapshot()['answers'], 'quick')

    def test_choosing_the_old_way_afterwards_is_kept(self):
        self.saved_before(answers='careful')
        store = ProfileStore(self.path)
        store.configure({'answers': 'careful'})
        self.assertEqual(ProfileStore(self.path).snapshot()['answers'], 'careful')
        self.assertEqual(ProfileStore(self.path).snapshot()['answers'], 'careful')      # and stays kept


if __name__ == '__main__':
    unittest.main()
