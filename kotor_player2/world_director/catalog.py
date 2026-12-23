"""World director data: combat bark lines, loot tables and placement constants."""
from __future__ import annotations


RAID_ONLY_UNIQUES = (
    'g_a_mstrrobe01',
    'g_a_mstrrobe02',
    'g_a_mstrrobe03',
    'g_a_kghtrobe03',
    'g_a_class8005',
    'g_w_dblsbr001',
    'g_w_lghtsbr05',
    'g_w_lghtsbr06',
    'g_w_sbrcrstl14',
    'g_w_sbrcrstl15',
    'g_w_sbrcrstl18',
    'g_w_sbrcrstl19',
)

BANNED_STATIC_PREFIXES = ('g_a_mstrrobe', 'g_w_sbrcrstl14', 'g_w_sbrcrstl15', 'g_w_sbrcrstl18', 'g_w_sbrcrstl19')

CHEST_LOOT_TABLE = (
    ('g_i_medeqpmnt01', 'Medpac'),
    ('g_i_medeqpmnt02', 'Advanced Medpac'),
    ('g_i_adrnaline001', 'Adrenal Alacrity'),
    ('g_i_adrnaline002', 'Adrenal Strength'),
    ('g_i_adrnaline003', 'Adrenal Stamina'),
    ('g_i_frarmbnds01', 'Energy Shield'),
    ('g_w_fraggren01', 'Frag Grenade'),
    ('g_w_iongren01', 'Ion Grenade'),
    ('g_w_stungren01', 'Stun Grenade'),
    ('g_w_blstrpstl001', 'Blaster Pistol'),
    ('g_w_blstrcrbn001', 'Blaster Carbine'),
    ('g_w_vbroshort01', 'Vibroblade'),
    ('g_a_class4001', 'Combat Suit'),
)

K2_CHEST_LOOT_TABLE = (
    ('g_i_medeqpmnt01', 'Medpac'),
    ('g_i_medeqpmnt02', 'Advanced Medpac'),
    ('g_w_fraggren01', 'Frag Grenade'),
    ('g_w_iongren01', 'Ion Grenade'),
    ('g_w_stungren01', 'Stun Grenade'),
    ('w_blaste_01', 'Blaster Pistol'),
    ('w_blaste_05', 'Heavy Blaster'),
    ('w_melee_01', 'Short Sword'),
    ('a_light_01', 'Light Combat Suit'),
    ('a_robe_05', 'Jedi Robe'),
)

WORLD_BOSS_UNIQUE_LOOT = (
    ('g_a_mstrrobe01', 'Jedi Master Robes'),
    ('g_w_dblsbr001', 'Double-Bladed Lightsaber'),
    ('g_w_sbrcrstl14', 'Solari Color Crystal'),
    ('g_w_sbrcrstl18', 'Mantle of the Force'),
    ('g_w_sbrcrstl19', 'Heart of the Guardian'),
    ('g_a_class8005', "Calrissian's Utility Belt Armor"),
)

WARD_BREAKING_ORDNANCE_SPELLS = {
    78: 'Shield Disruptor',
    79: 'Advanced Shield Disruptor',
    88: 'Concussion Grenade',
    89: 'Thermal Detonator',
    91: 'Sonic Grenade',
    93: 'CryoBan Grenade',
    95: 'Ion Grenade',
}

TECH_PRIMER_SPELLS = {
    78: ('Shield Disruptor', 'stagger'),
    79: ('Adv. Disruptor', 'stagger'),
    88: ('Stun Grenade', 'stagger'),
    90: ('Poison Grenade', 'stagger'),
    91: ('Sonic Grenade', 'stagger'),
    92: ('Adhesive Grenade', 'freeze'),
    93: ('CryoBan Grenade', 'freeze'),
    95: ('Ion Grenade', 'shock'),
    313: ('Distracting Blow', 'stagger'),
    314: ('Trip Attack', 'stagger'),
    349: ('Wire Tow', 'stagger'),
    350: ('Overload', 'stagger'),
    353: ('Carbonite Projector', 'freeze'),
}

TECH_DETONATOR_SPELLS = {
    87: 'Frag Detonation',
    89: 'Thermal Detonation',
    94: 'Plasma Incineration',
}

TECH_PRIMER_FEATS = {
    20: ('Imp. Sniper Shot', 'stagger'),
    31: ('Sniper Shot', 'stagger'),
    77: ('Master Sniper Shot', 'stagger'),
    8: ('Critical Strike', 'stagger'),
    19: ('Imp. Critical Strike', 'stagger'),
    81: ('Master Critical Strike', 'stagger'),
}

TECH_DETONATOR_FEATS = {
    18: 'Overcharged Power Blast',
    29: 'Power Blast',
    30: 'Rapid Shot',
    92: 'Suppressed Rapid Barrage',
    82: 'Master Power Blast',
    17: 'Imp. Power Attack',
    28: 'Power Attack',
    83: 'Master Power Attack',
    11: 'Flurry',
    91: 'Improved Flurry',
}

MOB_LOOT_TABLE = (
    ('g_w_blstrrfl001', 'Blaster Rifle'),
    ('g_w_blstrcrbn001', 'Blaster Carbine'),
    ('g_w_blstrpstl001', 'Blaster Pistol'),
    ('g_w_vbroswrd01', 'Vibrosword'),
    ('g_a_class4001', 'Combat Suit'),
    ('g_a_class5001', 'Heavy Combat Suit'),
    ('g_i_medeqpmnt02', 'Advanced Medpac'),
    ('g_i_frarmbnds01', 'Energy Shield'),
)

CAMP_BLUEPRINTS_BY_ZONE = {
    'danm14aa': (
        dict(name='Kath Pack', xp=220, credits=75, templates=('g_kathhound01', 'g_kathhound02')),
        dict(name='Rogue Kinrath Nest', xp=260, credits=90, templates=('g_kinrath01', 'g_kinrath02')),
        dict(name='Mandalorian Scouting Party', xp=340, credits=140, templates=('g_mandalor01', 'g_mandalor02')),
    ),
    'korr_m36aa': (
        dict(name='Tuk\'ata Stalker Pack', xp=280, credits=95, templates=('g_tukata01', 'g_tukata02')),
        dict(name='Rogue Dark Acolytes', xp=380, credits=150, templates=('g_darkjedi01', 'g_darkjedi02')),
        dict(name='Sith War Droid Patrol', xp=340, credits=130, templates=('g_wardroid01', 'g_assaultdroid01')),
    ),
    'tat_m18aa': (
        dict(name='Dune Wraid Pride', xp=260, credits=100, templates=('g_wraid01', 'g_wraid02')),
        dict(name='Desert Gammorean Raiders', xp=300, credits=130, templates=('c_gammorean', 'g_mandalor01')),
    ),
    'tar_m03aa': (
        dict(name='Rakghoul Pack', xp=220, credits=80, templates=('c_rakghoul', 'g_blkvulkgang01')),
        dict(name='Sith Patrol Squad', xp=280, credits=110, templates=('g_sithtroop01', 'g_sithcomm01')),
    ),
    'manm27aa': (
        dict(name='Sith Academy Security', xp=310, credits=130, templates=('g_sithtroop01', 'g_sithcomm01')),
        dict(name='Dark Jedi Inquisitors', xp=390, credits=170, templates=('g_darkjedi01', 'g_wardroid01')),
    ),
    'kas_m24aa': (
        dict(name='Shadowlands Kinrath Brood', xp=290, credits=110, templates=('g_kinrath01', 'g_kinrath02')),
        dict(name='Czerka Slaver Patrol', xp=350, credits=150, templates=('g_mandalor01', 'g_assaultdroid01')),
    ),
    'kas_m22ab': (
        dict(name='Great Walkway Kinrath', xp=270, credits=100, templates=('g_kinrath01', 'g_kinrath02')),
        dict(name='Mandalorian Canopy Raiders', xp=330, credits=140, templates=('g_mandalor01', 'g_assaultdroid01')),
    ),
    '303nar': (
        dict(name='Exchange Enforcer Squad', xp=340, credits=140, templates=('g_sithcomm01', 'g_assaultdroid01')),
        dict(name='Serocco Street Gang', xp=380, credits=165, templates=('g_sithass01', 'g_darkjedi01')),
    ),
    '401dxn': (
        dict(name='Dxun Cannok Pack', xp=360, credits=130, templates=('c_cannok01', 'c_boma01')),
        dict(name='Sith Jungle Stalkers', xp=440, credits=190, templates=('g_sithass01', 'g_darkjedi01')),
    ),
    'unk_m41aa': (
        dict(name='Rakata Temple Guards', xp=380, credits=160, templates=('g_mandalor01', 'g_darkjedi01')),
        dict(name='Lehon Assault Droids', xp=360, credits=150, templates=('g_wardroid01', 'g_assaultdroid01')),
    ),
    '502ond': (
        dict(name='Vaklu Shock Patrol', xp=390, credits=165, templates=('g_sithtroop01', 'g_sithcomm01')),
        dict(name='Iziz Sith Infiltrators', xp=450, credits=195, templates=('g_sithass01', 'g_darkjedi01')),
    ),
    '701kor': (
        dict(name='Tomb Lurkers', xp=420, credits=175, templates=('g_sithass01', 'g_darkjedi01')),
        dict(name='Valley Sentinel Droids', xp=390, credits=160, templates=('g_sithtroop01', 'g_assaultdroid01')),
    ),
    '901mal': (
        dict(name='Malachor Core Beasts', xp=460, credits=200, templates=('c_boma01', 'c_cannok01')),
        dict(name='Trayus Vanguard Patrol', xp=520, credits=230, templates=('g_sithass01', 'g_darkjedi01')),
    ),
}

DEFAULT_CAMPS = (
    dict(name='Outer Rim Raiders', xp=240, credits=90, templates=('g_mandalor01', 'g_blkvulkgang01')),
    dict(name='Rogue Security Droids', xp=280, credits=115, templates=('g_combatdroid01', 'g_assaultdroid01')),
)

BOSS_BY_ZONE = {
    'danm14aa': ('Exiled Dark Master', 'g_darkjedi005', 'g_darkjedi01', 1600, 900),
    'korr_m36aa': ('Dread Lord of Korriban', 'g_darkjedi005', 'g_tukata01', 1800, 1000),
    'tat_m18aa': ('Elder Krayt Matriarch', 'g_kraytdragon01', 'g_wraid01', 2000, 1200),
    'unk_m41aa': ('Ancient Rakatan Warlord', 'g_rancor01', 'g_darkjedi01', 1850, 1050),
    'tar_m03aa': ('Swoop Syndicate Enforcer', 'g_mandalor01', 'g_blkvulkgang01', 1500, 800),
    'tar_m05aa': ('Sewer Alpha Rancor', 'g_rancor01', 'c_rakghoul', 1700, 950),
    'manm27aa': ('Sith Base Commander', 'g_sithcomm01', 'g_darkjedi01', 1850, 1050),
    'kas_m24aa': ('Shadowlands Rancor', 'g_rancor01', 'g_kinrath02', 1900, 1100),
    'kas_m22ab': ('Walkway Alpha Kinrath', 'g_kinrath02', 'g_mandalor01', 1750, 950),
    '303nar': ("Visquis's Exchange Enforcer", 'g_darkjedi01', 'g_assaultdroid01', 1950, 1150),
    '401dxn': ('Elder Dxun Zakkeg', 'c_boma01', 'c_cannok01', 2200, 1350),
    '502ond': ('Iziz Royal Sith Inquisitor', 'g_darkjedi005', 'g_sithtroop01', 2350, 1400),
    '701kor': ('Tomb Lord of Ruined Dreshdae', 'g_darkjedi005', 'g_sithass01', 2350, 1400),
    '901mal': ('Shattered Storm Sovereign', 'g_darkjedi005', 'g_sithass01', 2500, 1500),
}

# Arena challenge encounters sited in active battle zones rather than safe HQs (#273).
ARENA_CHALLENGER_BY_ZONE = {
    '401dxn': ('Mandalorian Arena Champion', 'g_mandalor03', 'g_mandalor01', 2400, 1450),
}

DEFAULT_BOSS = ('Apex Rancor Titan', 'g_rancor01', 'g_assaultdroid01', 1600, 900)

# Zones whose vanilla module .ifo entry point places players in an unlit cliff corner
# or immediate hostile pit; anchor the shard hub and fresh arrivals on a verified lit overlook.
ZONE_HUB_SPAWN_OVERRIDES: dict[str, tuple[float, float, float]] = {
    '901mal': (21.38, -22.38, 81.16),
}

COMBAT_BARK_POOLS = {
    'boss_high': (
        (11, 'You dare challenge the dark side here?!'),
        (12, 'Strike together if you want to survive this!'),
        (13, 'Your feeble blades cannot pierce my guard!'),
    ),
    'boss_low': (
        (26, 'Impossible... I will drag you down with me!'),
        (25, 'Feel everything the dark side commands!'),
    ),
    'sith': (
        (11, 'For the Sith! Cut them down!'),
        (12, 'Your hesitation seals your fate!'),
        (14, 'Channel the Force - break their line!'),
    ),
    'sith_low': (
        (26, 'No... the dark side will sustain me!'),
    ),
    'mandalorian': (
        (11, 'Finally, a worthy hunt! Stand and fight!'),
        (12, 'For Mandalore - focus fire on the Jedi!'),
        (13, 'Keep moving, do not let them flank!'),
    ),
    'droid': (
        (11, 'Hostile organics detected. Engaging lethal protocol.'),
        (12, 'Targeting primary threat. Weapons free.'),
        (25, 'Warning: combat servos at peak output.'),
    ),
    'gang': (
        (11, 'Wrong sector, spacer - drop your credits!'),
        (12, 'Spread out and pin them down!'),
    ),
}

_BEAST_TOKENS = ('kath', 'kinrath', 'tukata', 'wraid', 'rakghoul', 'krayt', 'rancor')

HUB_NPCS = (
    dict(tag='p2legend_srv_jedi', name="Master Vandar's Envoy", role='jedi',
         class_slot=2, alignment=85, armor_tpl='g_a_jedirobe01', weapon_tpl='g_w_lghtsbr01'),
    dict(tag='p2legend_srv_sith', name='Overseer Harkun', role='sith',
         class_slot=0, alignment=12, armor_tpl='g_a_clothes05', weapon_tpl='g_w_lghtsbr02'),
    dict(tag='p2legend_srv_bounty', name='Marshal Cassus', role='bounty',
         class_slot=0, alignment=50, armor_tpl='g_a_class6001', weapon_tpl='g_w_blstrrfl001'),
)

FORCE_PRIMER_SPELLS = frozenset({9, 23, 26, 27, 29, 31, 32, 38, 45, 46, 47, 50, 329, 330})

PRIMER_SPELL_LABELS = {
    9: 'FORCE CHOKE',
    23: 'FORCE PUSH',
    26: 'FORCE WAVE',
    27: 'WHIRLWIND',
    29: 'HORROR',
    31: 'INSANITY',
    32: 'FORCE KILL',
    38: 'AFFLICTION',
    45: 'STASIS FIELD',
    46: 'FORCE STUN',
    47: 'STASIS',
    50: 'FORCE WOUND',
    329: 'SENSE SHATTERPOINT',
    330: 'REVEAL SHATTERPOINT',
}

SABER_DETONATOR_SPELLS = frozenset({4, 49})

LIGHTNING_DETONATOR_SPELLS = frozenset({11, 25, 35, 43})

RELIC_CRYSTAL_LOOT = ('g_w_sbrcrstl18', 'Mantle of the Force')

from .creature_traits import CREATURE_TRAITS  # noqa: E402,F401
