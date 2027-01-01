"""Autonomous Internet Discovery & Research Engine (Phase 3)."""

from .arxiv_provider import ArXivDiscoveryProvider
from .autonomous_tasks import AutonomousResearchTaskGenerator
from .contracts import (
    AutonomousResearchTask,
    ResearchSourceType,
    ResearchSynthesisReport,
    ResearchTaskStatus,
    ResearchTaskTrigger,
)
from .engine import AutonomousResearchEngine
from .knowledge_base import DuplicateDocumentError, ResearchKnowledgeBase
from .network_client import (
    DiscoveryRuntimeMode,
    ENV_DISCOVERY_MODE_VAR,
    PinnedHTTPConnection,
    PinnedHTTPSConnection,
    SecureHttpClient,
    SecureHttpResponse,
    get_discovery_runtime_mode,
)
from .regulatory_provider import RegulatoryNewsProvider
from .search_provider import WebSearchProvider
from .security import (
    DEFAULT_APPROVED_DOMAINS,
    ResearchSecurityGate,
    ResearchSecurityViolationError,
)
from .semantic_rag import SemanticRAGRetriever
from .synthesizer import ResearchSynthesizer
from .youtube_provider import YouTubeDiscoveryProvider

__all__ = [
    "ArXivDiscoveryProvider",
    "AutonomousResearchEngine",
    "AutonomousResearchTask",
    "AutonomousResearchTaskGenerator",
    "DiscoveryRuntimeMode",
    "DuplicateDocumentError",
    "DEFAULT_APPROVED_DOMAINS",
    "ENV_DISCOVERY_MODE_VAR",
    "PinnedHTTPConnection",
    "PinnedHTTPSConnection",
    "RegulatoryNewsProvider",
    "ResearchKnowledgeBase",
    "ResearchSecurityGate",
    "ResearchSecurityViolationError",
    "ResearchSourceType",
    "ResearchSynthesisReport",
    "ResearchSynthesizer",
    "ResearchTaskStatus",
    "ResearchTaskTrigger",
    "SecureHttpClient",
    "SecureHttpResponse",
    "SemanticRAGRetriever",
    "WebSearchProvider",
    "YouTubeDiscoveryProvider",
    "get_discovery_runtime_mode",
]
