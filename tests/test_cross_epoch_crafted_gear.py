"""Parity check between Python CHASSIS_FRAMES and C++ crossEpochCraftChassisResRef (#272)."""
from __future__ import annotations

from pathlib import Path
import re
import unittest

from kotor_player2.crafting.catalog import CHASSIS_FRAMES

ROOT = Path(__file__).resolve().parents[1]


class CrossEpochCraftedGearParityTests(unittest.TestCase):
    def test_every_differing_chassis_pair_matches_cpp_cross_epoch_table(self):
        cpp = (ROOT / 'engine' / 'src' / 'libs' / 'game' / 'coopprogress.cpp').read_text(encoding='utf-8')
        m = re.search(
            r'std::string crossEpochCraftChassisResRef\(std::string_view resref\)\s*\{(?P<body>.*?)\n\}',
            cpp,
            re.DOTALL,
        )
        self.assertIsNotNone(m, 'crossEpochCraftChassisResRef definition missing in coopprogress.cpp')
        pairs = {
            (k1.lower(), k2.lower())
            for k1, k2 in re.findall(r'\{"([a-z0-9_]+)"\s*,\s*"([a-z0-9_]+)"\}', m.group('body'), re.I)
        }
        expected = {
            (str(spec['k1_resref']).lower(), str(spec['k2_resref']).lower())
            for spec in CHASSIS_FRAMES.values()
            if str(spec['k1_resref']).lower() != str(spec['k2_resref']).lower()
        }
        self.assertEqual(pairs, expected)


if __name__ == '__main__':
    unittest.main()
