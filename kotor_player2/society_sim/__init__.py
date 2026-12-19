"""Universal Society Sim .NET 10 JSON-lines client, KotOR wilderness ecology adapter, and validity probe."""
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
from .validator import run_validity_audit

__all__ = [
    'GENERIC_SITES',
    'PILOT_WILDERNESS_ZONES',
    'SocietySimClient',
    'SocietySimError',
    'SocietySimTimeout',
    'SocietySimUnavailable',
    'WildernessEcologyAdapter',
    'WildernessSiteMap',
    'probe_modules',
    'quarantine_corrupt_checkpoint',
    'read_pair_marker',
    'resolve_cli_dll',
    'run_validity_audit',
    'write_pair_marker',
]
