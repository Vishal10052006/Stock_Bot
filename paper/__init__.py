"""Paper-trading runtime package."""

from __future__ import annotations

__all__ = [
    "DEFAULT_ARENA_BACKUP_DIR",
    "DEFAULT_ARENA_DB_PATH",
    "MaxChallengersReachedError",
    "PaperArena",
    "PaperArenaConfig",
]


def __getattr__(name: str):
    if name in __all__:
        from . import arena

        return getattr(arena, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
