"""WorldDirectorMixin: the daemon's world director, built from one mixin per concern."""
from __future__ import annotations
from .clock import WorldClockMixin
from .combat_loop import CombatLoopMixin
from .force_combat import ForceCombatMixin
from .guides import HubGuidesMixin
from .leads import LeadsMixin
from .hubs import HubSetupMixin
from .npc_barks import NpcBarksMixin
from .respawns import RespawnsMixin
from .ship_deck import ShipDeckMixin
from .spawning import SpawningMixin
from .world_events import WorldEventsMixin
from .world_cues import WorldCuesMixin
from .world_init import WorldInitMixin


class WorldDirectorMixin(
    WorldClockMixin,
    NpcBarksMixin,
    SpawningMixin,
    HubSetupMixin,
    ShipDeckMixin,
    HubGuidesMixin,
    LeadsMixin,
    WorldCuesMixin,
    WorldInitMixin,
    RespawnsMixin,
    WorldEventsMixin,
    ForceCombatMixin,
    CombatLoopMixin,
):
    """World clock, camp spawning, boss encounters, relic rifts, combat AI, and combo combos."""

    # Placeables.2da appearances verified against test-install/data/2da.bif
    PLC_COMP_PANEL = 23      # PLC_CompPnl (1.69m x 0.40m x 1.44m tech console)
    PLC_FOOTLOCKER = 39      # PLC_FootLker (0.60m x 1.20m x 0.40m med/supply chest)
    PLC_LARGE_LOCKER = 67    # PLC_LockerLg (0.35m x 0.45m x 1.95m upright wall locker)
    PLC_INFO_TERMINAL = 53   # PLC_InfoTerm (0.80m x 0.49m x 1.55m slim transit kiosk)
    PLC_RAKATAN_HOLO = 133   # PLC_RakatHol (1.00m x 1.00m x 0.50m wilderness rift relic)
    _SAFE_ZONE_STORY_AMBUSHER_TAGS = frozenset({
        'trooper1', 'droid1', 'droid2', 'calonord', 'darthbandon',
    })
    _MANAAN_BAY_SITH_TAGS = frozenset({
        'g_darkjedi01', 'g_sithtroop02', 'g_sithtroop06',
    })
    _FORCE_BOSS_SPELLS = '19,20,17,40,22,31,26,25,35,38,11,15,32,4'
    _FORCE_ADEPT_SPELLS = '18,48,30,23,45,43,9,15,49'
    _MELEE_FEATS = '11,28'
    _RANGED_FEATS = '30,29'
