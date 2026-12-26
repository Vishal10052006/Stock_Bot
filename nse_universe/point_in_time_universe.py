"""Pure re-export facade for point-in-time NSE index universe helpers."""

from market.data.historical.point_in_time_universe import (
    PointInTimeUniverseResult,
    UniverseExclusion,
    UniverseIdentityRecord,
    build_point_in_time_universe,
    resolve_symbol_isin,
    resolve_symbol_rename,
    universe_as_of,
    universe_coverage,
    universe_members_with_metadata,
    vendored_indices,
)

__all__ = [
    "PointInTimeUniverseResult",
    "UniverseExclusion",
    "UniverseIdentityRecord",
    "build_point_in_time_universe",
    "resolve_symbol_isin",
    "resolve_symbol_rename",
    "universe_as_of",
    "universe_coverage",
    "universe_members_with_metadata",
    "vendored_indices",
]
