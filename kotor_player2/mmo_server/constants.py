"""Server constants: name patterns, starter kits and feats, class ids, districts, player caps."""
from __future__ import annotations

import re


MODEL_SLUG_RE = re.compile(r'^[A-Za-z0-9_.:-]+/[A-Za-z0-9_.:-]+$')
_SANDBOX_OP_NAME_RE = re.compile(r'^[A-Za-z0-9_]+$')

# Compatibility value for providers that do not require Player2 registration.
DEFAULT_PROJECT_GAME_ID = '00000000-0000-0000-0000-000000000000'

STARTER_KITS = {
    'soldier': (
        'g_a_class6001', 'g_w_rptnblstr01', 'g_w_vbroswrd04',
        'g_w_fraggren01', 'g_w_iongren01', 'g_i_medeqpmnt01', 'g_i_frarmbnds05',
    ),
    'scout': (
        'g_a_class5001', 'g_w_dsrptrfl001', 'g_w_sonicrfl01',
        'g_w_stungren01', 'g_w_sonicgren01', 'g_i_medeqpmnt01', 'g_i_frarmbnds01',
    ),
    'scoundrel': (
        'g_a_class4001', 'g_w_dsrptpstl001', 'g_w_sonicpstl01',
        'g_w_iongren01', 'g_w_cryobgren001', 'g_i_medeqpmnt01', 'g_i_frarmbnds01',
    ),
}

K2_STARTER_KITS = {
    'soldier': ('a_light_01', 'w_melee_01', 'w_blaste_01', 'g_w_fraggren01', 'g_w_iongren01', 'g_i_medeqpmnt01'),
    'scout': ('a_light_01', 'w_blaste_01', 'w_melee_01', 'g_w_stungren01', 'g_w_sonicgren01', 'g_i_medeqpmnt01'),
    'scoundrel': ('g_a_clothes01', 'w_blaste_01', 'g_w_iongren01', 'g_i_medeqpmnt01'),
}

NONFORCE_STARTER_FEATS = {
    'soldier': (30, 29, 28, 84),     # RapidShot, PowerBlast, PowerAttack, Toughness
    'scout': (30, 31, 11, 84),       # RapidShot, SniperShot, Flurry, Toughness
    'scoundrel': (30, 31, 8, 84),    # RapidShot, SniperShot, CriticalStrike, Toughness
}

CLASS_ID_TO_KEY = {
    0: 'soldier',
    1: 'scout',
    2: 'scoundrel',
    3: 'guardian',
    4: 'consular',
    5: 'sentinel',
    9: 'tech_specialist',
    10: 'bounty_hunter',
    11: 'weapon_master',
    12: 'jedi_master',
    13: 'watchman',
    14: 'sith_marauder',
    15: 'sith_lord',
    16: 'sith_assassin',
    17: 'commando',
}

DISTRICT_ORDER = ('hub_plaza', 'frontier_camp', 'outpost_ridge')

MAX_PLAYERS_PER_ZONE = 32
DEFAULT_PLAYERS_PER_ZONE = 16
MAX_GALAXY_PLAYERS = 128
DEFAULT_GALAXY_PLAYERS = 64
