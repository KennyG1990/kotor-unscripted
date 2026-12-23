"""MMO World Director, Bosses, Camps, Loot, Combat AI, and Dynamic Events (`V080-3`)."""

# The code lives in the world_director/ package, one module per concern. This module keeps the old import path
# (`from .mmo_director import X`, `mmo_director.X`) working; add new code to the module for its concern.
from __future__ import annotations

# ruff: noqa: F401
import math  # noqa: F401
import random  # noqa: F401
import time  # noqa: F401
from . import (
    conquest as conquest_mod,
    dynamic_quests as dq_mod,
    factions as factions_mod,
    flashpoint as flashpoint_mod,
    mmo_crafting as craft_mod,
    mmo_krayt as krayt_mod,
    mmo_raids as raids_mod,
    mmo_vendors as vendors_mod,
    sandbox as sandbox_mod,
)

from .world_director.catalog import (  # noqa: F401
    ARENA_CHALLENGER_BY_ZONE,
    BANNED_STATIC_PREFIXES,
    _BEAST_TOKENS,
    BOSS_BY_ZONE,
    CAMP_BLUEPRINTS_BY_ZONE,
    CHEST_LOOT_TABLE,
    COMBAT_BARK_POOLS,
    DEFAULT_BOSS,
    DEFAULT_CAMPS,
    FORCE_PRIMER_SPELLS,
    HUB_NPCS,
    K2_CHEST_LOOT_TABLE,
    LIGHTNING_DETONATOR_SPELLS,
    MOB_LOOT_TABLE,
    PRIMER_SPELL_LABELS,
    RAID_ONLY_UNIQUES,
    RELIC_CRYSTAL_LOOT,
    SABER_DETONATOR_SPELLS,
    TECH_DETONATOR_FEATS,
    TECH_DETONATOR_SPELLS,
    TECH_PRIMER_FEATS,
    TECH_PRIMER_SPELLS,
    WARD_BREAKING_ORDNANCE_SPELLS,
    WORLD_BOSS_UNIQUE_LOOT,
    ZONE_HUB_SPAWN_OVERRIDES,
)
from .world_director.barks import (  # noqa: F401
    select_combat_bark_for_template,
)
from .world_director.creature_traits import (  # noqa: F401
    CREATURE_TRAITS,
    build_creature_trait_payload,
    compute_trait_dc,
    encode_trait_payload,
    match_creature_traits,
)
from .world_director.loot import (  # noqa: F401
    is_unique_item,
    strip_and_seed_containers,
)
from .world_director.paths import (  # noqa: F401
    _segment_clear_of_triggers,
)
from .world_director.ship_deck import (  # noqa: F401
    SHIP3_HARDPOINT_ORDER,
    ShipDeckMixin,
)
from .world_director.director import (  # noqa: F401
    WorldDirectorMixin,
)
