"""Unified Autonomous Internet Discovery & Research Engine (Phase 3).

Coordinates:
1. Real internet search (WebSearchProvider).
2. YouTube discovery & permitted transcript extraction (YouTubeDiscoveryProvider).
3. arXiv academic paper discovery (ArXivDiscoveryProvider).
4. Financial news & regulatory research (RegulatoryNewsProvider).
5. Multi-source research synthesis (ResearchSynthesizer).
6. Deduplicated persistent searchable knowledge base (ResearchKnowledgeBase).
7. Causal hybrid semantic RAG retrieval (SemanticRAGRetriever).
8. Autonomous research task generation from trading errors and knowledge gaps (AutonomousResearchTaskGenerator).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Any, Callable, Mapping, Sequence

from analysis.outcome_diagnostics import TradeDiagnosisResult
from research.contracts.models import ResearchDocument
from research.discovery.arxiv_provider import ArXivDiscoveryProvider
from research.discovery.autonomous_tasks import AutonomousResearchTaskGenerator
from research.discovery.contracts import (
    AutonomousResearchTask,
    ResearchSourceType,
    ResearchSynthesisReport,
    ResearchTaskStatus,
)
from research.discovery.knowledge_base import ResearchKnowledgeBase
from research.discovery.network_client import SecureHttpClient
from research.discovery.regulatory_provider import RegulatoryNewsProvider
from research.discovery.search_provider import WebSearchProvider
from research.discovery.security import ResearchSecurityGate
from research.discovery.semantic_rag import SemanticRAGRetriever
from research.discovery.synthesizer import ResearchSynthesizer
from research.discovery.youtube_provider import YouTubeDiscoveryProvider
from research.retrieval.interface import RetrievalHit


class AutonomousResearchEngine:
    """Production autonomous research coordinator for STOCK_BOT Phase 3."""

    def __init__(
        self,
        *,
        base_dir: str | Path = ".stock_bot_runtime/research",
        security_gate: ResearchSecurityGate | None = None,
        network_client: SecureHttpClient | None = None,
        knowledge_base: ResearchKnowledgeBase | None = None,
        search_provider: WebSearchProvider | None = None,
        youtube_provider: YouTubeDiscoveryProvider | None = None,
        arxiv_provider: ArXivDiscoveryProvider | None = None,
        regulatory_provider: RegulatoryNewsProvider | None = None,
        rag_retriever: SemanticRAGRetriever | None = None,
        synthesizer: ResearchSynthesizer | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.clock = clock or (lambda: datetime.now(timezone.utc))

        self.security_gate = security_gate or ResearchSecurityGate()
        self.network_client = network_client or SecureHttpClient(security_gate=self.security_gate)
        self.knowledge_base = knowledge_base or ResearchKnowledgeBase(
            storage_path=self.base_dir / "research_knowledge.jsonl",
            clock=self.clock,
        )

        self.search_provider = search_provider or WebSearchProvider(
            security_gate=self.security_gate,
            network_client=self.network_client,
            clock=self.clock,
        )
        self.youtube_provider = youtube_provider or YouTubeDiscoveryProvider(
            security_gate=self.security_gate,
            network_client=self.network_client,
            clock=self.clock,
        )
        self.arxiv_provider = arxiv_provider or ArXivDiscoveryProvider(
            security_gate=self.security_gate,
            network_client=self.network_client,
            clock=self.clock,
        )
        self.regulatory_provider = regulatory_provider or RegulatoryNewsProvider(
            security_gate=self.security_gate,
            network_client=self.network_client,
            clock=self.clock,
        )

        self.rag_retriever = rag_retriever or SemanticRAGRetriever()
        self.synthesizer = synthesizer or ResearchSynthesizer(clock=self.clock)

        self.tasks_file = self.base_dir / "autonomous_research_tasks.jsonl"
        self.syntheses_file = self.base_dir / "research_syntheses.jsonl"

        self._lock = threading.RLock()
        self._tasks: dict[str, AutonomousResearchTask] = {}
        self._syntheses: dict[str, ResearchSynthesisReport] = {}

        with self._lock:
            self._rehydrate()

    def _rehydrate(self) -> None:
        """Reload historical tasks and syntheses across restarts."""
        if self.tasks_file.exists():
            try:
                for line in self.tasks_file.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        t = AutonomousResearchTask.from_dict(json.loads(line))
                        self._tasks[t.task_id] = t
            except Exception:
                pass

        if self.syntheses_file.exists():
            try:
                for line in self.syntheses_file.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        s = ResearchSynthesisReport.from_dict(json.loads(line))
                        self._syntheses[s.synthesis_id] = s
            except Exception:
                pass

    def _persist_task(self, task: AutonomousResearchTask) -> None:
        self._tasks[task.task_id] = task
        self.tasks_file.parent.mkdir(parents=True, exist_ok=True)
        with self.tasks_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(task.to_dict(), sort_keys=True) + "\n")

    def _persist_synthesis(self, synthesis: ResearchSynthesisReport) -> None:
        self._syntheses[synthesis.synthesis_id] = synthesis
        self.syntheses_file.parent.mkdir(parents=True, exist_ok=True)
        with self.syntheses_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(synthesis.to_dict(), sort_keys=True) + "\n")

    def research_topic(
        self,
        topic: str,
        *,
        symbols: Sequence[str] = (),
        source_types: Sequence[ResearchSourceType] = (
            ResearchSourceType.WEB_SEARCH,
            ResearchSourceType.ARXIV,
            ResearchSourceType.REGULATORY,
        ),
        max_results_per_source: int = 3,
        as_of: datetime | None = None,
    ) -> tuple[tuple[ResearchDocument, ...], ResearchSynthesisReport]:
        """Execute multi-source discovery, index in knowledge base, and synthesize findings."""
        with self._lock:
            now = as_of or self.clock()
            all_documents: list[ResearchDocument] = []
            clean_symbols = tuple(sorted(set(s.strip().upper() for s in symbols if s.strip())))

            # 1. Run requested discovery providers
            for st in source_types:
                try:
                    if st == ResearchSourceType.WEB_SEARCH:
                        docs = self.search_provider.search(
                            topic,
                            symbols=clean_symbols,
                            max_results=max_results_per_source,
                            as_of=now,
                        )
                        all_documents.extend(docs)
                    elif st == ResearchSourceType.YOUTUBE:
                        docs = self.youtube_provider.search_and_extract(
                            topic,
                            symbols=clean_symbols,
                            max_results=max_results_per_source,
                            as_of=now,
                        )
                        all_documents.extend(docs)
                    elif st == ResearchSourceType.ARXIV:
                        docs = self.arxiv_provider.search_papers(
                            topic,
                            symbols=clean_symbols,
                            max_results=max_results_per_source,
                            as_of=now,
                        )
                        all_documents.extend(docs)
                    elif st in (ResearchSourceType.REGULATORY, ResearchSourceType.FINANCIAL_NEWS):
                        docs = self.regulatory_provider.fetch_regulatory_and_news(
                            symbols=clean_symbols,
                            query=topic,
                            max_results=max_results_per_source,
                            as_of=now,
                        )
                        all_documents.extend(docs)
                except Exception:
                    # Individual provider failure does not halt other channels
                    continue

            # 2. Ingest and deduplicate in Knowledge Base
            self.knowledge_base.add_batch(all_documents)

            # 3. Multi-source synthesis
            doc_seq = tuple(all_documents)
            if not doc_seq:
                # Fallback to general query in KB if providers returned empty
                doc_seq = self.knowledge_base.query(symbols=clean_symbols, limit=5)

            if doc_seq:
                synthesis = self.synthesizer.synthesize(
                    topic,
                    doc_seq,
                    symbols=clean_symbols,
                    as_of=now,
                )
            else:
                synthesis = ResearchSynthesisReport(
                    synthesis_id=f"SYN-EMPTY-{int(now.timestamp())}",
                    topic=topic,
                    symbols=clean_symbols,
                    summary=f"No external or internal research documents found for {topic}.",
                    key_findings=(),
                    regime_implications="No data available.",
                    risk_factors=("Insufficient research evidence.",),
                    falsifiable_conclusions=(),
                    source_document_ids=(),
                    source_urls=(),
                    synthesized_at=now,
                )

            self._persist_synthesis(synthesis)
            return doc_seq, synthesis

    def execute_task(
        self,
        task: AutonomousResearchTask,
        *,
        as_of: datetime | None = None,
    ) -> AutonomousResearchTask:
        """Execute an autonomous research task end-to-end."""
        with self._lock:
            now = as_of or self.clock()
            executing_task = replace(task, status=ResearchTaskStatus.EXECUTING)
            self._persist_task(executing_task)

            try:
                docs, synthesis = self.research_topic(
                    topic=task.query,
                    symbols=task.symbols,
                    source_types=task.target_source_types,
                    as_of=now,
                )
                completed_task = replace(
                    executing_task,
                    status=ResearchTaskStatus.COMPLETED,
                    completed_at=now,
                    result_document_ids=tuple(d.document_id for d in docs),
                )
                self._persist_task(completed_task)
                return completed_task
            except Exception as e:
                failed_task = replace(
                    executing_task,
                    status=ResearchTaskStatus.FAILED,
                    completed_at=now,
                    error_message=str(e),
                )
                self._persist_task(failed_task)
                return failed_task

    def process_trade_outcome_diagnosis(
        self,
        diagnosis: TradeDiagnosisResult,
        *,
        as_of: datetime | None = None,
    ) -> tuple[AutonomousResearchTask, AutonomousResearchTask, ResearchSynthesisReport | None]:
        """Closed-loop hook: automatically generate and execute research addressing a trade defect."""
        with self._lock:
            now = as_of or self.clock()
            task = AutonomousResearchTaskGenerator.generate_from_trade_diagnosis(diagnosis, created_at=now)
            self._persist_task(task)

            completed_task = self.execute_task(task, as_of=now)
            # Find latest synthesis for this topic
            synthesis = next(
                (s for s in reversed(list(self._syntheses.values())) if s.topic == task.query),
                None,
            )
            return task, completed_task, synthesis

    def retrieve_context(
        self,
        query: str,
        *,
        symbols: Sequence[str] = (),
        top_k: int = 5,
        as_of: datetime | None = None,
    ) -> tuple[RetrievalHit, ...]:
        """Execute causal RAG semantic retrieval over stored knowledge base documents."""
        with self._lock:
            now = as_of or self.clock()
            docs = self.knowledge_base.all_documents()
            return self.rag_retriever.search(
                docs,
                query,
                as_of=now,
                top_k=top_k,
                symbols=symbols,
            )

    def get_tasks(self) -> list[dict[str, Any]]:
        with self._lock:
            return [t.to_dict() for t in self._tasks.values()]

    def get_syntheses(self) -> list[dict[str, Any]]:
        with self._lock:
            return [s.to_dict() for s in self._syntheses.values()]


__all__ = ["AutonomousResearchEngine"]
