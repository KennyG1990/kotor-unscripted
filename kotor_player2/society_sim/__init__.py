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
    write_pair_marker,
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
from .validator import run_hub_memory_validity_audit, run_validity_audit

__all__ = [
    'GENERIC_SITES',
    'HUB_PILOT_ZONES',
    'HubMemoryAdapter',
    'PILOT_WILDERNESS_ZONES',
    'SocietySimClient',
    'SocietySimError',
    'SocietySimTimeout',
    'SocietySimUnavailable',
    'WildernessEcologyAdapter',
    'WildernessSiteMap',
    'build_hub_memory_manifest',
    'probe_modules',
    'quarantine_corrupt_checkpoint',
    'read_pair_marker',
    'resolve_cli_dll',
    'run_hub_memory_validity_audit',
    'run_validity_audit',
    'write_pair_marker',
]
