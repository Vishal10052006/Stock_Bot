"""Live Research Bot runtime adapters.

The live layer owns provider polling and an in-memory causal evidence cache.
It does not create trading decisions.
"""

from research.live.runtime import (
    LiveResearchCache,
    LiveResearchRuntime,
    create_live_research_runtime,
)

__all__ = [
    "LiveResearchCache",
    "LiveResearchRuntime",
    "create_live_research_runtime",
]
