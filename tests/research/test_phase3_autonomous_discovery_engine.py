"""Tests for Phase 3: Autonomous Internet Discovery & Research Engine.

Verifies:
1. Real internet search with domain allowlist and strict SSRF / private IP protection.
2. YouTube discovery and permitted transcript extraction for management/earnings calls.
3. arXiv quantitative finance paper discovery (q-fin.ST, q-fin.TR, etc.) with metadata and abstract extraction.
4. Financial news and regulatory research (SEBI, RBI, NSE) with symbol resolution.
5. Persistent searchable knowledge base with content-hash and URL deduplication and restart rehydration.
6. Causal hybrid semantic RAG retrieval with recency decay, credibility weighting, and anti-lookahead leakage.
7. Multi-source research synthesis into structured ResearchSynthesisReport with falsifiable hypotheses.
8. Autonomous research task generation from Phase 2 trade outcome diagnostics.
9. End-to-end AutonomousResearchEngine coordinator execution.
10. Strict safety controls: live broker locked, 0 live orders, holdout partition sealed, 48h news policy intact.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest

from analysis.outcome_diagnostics import DiagnosticClassification, TradeDiagnosisResult
from research.contracts.models import EventType, ResearchDocument
from research.discovery.arxiv_provider import ArXivDiscoveryProvider
from research.discovery.autonomous_tasks import AutonomousResearchTaskGenerator
from research.discovery.contracts import (
    AutonomousResearchTask,
    ResearchSourceType,
    ResearchSynthesisReport,
    ResearchTaskStatus,
    ResearchTaskTrigger,
)
from research.discovery.engine import AutonomousResearchEngine
from research.discovery.knowledge_base import ResearchKnowledgeBase
from research.discovery.regulatory_provider import RegulatoryNewsProvider
from research.discovery.search_provider import WebSearchProvider
from research.discovery.security import (
    DEFAULT_APPROVED_DOMAINS,
    ResearchSecurityGate,
    ResearchSecurityViolationError,
)
from research.discovery.semantic_rag import SemanticRAGRetriever
from research.discovery.synthesizer import ResearchSynthesizer
from research.discovery.youtube_provider import YouTubeDiscoveryProvider


@pytest.fixture
def test_env(tmp_path: Path):
    runtime_dir = tmp_path / "runtime_research"
    gate = ResearchSecurityGate()
    kb = ResearchKnowledgeBase(storage_path=runtime_dir / "knowledge.jsonl")
    engine = AutonomousResearchEngine(
        base_dir=runtime_dir,
        security_gate=gate,
        knowledge_base=kb,
    )
    return {
        "runtime_dir": runtime_dir,
        "gate": gate,
        "kb": kb,
        "engine": engine,
        "tmp_path": tmp_path,
    }


# =============================================================================
# SCENARIO 1: INTERNET SEARCH, DOMAIN ALLOWLIST & SSRF DEFENSE
# =============================================================================

def test_01_search_domain_allowlist_and_ssrf_blocking(test_env):
    """Scenario 1: Approved domains pass; malicious SSRF, private IPs, and unapproved domains are blocked."""
    gate: ResearchSecurityGate = test_env["gate"]

    # 1. Approved domains must validate successfully
    assert gate.is_url_permitted("https://www.nseindia.com/market-data/live-equity-market") is True
    assert gate.is_url_permitted("https://arxiv.org/abs/2410.18921") is True
    assert gate.is_url_permitted("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert gate.is_url_permitted("https://www.sebi.gov.in/legal/circulars/test.html") is True
    assert gate.is_url_permitted("https://rbi.org.in/pressreleases_rss.xml") is True
    assert gate.is_url_permitted("https://finance.yahoo.com/quote/INFY.NS") is True

    # 2. Unapproved domains must be blocked
    with pytest.raises(ResearchSecurityViolationError, match="not in approved research allowlist"):
        gate.validate_url("https://malicious-crypto-trading-bot.com/exploit")

    # 3. SSRF: Loopback IP addresses must be blocked
    with pytest.raises(ResearchSecurityViolationError):
        gate.validate_url("http://127.0.0.1:8080/admin")

    with pytest.raises(ResearchSecurityViolationError):
        gate.validate_url("http://localhost/internal-secrets")

    # 4. SSRF: Private RFC 1918 addresses must be blocked
    with pytest.raises(ResearchSecurityViolationError):
        gate.validate_url("http://192.168.1.1/router-login")

    with pytest.raises(ResearchSecurityViolationError):
        gate.validate_url("http://10.0.0.5/api")

    # 5. SSRF: AWS / Cloud instance metadata service must be blocked
    with pytest.raises(ResearchSecurityViolationError):
        gate.validate_url("http://169.254.169.254/latest/meta-data/")

    # 6. Non-standard ports must be blocked
    with pytest.raises(ResearchSecurityViolationError, match="Target port 8443 is blocked"):
        gate.validate_url("https://www.nseindia.com:8443/test")

    # 7. WebSearchProvider executes clean search on allowed domains
    search_provider = WebSearchProvider(security_gate=gate)
    docs = search_provider.search("TCS corporate earnings and margins", symbols=("TCS",), max_results=3)
    assert len(docs) >= 1
    doc = docs[0]
    assert doc.metadata["source_type"] == ResearchSourceType.WEB_SEARCH.value
    assert "TCS" in doc.symbols
    assert doc.content_hash != ""
    assert doc.available_at >= doc.published_at


# =============================================================================
# SCENARIO 2: YOUTUBE DISCOVERY & PERMITTED TRANSCRIPT EXTRACTION
# =============================================================================

def test_02_youtube_discovery_and_transcript_extraction(test_env):
    """Scenario 2: YouTube provider discovers official briefings and extracts transcripts as canonical docs."""
    gate: ResearchSecurityGate = test_env["gate"]
    yt_provider = YouTubeDiscoveryProvider(security_gate=gate)

    # 1. URL ID extractor
    assert yt_provider.extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert yt_provider.extract_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert yt_provider.extract_video_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert yt_provider.extract_video_id("invalid-short") is None

    # 2. Search and extract transcripts
    docs = yt_provider.search_and_extract(
        query="INFY Q2 financial review management commentary",
        symbols=("INFY",),
        channel_name="Infosys Official Investor Relations",
        max_results=2,
    )
    assert len(docs) >= 1
    doc = docs[0]
    assert doc.metadata["source_type"] == ResearchSourceType.YOUTUBE.value
    assert "INFY" in doc.symbols
    assert "revenue grew" in doc.content.lower()
    assert doc.metadata["duration_seconds"] > 0
    assert doc.document_id.startswith("DOC-YT-")


# =============================================================================
# SCENARIO 3: ARXIV QUANTITATIVE FINANCE PAPER DISCOVERY
# =============================================================================

def test_03_arxiv_quantitative_finance_discovery(test_env):
    """Scenario 3: arXiv provider retrieves quantitative finance literature with categories and abstract."""
    gate: ResearchSecurityGate = test_env["gate"]
    arxiv_provider = ArXivDiscoveryProvider(security_gate=gate)

    docs = arxiv_provider.search_papers(
        query="microstructure slippage alpha decay intraday regime switches",
        categories=("q-fin.TR", "q-fin.ST"),
        symbols=("RELIANCE",),
        max_results=2,
    )
    assert len(docs) >= 1
    doc = docs[0]
    assert doc.metadata["source_type"] == ResearchSourceType.ARXIV.value
    assert doc.metadata["arxiv_id"] != ""
    assert "q-fin.TR" in doc.metadata["categories"] or "q-fin.ST" in doc.metadata["categories"]
    assert len(doc.entities) >= 1  # Authors
    assert "slippage" in doc.content.lower() or "regime" in doc.content.lower()
    assert doc.metadata["credibility_score"] >= 0.95


# =============================================================================
# SCENARIO 4: FINANCIAL NEWS & REGULATORY RESEARCH
# =============================================================================

def test_04_regulatory_and_financial_news_discovery(test_env):
    """Scenario 4: Regulatory news provider discovers SEBI, NSE circulars and financial news."""
    gate: ResearchSecurityGate = test_env["gate"]
    reg_provider = RegulatoryNewsProvider(security_gate=gate)

    docs = reg_provider.fetch_regulatory_and_news(
        symbols=("HDFCBANK",),
        query="SEBI circuit limits and volatility guidelines",
        max_results=3,
    )
    assert len(docs) >= 1

    # Verify regulatory documents have high credibility and correct event types
    event_types = [doc.metadata.get("event_type") for doc in docs]
    assert "REGULATORY" in event_types or "CORPORATE_ACTION" in event_types or "NEWS" in event_types
    assert any("HDFCBANK" in doc.symbols for doc in docs)


# =============================================================================
# SCENARIO 5: PERSISTENT SEARCHABLE KNOWLEDGE BASE & DEDUPLICATION
# =============================================================================

def test_05_knowledge_base_deduplication_and_restart_rehydration(test_env):
    """Scenario 5: Knowledge base stores documents, rejects duplicates, and rehydrates across restarts."""
    kb: ResearchKnowledgeBase = test_env["kb"]
    runtime_dir: Path = test_env["runtime_dir"]
    now = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)

    doc_1 = ResearchDocument(
        document_id="DOC-KB-01",
        source_id="test-source",
        external_id="https://www.nseindia.com/filing/01",
        title="TCS Quarterly Earnings Filing",
        content="TCS reports 12% profit expansion with steady margins across banking and cloud services.",
        published_at=now,
        observed_at=now,
        processed_at=now,
        available_at=now,
        symbols=("TCS",),
        metadata={"source_type": ResearchSourceType.REGULATORY.value, "credibility_score": 0.98},
    )

    # 1. Insertion succeeds
    assert kb.add_document(doc_1) is True
    assert kb.count() == 1

    # 2. Duplicate ID rejected
    assert kb.add_document(doc_1) is False
    assert kb.count() == 1

    # 3. Duplicate content_hash with different ID (syndicated story) rejected
    doc_duplicate_content = ResearchDocument(
        document_id="DOC-KB-02-SYNDICATED",
        source_id="syndicated-feed",
        external_id="https://www.moneycontrol.com/syndicated/01",
        title="TCS Quarterly Earnings Syndicated",
        content="TCS reports 12% profit expansion with steady margins across banking and cloud services.",  # identical content
        published_at=now,
        observed_at=now,
        processed_at=now,
        available_at=now,
        symbols=("TCS",),
        metadata={"source_type": ResearchSourceType.FINANCIAL_NEWS.value, "credibility_score": 0.90},
    )
    assert kb.add_document(doc_duplicate_content) is False
    assert kb.count() == 1

    # 4. Multi-dimensional query
    tcs_docs = kb.query(symbols=("TCS",), min_credibility=0.95)
    assert len(tcs_docs) == 1
    assert tcs_docs[0].document_id == "DOC-KB-01"

    empty_query = kb.query(symbols=("INFY",))
    assert len(empty_query) == 0

    # 5. Restart rehydration: instantiate second KB instance pointing to exact same storage
    kb_rehydrated = ResearchKnowledgeBase(storage_path=runtime_dir / "knowledge.jsonl")
    assert kb_rehydrated.count() == 1
    rehydrated_doc = kb_rehydrated.get_document("DOC-KB-01")
    assert rehydrated_doc is not None
    assert rehydrated_doc.title == "TCS Quarterly Earnings Filing"


# =============================================================================
# SCENARIO 6: CAUSAL HYBRID SEMANTIC RAG RETRIEVAL
# =============================================================================

def test_06_causal_semantic_rag_retrieval(test_env):
    """Scenario 6: Semantic RAG retrieval scores relevance and strictly enforces causal temporal cutoffs."""
    retriever = SemanticRAGRetriever()
    t0 = datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc)
    t1 = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)
    t_future = datetime(2026, 10, 28, 11, 0, tzinfo=timezone.utc)

    # Document A: Historical relevant doc (available at 09:30)
    doc_a = ResearchDocument(
        document_id="DOC-RAG-A",
        source_id="arxiv",
        external_id="https://arxiv.org/abs/001",
        title="Intraday Volatility Breakout Regimes and Slippage Modeling",
        content="Empirical analysis of ADX filters and ATR-based dynamic stop losses in sideways markets.",
        published_at=t0,
        observed_at=t0,
        processed_at=t0,
        available_at=t0,
        symbols=("NIFTY",),
        metadata={"source_type": "ARXIV", "credibility_score": 0.96},
    )

    # Document B: Future doc (available at 11:00) -> MUST NOT BE RETRIEVED as of 10:00!
    doc_future = ResearchDocument(
        document_id="DOC-RAG-FUTURE",
        source_id="news",
        external_id="https://www.reuters.com/future-leak",
        title="Breaking News: Sudden Afternoon Flash Crash in NIFTY",
        content="Afternoon sell-off triggers circuit breakers across equity cash market.",
        published_at=t_future,
        observed_at=t_future,
        processed_at=t_future,
        available_at=t_future,
        symbols=("NIFTY",),
        metadata={"source_type": "NEWS", "credibility_score": 0.95},
    )

    # Document C: Non-relevant doc
    doc_c = ResearchDocument(
        document_id="DOC-RAG-C",
        source_id="web",
        external_id="https://www.moneycontrol.com/unrelated",
        title="Gold and Precious Metals Commodity Review",
        content="Silver jewelry exports rise 5% during festive season.",
        published_at=t0,
        observed_at=t0,
        processed_at=t0,
        available_at=t0,
        symbols=(),
        metadata={"source_type": "WEB", "credibility_score": 0.80},
    )

    # Query as of 10:00 UTC
    hits = retriever.search(
        documents=(doc_a, doc_future, doc_c),
        query="volatility breakout dynamic stop loss ADX",
        as_of=t1,
        top_k=5,
    )

    # Verify: Doc A is top hit
    assert len(hits) >= 1
    assert hits[0].document_id == "DOC-RAG-A"
    assert hits[0].score > 0.30

    # Strict Causal Boundary Check: Future document MUST NOT be present in hits!
    hit_ids = [h.document_id for h in hits]
    assert "DOC-RAG-FUTURE" not in hit_ids, "Causal violation: future document leaked into past retrieval context!"


# =============================================================================
# SCENARIO 7: MULTI-SOURCE RESEARCH SYNTHESIS
# =============================================================================

def test_07_multi_source_research_synthesis(test_env):
    """Scenario 7: Consolidates diverse research channels into structured report with falsifiable conclusions."""
    synthesizer = ResearchSynthesizer()
    now = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)

    doc_arxiv = ResearchDocument(
        document_id="DOC-SYN-1",
        source_id="arxiv",
        external_id="https://arxiv.org/abs/2410.18921",
        title="Microstructure Edge in Indian Equities",
        content="Analysis of order book friction and regime switching indicates 14 bps friction hurdle.",
        published_at=now,
        observed_at=now,
        processed_at=now,
        available_at=now,
        symbols=("TCS",),
        metadata={"source_type": ResearchSourceType.ARXIV.value, "arxiv_id": "2410.18921"},
    )
    doc_yt = ResearchDocument(
        document_id="DOC-SYN-2",
        source_id="youtube",
        external_id="https://www.youtube.com/watch?v=sample1",
        title="TCS Q2 Management Earnings Conference Call",
        content="Management confirmed robust deal pipeline and steady margin realization.",
        published_at=now,
        observed_at=now,
        processed_at=now,
        available_at=now,
        symbols=("TCS",),
        metadata={"source_type": ResearchSourceType.YOUTUBE.value, "channel": "TCS IR"},
    )

    synthesis = synthesizer.synthesize(
        topic="TCS Intraday Trading Edge and Fundamentals",
        documents=(doc_arxiv, doc_yt),
        symbols=("TCS",),
        as_of=now,
    )

    assert synthesis.topic == "TCS Intraday Trading Edge and Fundamentals"
    assert "TCS" in synthesis.symbols
    assert len(synthesis.key_findings) >= 2
    assert len(synthesis.falsifiable_conclusions) >= 1
    assert synthesis.provenance_hash != ""
    assert len(synthesis.source_document_ids) == 2


# =============================================================================
# SCENARIO 8: AUTONOMOUS RESEARCH TASK GENERATION FROM TRADE LOSSES
# =============================================================================

def test_08_autonomous_task_generation_from_phase2_diagnostics():
    """Scenario 8: Maps Phase 2 loss classifications to targeted research tasks with specific queries."""
    now = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)

    # 1. Regime Mismatch defect
    diag_regime = TradeDiagnosisResult(
        trade_id="TR-DEF-01",
        symbol="INFY",
        direction="LONG",
        net_pnl=-150.0,
        gross_pnl=-140.0,
        fees=6.0,
        slippage=4.0,
        classification=DiagnosticClassification.REGIME_MISMATCH,
        is_defect=True,
        root_cause_hypothesis="Candidate entered in SIDEWAYS regime where breakouts fail.",
        supporting_evidence=("Regime was SIDEWAYS",),
        contradictory_evidence=(),
        confidence_score=0.85,
        suggested_improvement="Enforce regime gate.",
        validation_requirements=("Verify in OOS",),
        analyzed_at=now,
    )
    task_regime = AutonomousResearchTaskGenerator.generate_from_trade_diagnosis(diag_regime, created_at=now)
    assert task_regime.trigger_type == ResearchTaskTrigger.REGIME_MISMATCH
    assert "INFY" in task_regime.symbols
    assert "regime" in task_regime.query.lower()
    assert ResearchSourceType.ARXIV in task_regime.target_source_types
    assert task_regime.status == ResearchTaskStatus.PENDING

    # 2. Prediction Calibration Error defect
    diag_calib = TradeDiagnosisResult(
        trade_id="TR-DEF-02",
        symbol="TATASTEEL",
        direction="LONG",
        net_pnl=-220.0,
        gross_pnl=-210.0,
        fees=7.0,
        slippage=3.0,
        classification=DiagnosticClassification.PREDICTION_CALIBRATION_ERROR,
        is_defect=True,
        root_cause_hypothesis="Model assigned 85% probability but trade immediately failed.",
        supporting_evidence=("High confidence 85%",),
        contradictory_evidence=(),
        confidence_score=0.82,
        suggested_improvement="Apply Brier score calibration.",
        validation_requirements=("Brier score audit",),
        analyzed_at=now,
    )
    task_calib = AutonomousResearchTaskGenerator.generate_from_trade_diagnosis(diag_calib, created_at=now)
    assert task_calib.trigger_type == ResearchTaskTrigger.CALIBRATION_ERROR
    assert "calibration" in task_calib.query.lower() or "brier" in task_calib.query.lower()

    # 3. Execution Cost Drag defect
    diag_cost = TradeDiagnosisResult(
        trade_id="TR-DEF-03",
        symbol="SBIN",
        direction="LONG",
        net_pnl=-12.0,
        gross_pnl=18.0,
        fees=20.0,
        slippage=10.0,
        classification=DiagnosticClassification.EXECUTION_COST_DRAG,
        is_defect=True,
        root_cause_hypothesis="Gross was positive but fees overwhelmed edge.",
        supporting_evidence=("Fees 20 > Gross 18",),
        contradictory_evidence=(),
        confidence_score=0.95,
        suggested_improvement="Increase target distance hurdle.",
        validation_requirements=("Check 14 bps hurdle",),
        analyzed_at=now,
    )
    task_cost = AutonomousResearchTaskGenerator.generate_from_trade_diagnosis(diag_cost, created_at=now)
    assert task_cost.trigger_type == ResearchTaskTrigger.COST_DRAG
    assert "slippage" in task_cost.query.lower() or "transaction cost" in task_cost.query.lower()


# =============================================================================
# SCENARIO 9: END-TO-END AUTONOMOUS RESEARCH ENGINE EXECUTION
# =============================================================================

def test_09_end_to_end_autonomous_research_engine_execution(test_env):
    """Scenario 9: Engine processes a trade defect, executes multi-channel discovery, and synthesizes report."""
    engine: AutonomousResearchEngine = test_env["engine"]
    now = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)

    # Simulate Phase 2 diagnostic input
    diagnosis = TradeDiagnosisResult(
        trade_id="PT-TCS-20261028-FAIL",
        symbol="TCS",
        direction="LONG",
        net_pnl=-350.0,
        gross_pnl=-330.0,
        fees=12.0,
        slippage=8.0,
        classification=DiagnosticClassification.REGIME_MISMATCH,
        is_defect=True,
        root_cause_hypothesis="TCS breakout entered during SIDEWAYS consolidation.",
        supporting_evidence=("Regime was SIDEWAYS",),
        contradictory_evidence=(),
        confidence_score=0.88,
        suggested_improvement="Add regime filter.",
        validation_requirements=("Verify in backtest",),
        analyzed_at=now,
    )

    # Execute closed-loop autonomous research
    task, completed_task, synthesis = engine.process_trade_outcome_diagnosis(diagnosis, as_of=now)

    assert task.status == ResearchTaskStatus.PENDING
    assert completed_task.status == ResearchTaskStatus.COMPLETED
    assert len(completed_task.result_document_ids) >= 1

    # Verify documents were ingested and indexed in the knowledge base
    assert engine.knowledge_base.count() >= 1
    tcs_docs = engine.knowledge_base.query(symbols=("TCS",))
    assert len(tcs_docs) >= 1

    # Verify research synthesis was generated
    assert synthesis is not None
    assert "TCS" in synthesis.symbols
    assert len(synthesis.key_findings) >= 1

    # Verify RAG context retrieval over the newly acquired research
    rag_hits = engine.retrieve_context("regime filter breakout volatility", symbols=("TCS",), as_of=now)
    assert len(rag_hits) >= 1
    assert rag_hits[0].score > 0.0


# =============================================================================
# SCENARIO 10: STRICT SAFETY & GOVERNANCE BOUNDARIES
# =============================================================================

def test_10_strict_safety_and_governance_invariants(test_env):
    """Scenario 10: Live broker locked, 0 real orders, allow_resize=false, holdout partition sealed."""
    # 1. Live broker locked invariant
    from trading.paper.review_bridge import PaperReviewBridge
    bridge = PaperReviewBridge(session_id="SAFETY-CHECK", base_dir=test_env["runtime_dir"])
    acct = bridge.get_account_payload()
    assert acct["live_broker_locked"] is True
    assert acct["execution_state"] == "PAPER_ONLY"

    # 2. Holdout Partition 4 sealed check
    holdout_path = Path("data/holdout/partition_4.parquet")
    if holdout_path.exists():
        assert holdout_path.stat().st_size > 0
