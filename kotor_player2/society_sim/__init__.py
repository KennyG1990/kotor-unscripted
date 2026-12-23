"""Universal Society Sim .NET 10 JSON-lines client, KotOR ecology/hub adapters, and validity probes."""
from __future__ import annotations

from .client import (
    SocietySimClient,
    SocietySimError,
    SocietySimTimeout,
    SocietySimUnavailable,
    probe_modules,
    quarantine_corrupt_checkpoint,
    read_pair_marker,
    resolve_cli_dll,
    society_sim_availability,
    write_pair_marker,
)
from .caravans import (
    CARAVAN_HUB_ZONES,
    GOOD_CODES,
    HUB_ZONE_TO_SITE,
    SITE_TO_HUB_ZONE,
    CaravanLogisticsAdapter,
    build_caravans_manifest,
    clamp_unit_float,
    hub_zone_for_zone,
    sanitize_shortage_signal,
)
from .ecology import (
    GENERIC_SITES,
    PILOT_WILDERNESS_ZONES,
    WildernessEcologyAdapter,
    WildernessSiteMap,
)
from .hub_memory import (
    HUB_PILOT_ZONES,
    HubMemoryAdapter,
    build_hub_memory_manifest,
)
from .validator import run_caravans_validity_audit, run_hub_memory_validity_audit, run_validity_audit

__all__ = [
    'CARAVAN_HUB_ZONES',
    'CaravanLogisticsAdapter',
    'GENERIC_SITES',
    'GOOD_CODES',
    'HUB_PILOT_ZONES',
    'HUB_ZONE_TO_SITE',
    'HubMemoryAdapter',
    'PILOT_WILDERNESS_ZONES',
    'SITE_TO_HUB_ZONE',
    'SocietySimClient',
    'SocietySimError',
    'SocietySimTimeout',
    'SocietySimUnavailable',
    'WildernessEcologyAdapter',
    'WildernessSiteMap',
    'build_caravans_manifest',
    'build_hub_memory_manifest',
    'clamp_unit_float',
    'hub_zone_for_zone',
    'probe_modules',
    'quarantine_corrupt_checkpoint',
    'read_pair_marker',
    'resolve_cli_dll',
    'run_caravans_validity_audit',
    'run_hub_memory_validity_audit',
    'run_validity_audit',
    'sanitize_shortage_signal',
    'society_sim_availability',
    'write_pair_marker',
]
