"""Crafting constants and data tables: recipes, frames, gadgets, essences, cosmetics, harvester numbers."""
from __future__ import annotations


AXES: tuple[str, ...] = ('conductivity', 'density', 'resonance', 'stability')
MATERIAL_FAMILIES: dict[str, dict] = {
    'ore': {'name': 'Beskar / Cortosis Ore', 'short': 'Ore', 'sell_cap': 18},
    'crystal': {'name': 'Resonant Saber Crystal', 'short': 'Crystal', 'sell_cap': 22},
    'biopolymer': {'name': 'Refined Biopolymer', 'short': 'Bio', 'sell_cap': 16},
    'techparts': {'name': 'Precision Tech Parts', 'short': 'Tech', 'sell_cap': 20},
}
SALVAGE_CORES: dict[str, dict] = {
    'salvage_core_t1': {'name': 'Frontier Salvage Core (T1)', 'tier': 1, 'min_q': 460},
    'salvage_core_t2': {'name': 'Enclave Salvage Core (T2)', 'tier': 2, 'min_q': 680},
    'salvage_core_t3': {'name': 'Star Forge Salvage Core (T3)', 'tier': 3, 'min_q': 840},
}

EPOCH_DURATION_SEC = 21600  # 6h rotation
NODE_HARVEST_COOLDOWN_SEC = 90.0
MAX_MATERIAL_LOTS = 30
MAX_SUBCOMPONENT_STOCK = 36
MAX_ESSENCE_STOCK = 24
RE_PITY_THRESHOLD = 6

MAX_SPECIALIZATIONS = 2
SPEC_RESPEC_COST = 500
WORK_ORDER_MIN_FEE = 100
WORK_ORDER_MAX_FEE = 50000
WORK_ORDER_CLAIM_TTL_SEC = 900.0
MAX_OPEN_WORK_ORDERS_PER_PLAYER = 3
TERMINAL_WORK_ORDER_RETENTION_SEC = 14 * 86400.0
MAX_TERMINAL_WORK_ORDERS = 250

# Craft flag bitmask shared with reone Item::Flags (`GEAR-3` uses bits 3-4, `GEAR-2` uses bit 5)
CRAFT_FLAG_CORRUPTED = 1 << 0
CRAFT_FLAG_MASTERWORK = 1 << 1
CRAFT_FLAG_ATTENUATED = 1 << 2
CRAFT_FLAG_REQUIRES_ATTUNEMENT = 1 << 3
CRAFT_FLAG_ATTUNED = 1 << 4
CRAFT_FLAG_UNARMOURED_ONLY = 1 << 5
GEAR_ATTUNE_MAX_LEVEL_TABLE = ((4, 2), (8, 3), (12, 4), (16, 5))

CRAFT_SPECIALIZATIONS: dict[str, dict] = {
    'artifice': {
        'name': 'Artifice',
        'short': 'Artifice',
        'desc': 'Lightsabers, Shortsabers, Force Robes & BoP Force Catalysts',
        'frames': ('lightsaber', 'shortsaber', 'robe'),
        'parts': ('emitter_matrix', 'focusing_chamber', 'power_core'),
        'tier2_consumables': False,
    },
    'armormech': {
        'name': 'Armormech',
        'short': 'Armormech',
        'desc': 'Beskar Armor, Force Robes & BoP Armor Catalysts',
        'frames': ('armor', 'robe'),
        'parts': ('underlay_weave', 'overlay_plating', 'utility_harness'),
        'tier2_consumables': False,
    },
    'armstech': {
        'name': 'Armstech',
        'short': 'Armstech',
        'desc': 'Blasters, Pistols, Vibroblades, Wrist Gadgets & BoP Ordnance Catalysts',
        'frames': ('blaster', 'pistol', 'vibroblade', 'gadget'),
        'parts': ('rifled_barrel', 'targeting_scope', 'gas_power_pack'),
        'tier2_consumables': False,
    },
    'biochem': {
        'name': 'Biochem',
        'short': 'Biochem',
        'desc': 'Cybernetic Implants, Master Stims, Adrenals, Medpacs, Shields & Detonators',
        'frames': ('implant',),
        'parts': (),
        'tier2_consumables': True,
    },
}

# Verified K1+K2 retail consumable sinks (max_qty = base_qty + 1; max_qty * npc_unit_cap < craft_cost)
CONSUMABLE_RECIPES: dict[str, dict] = {
    'medpac': {
        'name': 'Field Medpac Batch',
        'tier': 1,
        'biochem_only': False,
        'k1_resref': 'g_i_medeqpmnt01',
        'k2_resref': 'g_i_medeqpmnt01',
        'inputs': {'biopolymer': 1},
        'craft_cost': 30,
        'base_qty': 2,
        'npc_unit_cap': 6,
    },
    'alacrity_stim': {
        'name': 'Battle Alacrity Stim',
        'tier': 1,
        'biochem_only': False,
        'k1_resref': 'g_i_adrnaline002',
        'k2_resref': 'g_i_adrnaline002',
        'inputs': {'biopolymer': 1, 'crystal': 1},
        'craft_cost': 45,
        'base_qty': 2,
        'npc_unit_cap': 10,
    },
    'frag_grenade': {
        'name': 'Fragmentation Grenades',
        'tier': 1,
        'biochem_only': False,
        'k1_resref': 'g_w_fraggren01',
        'k2_resref': 'g_w_fraggren01',
        'inputs': {'ore': 1, 'techparts': 1},
        'craft_cost': 50,
        'base_qty': 2,
        'npc_unit_cap': 11,
    },
    'energy_shield': {
        'name': 'Energy Shield Cell',
        'tier': 1,
        'biochem_only': False,
        'k1_resref': 'g_i_frarmbnds01',
        'k2_resref': 'a_shield_01',
        'inputs': {'techparts': 1, 'crystal': 1},
        'craft_cost': 55,
        'base_qty': 1,
        'npc_unit_cap': 18,
    },
    'life_support_pack': {
        'name': 'Life Support Pack Batch',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_medeqpmnt03',
        'k2_resref': 'g_i_medeqpmnt03',
        'inputs': {'biopolymer': 2, 'crystal': 1},
        'craft_cost': 120,
        'base_qty': 2,
        'npc_unit_cap': 26,
    },
    'hyper_alacrity': {
        'name': 'Hyper-Alacrity Stim Pack',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_adrnaline005',
        'k2_resref': 'g_i_adrnaline005',
        'inputs': {'biopolymer': 2, 'crystal': 1},
        'craft_cost': 140,
        'base_qty': 2,
        'npc_unit_cap': 30,
    },
    'hyper_strength': {
        'name': 'Hyper-Battle Strength Stim',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_adrnaline004',
        'k2_resref': 'g_i_adrnaline004',
        'inputs': {'biopolymer': 2, 'ore': 1},
        'craft_cost': 140,
        'base_qty': 2,
        'npc_unit_cap': 30,
    },
    'hyper_stamina': {
        'name': 'Hyper-Endurance Stamina Stim',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_adrnaline006',
        'k2_resref': 'g_i_adrnaline006',
        'inputs': {'biopolymer': 2, 'techparts': 1},
        'craft_cost': 140,
        'base_qty': 2,
        'npc_unit_cap': 30,
    },
    'verpine_shield': {
        'name': 'Verpine Prototype Shield',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_frarmbnds09',
        'k2_resref': 'a_shield_07',
        'inputs': {'techparts': 2, 'crystal': 1},
        'craft_cost': 160,
        'base_qty': 1,
        'npc_unit_cap': 52,
    },
    'thermal_detonator': {
        'name': 'Thermal Detonator Pack',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_w_thermldet01',
        'k2_resref': 'g_w_thermldet01',
        'inputs': {'ore': 2, 'techparts': 1, 'crystal': 1},
        'craft_cost': 180,
        'base_qty': 2,
        'npc_unit_cap': 38,
    },
}

CONSUMABLE_CAP_BY_RESREF: dict[str, int] = {}
for _rcp in CONSUMABLE_RECIPES.values():
    for _rk in ('k1_resref', 'k2_resref'):
        _rr = str(_rcp[_rk]).lower()
        _cap = int(_rcp['npc_unit_cap'])
        CONSUMABLE_CAP_BY_RESREF[_rr] = min(CONSUMABLE_CAP_BY_RESREF.get(_rr, _cap), _cap)

# Verified K1+K2 placeables.2da appearances (identical label & MDL in both games)
PLC_RESOURCE_VEIN_BY_FAMILY: dict[str, int] = {
    'ore': 72,          # MetalBox_octagonal (plc_metalbox, 0.97x0.97x0.69m)
    'crystal': 133,     # RakatanHolo (plc_rakathol, 1.00x1.00x0.50m)
    'biopolymer': 77,   # PlasticCrate_cylinder (plc_plstccrt, 0.75x0.75x0.83m)
    'techparts': 39,    # Footlocker (plc_footlker, 0.60x1.20x0.40m)
}
PLC_RESOURCE_VEINS = (72, 133, 77, 39)
PLC_WORKBENCH = 168  # RepairTable1 (plc_reptab1, 2.15x1.00x1.65m — Ebon Hawk Workbench)
PLC_HARVESTER = 165  # KoltoHarvester1 (plc_kolp1, 1.08x1.00x2.22m — upright extractor rig)

# CRAFT-7 Deployable Planetary Extraction Harvester constants & anti-arbitrage caps
HARVESTER_DEED_BASE_COST = 600
HARVESTER_FUEL_BASE_COST = 240
HARVESTER_FUEL_TECH_BASE_COST = 200
HARVESTER_FUEL_CYCLES = 4
HARVESTER_CYCLE_SEC = 180.0
HARVESTER_BASE_YIELD = 1
HARVESTER_HOPPER_CAP = 20
HARVESTER_DRY_REAP_SEC = 300.0
MAX_HARVESTERS_PER_ACCOUNT = 2
MAX_HARVESTERS_PER_SHARD = 12
HARVESTER_MIN_SEPARATION_M = 2.0

PLANET_SURVEY_PROFILES: dict[str, dict[str, tuple[int, int]]] = {
    'Korriban': {
        'conductivity': (800, 975), 'density': (420, 620),
        'resonance': (780, 950), 'stability': (290, 500),
    },
    'Onderon': {
        'conductivity': (460, 650), 'density': (830, 985),
        'resonance': (280, 480), 'stability': (760, 930),
    },
    'Manaan': {
        'conductivity': (420, 620), 'density': (300, 500),
        'resonance': (820, 975), 'stability': (800, 960),
    },
    'Tatooine': {
        'conductivity': (770, 940), 'density': (760, 915),
        'resonance': (260, 460), 'stability': (480, 680),
    },
    'Kashyyyk': {
        'conductivity': (320, 520), 'density': (760, 920),
        'resonance': (760, 920), 'stability': (520, 720),
    },
    'Nar Shaddaa': {
        'conductivity': (760, 920), 'density': (440, 640),
        'resonance': (480, 680), 'stability': (740, 910),
    },
    'Dantooine': {
        'conductivity': (560, 770), 'density': (560, 770),
        'resonance': (600, 810), 'stability': (620, 820),
    },
    'Taris': {
        'conductivity': (440, 670), 'density': (450, 670),
        'resonance': (420, 640), 'stability': (520, 730),
    },
    'Telos': {
        'conductivity': (520, 720), 'density': (480, 690),
        'resonance': (640, 840), 'stability': (660, 860),
    },
}

FRONTIER_HARVEST_ZONES: dict[str, tuple[str, ...]] = {
    'danm14aa': ('ore', 'crystal', 'biopolymer'),
    'tat_m18aa': ('ore', 'techparts', 'biopolymer'),
    'korr_m36aa': ('crystal', 'ore', 'techparts'),
    'unk_m41aa': ('crystal', 'biopolymer', 'techparts'),
    'tar_m05aa': ('ore', 'techparts', 'biopolymer'),
    'kas_m24aa': ('biopolymer', 'crystal', 'ore'),
    'kas_m22ab': ('biopolymer', 'ore'),
    '303nar': ('techparts', 'crystal', 'ore'),
    '401dxn': ('ore', 'biopolymer', 'techparts'),
    '502ond': ('ore', 'techparts', 'crystal'),
    'manm26ad': ('crystal', 'biopolymer'),
    'manm26aa': ('crystal', 'biopolymer'),
    'tar_m02aa': ('ore', 'techparts'),
    'tat_m17ab': ('ore', 'biopolymer'),
    'tat_m17aa': ('ore', 'biopolymer'),
    '501ond': ('ore', 'techparts'),
    'danm13': ('crystal', 'biopolymer'),
    'korr_m33aa': ('crystal', 'ore'),
    '301nar': ('techparts', 'ore'),
    '201tel': ('techparts', 'biopolymer'),
}

# 3-Part Modular Sub-Component Schematics (CRAFT-4)
SUBCOMPONENT_RECIPES: dict[str, dict] = {
    # Lightsaber parts
    'emitter_matrix': {
        'name': 'Lightsaber Emitter Matrix',
        'family': 'lightsaber',
        'slot_idx': 0,
        'inputs': {'ore': 2, 'crystal': 1},
        'weights': {'conductivity': 0.60, 'density': 0.20, 'resonance': 0.10, 'stability': 0.10},
        'craft_cost': 60,
        'npc_value_cap': 45,
    },
    'focusing_chamber': {
        'name': 'Focusing Lens Chamber',
        'family': 'lightsaber',
        'slot_idx': 1,
        'inputs': {'crystal': 2, 'techparts': 1},
        'weights': {'conductivity': 0.45, 'density': 0.05, 'resonance': 0.40, 'stability': 0.10},
        'craft_cost': 70,
        'npc_value_cap': 52,
    },
    'power_core': {
        'name': 'Diathium Power Core',
        'family': 'lightsaber',
        'slot_idx': 2,
        'inputs': {'techparts': 2, 'ore': 1},
        'weights': {'conductivity': 0.15, 'density': 0.10, 'resonance': 0.25, 'stability': 0.50},
        'craft_cost': 60,
        'npc_value_cap': 45,
    },
    # Armor parts
    'underlay_weave': {
        'name': 'Biopolymer Underlay Weave',
        'family': 'armor',
        'slot_idx': 0,
        'inputs': {'biopolymer': 2, 'crystal': 1},
        'weights': {'conductivity': 0.10, 'density': 0.15, 'resonance': 0.40, 'stability': 0.35},
        'craft_cost': 55,
        'npc_value_cap': 42,
    },
    'overlay_plating': {
        'name': 'Beskar Overlay Plating',
        'family': 'armor',
        'slot_idx': 1,
        'inputs': {'ore': 2, 'biopolymer': 1},
        'weights': {'conductivity': 0.05, 'density': 0.65, 'resonance': 0.05, 'stability': 0.25},
        'craft_cost': 70,
        'npc_value_cap': 52,
    },
    'utility_harness': {
        'name': 'Tactical Utility Harness',
        'family': 'armor',
        'slot_idx': 2,
        'inputs': {'techparts': 2, 'biopolymer': 1},
        'weights': {'conductivity': 0.15, 'density': 0.15, 'resonance': 0.25, 'stability': 0.45},
        'craft_cost': 55,
        'npc_value_cap': 42,
    },
    # Blaster parts
    'rifled_barrel': {
        'name': 'Precision Blaster Barrel',
        'family': 'blaster',
        'slot_idx': 0,
        'inputs': {'ore': 2, 'techparts': 1},
        'weights': {'conductivity': 0.55, 'density': 0.30, 'resonance': 0.05, 'stability': 0.10},
        'craft_cost': 55,
        'npc_value_cap': 42,
    },
    'targeting_scope': {
        'name': 'Pinpoint Targeting Scope',
        'family': 'blaster',
        'slot_idx': 1,
        'inputs': {'techparts': 2, 'crystal': 1},
        'weights': {'conductivity': 0.45, 'density': 0.05, 'resonance': 0.30, 'stability': 0.20},
        'craft_cost': 65,
        'npc_value_cap': 48,
    },
    'gas_power_pack': {
        'name': 'Tibanna Gas Power Pack',
        'family': 'blaster',
        'slot_idx': 2,
        'inputs': {'crystal': 2, 'biopolymer': 1},
        'weights': {'conductivity': 0.35, 'density': 0.10, 'resonance': 0.15, 'stability': 0.40},
        'craft_cost': 55,
        'npc_value_cap': 42,
    },
}

CHASSIS_FRAMES: dict[str, dict] = {
    'lightsaber': {
        'name': 'Custom Lightsaber',
        'k1_resref': 'g_w_lghtsbr01',
        'k2_resref': 'g_w_lghtsbr01',
        'parts': ('emitter_matrix', 'focusing_chamber', 'power_core'),
        'base_cost': 320,
        'model_var': 3,
    },
    'shortsaber': {
        'name': 'Balanced Guard Saber',
        'k1_resref': 'g_w_lghtsbr04',
        'k2_resref': 'g_w_lghtsbr04',
        'parts': ('emitter_matrix', 'focusing_chamber', 'power_core'),
        'base_cost': 340,
        'model_var': 2,
    },
    'vibroblade': {
        'name': 'Master Vibroblade',
        'k1_resref': 'g_w_vbroswrd01',
        'k2_resref': 'w_melee_10',
        'parts': ('emitter_matrix', 'focusing_chamber', 'power_core'),
        'base_cost': 220,
        'model_var': -1,
    },
    'armor': {
        'name': 'Battle Cuirass',
        'k1_resref': 'g_a_class6001',
        'k2_resref': 'a_heavy_06',
        'parts': ('underlay_weave', 'overlay_plating', 'utility_harness'),
        'base_cost': 300,
        'model_var': -1,
    },
    'robe': {
        'name': 'Harmonic Force Robe',
        'k1_resref': 'g_a_jedirobe01',
        'k2_resref': 'a_robe_05',
        'parts': ('underlay_weave', 'overlay_plating', 'utility_harness'),
        'base_cost': 280,
        'model_var': -1,
    },
    'blaster': {
        'name': 'Mandalorian Repeater',
        'k1_resref': 'g_w_blstrrfl001',
        'k2_resref': 'w_blaste_10',
        'parts': ('rifled_barrel', 'targeting_scope', 'gas_power_pack'),
        'base_cost': 260,
        'model_var': -1,
    },
    'pistol': {
        'name': 'Precision Sidearm',
        'k1_resref': 'g_w_blstrpstl001',
        'k2_resref': 'w_blaste_05',
        'parts': ('rifled_barrel', 'targeting_scope', 'gas_power_pack'),
        'base_cost': 240,
        'model_var': -1,
    },
    'implant': {
        'name': 'Cybernetic Implant',
        'k1_resref': 'g_i_implant101',
        'k2_resref': 'e_imp1_01',
        'parts': ('underlay_weave', 'overlay_plating', 'utility_harness'),
        'base_cost': 300,
        'model_var': -1,
    },
    'gadget': {
        'name': 'Tech Wrist Gadget',
        'k1_resref': 'g_i_frarmbnds10',
        'k2_resref': 'a_band_c01',
        'parts': ('rifled_barrel', 'targeting_scope', 'gas_power_pack'),
        'base_cost': 260,
        'model_var': -1,
    },
}

# Verified non-activating forearm-band gadget registry & overcharge constants (`GEAR-1`)
GADGET_ROW_BASE = 348
GADGET_ROW_MAX = 357
GADGET_CATALOG: dict[str, dict] = {
    'jump_jet': {
        'name': 'Jump Jet',
        'label': 'GADGET_JUMP_JET',
        'row': 348,
        'base_level': 1,
        'action_slot': 2,
        'hostile': False,
        'concentration': False,
        'cooldown_sec': 8,
        'phase': 1,
        'tech_primer': '',
    },
    'wire_tow': {
        'name': 'Wire Tow',
        'label': 'GADGET_WIRE_TOW',
        'row': 349,
        'base_level': 2,
        'action_slot': 0,
        'hostile': True,
        'concentration': True,
        'cooldown_sec': 10,
        'phase': 1,
        'tech_primer': 'stagger',
    },
    'overload': {
        'name': 'Overload',
        'label': 'GADGET_OVERLOAD',
        'row': 350,
        'base_level': 1,
        'action_slot': 0,
        'hostile': True,
        'concentration': False,
        'cooldown_sec': 8,
        'phase': 1,
        'tech_primer': 'stagger',
    },
    'kolto_dispenser': {
        'name': 'Kolto Dispenser',
        'label': 'GADGET_KOLTO_DISPENSER',
        'row': 351,
        'base_level': 2,
        'action_slot': 1,
        'hostile': False,
        'concentration': True,
        'cooldown_sec': 12,
        'phase': 1,
        'tech_primer': '',
    },
    'target_lock': {
        'name': 'Target Lock',
        'label': 'GADGET_TARGET_LOCK',
        'row': 352,
        'base_level': 1,
        'action_slot': 0,
        'hostile': True,
        'concentration': True,
        'cooldown_sec': 6,
        'phase': 1,
        'tech_primer': '',
    },
    'carbonite': {
        'name': 'Carbonite Projector',
        'label': 'GADGET_CARBONITE',
        'row': 353,
        'base_level': 6,
        'action_slot': 0,
        'hostile': True,
        'concentration': True,
        'cooldown_sec': 12,
        'phase': 2,
        'tech_primer': 'freeze',
    },
    'squad_shield': {
        'name': 'Squad Shield Emitter',
        'label': 'GADGET_SQUAD_SHIELD',
        'row': 354,
        'base_level': 7,
        'action_slot': 2,
        'hostile': False,
        'concentration': True,
        'cooldown_sec': 12,
        'phase': 2,
        'tech_primer': '',
    },
}

# Verified retail implant bases per Implant Level 1-3 (`GEAR-2`)
IMPLANT_TIER_BASES: dict[int, dict] = {
    1: {'label': 'Cybernetic Package (Implant Lv 1)', 'cosmetic_id': 'mk1', 'k1_resref': 'g_i_implant101', 'k2_resref': 'e_imp1_01', 'max_modules': 2},
    2: {'label': 'Retinal Bio-Frame (Implant Lv 2)', 'cosmetic_id': 'mk2', 'k1_resref': 'g_i_implant201', 'k2_resref': 'e_imp2_01', 'max_modules': 3},
    3: {'label': 'Cordio-Neuro Chassis (Implant Lv 3)', 'cosmetic_id': 'mk3', 'k1_resref': 'g_i_implant301', 'k2_resref': 'e_imp3_01', 'max_modules': 4},
}

KOTOR_ABILITIES: tuple[str, ...] = ('str', 'dex', 'con', 'int', 'wis', 'cha')
KOTOR_SKILLS: tuple[str, ...] = (
    'computer_use', 'demolitions', 'stealth', 'awareness',
    'persuade', 'repair', 'security', 'treat_injury',
)
IMPLANT_ABILITY_SAVE_MAP: dict[str, str] = {
    'str': 'fortitude',
    'con': 'fortitude',
    'dex': 'reflex',
    'int': 'will',
    'wis': 'will',
    'cha': 'will',
}
IMPLANT_INSTALL_RETRY_COOLDOWN_SEC = 600.0

AUGMENT_MODULES: dict[str, dict] = {
    'ability_enhancement_basic': {
        'name': 'Ability Enhancement (Basic)',
        'prop_count': 2,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'ability_package': {
        'name': 'Ability Package',
        'prop_count': 2,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'skills_package': {
        'name': 'Skills Enhancement Package',
        'prop_count': 2,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'subdermal_armor_mk1': {
        'name': 'Integrated Subdermal Armor Mk I',
        'prop_count': 1,
        'ac_bonus': 3,
        'k2_only': False,
        'unarmoured_only': True,
    },
    'subdermal_armor_mk2': {
        'name': 'Integrated Subdermal Armor Mk II',
        'prop_count': 1,
        'ac_bonus': 4,
        'k2_only': False,
        'unarmoured_only': True,
    },
    'reflex_enhancer': {
        'name': 'Reflex Enhancer (Evasion)',
        'prop_count': 1,
        'k2_only': True,
        'unarmoured_only': False,
    },
    'skill_chip': {
        'name': 'Focused Neural Skill Chip',
        'prop_count': 1,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'combat_sensor': {
        'name': 'Targeting Optic Sensor',
        'prop_count': 1,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'adrenal_filter': {
        'name': 'Adrenal Stabilizer Filter',
        'prop_count': 1,
        'k2_only': False,
        'unarmoured_only': False,
    },
}

# Curated retail chitin.key-verified cosmetic chassis options with zero stat variance (`CRAFT-6`)
COSMETIC_VARIANTS: dict[str, dict[str, dict]] = {
    'lightsaber': {
        'green': {'label': 'Consular Green Blade', 'k1_resref': 'g_w_lghtsbr03', 'k2_resref': 'g_w_lghtsbr03', 'model_var': 3},
        'blue': {'label': 'Guardian Blue Blade', 'k1_resref': 'g_w_lghtsbr01', 'k2_resref': 'g_w_lghtsbr01', 'model_var': 1},
        'red': {'label': 'Crimson Sith Blade', 'k1_resref': 'g_w_lghtsbr02', 'k2_resref': 'g_w_lghtsbr02', 'model_var': 2},
        'yellow': {'label': 'Sentinel Gold Blade', 'k1_resref': 'g_w_lghtsbr04', 'k2_resref': 'g_w_lghtsbr04', 'model_var': 4},
        'violet': {'label': 'Master Violet Blade', 'k1_resref': 'g_w_lghtsbr05', 'k2_resref': 'g_w_lghtsbr05', 'model_var': 5},
    },
    'shortsaber': {
        'red': {'label': 'Crimson Guard Blade', 'k1_resref': 'g_w_lghtsbr04', 'k2_resref': 'g_w_lghtsbr04', 'model_var': 2},
        'blue': {'label': 'Guardian Blue Blade', 'k1_resref': 'g_w_lghtsbr01', 'k2_resref': 'g_w_lghtsbr01', 'model_var': 1},
        'green': {'label': 'Consular Green Blade', 'k1_resref': 'g_w_lghtsbr03', 'k2_resref': 'g_w_lghtsbr03', 'model_var': 3},
        'yellow': {'label': 'Sentinel Gold Blade', 'k1_resref': 'g_w_lghtsbr04', 'k2_resref': 'g_w_lghtsbr04', 'model_var': 4},
        'violet': {'label': 'Master Violet Blade', 'k1_resref': 'g_w_lghtsbr05', 'k2_resref': 'g_w_lghtsbr05', 'model_var': 5},
    },
    'vibroblade': {
        'classic': {'label': 'Republic Vibroblade', 'k1_resref': 'g_w_vbroswrd01', 'k2_resref': 'w_melee_10', 'model_var': 1},
        'echani': {'label': 'Echani Foil Style', 'k1_resref': 'g_w_vbroswrd01', 'k2_resref': 'w_melee_10', 'model_var': 2},
        'mandalorian': {'label': 'Mandalorian Cleaver', 'k1_resref': 'g_w_vbroswrd01', 'k2_resref': 'w_melee_10', 'model_var': 3},
    },
    'blaster': {
        'republic': {'label': 'Republic Rifle Frame', 'k1_resref': 'g_w_blstrrfl001', 'k2_resref': 'w_blaste_10', 'model_var': 1},
        'czerka': {'label': 'Czerka Carbine Frame', 'k1_resref': 'g_w_blstrrfl001', 'k2_resref': 'w_blaste_10', 'model_var': 2},
        'mandalorian': {'label': 'Mandalorian Repeater', 'k1_resref': 'g_w_blstrrfl001', 'k2_resref': 'w_blaste_10', 'model_var': 3},
    },
    'pistol': {
        'standard': {'label': 'Republic Sidearm', 'k1_resref': 'g_w_blstrpstl001', 'k2_resref': 'w_blaste_05', 'model_var': 1},
        'officer': {'label': 'Officer Carbine Pistol', 'k1_resref': 'g_w_blstrpstl001', 'k2_resref': 'w_blaste_05', 'model_var': 2},
        'duelist': {'label': 'Duelist Heavy Barrel', 'k1_resref': 'g_w_blstrpstl001', 'k2_resref': 'w_blaste_05', 'model_var': 3},
        'smuggler': {'label': 'Smuggler Holdout Style', 'k1_resref': 'g_w_blstrpstl001', 'k2_resref': 'w_blaste_05', 'model_var': 4},
    },
    'robe': {
        'padawan_brown': {'label': 'Padawan Brown Robe', 'k1_resref': 'g_a_jedirobe01', 'k2_resref': 'a_robe_02', 'model_var': -1, 'texture_var': 1},
        'guardian_blue': {'label': 'Guardian Blue Robe', 'k1_resref': 'g_a_jedirobe02', 'k2_resref': 'a_robe_02', 'model_var': -1, 'texture_var': 2},
        'dark_jedi': {'label': 'Shadow Dark Robe', 'k1_resref': 'g_a_jedirobe03', 'k2_resref': 'a_robe_03', 'model_var': -1, 'texture_var': 3},
        'crimson_order': {'label': 'Crimson Council Robe', 'k1_resref': 'g_a_jedirobe04', 'k2_resref': 'a_robe_03', 'model_var': -1, 'texture_var': 4},
    },
    'armor': {
        'standard_plate': {'label': 'Standard Battle Cuirass', 'k1_resref': 'g_a_class6001', 'k2_resref': 'a_heavy_06', 'model_var': -1, 'texture_var': 1},
        'republic_cobalt': {'label': 'Republic Cobalt Trim', 'k1_resref': 'g_a_class6001', 'k2_resref': 'a_heavy_06', 'model_var': -1, 'texture_var': 2},
        'sith_obsidian': {'label': 'Obsidian Alloy Trim', 'k1_resref': 'g_a_class6001', 'k2_resref': 'a_heavy_06', 'model_var': -1, 'texture_var': 3},
        'mandalorian_beskar': {'label': 'Beskar Warplate Trim', 'k1_resref': 'g_a_class6001', 'k2_resref': 'a_heavy_06', 'model_var': -1, 'texture_var': 4},
    },
    'implant': {
        'mk1': {'label': 'Implant Lv 1 Base', 'k1_resref': 'g_i_implant101', 'k2_resref': 'e_imp1_01', 'model_var': -1},
        'mk2': {'label': 'Implant Lv 2 Base', 'k1_resref': 'g_i_implant201', 'k2_resref': 'e_imp2_01', 'model_var': -1},
        'mk3': {'label': 'Implant Lv 3 Base', 'k1_resref': 'g_i_implant301', 'k2_resref': 'e_imp3_01', 'model_var': -1},
    },
    'gadget': {
        'republic_gauntlet': {'label': 'Republic Vambrace', 'k1_resref': 'g_i_frarmbnds10', 'k2_resref': 'a_band_c01', 'model_var': 1},
        'czerka_emitter': {'label': 'Czerka Wrist Unit', 'k1_resref': 'g_i_frarmbnds10', 'k2_resref': 'a_band_c01', 'model_var': 2},
        'mandalorian_vambrace': {'label': 'Mandalorian Gauntlet', 'k1_resref': 'g_i_frarmbnds10', 'k2_resref': 'a_band_c01', 'model_var': 3},
    },
}

REFORGE_BASE_COST = 250
PURIFY_BASE_COST = 350

# Capped 2-piece / 4-piece Planetary Crafted Set Synergies (`CRAFT-6`)
PLANETARY_SET_BONUSES: dict[str, dict] = {
    'Korriban': {
        'set_name': 'Sith Warplate Mastery',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Onderon': {
        'set_name': 'Dxun Beskar Vanguard',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Manaan': {
        'set_name': 'Kolto Resonance Suit',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'regen_hp', 'value': 1},
    },
    'Tatooine': {
        'set_name': 'Dune Stalker Rig',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Kashyyyk': {
        'set_name': 'Wroshyr Vitalist Harness',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'regen_hp', 'value': 1},
    },
    'Nar Shaddaa': {
        'set_name': 'Shadow Syndicate Kit',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Dantooine': {
        'set_name': 'Enclave Guardian Vestments',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'regen_hp', 'value': 1},
    },
    'Taris': {
        'set_name': 'Undercity Survivor Gear',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Telos': {
        'set_name': 'Restoration Bastion Kit',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'regen_hp', 'value': 1},
    },
}

AUGMENT_ESSENCES: dict[str, dict] = {
    'keen_edge': {
        'name': 'Keen Edge Essence',
        'families': ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol'),
        'prop': {'kind': 'keen'},
        'npc_value_cap': 85,
    },
    'ion_capacitor': {
        'name': 'Ion Capacitor Essence',
        'families': ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol'),
        'prop': {'kind': 'damage_bonus', 'subtype': 'ion', 'value': '1d4'},
        'npc_value_cap': 80,
    },
    'slow_resonator': {
        'name': 'Chrono-Slow Essence',
        'families': ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol'),
        'prop': {'kind': 'on_hit', 'subtype': 'slow', 'value': 16},
        'npc_value_cap': 90,
    },
    'deflection_field': {
        'name': 'Deflection Matrix Essence',
        'families': ('lightsaber', 'shortsaber', 'armor', 'robe'),
        'prop': {'kind': 'blaster_deflect', 'value': 3},
        'npc_value_cap': 80,
    },
    'beskar_weave': {
        'name': 'Beskar Guard Essence',
        'families': ('armor', 'robe'),
        'prop': {'kind': 'damage_reduction', 'subtype': '1', 'value': 5},
        'npc_value_cap': 90,
    },
    'force_conduit': {
        'name': 'Force Conduit Essence',
        'families': ('robe', 'lightsaber', 'shortsaber'),
        'prop': {'kind': 'force_resistance', 'value': 18},
        'npc_value_cap': 85,
    },
    'mind_ward': {
        'name': 'Mind Ward Essence',
        'families': ('armor', 'robe'),
        'prop': {'kind': 'immunity', 'subtype': 'mind_affecting'},
        'npc_value_cap': 95,
    },
    # GEARCHECK-1 (#270) wards: they answer a boss check, drop only from the tier below (boss_checks.py), are
    # bind-on-pickup, and never come out of random dismantling.
    'antitoxin_filter': {
        'name': 'Antitoxin Filter Essence',
        'families': ('armor', 'implant'),
        'prop': {'kind': 'immunity', 'subtype': 'poison'},
        'npc_value_cap': 95,
        'ward': True,
        'bind_on_pickup': True,
        'answers': 'venom',
    },
    'steadfast_core': {
        'name': 'Steadfast Core Essence',
        'families': ('armor', 'robe'),
        'prop': {'kind': 'immunity', 'subtype': 'fear'},
        'npc_value_cap': 95,
        'ward': True,
        'bind_on_pickup': True,
        'answers': 'terror',
    },
    'crit_plating': {
        'name': 'Crit Plating Essence',
        'families': ('armor',),
        'prop': {'kind': 'immunity', 'subtype': 'critical_hit'},
        'npc_value_cap': 95,
        'ward': True,
        'bind_on_pickup': True,
        'answers': 'precision',
    },
    # Element wards: resistance to one damage type. Armour and robes.
    'insulated_weave': {
        'name': 'Insulated Weave Essence',
        'families': ('armor', 'robe'),
        'prop': {'kind': 'damage_resistance', 'subtype': 'electrical', 'value': 10},
        'npc_value_cap': 95,
        'ward': True,
        'bind_on_pickup': True,
        'answers': 'lightning',
    },
    'heat_sink_weave': {
        'name': 'Heat-Sink Weave Essence',
        'families': ('armor', 'robe'),
        'prop': {'kind': 'damage_resistance', 'subtype': 'fire', 'value': 10},
        'npc_value_cap': 95,
        'ward': True,
        'bind_on_pickup': True,
        'answers': 'flame',
    },
    'stasis_dampener': {
        'name': 'Stasis Dampener Essence',
        'families': ('armor', 'implant'),
        'prop': {'kind': 'immunity', 'subtype': 'paralysis'},
        'npc_value_cap': 95,
        'ward': True,
        'bind_on_pickup': True,
        'answers': 'stasis',
    },
    # Armour as well as robes: every robe needs Jedi Defense (baseitems reqfeat0 = 55 in both games), so a robes-only
    # weave would leave every non-Jedi without an answer to a Void check.
    'void_weave': {
        'name': 'Void-Warded Weave Essence',
        'families': ('armor', 'robe'),
        'prop': {'kind': 'force_resistance', 'value': 22},
        'npc_value_cap': 95,
        'ward': True,
        'bind_on_pickup': True,
        'answers': 'void',
    },
    'precision_optics': {
        'name': 'Precision Repair Essence',
        'families': ('armor', 'robe', 'blaster', 'pistol', 'lightsaber', 'shortsaber', 'vibroblade', 'gadget'),
        'prop': {'kind': 'skill_bonus', 'subtype': 'repair', 'value': 4},
        'npc_value_cap': 75,
    },
    'biting_crystal': {
        'name': 'Biting Crystal Essence',
        'families': ('lightsaber', 'shortsaber'),
        'element': 'acid',
        'prop': {'kind': 'on_hit', 'subtype': 'attack_disadvantage', 'value': 15, 'chance': 50},
        'grade_dc': True,
        'crystal_label': 'Biting',
        'npc_value_cap': 95,
    },
    'bright_crystal': {
        'name': 'Bright Crystal Essence',
        'families': ('lightsaber', 'shortsaber'),
        'element': 'fire',
        'prop': {'kind': 'on_hit', 'subtype': 'burn', 'value': 15, 'chance': 50},
        'grade_dc': True,
        'crystal_label': 'Bright',
        'npc_value_cap': 95,
    },
    'corruption_crystal': {
        'name': 'Corruption Crystal Essence',
        'families': ('lightsaber', 'shortsaber'),
        'element': 'darkside',
        'prop': {'kind': 'on_hit', 'subtype': 'heal_block', 'value': 15, 'chance': 50},
        'grade_dc': True,
        'crystal_label': 'Corruption',
        'npc_value_cap': 95,
    },
    'shocking_essence': {
        'name': 'Shocking Composite Essence',
        'families': ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol'),
        'props': [
            {'kind': 'damage_bonus', 'subtype': 'electrical', 'value': '1d4'},
            {'kind': 'on_hit', 'subtype': 'shocked', 'value': 15, 'chance': 50},
        ],
        'grade_dc': True,
        'crystal_label': 'Shocking',
        'npc_value_cap': 95,
    },
    'reactive_plating': {
        'name': 'Reactive Plating Essence',
        'families': ('armor', 'robe'),
        'prop': {'kind': 'reactive_armor', 'value': 2},
        'npc_value_cap': 95,
    },
}

IMPRINTABLE_FEATS: dict[str, dict] = {
    'toughness': {'name': 'Toughness', 'families': ('armor', 'robe', 'lightsaber', 'shortsaber', 'vibroblade')},
    'double_weapon_fighting': {'name': 'Two-Weapon Fighting', 'families': ('lightsaber', 'shortsaber', 'vibroblade', 'pistol')},
    'dueling': {'name': 'Dueling', 'families': ('lightsaber', 'shortsaber', 'vibroblade', 'pistol')},
    'finesse_lightsabers': {'name': 'Finesse: Lightsabers', 'families': ('lightsaber', 'shortsaber')},
    'armor_prof_heavy': {'name': 'Armor Prof: Heavy', 'families': ('armor',)},
    'weapon_focus_lightsaber': {'name': 'Focus: Lightsaber', 'families': ('lightsaber', 'shortsaber')},
    'weapon_focus_blaster': {'name': 'Focus: Blaster Pistol', 'families': ('pistol',)},
    'weapon_focus_rifle': {'name': 'Focus: Blaster Rifle', 'families': ('blaster',)},
    'iron_will': {'name': 'Iron Will', 'families': ('armor', 'robe')},
    'gear_head': {'name': 'Gear Head', 'families': ('armor', 'robe', 'blaster', 'pistol')},
}

RAID_CATALYSTS: dict[str, dict] = {
    'star_forge_alloy': {'name': 'Star Forge Alloy', 'quality_bonus': 75, 'families': ('lightsaber', 'shortsaber', 'armor', 'implant')},
    'nihilus_void_essence': {'name': 'Nihilus Void Essence', 'quality_bonus': 85, 'families': ('lightsaber', 'shortsaber', 'robe')},
    'malachor_conduit': {'name': 'Malachor Conduit', 'quality_bonus': 80, 'families': ('blaster', 'pistol', 'armor', 'robe', 'implant', 'gadget')},
    # EVENT-2: one of these per kill of the Elder Krayt Matriarch (level 45+), weighted 40/30/30.
    'krayt_dragon_pearl': {'name': 'Krayt Dragon Pearl', 'quality_bonus': 90, 'families': ('lightsaber', 'shortsaber')},
    'elder_krayt_scale': {'name': 'Elder Krayt Scale', 'quality_bonus': 85, 'families': ('armor', 'robe')},
    'krayt_venom_sac': {'name': 'Krayt Venom Sac', 'quality_bonus': 85, 'families': ('vibroblade', 'blaster', 'pistol')},
}

VARIANT_SCHEMATICS: dict[str, dict] = {
    'sun_crusher_saber': {'family': 'lightsaber', 'name': 'Sun-Crusher Emitter Variant', 'bonus_q': 35},
    'mandalorian_beskargam': {'family': 'armor', 'name': 'Mandalorian Beskargam Plate', 'bonus_q': 35},
    'czerka_ion_carbine': {'family': 'blaster', 'name': 'Czerka Ion-Arc Carbine', 'bonus_q': 35},
    'arc_caster_robe': {'family': 'robe', 'name': 'Elder Arc-Conduit Robe', 'bonus_q': 35},
    # EVENT-2: the krayt hunt's own pool. 'pool' keeps them out of crafting discovery and other bosses' drops.
    'krayt_pearl_emitter': {'family': 'lightsaber', 'name': 'Krayt-Pearl Saber Emitter', 'bonus_q': 40, 'pool': 'krayt'},
    'elder_krayt_plate': {'family': 'armor', 'name': 'Elder Krayt Scale Plate', 'bonus_q': 40, 'pool': 'krayt'},
    'krayt_bone_vibroblade': {'family': 'vibroblade', 'name': 'Krayt Bone Vibroblade', 'bonus_q': 40, 'pool': 'krayt'},
    'dune_hunter_robe': {'family': 'robe', 'name': "Dune Hunter's Robe", 'bonus_q': 40, 'pool': 'krayt'},
}

ALLOWLISTED_PROP_LIMITS = {
    'attack_bonus': (1, 5),
    'enhancement': (1, 5),
    'ac_bonus': (1, 4),
    'ability_bonus': (1, 4),
    'skill_bonus': (1, 6),
    'save_bonus': (1, 4),
    'blaster_deflect': (1, 4),
    'force_resistance': (12, 24),
    'regen_hp': (1, 3),
    'regen_fp': (1, 3),
    'decreased_ac': (1, 4),
    'decreased_save': (1, 4),
    'decreased_ability': (1, 4),
    'decreased_skill': (1, 6),
    'reactive_armor': (1, 3),
}
ALLOWLISTED_HARD_CC_RIDERS: frozenset[str] = frozenset({'stun', 'paralyze', 'confusion', 'fear'})
ALLOWLISTED_SOFT_RIDERS: frozenset[str] = frozenset({
    'slow', 'ability_drain', 'poison',
    'attack_disadvantage', 'burn', 'heal_block', 'shocked',
})

TURN_CONDITIONS = ('STABLE', 'HARMONIC', 'SURGING', 'VOLATILE')
CONDITION_MODIFIERS = {
    'STABLE': {'prog': 1.00, 'qual': 1.00, 'stab': 1.00},
    'HARMONIC': {'prog': 1.05, 'qual': 1.40, 'stab': 0.75},
    'SURGING': {'prog': 1.35, 'qual': 1.30, 'stab': 1.25},
    'VOLATILE': {'prog': 1.15, 'qual': 1.55, 'stab': 1.55},
}
