"""Production entity master and boundary-safe entity resolution subsystem."""
from research.entities.master import EntityMaster
from research.entities.registry import (
    AMBIGUOUS_GROUP_ALIASES,
    COMMON_WORD_STOPWORDS,
    DEFAULT_EQUITY_ALIASES,
    normalize_symbol,
)
from research.entities.resolver import EntityResolutionDetails, EntityResolver

__all__ = [
    "EntityMaster",
    "EntityResolver",
    "EntityResolutionDetails",
    "DEFAULT_EQUITY_ALIASES",
    "AMBIGUOUS_GROUP_ALIASES",
    "COMMON_WORD_STOPWORDS",
    "normalize_symbol",
]

