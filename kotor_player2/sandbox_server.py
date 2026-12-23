"""Dedicated Real-Time Galaxy Sandbox Server Core, AI Fallback Ping & MMO Economy.

Runs on top of `play/fork/host/engine.exe --dedicated --coop-no-pause` so the
server owns all combat, XP, credits, quest progression, respawning monster camps,
5-phase raid World Bosses, Level-8 Jedi Order / Sith Academy trials, static-unique
stripping, and randomized respawning container loot.

IMPORTANT (--dedicated rule): `Game::Screen::Conversation` on `--dedicated`
broadcasts the conversation GUI to EVERY connected player (`coopdedicated.cpp`).
All NPC dialogue, quests, and trial prompts therefore run in 100% real time via
creature clicks (`talkRequests`) + Co-Op Chat (`coopchat` / `coopsay`) — never
calling `talkopen` on the dedicated host.

Domain mixins (`V080-3`):
  - `WorldDirectorMixin` (`mmo_director.py`)
  - `ProgressionAndQuestsMixin` (`mmo_progression.py`)
  - `ChatAndInteractionsMixin` (`mmo_chat_commands.py`)
  - `TransitAndHudMixin` (`mmo_transit.py`)
"""

# The code lives in the mmo_server/ package, one module per concern. This module keeps the old import path
# (`from .sandbox_server import X`, `sandbox_server.X`) working; add new code to the module for its concern.
from __future__ import annotations

# ruff: noqa: F401
from dataclasses import asdict, dataclass, field  # noqa: F401
import base64  # noqa: F401
import collections  # noqa: F401
import concurrent.futures  # noqa: F401
import json  # noqa: F401
import math  # noqa: F401
import os  # noqa: F401
from pathlib import Path  # noqa: F401
import random  # noqa: F401
import re  # noqa: F401
import secrets  # noqa: F401
import threading  # noqa: F401
import time  # noqa: F401
from . import (
    ailive_cards as ailive_cards_mod,
    backend,
    cluster_store as store_mod,
    conquest as conquest_mod,
    destiny as destiny_mod,
    diagnostics as diag_mod,
    engine as eng_mod,
    games as games_mod,
    github_updater as updater_mod,
    jedi,
    locker as locker_mod,
    mmo_bounties as bounties_mod,
    mmo_crafting as craft_mod,
    mmo_directory as dir_mod,
    mmo_economy as econ_mod,
    mmo_events as events_mod,
    mmo_krayt as krayt_mod,
    mmo_mercenaries as merc_mod,
    mmo_raids as raids_mod,
    mmo_ship_fleet as fleet_mod,
    mmo_social as social_mod,
    mmo_vendors as vendors_mod,
    openrouter_setup,
    origins as origins_mod,
    sandbox as sandbox_mod,
    settings_page,
    story_director as story_mod,
)
from .mmo_chat_commands import ChatAndInteractionsMixin  # noqa: F401
from .mmo_director import (
    ARENA_CHALLENGER_BY_ZONE,
    BANNED_STATIC_PREFIXES,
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
    WorldDirectorMixin,
    ZONE_HUB_SPAWN_OVERRIDES,
    _BEAST_TOKENS,
    _segment_clear_of_triggers,
    is_unique_item,
    select_combat_bark_for_template,
    strip_and_seed_containers,
)
from .mmo_progression import (
    D20_K2_LEVEL_THRESHOLDS,
    D20_LEVEL_THRESHOLDS,
    ProgressionAndQuestsMixin,
    d20_level_from_xp,
)
from .mmo_transit import TransitAndHudMixin  # noqa: F401

from .mmo_server.constants import (  # noqa: F401
    CLASS_ID_TO_KEY,
    DEFAULT_GALAXY_PLAYERS,
    DEFAULT_PLAYERS_PER_ZONE,
    DEFAULT_PROJECT_GAME_ID,
    DISTRICT_ORDER,
    K2_STARTER_KITS,
    MAX_GALAXY_PLAYERS,
    MAX_PLAYERS_PER_ZONE,
    MODEL_SLUG_RE,
    NONFORCE_STARTER_FEATS,
    _SANDBOX_OP_NAME_RE,
    STARTER_KITS,
)
from .mmo_server.menu_actions import (  # noqa: F401
    _BoundMenuActions,
)
from .mmo_server.config import (  # noqa: F401
    apply_server_preset,
    _clean_bool,
    _clean_float,
    _clean_int,
    load_server_config,
    SandboxServerConfig,
    save_server_config,
    server_config_path,
    SERVER_PRESETS,
)
from .mmo_server.ai_router import (  # noqa: F401
    ping_ai_backend,
    _project_game_client_id,
    _resolve_openrouter_key,
    SandboxAiRouter,
)
from .mmo_server.daemon import (  # noqa: F401
    SandboxServerDaemon,
)
