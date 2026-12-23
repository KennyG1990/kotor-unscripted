"""Parity check between Python crafting catalogs (CHASSIS_FRAMES, IMPLANT_TIER_BASES, COSMETIC_VARIANTS) and C++ crossEpochCraftChassisResRef (#272)."""
from __future__ import annotations

from pathlib import Path
import re
import unittest

from kotor_player2.crafting.catalog import CHASSIS_FRAMES, COSMETIC_VARIANTS, IMPLANT_TIER_BASES

ROOT = Path(__file__).resolve().parents[1]


def _parse_cpp_cross_epoch_mappings() -> tuple[set[tuple[str, str]], dict[str, str]]:
    cpp = (ROOT / 'engine' / 'src' / 'libs' / 'game' / 'coopprogress.cpp').read_text(encoding='utf-8')
    m = re.search(
        r'std::string crossEpochCraftChassisResRef\(std::string_view resref\)\s*\{(?P<body>.*?)\n\}',
        cpp,
        re.DOTALL,
    )
    assert m is not None, 'crossEpochCraftChassisResRef definition missing in coopprogress.cpp'
    body = m.group('body')
    m_pairs = re.search(r'kPairs\[\]\s*\{(?P<pairs>.*?)\};', body, re.DOTALL)
    assert m_pairs is not None, 'kPairs missing in crossEpochCraftChassisResRef'
    pairs = {
        (k1.lower(), k2.lower())
        for k1, k2 in re.findall(r'\{"([a-z0-9_]+)"\s*,\s*"([a-z0-9_]+)"\}', m_pairs.group('pairs'), re.I)
    }
    lookup: dict[str, str] = {}
    for k1, k2 in pairs:
        lookup[k1] = k2
        lookup[k2] = k1
    m_oneway = re.search(r'kOneWay\[\]\s*\{(?P<oneway>.*?)\};', body, re.DOTALL)
    if m_oneway is not None:
        for src, dst in re.findall(r'\{"([a-z0-9_]+)"\s*,\s*"([a-z0-9_]+)"\}', m_oneway.group('oneway'), re.I):
            lookup[src.lower()] = dst.lower()
    return pairs, lookup


class CrossEpochCraftedGearParityTests(unittest.TestCase):
    def test_every_differing_chassis_pair_and_cosmetic_implant_variant_maps_across_epochs(self):
        pairs, lookup = _parse_cpp_cross_epoch_mappings()
        bidirectional_expected = {
            (str(spec['k1_resref']).lower(), str(spec['k2_resref']).lower())
            for spec in list(CHASSIS_FRAMES.values()) + list(IMPLANT_TIER_BASES.values())
            if str(spec['k1_resref']).lower() != str(spec['k2_resref']).lower()
        }
        self.assertTrue(bidirectional_expected <= pairs, bidirectional_expected - pairs)

        # Every differing resref in CHASSIS_FRAMES, IMPLANT_TIER_BASES, and COSMETIC_VARIANTS must resolve both ways
        # to a valid crafted resref of the opposite epoch.
        all_specs = list(CHASSIS_FRAMES.values()) + list(IMPLANT_TIER_BASES.values())
        for variants in COSMETIC_VARIANTS.values():
            all_specs.extend(variants.values())
        valid_k1 = {str(spec['k1_resref']).lower() for spec in all_specs}
        valid_k2 = {str(spec['k2_resref']).lower() for spec in all_specs}
        for spec in all_specs:
            k1 = str(spec['k1_resref']).lower()
            k2 = str(spec['k2_resref']).lower()
            if k1 == k2:
                continue
            self.assertIn(k1, lookup, f'Missing K1->K2 mapping for {k1}')
            self.assertIn(lookup[k1], valid_k2, f'{k1} mapped to unexpected {lookup[k1]}')
            self.assertIn(k2, lookup, f'Missing K2->K1 mapping for {k2}')
            self.assertIn(lookup[k2], valid_k1, f'{k2} mapped to unexpected {lookup[k2]}')


if __name__ == '__main__':
    unittest.main()
