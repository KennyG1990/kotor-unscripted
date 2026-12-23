"""Galaxy Sandbox Mode + 16-Bot GTA-Style Autonomous World Director.

Launches players straight onto any KotOR planet/city with starting class feats,
Force powers, credits, and gear (skipping Endar Spire), while populating the
galaxy with 16 autonomous bot travellers (up to `local_count` physically spawned
in the active module via `cooplegend`, and the remainder simulated off-world).

Wandering, idling, and `coopduel` sparring cost zero LLM tokens. Clicking a bot
to talk opens KotOR's native conversation screen (`talkopen`) with optional
on-demand Player2 dialogue.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import re
import time
import zlib

from . import backend, talk as talking

SAFE_NAME_RE = re.compile(r'[^A-Za-z0-9 _\-\']')

DEFAULT_PLAYER_NAME = 'Wanderer'
DEFAULT_HUB_ZONE_ID = 'manm26ad'
DEFAULT_TOTAL_BOTS = 16
DEFAULT_LOCAL_BOTS = 8
MAX_TOTAL_BOTS = 24
DUEL_COOLDOWN_SECONDS = 45.0
DUEL_DURATION_SECONDS = 18.0
MIN_ANCHOR_SPACING = 2.5

# Verified K1 FeatType enum values (`include/reone/game/types.h`)
FEAT_AMBIDEXTERITY = 3
FEAT_TWO_WEAPON_FIGHTING = 9
FEAT_WP_LIGHTSABER = 43
FEAT_JEDI_DEFENSE = 55
FEAT_PROFICIENCY_ALL = 93
FEAT_FORCE_JUMP = 101
FEAT_FORCE_SENSITIVE = 116

# Verified K1 SpellType enum values (`include/reone/game/types.h`)
SPELL_SPEED_BURST = 8
SPELL_CHOKE = 9
SPELL_CURE = 10
SPELL_FEAR = 16
SPELL_FORCE_ARMOR = 17
SPELL_FORCE_AURA = 18
SPELL_FORCE_IMMUNITY = 20
SPELL_FORCE_PUSH = 23
SPELL_FORCE_STORM = 25
SPELL_FORCE_WAVE = 26
SPELL_HEAL = 28
SPELL_KNIGHT_SPEED = 34
SPELL_LIGHTNING = 35
SPELL_SHOCK = 43
SPELL_STUN = 46
SPELL_WOUND = 50


@dataclass(frozen=True)
class SandboxClassSpec:
    key: str
    label: str
    faction: str
    class_slot: int
    alignment: int
    armor_candidates: tuple
    weapon_candidates: tuple
    feats: tuple
    spells: tuple
    fp: int
    xp: int
    credits: int
    kit: tuple
    blurb: str


SANDBOX_CLASSES = (
    SandboxClassSpec(
        key='guardian',
        label='Guardian',
        faction='force',
        class_slot=0,
        alignment=76,
        armor_candidates=('g_a_kghtrobe01', 'g_a_jedirobe01', 'a_robe_02', 'g_a_clothes01'),
        weapon_candidates=('g_w_lghtsbr01', 'g_w_vbroswrd01', 'w_melee_01'),
        feats=(FEAT_FORCE_SENSITIVE, FEAT_WP_LIGHTSABER, FEAT_JEDI_DEFENSE, FEAT_TWO_WEAPON_FIGHTING, FEAT_PROFICIENCY_ALL, FEAT_FORCE_JUMP),
        spells=(SPELL_FORCE_PUSH, SPELL_KNIGHT_SPEED, SPELL_FORCE_ARMOR, SPELL_CURE),
        fp=120,
        xp=6000,
        credits=1500,
        kit=('g_i_medeqpmnt01', 'g_i_adrnaline001', 'g_i_frarmbnds01'),
        blurb='Front-line lightsaber duelist with Force Jump, Knight Speed, and martial prowess.',
    ),
    SandboxClassSpec(
        key='consular',
        label='Consular',
        faction='force',
        class_slot=2,
        alignment=84,
        armor_candidates=('g_a_jedirobe01', 'g_a_kghtrobe01', 'a_robe_02', 'g_a_clothes01'),
        weapon_candidates=('g_w_lghtsbr03', 'g_w_lghtsbr01', 'g_w_vbroswrd01', 'w_melee_01'),
        feats=(FEAT_FORCE_SENSITIVE, FEAT_WP_LIGHTSABER, FEAT_JEDI_DEFENSE, FEAT_PROFICIENCY_ALL),
        spells=(SPELL_FORCE_PUSH, SPELL_FORCE_WAVE, SPELL_HEAL, SPELL_CURE, SPELL_STUN, SPELL_KNIGHT_SPEED, SPELL_FORCE_AURA),
        fp=180,
        xp=6000,
        credits=1500,
        kit=('g_i_medeqpmnt01', 'g_i_medeqpmnt02', 'g_i_adrnaline002'),
        blurb='Force adept wielding Force Wave, Heal, Stun, and deep Force reserves.',
    ),
    SandboxClassSpec(
        key='sentinel',
        label='Sentinel',
        faction='force',
        class_slot=1,
        alignment=68,
        armor_candidates=('g_a_jedirobe01', 'g_a_kghtrobe01', 'a_robe_02', 'g_a_clothes01'),
        weapon_candidates=('g_w_lghtsbr04', 'g_w_lghtsbr01', 'g_w_vbroswrd01', 'w_melee_01'),
        feats=(FEAT_FORCE_SENSITIVE, FEAT_WP_LIGHTSABER, FEAT_JEDI_DEFENSE, FEAT_TWO_WEAPON_FIGHTING, FEAT_PROFICIENCY_ALL),
        spells=(SPELL_FORCE_PUSH, SPELL_KNIGHT_SPEED, SPELL_FORCE_IMMUNITY, SPELL_CURE, SPELL_STUN),
        fp=140,
        xp=6000,
        credits=1500,
        kit=('g_i_medeqpmnt01', 'g_i_frarmbnds01', 'g_i_adrnaline001'),
        blurb='Investigator balancing Force Immunity, practical skills, and blade mastery.',
    ),
    SandboxClassSpec(
        key='soldier',
        label='Soldier',
        faction='none',
        class_slot=0,
        alignment=50,
        armor_candidates=('g_a_class6001', 'g_a_class5001', 'g_a_class4001', 'a_light_01', 'g_a_clothes01'),
        weapon_candidates=('g_w_rptnblstr01', 'g_w_blstrrfl001', 'g_w_vbroswrd01', 'w_melee_01', 'w_blaste_01'),
        feats=(FEAT_PROFICIENCY_ALL, FEAT_TWO_WEAPON_FIGHTING, 30, 29, 28, 84),
        spells=(),
        fp=0,
        xp=6000,
        credits=1800,
        kit=('g_i_medeqpmnt01', 'g_w_fraggren01', 'g_w_iongren01', 'g_i_frarmbnds01'),
        blurb='Frontline armored trooper proficient in heavy repeaters, blades, and battle armor.',
    ),
    SandboxClassSpec(
        key='scoundrel',
        label='Scoundrel',
        faction='none',
        class_slot=2,
        alignment=50,
        armor_candidates=('g_a_class4001', 'g_a_clothes06', 'a_light_01', 'g_a_clothes01'),
        weapon_candidates=('g_w_dsrptpstl001', 'g_w_sonicpstl01', 'g_w_blstrpstl005', 'g_w_blstrpstl001', 'w_blaste_01'),
        feats=(FEAT_PROFICIENCY_ALL, FEAT_AMBIDEXTERITY, FEAT_TWO_WEAPON_FIGHTING, 30, 31, 8, 84),
        spells=(),
        fp=0,
        xp=6000,
        credits=2200,
        kit=('g_i_medeqpmnt01', 'g_w_iongren01', 'g_w_cryobgren001', 'g_i_adrnaline002'),
        blurb='Quick-draw spacer armed with undeflectable disruptor pistols, grenades, and Sneak Attack.',
    ),
    SandboxClassSpec(
        key='scout',
        label='Scout',
        faction='none',
        class_slot=1,
        alignment=50,
        armor_candidates=('g_a_class5001', 'g_a_class4001', 'g_a_clothes02', 'a_light_01', 'g_a_clothes01'),
        weapon_candidates=('g_w_dsrptrfl001', 'g_w_sonicrfl01', 'g_w_blstrcrbn001', 'g_w_blstrrfl001', 'g_w_blstrpstl001', 'w_blaste_01'),
        feats=(FEAT_PROFICIENCY_ALL, 30, 31, 11, 84),
        spells=(),
        fp=0,
        xp=6000,
        credits=1700,
        kit=('g_i_medeqpmnt01', 'g_w_stungren01', 'g_w_sonicgren01', 'g_i_adrnaline001'),
        blurb='Pathfinder outfitted with disruptor rifles, high saves, implants, and tech skills.',
    ),
)

CLASS_BY_KEY = {c.key: c for c in SANDBOX_CLASSES}
LEGACY_CLASS_ALIASES = {
    'jedi_guardian': 'guardian',
    'jedi_consular': 'consular',
    'jedi_sentinel': 'sentinel',
    'sith_apprentice': 'guardian',
}
for _old_k, _new_k in LEGACY_CLASS_ALIASES.items():
    CLASS_BY_KEY[_old_k] = CLASS_BY_KEY[_new_k]

ADVANCED_CLASS_SPECS = {
    'commando': dict(
        key='commando',
        class_id=17,
        label='Commando',
        force=False,
        items=('g_a_class9001', 'g_w_rptnblstr03', 'g_i_frarmbnds07', 'g_w_iongren01', 'g_w_thermldet01'),
        k2_items=('a_heavy_06', 'w_brifle_10', 'a_shield_07', 'g_w_iongren01', 'g_w_thermldet01'),
        blurb='d12 HP, 1:1 BAB, 1 feat/lvl, Heavy Battle Armor, Master Toughness, and Implant Lv 3.',
    ),
    'bounty_hunter': dict(
        key='bounty_hunter',
        class_id=10,
        label='Bounty Hunter',
        force=False,
        items=('g_a_class8001', 'g_w_dsrptpstl002', 'g_w_dsrptrfl002', 'g_w_adhsvgren001', 'g_w_iongren01'),
        k2_items=('a_heavy_01', 'w_blaste_05', 'w_brifle_08', 'g_w_adhsvgren001', 'g_w_iongren01'),
        blurb="1:1 BAB, Scoundrel's Luck +6 Defense, Sneak Attack, Uncanny Dodge II, and Disruptor burst.",
    ),
    'tech_specialist': dict(
        key='tech_specialist',
        class_id=9,
        label='Tech Specialist',
        force=False,
        items=('g_a_class6001', 'g_w_dsrptpstl001', 'g_w_iongren01', 'g_w_cryobgren001', 'g_i_medeqpmnt02'),
        k2_items=('a_medium_01', 'w_blaste_05', 'g_w_iongren01', 'g_w_cryobgren001', 'g_i_medeqpmnt02'),
        blurb='All 3 high saves, 8 skill pts/lvl (all 8 skills), Implant Lv 3, Medic & Grenade mastery.',
    ),
    'guardian': dict(
        key='guardian',
        class_id=3,
        label='Guardian',
        force=True,
        items=('g_a_kghtrobe01', 'g_w_lghtsbr01', 'g_i_frarmbnds01'),
        k2_items=('a_robe_05', 'g_w_lghtsbr01', 'a_shield_01'),
        blurb='1:1 BAB frontline lightsaber master with Force Jump.',
    ),
    'sentinel': dict(
        key='sentinel',
        class_id=5,
        label='Sentinel',
        force=True,
        items=('g_a_jedirobe01', 'g_w_lghtsbr04', 'g_i_frarmbnds01'),
        k2_items=('a_robe_02', 'g_w_lghtsbr04', 'a_shield_01'),
        blurb='Balanced blade, skills, and natural Force Immunity.',
    ),
    'consular': dict(
        key='consular',
        class_id=4,
        label='Consular',
        force=True,
        items=('g_a_jedirobe01', 'g_w_lghtsbr03', 'g_i_medeqpmnt02'),
        k2_items=('a_robe_02', 'g_w_lghtsbr03', 'g_i_medeqpmnt02'),
        blurb='High-FP Force Focus specialist with unmatched power potency.',
    ),
}


def class_items_for_epoch(spec: dict, epoch: str = 'k1') -> tuple:
    """Return K1 or K2 starter gear resrefs for an advanced/prestige class spec."""
    if not isinstance(spec, dict):
        return ()
    ep = str(epoch or 'k1').strip().lower()
    if ep == 'k2' and spec.get('k2_items'):
        return tuple(spec['k2_items'])
    return tuple(spec.get('items') or ())

# KotOR II Prestige Classes (ClassType 11..16; unlocked at Level >= 15 in TSL / Combined Galaxy)
PRESTIGE_CLASS_SPECS = {
    'weapon_master': dict(
        key='weapon_master',
        class_id=11,
        label='Jedi Weapon Master',
        force=True,
        alignment=80,
        items=('a_robe_15', 'g_w_lghtsbr01', 'g_i_medeqpmnt01'),
        feats=(159, 190),
        blurb='Light-side combat pinnacle: Juyo lightsaber mastery & Superior Weapon Focus.',
    ),
    'jedi_master': dict(
        key='jedi_master',
        class_id=12,
        label='Jedi Master',
        force=True,
        alignment=85,
        items=('a_robe_15', 'g_w_lghtsbr03', 'g_i_medeqpmnt01'),
        feats=(),
        blurb='Light-side Force sage: Inspiring Aura & unmatched Force potency.',
    ),
    'watchman': dict(
        key='watchman',
        class_id=13,
        label='Jedi Watchman',
        force=True,
        alignment=75,
        items=('a_robe_15', 'g_w_lghtsbr04', 'g_i_medeqpmnt01'),
        feats=(159,),
        blurb='Light-side investigator: Force Camouflage, Sneak Attack, and immunity traits.',
    ),
    'sith_marauder': dict(
        key='sith_marauder',
        class_id=14,
        label='Sith Marauder',
        force=True,
        alignment=10,
        items=('a_robe_15', 'g_w_lghtsbr02', 'g_i_medeqpmnt01'),
        feats=(159, 190),
        blurb='Dark-side fury juggernaut: Juyo strikes, Superior Melee/Lightsaber Focus, Ignore Pain.',
    ),
    'sith_lord': dict(
        key='sith_lord',
        class_id=15,
        label='Sith Lord',
        force=True,
        alignment=5,
        items=('a_robe_15', 'g_w_lghtsbr05', 'g_i_medeqpmnt01'),
        feats=(),
        blurb='Dark-side dread overlord: Force Crush, Corrupt Presence, and bottomless Force pool.',
    ),
    'sith_assassin': dict(
        key='sith_assassin',
        class_id=16,
        label='Sith Assassin',
        force=True,
        alignment=15,
        items=('a_robe_15', 'g_w_shortsbr02', 'g_i_medeqpmnt01'),
        feats=(159,),
        blurb='Dark-side stalker: Force Cloak ambush & lethal Sneak Attack chains.',
    ),
}

FACTION_TITLE_PREFIXES = {
    'jedi_order': 'Jedi',
    'sith_academy': 'Sith',
    'mandalorians': 'Mandalorian',
    'republic_fleet': 'Republic',
}


def compose_player_title(affiliations_or_faction, class_label: str) -> str:
    """Compose two-axis title: optional Faction prefix + vanilla Class name."""
    cls = ' '.join(str(class_label or 'Soldier').split()) or 'Soldier'
    if isinstance(affiliations_or_faction, str):
        affs = [affiliations_or_faction] if affiliations_or_faction else []
    else:
        affs = list(affiliations_or_faction or ())
    for fid in ('jedi_order', 'sith_academy', 'mandalorians', 'republic_fleet'):
        if fid in affs:
            return f"{FACTION_TITLE_PREFIXES[fid]} {cls}"
    return cls


@dataclass(frozen=True)
class SandboxZoneSpec:
    zone_id: str
    planet: str
    label: str
    kind: str
    weather: str
    blurb: str
    module_name: str = ''
    is_hub: bool = False
    is_safe_zone: bool = False
    game_id: str = 'k1'

    @property
    def engine_module(self) -> str:
        return self.module_name or self.zone_id


SANDBOX_ZONES = (
    # City & Starport Landing Zone Hubs (0 native hostiles, Safe Sanctuary Zones)
    SandboxZoneSpec('manm26ad', 'Manaan', 'Manaan — Docking Bay', 'city', 'Ocean Breeze',
                    'Ebon Hawk arrival docking bay & neutral Ahto customs concourse — primary Safe Zone Galactic Hub.',
                    is_hub=True, is_safe_zone=True),
    SandboxZoneSpec('tat_m17ab', 'Tatooine', 'Tatooine — Docking Bay', 'city', 'Bright Sun',
                    'Czerka starport landing bay where off-world crews touch down before entering Anchorhead.',
                    is_hub=True, is_safe_zone=True),
    SandboxZoneSpec('danm13', 'Dantooine', 'Dantooine — Jedi Enclave Landing Pad', 'sanctuary', 'Interior',
                    'Protected Jedi Council enclave & starport courtyard for Force initiates.',
                    is_hub=True, is_safe_zone=True),
    SandboxZoneSpec('tar_m02aa', 'Taris', 'Taris — Upper City South', 'city', 'City Haze',
                    'Guarded Upper City starport promenade with lifts, shops, and safe skywalks.',
                    is_hub=True, is_safe_zone=True),
    SandboxZoneSpec('tar_m02ae', 'Taris', 'Taris — Upper City Cantina', 'cantina', 'Interior',
                    'Dueling arena floor, Pazaak tables, and off-world mercenaries.',
                    is_hub=True, is_safe_zone=True),
    SandboxZoneSpec('korr_m33aa', 'Korriban', 'Korriban — Dreshdae Spaceport', 'city', 'Dusk Ash',
                    'Red-canyon Sith colony spaceport beside Czerka docks and acolyte bars.',
                    is_hub=True, is_safe_zone=True),
    SandboxZoneSpec('korr_m35aa', 'Korriban', 'Korriban — Sith Academy', 'sanctuary', 'Interior',
                    'Obsidian training halls of Uthar Wynn and Yuthura Ban for aspiring Sith.',
                    is_hub=True, is_safe_zone=True),
    SandboxZoneSpec('kas_m22aa', 'Kashyyyk', 'Kashyyyk — Czerka Landing Port', 'city', 'Canopy Mist',
                    'Wooden wroshyr-limb docks suspended high above the Shadowlands.',
                    is_hub=True, is_safe_zone=True),
    # Secondary Safe City Hubs (0-Hostile Urban Plazas & Sanctuaries, Safe Zone, Hub, Non-Spaceport)
    SandboxZoneSpec('manm26aa', 'Manaan', 'Manaan — Ahto West', 'city', 'Ocean Breeze',
                    'Western Ahto promenade beside the Czerka mercantile offices and swoop hall.',
                    is_hub=True, is_safe_zone=True),
    SandboxZoneSpec('tat_m17aa', 'Tatooine', 'Tatooine — Anchorhead Plaza', 'city', 'Bright Sun',
                    'Dusty Anchorhead avenue ringed by cantina regulars, the hunting lodge, and Czerka offices.',
                    is_hub=True, is_safe_zone=True),
    # Peaceful 0-Hostile Faction HQs & Safe Urban Sectors (Safe Zone, Non-Hub)
    SandboxZoneSpec('manm26ac', 'Manaan', 'Manaan — Ahto West Central', 'city', 'Ocean Breeze',
                    'Central Selkath magistracy plaza linking the docking bays to Ahto West and the Republic Embassy.',
                    is_hub=False, is_safe_zone=True),
    SandboxZoneSpec('tar_m02ac', 'Taris', 'Taris — Upper City South Concourse', 'city', 'City Haze',
                    'Upper City promenade linking the apartments to Upper City North and the cantina.',
                    is_hub=False, is_safe_zone=True),
    SandboxZoneSpec('tar_m02ab', 'Taris', 'Taris — Upper City North', 'city', 'City Haze',
                    'Elevated Upper City plaza with Sith checkpoint gates and the elevator to the Lower City.',
                    is_hub=False, is_safe_zone=True),
    SandboxZoneSpec('korr_m33ab', 'Korriban', 'Korriban — Valley Gate (Dreshdae)', 'city', 'Dusk Ash',
                    'Dreshdae cantina district and Sith checkpoint gateway leading to the Sith Academy.',
                    is_hub=False, is_safe_zone=True),
    SandboxZoneSpec('tat_m17ad', 'Tatooine', 'Tatooine — Anchorhead Hunting Lodge', 'hq', 'Interior',
                    'Smoky guildhall where Outer Rim bounty hunters post high-credit marks.',
                    is_hub=False, is_safe_zone=True),
    SandboxZoneSpec('tat_m17ag', 'Tatooine', 'Tatooine — Czerka Office', 'hq', 'Interior',
                    'Corporate frontier command managing sandcrawler mining & security contracts.',
                    is_hub=False, is_safe_zone=True),
    SandboxZoneSpec('kas_m23aa', 'Kashyyyk', 'Kashyyyk — Village of Rwookrrorro', 'hq', 'Canopy Shade',
                    'Great tree-city bastion of Freyyr and the Wookiee Resistance.',
                    is_hub=False, is_safe_zone=True),
    SandboxZoneSpec('manm26ab', 'Manaan', 'Manaan — Ahto East (GenoHaradan)', 'hq', 'Ocean Breeze',
                    'Hidden courtyard where Hulas brokers covert GenoHaradan assassinations.',
                    is_hub=False, is_safe_zone=True),
    SandboxZoneSpec('manm26ae', 'Manaan', 'Manaan — Republic Embassy District', 'hq', 'Ocean Breeze',
                    'Diplomatic military command led by Roland Wann on the eastern spires.',
                    is_hub=False, is_safe_zone=True),
    # Hostile Compounds, Contested Streets, Open-World Frontiers & Flashpoints (Combat / PvP Active)
    SandboxZoneSpec('danm14aa', 'Dantooine', 'Dantooine — Courtyard Plains', 'frontier', 'Overcast / Rain',
                    'Wilderness outside the Enclave overrun by Kath Hounds and open-world PvP.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('tat_m18aa', 'Tatooine', 'Tatooine — Dune Sea', 'frontier', 'Sandstorm',
                    'Sweeping orange sands with live sandstorm shaders beyond the gate.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('korr_m36aa', 'Korriban', 'Korriban — Valley of Dark Lords', 'frontier', 'Ash Winds',
                    'Monumental Sith tomb valley primed for rival blade spars and world bosses.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('unk_m41aa', 'Lehon', 'Lehon — Rakatan Beachfront', 'frontier', 'Tropical Storm',
                    'Crashing coastal surf, ancient temple spires, and dynamic storm clouds.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('tar_m03aa', 'Taris', 'Taris — Lower City Streets', 'contested', 'Smog',
                    'Neon-lit Swoop gang battlegrounds, Black Vulkar ambushers, and bounties.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('tar_m05aa', 'Taris', 'Taris — Lower Sewers', 'frontier', 'Hazard Fog',
                    'Infected subterranean tunnels infested with Rakghouls and Gamorrean raiders.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('tar_m11aa', 'Taris', 'Taris — Hidden Bek Base', 'hq', 'Interior',
                    'Guarded swoop-gang compound loyal to Gadon Thek in the Lower City.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('tar_m10aa', 'Taris', 'Taris — Black Vulkar Base', 'hq', 'Interior',
                    'Hostile cyber-gang swoop garage controlled by Brejik and Kandon Ark.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('tar_m08aa', 'Taris', "Taris — Davik's Estate (Exchange)", 'hq', 'Interior',
                    'Heavily guarded crime-lord compound housing The Exchange syndicate.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('tat_m20aa', 'Tatooine', 'Tatooine — Sand People Enclave', 'hq', 'Interior',
                    'Guarded Tusken canyon fortress ruled by the Chieftain and Storyteller.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('manm27aa', 'Manaan', 'Manaan — Sith Base', 'contested', 'Interior',
                    'Infiltrated Sith embassy wing patrolled by Dark Acolytes and assault droids.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('kas_m24aa', 'Kashyyyk', 'Kashyyyk — Upper Shadowlands', 'frontier', 'Hazard Fog',
                    'Bioluminescent lower-canopy wilderness crawling with Kinrath, Katarn, and Czerka poachers.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec('kas_m22ab', 'Kashyyyk', 'Kashyyyk — The Great Walkway', 'wilds', 'Canopy Mist',
                    'Suspended wroshyr-branch trail linking Czerka Landing Port to Rwookrrorro and the Shadowlands.',
                    is_hub=False, is_safe_zone=False),
    SandboxZoneSpec(
        'fp_enclave',
        'Flashpoint',
        'Flashpoint: Enclave Siege (2-4P)',
        'flashpoint',
        'Overcast / Siege',
        'Instanced 3-stage co-op dungeon: slice the perimeter minefield, hijack Rakatan assault droids, and shatter Archon Vaelor\'s Force Ward.',
        module_name='danm13',
        is_hub=False,
        is_safe_zone=False,
    ),
    SandboxZoneSpec(
        'liv_m99aa',
        'Mandalore Sector',
        'Mandalore — Crusader War-Station',
        'hq',
        'Interior',
        'Armored orbital war-station & beskar armory of the Mandalorian Clans.',
        is_hub=True,
        is_safe_zone=True,
    ),
    SandboxZoneSpec(
        'raid_leviathan',
        'Raid',
        'Raid: Interdictor Leviathan (Lv 12+)',
        'raid',
        'Alert / Interior',
        "Board Saul Karath's flagship and survive your first raid clash against Darth Malak.",
        module_name='lev_m40ac',
        is_hub=False,
        is_safe_zone=False,
    ),
    SandboxZoneSpec(
        'raid_star_forge',
        'Raid',
        'Raid: The Star Forge (Lv 20)',
        'raid',
        'Star Forge',
        'Endgame 2-4+ player Level-20 raid atop the Star Forge Viewing Platform against Darth Malak.',
        module_name='sta_m45ad',
        is_hub=False,
        is_safe_zone=False,
    ),
    SandboxZoneSpec(
        '301nar',
        'Nar Shaddaa',
        'Nar Shaddaa — Refugee Landing Pad',
        'city',
        'Smog Rain',
        'Smuggler-moon spaceport promenade beside cantina docks, Refugee Sector, and Exchange enforcers.',
        is_hub=True,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '303nar',
        'Nar Shaddaa',
        'Nar Shaddaa — Refugee Sector & Docks',
        'wilds',
        'Industrial Haze',
        'Contested refugee walkways, Serocco/Exchange hunting alleys, and smuggling berths off the landing pad.',
        is_hub=False,
        is_safe_zone=False,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '201tel',
        'Telos',
        'Telos — Citadel Station Promenade',
        'city',
        'Orbital Atrium',
        'Republic restoration citadel docking promenade overlooking ruined Telos IV.',
        is_hub=True,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '401dxn',
        'Dxun',
        'Dxun — Jungle & Mandalorian Outpost',
        'wilds',
        'Monsoon Rain',
        'Predator-choked jungle moon of Onderon — hunting grounds of the Neo-Crusader clans.',
        is_hub=True,
        is_safe_zone=False,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '402dxn',
        'Dxun',
        'Dxun — Mandalorian Jungle Camp (HQ)',
        'hq',
        'Jungle Canopy',
        "Mandalore the Preserver's fortified Mandalorian Clan war-camp deep in Dxun's jungle.",
        is_hub=True,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '202tel',
        'Telos',
        'Telos — Citadel Entertainment Module',
        'city',
        'Orbital Blue',
        'Citadel Station concourse, cantina strip, and Bumani exchange connector.',
        is_hub=False,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '501ond',
        'Onderon',
        'Onderon — Iziz Spaceport',
        'city',
        'Royal Sunset',
        'Guarded Iziz starport landing pad and customs gate — neutral Safe Zone entry to Onderon.',
        is_hub=True,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '502ond',
        'Onderon',
        'Onderon — Iziz Merchant Quarter',
        'wilds',
        'Royal Sunset',
        'Contested Iziz market square patrolled by Vaklu Royalists, mercenaries, and Sith infiltrators.',
        is_hub=False,
        is_safe_zone=False,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '101per',
        'Peragus',
        'Peragus — Mining Facility Docks',
        'city',
        'Drift Cold',
        'Isolated orbital astromech mining station hovering in the Peragus II asteroid drift.',
        is_hub=True,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '601dan',
        'Dantooine K2',
        'Dantooine (K2) — Khoonda Landing Pad',
        'city',
        'Plains Wind',
        'Rebuilt Khoonda administrator outpost and salvaged Jedi Enclave plateau.',
        is_hub=True,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '602dan',
        'Dantooine K2',
        'Dantooine (K2) — Khoonda Administrator Hall',
        'city',
        'Interior',
        'Fortified Khoonda interior garrison headquarters overlooking the surrounding plains.',
        is_hub=False,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '701kor',
        'Korriban K2',
        'Korriban (K2) — Ruined Dreshdae & Valley',
        'wilds',
        'Dusk Ash',
        'Shattered remnants of the Sith Academy beside ancient Valley tombs.',
        is_hub=True,
        is_safe_zone=False,
        game_id='k2',
    ),
    SandboxZoneSpec(
        '901mal',
        'Malachor V',
        'Malachor V — Shattered Surface',
        'wilds',
        'Storm Core',
        'Storm-riven fractured obsidian wastes orbiting the Trayus Core.',
        is_hub=True,
        is_safe_zone=False,
        game_id='k2',
    ),
    SandboxZoneSpec(
        'raid_ravager',
        'Raid',
        'Raid: The Ravager — Darth Nihilus (Lv 50)',
        'raid',
        'Void Bridge',
        'Endgame 4-16 player Level-50 Sith Triumvirate raid aboard the flagship Ravager against Darth Nihilus.',
        module_name='852nih',
        is_hub=False,
        is_safe_zone=False,
        game_id='k2',
    ),
    SandboxZoneSpec(
        'raid_trayus',
        'Raid',
        'Raid: Malachor V — Trayus Core (Lv 50)',
        'raid',
        'Storm Core',
        'Endgame 4-16 player Level-50 Sith Triumvirate raid at the Trayus Core against Darth Sion & Darth Traya.',
        module_name='907mal',
        is_hub=False,
        is_safe_zone=False,
        game_id='k2',
    ),
    SandboxZoneSpec(
        'raid_revan',
        'Raid',
        'Raid: Korriban Secret Tomb — Echo of Darth Revan (Apex Lv 50)',
        'raid',
        'Dark Force Nexus',
        'Apex 4-16 player Level-50 raid inside the Shyrack Cave Secret Tomb against the Echo of Darth Revan.',
        module_name='711kor',
        is_hub=False,
        is_safe_zone=False,
        game_id='k2',
    ),
    SandboxZoneSpec(
        'ebo_m12aa',
        'Ebon Hawk',
        'Ebon Hawk — Ship Interior',
        'ship',
        'Interior',
        'Your personal interstellar starship. Plot hyperspace routes at the Cockpit Galaxy Map and disembark via the Boarding Ramp.',
        is_hub=True,
        is_safe_zone=True,
    ),
)

EBON_HAWK_ZONE_ID = 'ebo_m12aa'


@dataclass(frozen=True)
class ShipHullSpec:
    """Unlockable phased starship hull mapped to a verified KotOR I/II interior module (`SHIP-1`)."""

    key: str
    zone_id: str
    module_name: str
    name: str
    short_name: str
    game_id: str
    unlock_cost: int = 0
    discount_cost: int = 0
    faction_ids: tuple[str, ...] = ()
    min_rep: int = 0
    crafter_discount: bool = False
    default_unlocked: bool = False
    blurb: str = ''


SHIP_HULLS: tuple[ShipHullSpec, ...] = (
    ShipHullSpec(
        key='ship_ebon_hawk',
        zone_id='ebo_m12aa',
        module_name='ebo_m12aa',
        name='Ebon Hawk',
        short_name='Ebon Hawk',
        game_id='k1',
        unlock_cost=0,
        discount_cost=0,
        default_unlocked=True,
        blurb='Legendary Dynamic-class freighter (unlocked for all starters).',
    ),
    ShipHullSpec(
        key='ship_corvette',
        zone_id='ship_corvette',
        module_name='end_m01aa',
        name='Republic Hammerhead Corvette',
        short_name='Corvette',
        game_id='k1',
        unlock_cost=2500,
        discount_cost=500,
        faction_ids=('republic_fleet', 'jedi_order'),
        min_rep=100,
        blurb='Capital-deck Endar Spire command hull with full War Room & Workbench.',
    ),
    ShipHullSpec(
        key='ship_sith_cruiser',
        zone_id='ship_sith_cruiser',
        module_name='lev_m40aa',
        name='Sith Interdictor Cruiser',
        short_name='Sith Cruiser',
        game_id='k1',
        unlock_cost=3500,
        discount_cost=750,
        faction_ids=('sith_academy', 'mandalorians'),
        min_rep=100,
        blurb='Heavy Sith dreadnought detention & bridge command deck.',
    ),
    ShipHullSpec(
        key='ship_exile_yacht',
        zone_id='ship_exile_yacht',
        module_name='003ebo',
        name="Exile's Upgraded Freighter",
        short_name='Exile Yacht',
        game_id='k2',
        unlock_cost=4000,
        discount_cost=1000,
        crafter_discount=True,
        blurb='KotOR II upgraded Ebon Hawk refit with specialist engineering bay.',
    ),
    ShipHullSpec(
        key='ship_leviathan_cmd',
        zone_id='ship_leviathan_cmd',
        module_name='lev_m40ab',
        name='Leviathan Capital Command Deck',
        short_name='Leviathan Cmd',
        game_id='k1',
        unlock_cost=6000,
        discount_cost=2200,
        faction_ids=('sith_academy', 'mandalorians'),
        min_rep=200,
        blurb='Massive Sith Interdictor dreadnought bridge & war-room flagship.',
    ),
    ShipHullSpec(
        key='ship_harbinger',
        zone_id='ship_harbinger',
        module_name='151har',
        name='Republic Harbinger Warship',
        short_name='Harbinger',
        game_id='k2',
        unlock_cost=6500,
        discount_cost=2500,
        faction_ids=('republic_fleet', 'jedi_order'),
        min_rep=200,
        blurb='Heavy Hammerhead Republic warship command deck with orbital bays.',
    ),
    ShipHullSpec(
        key='ship_peragus_station',
        zone_id='ship_peragus_station',
        module_name='101per',
        name='Peragus Orbital Fleet Station',
        short_name='Orbital Station',
        game_id='k2',
        unlock_cost=7500,
        discount_cost=3000,
        crafter_discount=True,
        blurb='Industrial orbital homestead & deep-space refinery command station.',
    ),
)

EXTRA_SHIP_ZONES: tuple[SandboxZoneSpec, ...] = (
    SandboxZoneSpec(
        'ship_corvette',
        'Republic Corvette',
        'Republic Hammerhead Corvette — Command Deck',
        'ship',
        'Interior',
        'Mobile phased Republic Hammerhead base with Galaxy Map, Galactic Vault, and Workbench.',
        module_name='end_m01aa',
        is_hub=True,
        is_safe_zone=True,
        game_id='k1',
    ),
    SandboxZoneSpec(
        'ship_sith_cruiser',
        'Sith Cruiser',
        'Sith Interdictor Cruiser — Command Bay',
        'ship',
        'Interior',
        'Mobile phased Sith Interdictor command hull with Galaxy Map, Galactic Vault, and Workbench.',
        module_name='lev_m40aa',
        is_hub=True,
        is_safe_zone=True,
        game_id='k1',
    ),
    SandboxZoneSpec(
        'ship_exile_yacht',
        'Exile Freighter',
        "Exile's Freighter — Refit Interior",
        'ship',
        'Interior',
        'Upgraded KotOR II phased starship base with Galaxy Map, Galactic Vault, and Workbench.',
        module_name='003ebo',
        is_hub=True,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        'ship_leviathan_cmd',
        'Leviathan Command',
        'Leviathan Capital Command Deck — Bridge',
        'ship',
        'Interior',
        'Staged Sith dreadnought bridge flagship with Galaxy Map, Galactic Vault, Workbench, and Crew Ops.',
        module_name='lev_m40ab',
        is_hub=True,
        is_safe_zone=True,
        game_id='k1',
    ),
    SandboxZoneSpec(
        'ship_harbinger',
        'Harbinger Warship',
        'Republic Harbinger Warship — Command Deck',
        'ship',
        'Interior',
        'Staged Republic warship flagship with Galaxy Map, Galactic Vault, Workbench, and Crew Ops.',
        module_name='151har',
        is_hub=True,
        is_safe_zone=True,
        game_id='k2',
    ),
    SandboxZoneSpec(
        'ship_peragus_station',
        'Orbital Station',
        'Peragus Orbital Fleet Station — Operations',
        'ship',
        'Interior',
        'Deep-space orbital industrial homestead station with Galaxy Map, Galactic Vault, and Workbench.',
        module_name='101per',
        is_hub=True,
        is_safe_zone=True,
        game_id='k2',
    ),
)

SHIP_HULL_BY_KEY: dict[str, ShipHullSpec] = {h.key: h for h in SHIP_HULLS}
SHIP_HULL_BY_ZONE_ID: dict[str, ShipHullSpec] = {h.zone_id: h for h in SHIP_HULLS}
SHIP_ZONE_IDS: frozenset[str] = frozenset(h.zone_id for h in SHIP_HULLS)
SHIP_HULL_ALIASES: dict[str, str] = {
    'ebon': 'ship_ebon_hawk',
    'hawk': 'ship_ebon_hawk',
    'ebon_hawk': 'ship_ebon_hawk',
    'ebo_m12aa': 'ship_ebon_hawk',
    'corvette': 'ship_corvette',
    'hammerhead': 'ship_corvette',
    'republic': 'ship_corvette',
    'endar': 'ship_corvette',
    'end_m01aa': 'ship_corvette',
    'cruiser': 'ship_sith_cruiser',
    'interdictor': 'ship_sith_cruiser',
    'sith': 'ship_sith_cruiser',
    'leviathan': 'ship_sith_cruiser',
    'shuttle': 'ship_sith_cruiser',
    'lev_m40aa': 'ship_sith_cruiser',
    'yacht': 'ship_exile_yacht',
    'exile': 'ship_exile_yacht',
    'freighter': 'ship_exile_yacht',
    '003ebo': 'ship_exile_yacht',
    'leviathan_cmd': 'ship_leviathan_cmd',
    'lev_m40ab': 'ship_leviathan_cmd',
    'dreadnought': 'ship_leviathan_cmd',
    'command': 'ship_leviathan_cmd',
    'flagship': 'ship_leviathan_cmd',
    'harbinger': 'ship_harbinger',
    '151har': 'ship_harbinger',
    'warship': 'ship_harbinger',
    'peragus': 'ship_peragus_station',
    'station': 'ship_peragus_station',
    '101per': 'ship_peragus_station',
}


def is_ship_zone(zone_id: str | None) -> bool:
    return str(zone_id or '').strip().lower() in SHIP_ZONE_IDS


def resolve_ship_hull(query: str) -> ShipHullSpec | None:
    clean = ' '.join(str(query or '').strip().lower().split())
    if not clean:
        return None
    slug = clean.replace('-', '_').replace(' ', '_')
    if slug in SHIP_HULL_BY_KEY:
        return SHIP_HULL_BY_KEY[slug]
    if clean in SHIP_HULL_BY_ZONE_ID:
        return SHIP_HULL_BY_ZONE_ID[clean]
    if slug in SHIP_HULL_ALIASES:
        return SHIP_HULL_BY_KEY.get(SHIP_HULL_ALIASES[slug])
    for hull in SHIP_HULLS:
        if len(clean) >= 3 and (
            clean in hull.key or clean in hull.name.lower() or clean in hull.short_name.lower()
        ):
            return hull
    return None


def available_ship_hulls(galaxy_mode: str = 'k1', root=None) -> tuple[ShipHullSpec, ...]:
    mode = normalize_galaxy_mode(galaxy_mode)
    out = []
    for hull in SHIP_HULLS:
        if mode == 'k1' and hull.game_id != 'k1':
            continue
        if mode == 'k2' and hull.game_id != 'k2':
            continue
        if root is not None and not zone_installed(root, hull.zone_id):
            continue
        out.append(hull)
    return tuple(out)
CONTESTABLE_ZONE_KINDS = ('frontier', 'contested', 'wilds')
UNTAMED_WILDS_ZONES: frozenset[str] = frozenset(('tar_m05aa', 'unk_m41aa', 'korr_m36aa', '401dxn'))
CONTESTABLE_WARFRONT_ZONES: frozenset[str] = frozenset((
    'tar_m03aa', 'tat_m18aa', 'manm27aa', 'kas_m24aa', 'danm14aa', '303nar', '502ond',
))


def contestable_zone_specs(galaxy_mode: str = 'k1') -> tuple[SandboxZoneSpec, ...]:
    """Return all Strategic Warfront open-world conquest zones active for `galaxy_mode`."""
    mode = str(galaxy_mode or 'k1').strip().lower()
    out = []
    for z in SANDBOX_ZONES:
        if z.kind not in CONTESTABLE_ZONE_KINDS or z.is_safe_zone:
            continue
        if z.zone_id in UNTAMED_WILDS_ZONES or z.zone_id not in CONTESTABLE_WARFRONT_ZONES:
            continue
        if mode == 'k1' and z.game_id != 'k1':
            continue
        if mode == 'k2' and z.game_id != 'k2':
            continue
        out.append(z)
    return tuple(out)

PLANET_SPACEPORT = {
    'Manaan': 'manm26ad',
    'Tatooine': 'tat_m17ab',
    'Dantooine': 'danm13',
    'Mandalore Sector': 'liv_m99aa',
    'Korriban': 'korr_m33aa',
    'Kashyyyk': 'kas_m22aa',
    'Taris': 'tar_m02aa',
    'Lehon': 'unk_m41aa',
    'Peragus': '101per',
    'Nar Shaddaa': '301nar',
    'Telos': '201tel',
    'Dxun': '401dxn',
    'Onderon': '501ond',
    'Dantooine K2': '601dan',
    'Korriban K2': '701kor',
    'Malachor V': '901mal',
}

PLANET_HUNTING_ZONE = {
    'Korriban': 'korr_m36aa',
    'Dantooine': 'danm14aa',
    'Taris': 'tar_m03aa',
    'Tatooine': 'tat_m18aa',
    'Manaan': 'manm27aa',
    'Kashyyyk': 'kas_m24aa',
    'Lehon': 'unk_m41aa',
    'Mandalore Sector': 'unk_m41aa',
    'Peragus': '303nar',
    'Nar Shaddaa': '303nar',
    'Telos': '303nar',
    'Dxun': '401dxn',
    'Onderon': '502ond',
    'Dantooine K2': '303nar',
    'Korriban K2': '701kor',
    'Malachor V': '901mal',
}

STARTING_WORLDS = (
    dict(zone_id='korr_m33aa', planet='Korriban', label='Korriban — Dreshdae & Sith Academy',
         hunting_zone='korr_m36aa', faction_hint='Sith / Dark Side', game_id='k1',
         blurb='Start beside the Sith Colony docks and march straight into the Valley of Dark Lords.'),
    dict(zone_id='danm13', planet='Dantooine', label='Dantooine — Jedi Enclave',
         hunting_zone='danm14aa', faction_hint='Jedi / Republic', game_id='k1',
         blurb='Begin at the Jedi Enclave starport overlooking the Kath-hound plains.'),
    dict(zone_id='tar_m02aa', planet='Taris', label='Taris — Upper City Promenade',
         hunting_zone='tar_m03aa', faction_hint='Mercenary / Swoop', game_id='k1',
         blurb='Start in the Upper City metropolis above the Lower City gang streets and sewers.'),
    dict(zone_id='tat_m17ab', planet='Tatooine', label='Tatooine — Docking Bay',
         hunting_zone='tat_m18aa', faction_hint='Bounty Guild / Czerka', game_id='k1',
         blurb='Touch down at Anchorhead Docking Bay steps from the streets, Bounty Guild, and Dune Sea.'),
    dict(zone_id='manm26ad', planet='Manaan', label='Manaan — Docking Bay',
         hunting_zone='manm27aa', faction_hint='Republic / GenoHaradan', game_id='k1',
         blurb='Touch down at Ahto Docking Bay beside West Central, Ahto West, and the Republic Embassy.'),
    dict(zone_id='kas_m22aa', planet='Kashyyyk', label='Kashyyyk — Czerka Landing Port',
         hunting_zone='kas_m24aa', faction_hint='Wookiee / Frontier', game_id='k1',
         blurb='Start high in the wroshyr canopy with rapid transit down to the Shadowlands.'),
    dict(zone_id='liv_m99aa', planet='Mandalore Sector', label='Mandalore Sector — Yavin Orbital Station',
         hunting_zone='unk_m41aa', faction_hint='Mandalorian / Crusader', game_id='k1',
         blurb='Begin aboard Suvam Tan and Canderous Ordo-aligned orbital war station with rapid drops to Rakata Prime.'),
    dict(zone_id='unk_m41aa', planet='Lehon', label='Lehon — Rakata Prime Beach',
         hunting_zone='unk_m41aa', faction_hint='Rakata Frontier / Star Forge', game_id='k1',
         blurb='Land directly on the tropical Unknown World coast outside the Temple of the Ancients.'),
)
K2_STARTING_WORLDS = (
    dict(zone_id='101per', planet='Peragus', label='Peragus — Mining Facility Docks',
         hunting_zone='303nar', faction_hint='Republic Exile (K2)', game_id='k2',
         blurb='Start aboard the Peragus II mining station overlooking the asteroid drift.'),
    dict(zone_id='201tel', planet='Telos', label='Telos — Citadel Station Promenade',
         hunting_zone='303nar', faction_hint='Republic Restoration (K2)', game_id='k2',
         blurb='Begin aboard Citadel Station above ruined Telos IV beside Czerka & TSF brokers.'),
    dict(zone_id='301nar', planet='Nar Shaddaa', label='Nar Shaddaa — Refugee Landing Pad',
         hunting_zone='303nar', faction_hint='Smuggler / Exchange (K2)', game_id='k2',
         blurb='Start on the smuggler-moon docks with rapid access to the Refugee Sector hunting lanes.'),
    dict(zone_id='401dxn', planet='Dxun', label='Dxun — Jungle & Mandalorian Outpost',
         hunting_zone='401dxn', faction_hint='Mandalorian Clan / Wilds (K2)', game_id='k2',
         blurb='Drop straight into the monsoon jungle among Cannoks, Bomas, and Mandalorian clans.'),
    dict(zone_id='501ond', planet='Onderon', label='Onderon — Iziz Spaceport',
         hunting_zone='502ond', faction_hint='Royalists / Mandalorian (K2)', game_id='k2',
         blurb='Land at the guarded Iziz Spaceport gate overlooking Onderon\'s contested Merchant Quarter.'),
    dict(zone_id='601dan', planet='Dantooine K2', label='Dantooine (K2) — Khoonda Landing Pad',
         hunting_zone='303nar', faction_hint='Khoonda Militia (K2)', game_id='k2',
         blurb='Touch down on Khoonda plains beside salvage brokers rebuilding the ruined Enclave.'),
    dict(zone_id='701kor', planet='Korriban K2', label='Korriban (K2) — Ruined Dreshdae & Valley',
         hunting_zone='701kor', faction_hint='Sith Ruins / Looter (K2)', game_id='k2',
         blurb='Step into post-war Korriban amid abandoned Sith tombs and dark-side scavengers.'),
    dict(zone_id='901mal', planet='Malachor V', label='Malachor V — Shattered Surface',
         hunting_zone='901mal', faction_hint='Sith Triumvirate / Core (K2)', game_id='k2',
         blurb='Begin on the lightning-scoured crags of Malachor V beneath Trayus Academy.'),
)
ALL_STARTING_WORLDS = STARTING_WORLDS + K2_STARTING_WORLDS
STARTING_WORLD_BY_ID = {w['zone_id']: w for w in ALL_STARTING_WORLDS}


def normalize_galaxy_mode(mode: str | None) -> str:
    low = str(mode or 'k1').strip().lower()
    if low in ('k1', 'k2', 'combined'):
        return low
    return 'k1'


def parse_server_invite(raw_address: str) -> tuple[str, str]:
    """Split optional trailing `|<galaxy_mode>` invite suffix (`k1`, `k2`, or `combined`) from server endpoint."""
    raw = str(raw_address or '').strip()
    if '|' in raw:
        addr_part, suffix = raw.rsplit('|', 1)
        cand = suffix.strip().lower()
        if cand in ('k1', 'k2', 'combined') and addr_part.strip():
            return addr_part.strip(), cand
    return raw, ''


def zones_for_galaxy_mode(galaxy_mode: str = 'k1') -> tuple[SandboxZoneSpec, ...]:
    mode = normalize_galaxy_mode(galaxy_mode)
    if mode == 'combined':
        return SANDBOX_ZONES
    if mode == 'k2':
        return tuple(z for z in SANDBOX_ZONES if z.game_id == 'k2')
    return tuple(z for z in SANDBOX_ZONES if z.game_id == 'k1')


def starting_worlds_for_mode(galaxy_mode: str = 'k1') -> tuple[dict, ...]:
    mode = normalize_galaxy_mode(galaxy_mode)
    if mode == 'combined':
        return ALL_STARTING_WORLDS
    if mode == 'k2':
        return K2_STARTING_WORLDS
    return STARTING_WORLDS

ZONE_BY_ID = {z.zone_id: z for z in (SANDBOX_ZONES + EXTRA_SHIP_ZONES)}

ZONE_ALIASES = {
    'ebon hawk': 'ebo_m12aa',
    'ebon_hawk': 'ebo_m12aa',
    'ebon': 'ebo_m12aa',
    'hawk': 'ebo_m12aa',
    'ship': 'ebo_m12aa',
    'flashpoint': 'fp_enclave',
    'enclave siege': 'fp_enclave',
    'fp_enclave': 'fp_enclave',
    'hub': 'manm26ad',
    'spaceport': 'manm26ad',
    'ahto': 'manm26ad',
    'docking bay': 'manm26ad',
    'dantooine': 'danm13',
    'dantooine plains': 'danm14aa',
    'courtyard': 'danm14aa',
    'enclave': 'danm13',
    'jedi enclave': 'danm13',
    'jedi temple': 'danm13',
    'taris': 'tar_m02aa',
    'upper city': 'tar_m02aa',
    'upper city north': 'tar_m02ab',
    'upper city south': 'tar_m02ac',
    'tar_m02ab': 'tar_m02ab',
    'tar_m02ac': 'tar_m02ac',
    'lower city': 'tar_m03aa',
    'cantina': 'tar_m02ae',
    'sewers': 'tar_m05aa',
    'lower sewers': 'tar_m05aa',
    'hidden beks': 'tar_m11aa',
    'hidden bek base': 'tar_m11aa',
    'beks': 'tar_m11aa',
    'black vulkars': 'tar_m10aa',
    'black vulkar base': 'tar_m10aa',
    'vulkars': 'tar_m10aa',
    'exchange': 'tar_m08aa',
    'the exchange': 'tar_m08aa',
    'davik': 'tar_m08aa',
    'tatooine': 'tat_m17ab',
    'tatooine bay': 'tat_m17ab',
    'tat_m17ab': 'tat_m17ab',
    'anchorhead': 'tat_m17aa',
    'hunting lodge': 'tat_m17ad',
    'bounty': 'tat_m17ad',
    'bounty hunters': 'tat_m17ad',
    'czerka': 'tat_m17ag',
    'dune sea': 'tat_m18aa',
    'sand people': 'tat_m20aa',
    'tusken': 'tat_m20aa',
    'korriban': 'korr_m33aa',
    'dreshdae': 'korr_m33aa',
    'valley gate': 'korr_m33ab',
    'korr_m33ab': 'korr_m33ab',
    'sith academy': 'korr_m35aa',
    'academy': 'korr_m35aa',
    'valley': 'korr_m36aa',
    'valley of dark lords': 'korr_m36aa',
    'kashyyyk': 'kas_m22aa',
    'great walkway': 'kas_m22ab',
    'kas_m22ab': 'kas_m22ab',
    'wookiee': 'kas_m23aa',
    'rwookrrorro': 'kas_m23aa',
    'manaan': 'manm26ad',
    'manm26ad': 'manm26ad',
    'west central': 'manm26ac',
    'manm26ac': 'manm26ac',
    'ahto west': 'manm26aa',
    'manaan sith base': 'manm27aa',
    'sith base': 'manm27aa',
    'kashyyyk shadowlands': 'kas_m24aa',
    'shadowlands': 'kas_m24aa',
    'upper shadowlands': 'kas_m24aa',
    'genoharadan': 'manm26ab',
    'ahto east': 'manm26ab',
    'republic': 'manm26ae',
    'republic fleet': 'manm26ae',
    'embassy': 'manm26ae',
    'lehon': 'unk_m41aa',
    'rakata': 'unk_m41aa',
    'mandalore': 'liv_m99aa',
    'mandalorian': 'liv_m99aa',
    'mandalorians': 'liv_m99aa',
    'war station': 'liv_m99aa',
    'yavin': 'liv_m99aa',
    'nar shaddaa': '301nar',
    'narshaddaa': '301nar',
    'nar': '301nar',
    '301nar': '301nar',
    'nar docks': '303nar',
    'refugee sector': '303nar',
    '303nar': '303nar',
    'telos': '201tel',
    'citadel': '201tel',
    '201tel': '201tel',
    'telos entertainment': '202tel',
    '202tel': '202tel',
    'dxun': '401dxn',
    '401dxn': '401dxn',
    'dxun camp': '402dxn',
    'mandalorian camp': '402dxn',
    '402dxn': '402dxn',
    'onderon': '501ond',
    'iziz': '501ond',
    '501ond': '501ond',
    'merchant quarter': '502ond',
    '502ond': '502ond',
    'peragus': '101per',
    '101per': '101per',
    'khoonda': '601dan',
    'dantooine k2': '601dan',
    '601dan': '601dan',
    'khoonda hall': '602dan',
    '602dan': '602dan',
    'korriban k2': '701kor',
    '701kor': '701kor',
    'malachor surface': '901mal',
    'malachor v': '901mal',
    '901mal': '901mal',
    'ravager': 'raid_ravager',
    'nihilus': 'raid_ravager',
    'darth nihilus': 'raid_ravager',
    'raid_ravager': 'raid_ravager',
    'trayus': 'raid_trayus',
    'malachor': 'raid_trayus',
    'sion': 'raid_trayus',
    'traya': 'raid_trayus',
    'raid_trayus': 'raid_trayus',
    'revan': 'raid_revan',
    'darth revan': 'raid_revan',
    'secret tomb': 'raid_revan',
    '711kor': 'raid_revan',
    'raid_revan': 'raid_revan',
    'leviathan': 'raid_leviathan',
    'raid_leviathan': 'raid_leviathan',
    'saul karath': 'raid_leviathan',
    'star forge': 'raid_star_forge',
    'starforge': 'raid_star_forge',
    'raid_star_forge': 'raid_star_forge',
    'malak': 'raid_star_forge',
}

# Progression level bands: pure K1 stays 1..20; K2/Combined uses a 1..42 planet ladder + Lv 50 raids.
ZONE_LEVEL_BANDS_K1 = {
    'tar_m03aa': 5, 'tar_m05aa': 7, 'danm14aa': 10, 'tat_m18aa': 13,
    'kas_m22ab': 14, 'kas_m24aa': 15, 'manm27aa': 16, 'korr_m36aa': 18, 'unk_m41aa': 20,
    'fp_enclave': 10, 'raid_leviathan': 15, 'raid_star_forge': 20,
}
ZONE_LEVEL_BANDS_COMBINED = {
    'tar_m03aa': 8, 'tar_m05aa': 11, '101per': 12, 'danm14aa': 14, '201tel': 14, 'fp_enclave': 16,
    'tat_m18aa': 20, '601dan': 22, 'kas_m22ab': 23, 'kas_m24aa': 24, '303nar': 26, 'manm27aa': 28,
    'korr_m36aa': 34, '502ond': 36, '701kor': 36, '401dxn': 38, 'unk_m41aa': 40, '901mal': 42,
    'raid_leviathan': 42, 'raid_star_forge': 50,
    'raid_ravager': 50, 'raid_trayus': 50, 'raid_revan': 50,
}


def zone_target_level(zone_id: str, galaxy_mode: str = 'k1') -> int:
    """Return authoritative target combat level for `zone_id` respecting galaxy mode isolation."""
    zid = str(zone_id or '').strip().lower()
    mode = normalize_galaxy_mode(galaxy_mode)
    if mode in ('k2', 'combined'):
        return int(ZONE_LEVEL_BANDS_COMBINED.get(zid, 24))
    return int(ZONE_LEVEL_BANDS_K1.get(zid, 10))


def resolve_starting_zone(raw: str) -> str | None:
    """Resolve a client starting-world selection (`zone_id`, planet alias, or `'choose'`) safely."""
    txt = ' '.join(str(raw or '').strip().lower().split())
    if not txt:
        return None
    if txt in ('choose', 'ask', 'menu'):
        return 'choose'
    if txt in STARTING_WORLD_BY_ID:
        return txt
    alias_zid = ZONE_ALIASES.get(txt)
    if alias_zid and alias_zid in STARTING_WORLD_BY_ID:
        return alias_zid
    for w in ALL_STARTING_WORLDS:
        if txt == w['planet'].lower():
            return w['zone_id']
    if len(txt) >= 3:
        for w in ALL_STARTING_WORLDS:
            if txt in w['label'].lower():
                return w['zone_id']
    z = resolve_zone(txt)
    if z and z.planet in PLANET_SPACEPORT:
        sp = PLANET_SPACEPORT[z.planet]
        if sp in STARTING_WORLD_BY_ID:
            return sp
    return None


def resolve_zone(query: str):
    """Resolve a zone ID, friendly alias, or 3+ char planet/label substring to a `SandboxZoneSpec`."""
    raw = ' '.join(str(query or '').strip().lower().split())
    if not raw:
        return None
    if raw in ZONE_BY_ID:
        return ZONE_BY_ID[raw]
    if raw in ZONE_ALIASES:
        return ZONE_BY_ID.get(ZONE_ALIASES[raw])
    if len(raw) < 3:
        return None
    for z in SANDBOX_ZONES + EXTRA_SHIP_ZONES:
        if raw in z.zone_id or raw in z.label.lower() or raw in z.planet.lower():
            return z
    return None


def same_planet_zones(zone_id: str) -> list[SandboxZoneSpec]:
    """Return other zones on the same planet, placing its Spaceport first."""
    cur = ZONE_BY_ID.get(str(zone_id or '').strip().lower())
    if cur is None or is_ship_zone(cur.zone_id) or cur.kind in ('flashpoint', 'raid'):
        return []
    spaceport_id = PLANET_SPACEPORT.get(cur.planet, '')
    out = [z for z in SANDBOX_ZONES if z.planet == cur.planet and z.zone_id != cur.zone_id]
    out.sort(key=lambda z: (0 if z.zone_id == spaceport_id else 1, 0 if z.is_hub else 1, z.zone_id))
    return out


def validate_travel_route(from_zone_id: str, to_zone_id: str) -> tuple[bool, str]:
    """Enforce realistic KOTOR travel: cross-planet travel requires boarding a phased starship hull."""
    fz = ZONE_BY_ID.get(str(from_zone_id or '').strip().lower())
    tz = ZONE_BY_ID.get(str(to_zone_id or '').strip().lower())
    if fz is None or tz is None:
        return (False, 'unknown_zone')
    if fz.zone_id == tz.zone_id:
        return (False, 'already_here')
    spaceports = set(PLANET_SPACEPORT.values())
    if is_ship_zone(fz.zone_id) and is_ship_zone(tz.zone_id):
        return (True, 'ship_transfer')
    if is_ship_zone(tz.zone_id):
        if fz.zone_id in spaceports or fz.kind in ('flashpoint', 'raid'):
            return (True, 'board_ebon_hawk')
        return (False, 'need_spaceport')
    if is_ship_zone(fz.zone_id):
        if tz.zone_id in spaceports or tz.kind in ('flashpoint', 'raid'):
            return (True, 'disembark_ebon_hawk')
        return (False, 'ship_lands_at_spaceport')
    if fz.planet == tz.planet:
        return (True, 'same_planet')
    return (False, 'need_ebon_hawk')


def ebon_hawk_phase_id(*, party_id: int = 0, player_name: str = '') -> int:
    """Deterministic non-zero Ebon Hawk instance phase ID.

    Parties share `1..999_999` (matching their `party_id` so the leader and
    every party member walk onto the same Ebon Hawk); solo travellers receive
    an isolated private phase `>= 1_000_000`.
    """
    pid = int(party_id or 0)
    if pid > 0:
        return max(1, min(999_999, pid))
    norm = str(player_name or '').strip().lower().encode('utf-8')
    return 1_000_000 + (zlib.crc32(norm) % 1_000_000_000)

# Distinct lore-appropriate player/traveller roster (supports up to MAX_TOTAL_BOTS)
BOT_PERSONAS = (
    ('Kira Valen', 'guardian', 'Measured, watchful padawan who tracks blade footwork more than gossip.', 'jedi'),
    ('Darth Vexor', 'guardian', 'Terse Dreshdae duelist always sizing up the nearest lightsaber hilt.', 'sith'),
    ('Jarek Antilles', 'scoundrel', 'Grinning Corellian pilot with two backup plans and zero respect for customs.', 'free'),
    ('Master Odan', 'consular', 'Calm scholar who watches weather patterns and local Force ripples.', 'jedi'),
    ('Nia Ordo', 'soldier', 'Mandalorian gun-for-hire keeping her blaster carbine tuned for trouble.', 'mandalorian'),
    ('Theron Ren', 'sentinel', 'Quiet shadow investigator hunting Sith datapads across Outer Rim hubs.', 'jedi'),
    ('Malakay', 'guardian', 'Brash Korriban acolyte eager to prove crimson steel beats Enclave poise.', 'sith'),
    ('Bryn Kestis', 'scout', 'Survey runner who maps fast exits before stepping into any cantina.', 'republic'),
    ('Talia Sunrider', 'consular', 'Patient healer checking wounded spacers whenever patrols get rough.', 'jedi'),
    ('Kael Thorne', 'sentinel', 'Cynical former Republic officer who traded uniform brass for dark iron.', 'sith'),
    ('Dex Carbine', 'soldier', 'Square-jawed trooper treating every spaceport plaza like a perimeter post.', 'republic'),
    ('Sera Shan', 'guardian', 'Energetic Enclave sparring partner who greets strangers with a half-bow.', 'jedi'),
    ('Voss Kryze', 'scoundrel', 'Mandalorian information broker trading hyperspace rumours for good Pazaak stakes.', 'mandalorian'),
    ('Maren Locke', 'scout', 'Dry-humored pathfinder hauling spare medpacs across dusty starports.', 'republic'),
    ('Corvus Nihl', 'consular', 'Soft-spoken red-blade wanderer testing whether Jedi still hold nerve.', 'sith'),
    ('Lira Vos', 'sentinel', 'Practical sentinel watching spaceport traffic with keen awareness.', 'jedi'),
    ('Renn Tano', 'guardian', 'Young blade adept wandering frontiers looking for worthy sparring bouts.', 'jedi'),
    ('Dax Solo', 'scoundrel', 'Cocky smuggler leaning on invisible credit accounts and fast feet.', 'free'),
    ('Hela Marr', 'sentinel', 'Sharp-tongued acolyte scornful of bureaucracy and small talk alike.', 'sith'),
    ('Bram Organa', 'soldier', 'Alderaanian guard keeping watch between docking bay and cantina steps.', 'republic'),
    ('Yuna Nomi', 'consular', 'Serene consular who prefers quiet diplomacy until lightning starts flying.', 'jedi'),
    ('Garrick Fenn', 'scout', 'Veteran Mandalorian tracker accustomed to Dune Sea storms and canopy rain.', 'mandalorian'),
    ('Zayne Koon', 'sentinel', 'Curious wanderer collecting spacer stories from Taris to Manaan.', 'jedi'),
    ('Torin Vizsla', 'soldier', 'Armored Mandalorian mercenary looking for high-stakes duels or honest coin.', 'mandalorian'),
)


def sanitize_player_name(name):
    cleaned = SAFE_NAME_RE.sub('', ' '.join(str(name or '').split())).strip()
    return (cleaned[:24].strip() or DEFAULT_PLAYER_NAME)


def zone_installed(root, zone_id):
    if not root:
        return True
    base = Path(root)
    key = str(zone_id or '').strip().lower()
    spec = ZONE_BY_ID.get(key)
    mod_id = spec.engine_module if spec is not None else key
    game_id = spec.game_id if spec is not None else 'k1'
    low_name = base.name.lower()
    if low_name == 'test-install':
        ws_root = base.parent
    elif low_name == 'k2' and base.parent.name.lower() == 'games':
        ws_root = base.parent.parent
    else:
        ws_root = base
    if game_id == 'k2':
        for cand in (ws_root / 'games' / 'k2' / 'Modules', ws_root / 'games' / 'k2' / 'modules'):
            if cand.is_dir():
                return (cand / f'{mod_id}.rim').is_file()
        if (base / 'swkotor2.exe').is_file() or (base / 'swkotor2.ini').is_file():
            for cand in (base / 'Modules', base / 'modules'):
                if cand.is_dir():
                    return (cand / f'{mod_id}.rim').is_file()
            return False
        if not (ws_root / 'test-install').is_dir() and not (base / 'modules').is_dir():
            return True
        if not (ws_root / 'test-install').is_dir() and (base / 'modules').is_dir():
            return (base / 'modules' / f'{mod_id}.rim').is_file()
        return False
    k1_mods = ws_root / 'test-install' / 'modules'
    if k1_mods.is_dir():
        return (k1_mods / f'{mod_id}.rim').is_file()
    if (base / 'swkotor2.exe').is_file() or (base / 'swkotor2.ini').is_file():
        return False
    if (base / 'modules').is_dir():
        return (base / 'modules' / f'{mod_id}.rim').is_file()
    return True


def launcher_catalog(root=None, *, galaxy_mode='k1'):
    """Return sandbox options cleanly structured for the Unified Launcher JSON snapshot."""
    mode = normalize_galaxy_mode(galaxy_mode)
    return dict(
        classes=[dict(key=c.key, label=c.label, faction=c.faction, alignment=c.alignment, blurb=c.blurb)
                 for c in SANDBOX_CLASSES]
        + [dict(key='random', label='Random Class (Surprise Me)', faction='any', alignment=50,
                blurb='Picks one of the seven Jedi, Sith, Soldier, Scoundrel, or Scout loadouts at drop-in.')],
        prestige_classes=[
            dict(key=p['key'], class_id=p['class_id'], label=p['label'], blurb=p['blurb'])
            for p in PRESTIGE_CLASS_SPECS.values()
        ],
        zones=[dict(id=z.zone_id, planet=z.planet, label=z.label, kind=z.kind, weather=z.weather,
                    blurb=z.blurb, installed=zone_installed(root, z.zone_id),
                    is_hub=bool(z.is_hub), is_safe_zone=bool(z.is_safe_zone), game_id=z.game_id)
               for z in SANDBOX_ZONES]
        + [dict(id='random', planet='Random', label='Random Planet / City', kind='any', weather='Dynamic',
                blurb='Drops you onto a random planet plaza, cantina, or frontier wilderness.', installed=True,
                is_hub=False, is_safe_zone=False, game_id='k1')],
        starting_worlds=list(starting_worlds_for_mode(mode)),
        k1_starting_worlds=list(STARTING_WORLDS),
        k2_starting_worlds=list(K2_STARTING_WORLDS),
        bot_presets=[
            dict(count=16, label='16 AI Travellers (8 Local + 8 Off-World)'),
            dict(count=12, label='12 AI Travellers (6 Local + 6 Off-World)'),
            dict(count=8, label='8 AI Travellers (4 Local + 4 Off-World)'),
            dict(count=0, label='0 Bots (Solo Sandbox)'),
        ],
        defaults=dict(
            player_name=DEFAULT_PLAYER_NAME,
            class_key='soldier',
            zone_id=DEFAULT_HUB_ZONE_ID,
            bot_count=DEFAULT_TOTAL_BOTS,
        ),
    )


def resolve_player_selection(class_key='soldier', zone_id=DEFAULT_HUB_ZONE_ID, *, root=None, seed=None):
    """Resolve `'random'` or explicit class & starting zone keys cleanly."""
    rng = random.Random(seed)
    ck = str(class_key or 'soldier').strip().lower()
    if ck == 'random' or ck not in CLASS_BY_KEY:
        cls = rng.choice(SANDBOX_CLASSES)
    else:
        cls = CLASS_BY_KEY[ck]

    zk = str(zone_id or DEFAULT_HUB_ZONE_ID).strip().lower()
    installed_zones = [z for z in SANDBOX_ZONES if zone_installed(root, z.zone_id)] or list(SANDBOX_ZONES)
    if zk == 'random' or zk not in ZONE_BY_ID:
        zone = rng.choice(installed_zones)
    else:
        zone = ZONE_BY_ID[zk]
    return cls, zone


def generate_galaxy_roster(total_bots=DEFAULT_TOTAL_BOTS, active_zone=DEFAULT_HUB_ZONE_ID, *,
                           local_count=DEFAULT_LOCAL_BOTS, seed=None, root=None, galaxy_mode='k1'):
    """Create `total_bots` distinct bot profiles; up to `local_count` spawn locally, rest simulate off-world."""
    total = max(0, min(MAX_TOTAL_BOTS, int(total_bots)))
    if total == 0:
        return []
    local_target = min(total, max(1, int(local_count)))
    rng = random.Random(seed)

    indices = list(range(len(BOT_PERSONAS)))
    rng.shuffle(indices)
    pool = zones_for_galaxy_mode(galaxy_mode)
    installed_zones = [z.zone_id for z in pool if zone_installed(root, z.zone_id)] or [z.zone_id for z in pool]
    other_zones = [zid for zid in installed_zones if zid != active_zone] or [active_zone]

    # Ensure faction mix locally if total >= 2 (at least one Jedi + one Sith/martial when available)
    ordered = []
    if local_target >= 2:
        jedi_idx = [i for i in indices if BOT_PERSONAS[i][3] == 'jedi']
        sith_idx = [i for i in indices if BOT_PERSONAS[i][3] == 'sith']
        chosen = []
        if jedi_idx:
            chosen.append(jedi_idx[0])
        if sith_idx and sith_idx[0] not in chosen:
            chosen.append(sith_idx[0])
        ordered.extend(chosen)
        ordered.extend(i for i in indices if i not in chosen)
    else:
        ordered = indices

    roster = []
    for slot_idx in range(total):
        name, cls_key, bio, bot_faction = BOT_PERSONAS[ordered[slot_idx % len(ordered)]]
        suffix = f' {slot_idx // len(BOT_PERSONAS) + 1}' if slot_idx >= len(BOT_PERSONAS) else ''
        full_name = name + suffix
        is_local = slot_idx < local_target
        home_zone = active_zone if is_local else rng.choice(other_zones)
        digest = hashlib.sha1(full_name.encode('utf-8')).hexdigest()[:6]
        tag = f'p2legend_sbx{slot_idx:02d}_{digest}'
        roster.append(dict(
            slot=slot_idx,
            tag=tag,
            name=full_name,
            class_key=cls_key,
            faction=bot_faction,
            bio=bio,
            zone_id=home_zone,
            is_local=is_local,
        ))
    return roster


def _try_equip_candidates(host, target_id, slot_name, candidates, *, give_to_id=None):
    """Give + equip the first candidate blueprint that succeeds for `target_id`."""
    giver = int(give_to_id if give_to_id is not None else target_id)
    for tpl in candidates:
        try:
            host.cmd(f'giveloot {giver} {tpl}')
            host.cmd(f'equipslot {tpl} {slot_name} @{int(target_id)}')
            return tpl
        except RuntimeError:
            continue
    return None


KIT_ITEM_FALLBACKS = {
    'g_i_frarmbnds01': 'a_shield_01',
}


def _apply_build_to_actor(host, actor_id, spec: SandboxClassSpec, *, give_to_id=None, grant_xp_gold=False):
    """Apply feats, Force powers, alignment, FP, and equipment with guaranteed `selectleader` restoration."""
    cid = int(actor_id)
    try:
        host.cmd(f'selectobjectbyid {cid}')
        host.cmd(f'setalign {int(spec.alignment)}')
        for feat_id in spec.feats:
            host.cmd(f'addfeat {int(feat_id)}')
        for spell_id in spec.spells:
            host.cmd(f'addspell {int(spell_id)}')
        if grant_xp_gold:
            if spec.xp > 0:
                host.cmd(f'givexp {int(spec.xp)}')
            if spec.credits > 0:
                host.cmd(f'givegold {int(spec.credits)}')
        if spec.fp > 0:
            host.cmd(f'setvitals hp=999 fp={int(spec.fp)} @{cid}')
        else:
            host.cmd(f'setvitals hp=999 @{cid}')
    finally:
        try:
            host.cmd('selectleader')
        except RuntimeError:
            pass
    if grant_xp_gold:
        try:
            host.cmd('closescreen')
        except RuntimeError:
            pass

    equipped_armor = _try_equip_candidates(host, cid, 'body', spec.armor_candidates, give_to_id=give_to_id)
    equipped_weapon = _try_equip_candidates(host, cid, 'rightweapon', spec.weapon_candidates, give_to_id=give_to_id)
    giver = int(give_to_id if give_to_id is not None else cid)
    kit_granted = []
    for item_tpl in spec.kit:
        try:
            host.cmd(f'giveloot {giver} {item_tpl}')
            kit_granted.append(item_tpl)
        except RuntimeError:
            fb_tpl = KIT_ITEM_FALLBACKS.get(item_tpl)
            if fb_tpl:
                try:
                    host.cmd(f'giveloot {giver} {fb_tpl}')
                    kit_granted.append(fb_tpl)
                except RuntimeError:
                    pass
    return dict(armor=equipped_armor, weapon=equipped_weapon, kit=kit_granted)


def equip_player_sandbox(host, player_id, spec: SandboxClassSpec):
    """Equip the player character with full starting class feats, Force powers, gear, XP, and credits."""
    gear = _apply_build_to_actor(host, player_id, spec, give_to_id=player_id, grant_xp_gold=True)
    return dict(class_key=spec.key, label=spec.label, **gear)


def spawn_and_equip_bot(host, bot_entry, *, bridge=None):
    """Spawn a sandbox bot via `cooplegend` using base-legal items, then upgrade feats/spells/gear."""
    spec = CLASS_BY_KEY[bot_entry['class_key']]
    spawn_payload = dict(
        name=bot_entry['name'],
        tag=bot_entry['tag'],
        class_slot=spec.class_slot,
        alignment=spec.alignment,
        armor_tpl='g_a_clothes01',
        weapon_tpl='g_w_vbroswrd01',
    )
    if bridge is not None:
        res = bridge.spawn_legend(spawn_payload)
    else:
        import base64
        encoded = base64.b64encode(json.dumps(spawn_payload, ensure_ascii=False).encode('utf-8')).decode('ascii')
        res = host.state(f'cooplegend {encoded}')
    bot_id = int(res['id'])
    try:
        host.cmd(f'setvitals hp=120 fp={int(spec.fp)} @{bot_id}')
    except RuntimeError:
        pass
    gear = _apply_build_to_actor(host, bot_id, spec, give_to_id=bot_id, grant_xp_gold=False)
    return dict(id=bot_id, tag=str(res.get('tag') or bot_entry['tag']), position=res.get('position'), **gear)


def discover_anchors(nearby, leader_pos):
    """Derive deduplicated walkable plaza/corridor coordinates from live area objects + radial fallback."""
    anchors = []
    seen = []

    def add_point(pos):
        if not (isinstance(pos, (list, tuple)) and len(pos) >= 2):
            return
        x, y = float(pos[0]), float(pos[1])
        z = float(pos[2]) if len(pos) >= 3 else float(leader_pos[2] if len(leader_pos) >= 3 else 0.0)
        for sx, sy, _ in seen:
            if math.hypot(x - sx, y - sy) < MIN_ANCHOR_SPACING:
                return
        pt = (round(x, 2), round(y, 2), round(z, 2))
        seen.append(pt)
        anchors.append(pt)

    for obj in nearby or ():
        if not isinstance(obj, dict):
            continue
        if obj.get('type') in ('waypoint', 'door', 'placeable', 'creature', 'store'):
            pos = obj.get('pos')
            if pos and math.hypot(float(pos[0]) - float(leader_pos[0]), float(pos[1]) - float(leader_pos[1])) <= 36.0:
                add_point(pos)

    if len(anchors) < 8:
        lx, ly = float(leader_pos[0]), float(leader_pos[1])
        lz = float(leader_pos[2]) if len(leader_pos) >= 3 else 0.0
        for step in range(10):
            angle = (2.0 * math.pi * step) / 10.0
            radius = 5.5 + (step % 3) * 3.2
            add_point((lx + math.cos(angle) * radius, ly + math.sin(angle) * radius, lz))

    return anchors


def warp_and_settle(host, target_zone, *, timeout=40.0):
    """Warp off Endar Spire into `target_zone`, dismissing arrival cutscenes/pauses and disabling autoskip."""
    host.cmd('autoskipenable 1')
    host.cmd('autoskipentries ' + ' '.join(['1'] * 16))
    host.cmd('autoskipreplies ' + ' '.join(['1'] * 64))
    warped = False
    deadline = time.monotonic() + timeout
    stable = 0
    last_tick = -1
    target_lower = str(target_zone).strip().lower()
    while time.monotonic() < deadline:
        state = host.state('dumpstate')
        mod = str(state.get('module') or '').strip().lower()
        if not warped and mod:
            if mod != target_lower:
                host.cmd(f'warp {target_lower}')
            warped = True
            time.sleep(0.5)
            continue
        if state.get('movie'):
            host.cmd('skipmovie')
        conv = state.get('conversation')
        if conv and conv.get('entryEnded') and conv.get('replies'):
            host.cmd('pickreply 0')
        elif state.get('screen') == 'party_selection':
            host.cmd('partyselect available')
        elif state.get('paused'):
            host.cmd('key Space')
        ok = (
            mod == target_lower
            and state.get('screen') == 'in_game'
            and not state.get('movie')
            and not state.get('conversation')
            and not state.get('paused')
        )
        tick = int(state.get('tick') or 0)
        stable = stable + 1 if ok and tick > last_tick else 0
        last_tick = tick
        if stable >= 2:
            host.cmd('autoskipenable 0')
            return state
        time.sleep(0.35)
    try:
        host.cmd('autoskipenable 0')
    except Exception:
        pass
    raise TimeoutError(f'Did not settle into sandbox module {target_zone} within {timeout}s')


def fallback_bot_chat(bot_entry, zone: SandboxZoneSpec, player_name):
    name = bot_entry['name']
    cls_label = CLASS_BY_KEY[bot_entry['class_key']].label
    return (
        f"Quiet day in {zone.planet}, {player_name}. Keeps a {cls_label} sharp enough without Endar Spire sirens — "
        f"I'm {name}, just making the rounds around {zone.label.split('—')[-1].strip()}. Need steel tested or directions?"
    )


def _sandbox_reply(value):
    line = value.get('reply') if isinstance(value, dict) else None
    if isinstance(line, str):
        line = ' '.join(line.replace('<', '').replace('>', '').split())
    if not isinstance(line, str) or not line.isprintable() or not 8 <= len(line) <= 240:
        raise ValueError('Expected a short line of dialogue.')
    return line.strip()


def _chat_registration(root):
    from .registration import project_game_id
    return project_game_id(root) if backend.provider(root) == 'player2' else ''


def on_demand_bot_reply(root, bot_entry, zone: SandboxZoneSpec, player_name, *, requested=False):
    """Use a model only when the player selects the labelled Player2 option."""
    fallback = fallback_bot_chat(bot_entry, zone, player_name)
    if not requested:
        return fallback
    from . import budget, player2
    try:
        game_id = _chat_registration(root)
        if not game_id:
            return fallback
        client = player2.Player2Client(game_id, root=root, route=backend.player2_route())
        client = budget.day_budget(root).guard(client, 'sandbox')
        cls_label = CLASS_BY_KEY[bot_entry['class_key']].label
        prompt = (
            f"You are {bot_entry['name']}, a {cls_label} in Star Wars: KotOR Galaxy Sandbox mode on {zone.label}. "
            f"Personality: {bot_entry['bio']} Speak in-universe in 2 concise sentences to {player_name} who just tapped you on the shoulder."
        )
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(reply=dict(type='string', minLength=8, maxLength=240)),
            required=['reply'],
        )
        out = client._structured(
            [dict(role='system', content=prompt), dict(role='user', content='Say hello in character.')],
            'sandbox_bot_reply',
            schema,
            resource='sandbox', check=_sandbox_reply, temperature=0.65, max_tokens=100,
            wait=12, failed='No sandbox reply.',
        )
        return _sandbox_reply({'reply': out})
    except (player2.Player2Error, OSError, ValueError):
        return fallback


class SandboxDirector:
    """Drives initial galaxy setup, GTA autonomous bot roaming/dueling, off-world feed, and on-demand p2talk."""

    def __init__(self, root, host, player_name, class_key, zone_id, *, total_bots=DEFAULT_TOTAL_BOTS,
                 local_count=DEFAULT_LOCAL_BOTS, bridge=None, seed=None, rng_seed=None):
        self.root = Path(root)
        self.host = host
        self.bridge = bridge
        self.player_name = sanitize_player_name(player_name)
        use_seed = rng_seed if rng_seed is not None else seed
        self.rng = random.Random(use_seed)
        self.player_spec, self.zone = resolve_player_selection(class_key, zone_id, root=self.root, seed=use_seed)
        self.total_bots = max(0, min(MAX_TOTAL_BOTS, int(total_bots)))
        self.local_count = max(1, int(local_count)) if self.total_bots else 0
        self.roster = generate_galaxy_roster(
            self.total_bots, self.zone.zone_id, local_count=self.local_count, seed=use_seed, root=self.root
        )
        self.player_id = None
        self.local_bots = {}      # tag -> dict(id, name, tag, class_key, faction, state, next_move_at, pos, duel_cooldown_until, following)
        self.active_duel = None   # dict(a_tag, b_tag, a_id, b_id, ends_at)
        self.offworld_feed = []
        self.anchors = []
        self.seen_clicks = {}
        self.active_talk = None   # dict(bot_tag, bot_id, opened, mode, rows)
        self._reply_pending = None
        self.last_offworld_tick = 0.0
        self.next_anchor_idx = 0

    def bootstrap_world(self, *, new_game=True):
        """Start clean sandbox world on `self.zone`, equip player, discover anchors, and spawn 8 local bots."""
        if new_game:
            self.host.cmd(f'newgame 0 {self.player_name}')
        state = warp_and_settle(self.host, self.zone.zone_id)
        self.player_id = int(state['leader'])
        player_gear = equip_player_sandbox(self.host, self.player_id, self.player_spec)
        return self.populate_current_zone(extra_info=dict(player=player_gear))

    def populate_current_zone(self, extra_info=None):
        state = self.host.state('dumpstate 120')
        leader_pos = state.get('leaderPos') or next(
            (p.get('pos') for p in state.get('party') or () if p.get('id') == state.get('leader')),
            [0.0, 0.0, 0.0],
        )
        self.player_id = int(state['leader'])
        self.anchors = discover_anchors(state.get('nearby'), leader_pos)
        self.local_bots.clear()
        self.seen_clicks.clear()
        self.active_duel = None
        self.active_talk = None

        spawned = []
        for idx, entry in enumerate(x for x in self.roster if x['zone_id'] == self.zone.zone_id):
            info = spawn_and_equip_bot(self.host, entry, bridge=self.bridge)
            tag = info['tag']
            anchor = self.anchors[idx % len(self.anchors)]
            run_flag = 1 if idx >= 3 else 0
            try:
                self.host.cmd(f'moveto {anchor[0]:.2f} {anchor[1]:.2f} run={run_flag} @{tag}')
            except RuntimeError:
                pass
            self.local_bots[tag] = dict(
                entry=entry,
                id=info['id'],
                tag=tag,
                name=entry['name'],
                class_key=entry['class_key'],
                faction=entry['faction'],
                pos=info.get('position') or list(leader_pos),
                state='roaming',
                following=False,
                next_move_at=time.monotonic() + self.rng.uniform(2.5, 6.5),
                duel_cooldown_until=0.0,
                gear=info,
            )
            spawned.append(info)
        res = dict(zone=self.zone.zone_id, anchors=len(self.anchors), spawned=spawned, offworld=len(self.offworld_bots()))
        if extra_info:
            res.update(extra_info)
        return res

    def offworld_bots(self):
        return [x for x in self.roster if x['zone_id'] != self.zone.zone_id]

    def _sync_local_positions(self, net, dump):
        by_id = {x.get('id'): x for x in dump.get('nearby') or () if isinstance(x, dict) and x.get('id')}
        legend_by_tag = {x.get('tag'): x for x in net.get('legends') or () if isinstance(x, dict) and x.get('tag')}
        for tag, bot in self.local_bots.items():
            leg = legend_by_tag.get(tag)
            if leg and leg.get('id'):
                bot['id'] = int(leg['id'])
            obj = by_id.get(bot['id'])
            if obj and obj.get('pos'):
                bot['pos'] = list(obj['pos'])
                bot['hp'] = obj.get('hp', 120)
                bot['talkRequests'] = int((leg or {}).get('talkRequests') or 0)
            elif leg:
                bot['talkRequests'] = int(leg.get('talkRequests') or 0)

    def _finish_duel(self):
        if not self.active_duel:
            return
        d = self.active_duel
        now = time.monotonic()
        try:
            self.host.cmd(f"coopduel end {d['a_id']} {d['b_id']}")
        except RuntimeError:
            pass
        for bid, tag in ((d['a_id'], d['a_tag']), (d['b_id'], d['b_tag'])):
            try:
                self.host.cmd(f'setvitals hp=120 @{int(bid)}')
            except RuntimeError:
                pass
            bot = self.local_bots.get(tag)
            if bot:
                bot['state'] = 'roaming'
                bot['duel_cooldown_until'] = now + DUEL_COOLDOWN_SECONDS
                bot['next_move_at'] = now + 2.0
        self.active_duel = None

    def try_start_rival_duel(self, a_tag=None, b_tag=None, *, force=False):
        """Start a non-lethal `coopduel` between two local bots of opposing/martial factions (or explicit pair)."""
        if self.active_duel is not None:
            return False
        now = time.monotonic()
        if a_tag and b_tag:
            a, b = self.local_bots.get(a_tag), self.local_bots.get(b_tag)
            if not a or not b or a['id'] == b['id']:
                return False
            pair = (a, b)
        else:
            pair = None
            bots = [b for b in self.local_bots.values()
                    if b['state'] == 'roaming' and not b['following'] and now >= b['duel_cooldown_until']]
            for i, a in enumerate(bots):
                for b in bots[i + 1:]:
                    rivals = {a['faction'], b['faction']}
                    if rivals == {'jedi', 'sith'} or (force and len(rivals) >= 2):
                        if force or math.dist(a['pos'][:2], b['pos'][:2]) <= 12.0:
                            pair = (a, b)
                            break
                if pair:
                    break
        if not pair:
            return False
        a, b = pair
        try:
            self.host.cmd(f"coopduel start {a['id']} {b['id']}")
            self.host.cmd(f"movetoobject {b['id']} run=1 distance=1.5 @{a['tag']}")
        except RuntimeError:
            return False
        a['state'] = 'dueling'
        b['state'] = 'dueling'
        self.active_duel = dict(a_tag=a['tag'], b_tag=b['tag'], a_id=a['id'], b_id=b['id'],
                                ends_at=now + DUEL_DURATION_SECONDS)
        return True

    def _open_root_talk(self, bot_tag):
        bot = self.local_bots[bot_tag]
        bot['state'] = 'talking'
        try:
            self.host.cmd(f'clearactions @{bot_tag}')
        except RuntimeError:
            pass
        greeting = (
            f"Hail, {self.player_name}. {bot['name']} here — good to run into another traveller out on {self.zone.planet}."
        )
        follow_label = '[Tell them to stop patrolling with you]' if bot['following'] else '[Ask them to patrol with you]'
        wire = [
            dict(label='[Chat about what is happening here]', line='What brings you out this way?'),
            dict(label='[Challenge them to a friendly sparring duel]', line='Fancy testing our blades for a bout?', end=True),
            dict(label=follow_label, line='Walk with me for a stretch.' if not bot['following'] else 'Hold up here — good walking with you.', end=True),
            dict(label='[Shuttle to another planet]', line='Let us check outbound shuttle coordinates.'),
            dict(label="That's all for now.", line="That's all for now.", end=True),
        ]
        rows = [
            dict(kind='chat', bot_tag=bot_tag),
            dict(kind='spar', bot_tag=bot_tag),
            dict(kind='toggle_follow', bot_tag=bot_tag),
            dict(kind='transit_menu', bot_tag=bot_tag),
            dict(kind='leave', bot_tag=bot_tag),
        ]
        if _chat_registration(self.root):
            wire.insert(-1, dict(label='[Ask for a Player2 reply (uses credits)]', line='What have you heard lately?'))
            rows.insert(-1, dict(kind='player2_chat', bot_tag=bot_tag))
        spec = dict(line=greeting, playerTag='', hold=45, read=3, mouth=0.9, options=wire)
        opened = json.loads(''.join(self.host.cmd(f"talkopen {bot['id']} {talking.encode(spec)}").get('output', [])))
        self.active_talk = dict(bot_tag=bot_tag, bot_id=bot['id'], opened=opened.get('opened'), mode='root', rows=rows)

    def _open_transit_submenu(self, bot_tag):
        bot = self.local_bots[bot_tag]
        choices = [z for z in SANDBOX_ZONES if z.zone_id != self.zone.zone_id and zone_installed(self.root, z.zone_id)][:4]
        wire, rows = [], []
        for z in choices:
            wire.append(dict(label=f'[Shuttle to {z.planet}: {z.zone_id}]', line=f'Setting course for {z.planet}.', end=True))
            rows.append(dict(kind='warp_zone', zone_id=z.zone_id, bot_tag=bot_tag))
        wire.append(dict(label='[Back]', line='Actually, never mind the shuttle.'))
        rows.append(dict(kind='back', bot_tag=bot_tag))
        wire.append(dict(label="That's all for now.", line="That's all for now.", end=True))
        rows.append(dict(kind='leave', bot_tag=bot_tag))
        spec = dict(line='Outbound lanes are clear across the sector. Pick a landing vector:', playerTag='',
                    hold=45, read=2, mouth=0.4, options=wire)
        opened = json.loads(''.join(self.host.cmd(f"talkopen {bot['id']} {talking.encode(spec)}").get('output', [])))
        self.active_talk = dict(bot_tag=bot_tag, bot_id=bot['id'], opened=opened.get('opened'), mode='transit', rows=rows)

    def _request_chat_reply(self, bot_tag):
        bot = self.local_bots[bot_tag]
        if self._reply_pending and not self._reply_pending.done():
            self._open_chat_reply(bot_tag)
            return
        # Never queue another charge behind a slow or abandoned conversation.
        worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='solo_dialogue')
        try:
            self._reply_pending = worker.submit(on_demand_bot_reply, self.root, dict(bot['entry']),
                                                self.zone, self.player_name, requested=True)
        finally:
            worker.shutdown(wait=False)
        self.active_talk['mode'] = 'pending'
        self.active_talk['reply'] = self._reply_pending

    def _open_chat_reply(self, bot_tag, line=None):
        bot = self.local_bots[bot_tag]
        line = line or fallback_bot_chat(bot['entry'], self.zone, self.player_name)
        wire = [
            dict(label='[Back]', line='Good to know.'),
            dict(label="That's all for now.", line="That's all for now.", end=True),
        ]
        rows = [dict(kind='back', bot_tag=bot_tag), dict(kind='leave', bot_tag=bot_tag)]
        spec = dict(line=line, playerTag='', hold=45, read=4, mouth=1.0, options=wire)
        opened = json.loads(''.join(self.host.cmd(f"talkopen {bot['id']} {talking.encode(spec)}").get('output', [])))
        self.active_talk = dict(bot_tag=bot_tag, bot_id=bot['id'], opened=opened.get('opened'), mode='chat', rows=rows)

    def _poll_talk(self, net):
        if self.active_talk is not None:
            tstate = self.host.state('talkstate')
            if tstate.get('opened') != self.active_talk.get('opened'):
                bot = self.local_bots.get(self.active_talk['bot_tag'])
                if bot:
                    bot['state'] = 'roaming'
                self.active_talk = None
                return
            if self.active_talk['mode'] == 'pending':
                tag = self.active_talk['bot_tag']
                bot = self.local_bots.get(tag)
                future = self.active_talk['reply']
                if not tstate.get('running') or not bot or bot['id'] != self.active_talk['bot_id']:
                    future.cancel()
                    if bot and bot['id'] == self.active_talk['bot_id']:
                        bot['state'] = 'roaming'
                    self.active_talk = None
                elif future.done():
                    self._open_chat_reply(tag, None if future.exception() else future.result())
                return
            done = talking.outcome(tstate, self.active_talk['rows'])
            if not done:
                if not tstate.get('running'):
                    bot = self.local_bots.get(self.active_talk['bot_tag'])
                    if bot:
                        bot['state'] = 'roaming'
                    self.active_talk = None
                return
            kind = done.get('kind')
            row = done.get('row') or {}
            btag = self.active_talk['bot_tag']
            bot = self.local_bots.get(btag)
            if kind == 'leave':
                if bot:
                    bot['state'] = 'roaming'
                self.active_talk = None
            elif kind == 'back':
                self._open_root_talk(btag)
            elif kind == 'chat':
                self._open_chat_reply(btag)
            elif kind == 'player2_chat':
                if (tstate.get('running') and self.active_talk.get('opened') and bot
                        and bot['id'] == self.active_talk['bot_id']):
                    self._request_chat_reply(btag)
                else:
                    if bot and bot['id'] == self.active_talk['bot_id']:
                        bot['state'] = 'roaming'
                    self.active_talk = None
            elif kind == 'transit_menu':
                self._open_transit_submenu(btag)
            elif kind == 'toggle_follow' and bot:
                bot['following'] = not bot['following']
                bot['state'] = 'roaming'
                if bot['following'] and self.player_id:
                    try:
                        self.host.cmd(f"movetoobject {self.player_id} run=1 distance=2.5 @{btag}")
                    except RuntimeError:
                        pass
                self.active_talk = None
            elif kind == 'spar' and bot:
                self.active_talk = None
                bot['state'] = 'roaming'
                if self.player_id:
                    try:
                        self.host.cmd(f"coopduel start {self.player_id} {bot['id']}")
                    except RuntimeError:
                        pass
            elif kind == 'warp_zone':
                self.active_talk = None
                new_zid = row.get('zone_id')
                if new_zid and new_zid in ZONE_BY_ID:
                    prev_zid = self.zone.zone_id
                    self.zone = ZONE_BY_ID[new_zid]
                    for slot_i, x in enumerate(self.roster):
                        x['is_local'] = slot_i < self.local_count
                        if x['is_local']:
                            x['zone_id'] = self.zone.zone_id
                        elif x['zone_id'] == new_zid:
                            x['zone_id'] = prev_zid
                    warp_and_settle(self.host, self.zone.zone_id)
                    self.populate_current_zone()
            return

        for leg in net.get('legends') or ():
            if not isinstance(leg, dict):
                continue
            tag = str(leg.get('tag') or '').strip()
            reqs = int(leg.get('talkRequests') or 0)
            if tag in self.local_bots and reqs > self.seen_clicks.get(tag, 0):
                self.seen_clicks[tag] = reqs
                self._open_root_talk(tag)
                break

    def step(self):
        """Run one non-blocking tick of GTA autonomy, duel refereeing, off-world sim, and click-to-talk."""
        now = time.monotonic()
        net = self.host.state('netstatus')
        dump = self.host.state('dumpstate 120')
        self._sync_local_positions(net, dump)
        self._poll_talk(net)

        if self.active_duel and now >= self.active_duel['ends_at']:
            self._finish_duel()
        elif self.active_duel is None and self.rng.random() < 0.08:
            self.try_start_rival_duel()

        for tag, bot in self.local_bots.items():
            if bot['state'] != 'roaming':
                continue
            if bot['following'] and self.player_id and now >= bot['next_move_at']:
                try:
                    self.host.cmd(f"movetoobject {self.player_id} run=1 distance=2.6 @{tag}")
                except RuntimeError:
                    pass
                bot['next_move_at'] = now + 2.5
                continue
            if now >= bot['next_move_at'] and self.anchors:
                anchor = self.anchors[self.next_anchor_idx % len(self.anchors)]
                self.next_anchor_idx += 1
                run_flag = 1 if self.rng.random() < 0.35 else 0
                try:
                    self.host.cmd(f"moveto {anchor[0]:.2f} {anchor[1]:.2f} run={run_flag} @{tag}")
                except RuntimeError:
                    pass
                bot['next_move_at'] = now + self.rng.uniform(3.5, 8.0)

        if now - self.last_offworld_tick >= 18.0:
            self.last_offworld_tick = now
            offworld = self.offworld_bots()
            if offworld:
                traveller = self.rng.choice(offworld)
                others = [z.zone_id for z in SANDBOX_ZONES if z.zone_id not in (self.zone.zone_id, traveller['zone_id'])]
                if others:
                    traveller['zone_id'] = self.rng.choice(others)
                    dest_label = ZONE_BY_ID[traveller['zone_id']].planet
                    self.offworld_feed.append(f"{traveller['name']} touched down on {dest_label}.")
                    self.offworld_feed = self.offworld_feed[-12:]
