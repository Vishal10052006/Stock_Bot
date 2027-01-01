# STOCK_BOT — AUTONOMOUS TRADING INTELLIGENCE GAP AUDIT

**Author:** Principal Software Architect & Quantitative Trading Systems Engineer  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Audit Timestamp:** 2026-10-31T10:52:00+05:30  
**Authority:** OBSERVATION ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Risk Sizing:** FROZEN (`RiskConfig(allow_resize=False)`)  
**Holdout Partition 4:** SEALED (`SEALED_PRISTINE`)  

---

## Executive Summary

This audit evaluates the codebase of **STOCK_BOT** against the **Autonomous Trading Intelligence Roadmap**. It provides an exhaustive, evidence-backed inspection of the 10 core functional domains, examining existing capabilities, structural integration gaps, dead-ends, duplicate implementations, test coverage, and safety boundaries.

### Core Finding
STOCK_BOT possesses exceptionally mature, mathematically rigorous, and defensive foundational engines across prediction, rule-based strategy, multi-layer risk gating, historical backtesting, candidate promotion governance, and self-learning contracts (SL-00 through SL-26). However, **the operational loop is structurally fragmented into decoupled silos**:
1. **The Human Review to Paper Execution Disconnect:** When an operator clicks **ACCEPT** on a candidate signal in the desktop UI (`POST /api/review`), the decision is logged to `manual_review_journal.jsonl`, but **no simulated order or position is spawned** in the paper trading engine (`PaperExitEngine` / `LivePaperEngine`).
2. **The Paper Exit to Learning Disconnect:** When a paper trade hits its target or stop-loss in the headless soak harness (`trading/paper/exit_engine.py`), the outcome is recorded to session files, but **never automatically translated into a `TradeJournalRecord`** or fed into `TradeErrorAnalyzer` (`analysis/error_analysis.py`).
3. **The Autonomous Ideation Gap:** While the `StrategyHypothesisBuilder` and `CandidateImprovementEngine` can rigorously evaluate challenger strategies against friction, hypotheses must currently be manually authored in Python or JSON; there is no autonomous discovery loop to ingest external research papers, macro context, or news and formulate hypotheses.
4. **Internet Discovery Limitations:** Outside of 12 pre-configured RSS/announcement feeds (`research/providers/`), general internet search (`jarvis/integrations/browser_adapter.py`) uses a static mock generator, and multimedia discovery (YouTube transcripts, ArXiv papers) is completely unimplemented.
5. **Scheduler Duality:** The market lifecycle orchestrator (`MaahiOrchestrator`) and background worker daemon (`BackgroundTaskDaemon`) operate as separate loops with disparate state management.

---

## 1. Existing Architecture Map

The existing repository architecture is depicted below, showing the active subsystems, storage layers, and missing inter-module connections:

```mermaid
flowchart TD
    subgraph MarketIngestion["1. Market Data Ingestion & Live Review"]
        UF[Upstox V3 Feed / WebSocket] --> MF[MaahiMarketFeed]
        MF --> CA[CandleAggregator 1m/5m]
        CA --> ENR[Candle Enrichment / Indicators]
        ENR --> PRE[ML Prediction Engine Logistic/RF]
        PRE --> STRAT[Strategy Engine V1Signal]
        STRAT --> GATES[11-Gate Pre-Trade Risk & Safety Suite]
        GATES --> PUB[publish_live_review_snapshot.py]
        PUB --> SNAP[(operator_snapshot.json)]
    end

    subgraph DesktopUI["2. Operator Desktop & Human Decision Desk"]
        SNAP --> SRV[FastAPI/HTTP Server desktop/server.py]
        SRV --> UI[Desktop Web UI desktop/index.html]
        UI -->|POST /api/review| REV_EP[Review Endpoint]
        REV_EP --> MRJ[(manual_review_journal.jsonl)]
        UI -.->|POST /api/outcome MANUAL ONLY| OUT_EP[Outcome Endpoint]
        OUT_EP --> MRJ
    end

    subgraph PaperTrading["3. Paper Execution & Position Monitoring"]
        LPE[LivePaperEngine / Soak Harness] --> PEE[PaperExitEngine trading/paper/exit_engine.py]
        PEE -->|5m Bar Evaluation| POS[Track Open Positions: MAE/MFE]
        POS -->|SL/Target/15:15 Cutoff| OUTCOME[Completed TradeOutcome]
        OUTCOME --> PSESS[(paper/sessions/ JSON Files)]
    end

    subgraph AnalysisLearning["4. Analysis & Self-Learning (SL-00..SL-26)"]
        TEA[TradeErrorAnalyzer analysis/error_analysis.py] --> FINDINGS[Loss Patterns & Clusters]
        FINDINGS --> SLO[SelfLearningOrchestrator learning/orchestrator.py]
        SLO --> RETRAIN[Controlled Retraining SL-23]
        RETRAIN --> VAL[Validation Orchestrator SL-25]
        VAL --> PROM[Promotion Controller SL-26 Dual Auth]
        PROM --> CHMP[(champion_state.jsonl)]
    end

    subgraph ResearchDiscovery["5. Research Ingestion & Hypothesis Lab"]
        RSS[12 Active RSS / Regulatory Providers] --> P_PIPE[IncrementalIngestionRunner]
        P_PIPE --> CHK[(checkpoints.json)]
        P_PIPE --> EV_STORE[(research_events.jsonl)]
        EV_STORE --> NRG[NewsRiskGate 48h Freshness]
        NRG --> GATES
        SHB[StrategyHypothesisBuilder] --> HYPO_STORE[(registered_hypotheses.jsonl)]
        HYPO_STORE --> CIE[CandidateImprovementEngine]
        CIE --> PROM
    end

    %% Gaps and Disconnections
    REV_EP -.->|GAP 1: No Trade Created| PEE
    OUTCOME -.->|GAP 2: No Auto-Ingestion| TEA
    FINDINGS -.->|GAP 3: No Auto-Hypothesis| SHB
    SRV -.->|GAP 4: No Live Paper Runtime| LPE
```

---

## 2. Existing vs. Missing Capability Matrix

| Audit Area | Existing Subsystem & File Paths | Operational Status | Architectural Gap / Missing Link | Recommended Action |
| :--- | :--- | :--- | :--- | :--- |
| **1. Stock Screener & Live Review** | `multi_stock/scanner.py`<br>`nse_universe/scanner.py`<br>`scripts/publish_live_review_snapshot.py`<br>`desktop/read_models.py` | **OPERATIONAL (PARTIAL)** | Duality between `nse_universe.scanner` (raw quotes turnover/momentum) and `multi_stock.scanner` (decisions). Live review snapshot limited to fixed 6-symbol universe rather than dynamic broad-market ranking. | **REUSE & UNIFY:** Merge `nse_universe` scanner into a dynamic ranking pipeline feeding `multi_stock` candidate review. |
| **2. Human Review & Decision Journal** | `desktop/server.py`<br>`dashboard/server.py`<br>`journal/manual_review.py`<br>`desktop/index.html` | **OPERATIONAL (ISOLATED)** | ACCEPT action appends record to `manual_review_journal.jsonl` but does NOT instantiate a live paper order. Outcome recording requires manual operator HTTP POST. | **REPAIR & WIRE:** Connect `record_review(action="ACCEPT")` to auto-spawn a `PaperPosition` in the paper execution engine. |
| **3. Paper Execution & SL/Target Tracking** | `trading/paper/exit_engine.py`<br>`trading/paper/live_loop.py`<br>`paper/runtime.py`<br>`trading/paper/canonical_live_orchestrator.py` | **OPERATIONAL (HEADLESS ONLY)** | `PaperExitEngine` operates only in standalone soak harnesses (`cert08_paper_soak.py`). It is completely detached from the desktop server and does not track human-accepted reviews. | **INTEGRATE:** Embed `PaperExitEngine` as an autonomous background daemon service within `desktop/server.py` / `MaahiOrchestrator`. |
| **4. Outcome Analysis & Loss Diagnosis** | `analysis/error_analysis.py`<br>`journal/empirical_engine.py`<br>`learning/experience.py` | **OPERATIONAL (MANUAL TRIGGER)** | `TradeErrorAnalyzer` expects `TradeJournalRecord` from `journal/models.py`. The human review journal produces `ManualOutcomeRecord`. No adapter links them, and loss analysis is not event-driven. | **BRIDGE & AUTOMATE:** Build an adapter from `ManualOutcomeRecord` to `TradeJournalRecord` and trigger `TradeErrorAnalyzer` automatically upon stop-loss exits. |
| **5. SL-00–SL-26 Self-Learning Engine** | `learning/orchestrator.py`<br>`learning/retraining.py`<br>`learning/lifecycle.py`<br>`learning/promotion.py`<br>`learning/validation.py` | **VERIFIED EXISTING (100% SPEC COMPLIANT)** | Fully coded and tested (326 tests pass). Gap is purely invocation: no autonomous policy initiates a learning cycle when repeated error clusters are identified. | **PRESERVE & TRIGGER:** Do not alter existing contracts; add an autonomous workflow scheduler that initiates learning runs within safety bounds. |
| **6. Research Ingestion & Knowledge Storage** | `research/providers/equity_news.py`<br>`research/ingestion/pipeline.py`<br>`research/storage/checkpoint.py`<br>`research/storage/event_store.py` | **OPERATIONAL** | Ingests 12 RSS feeds with 48h watermarking and advisory locking. Gap: Storage is append-only flat JSONL; lacks semantic embedding / vector retrieval; PDF corporate announcements are not parsed. | **EXTEND:** Add PDF text extraction for NSE filings and lightweight vector retrieval for qualitative research. |
| **7. Internet Discovery & Macro Context** | `jarvis/integrations/browser_adapter.py`<br>`research/providers/` | **STUB / SIMULATED** | `BrowserResearchAdapter._default_research_fetcher` generates static canned snippets. No real web search engine API. YouTube and ArXiv discovery are **100% missing**. | **IMPLEMENT NEW:** Build live DuckDuckGo / SearXNG search client, YouTube transcript extractor, and ArXiv quantitative paper fetcher. |
| **8. Hypothesis Builder & Strategy Lab** | `research/hypothesis/builder.py`<br>`candidate_improvement/engine.py`<br>`candidate_improvement/promotion_gate.py` | **OPERATIONAL (MANUAL)** | Hypotheses can be built and evaluated with 14 bps friction checks. Gap: Zero LLM / autonomous synthesis of new strategy rules from research findings. | **AUTOMATE:** Connect Jarvis Intent/LLM pipeline to synthesize candidate `StrategyHypothesis` definitions from `TradeFinding` patterns. |
| **9. Continuous Task Scheduler & Recovery** | `jarvis/tasks/daemon.py`<br>`jarvis/tasks/journal.py`<br>`maahi/orchestrator.py` | **OPERATIONAL (FRAGMENTED)** | `BackgroundTaskDaemon` (`tasks.db`) and `MaahiOrchestrator` (`schedule_info`) run separate, uncoordinated event loops. Lack of unified system-wide pause/resume. | **UNIFY:** Bridge `MaahiOrchestrator` lifecycle stages into `BackgroundTaskDaemon` job queue. |
| **10. Desktop / API / DB & Observability** | `desktop/server.py`<br>`desktop/read_models.py`<br>`desktop/index.html`<br>`jarvis/security/audit_trail.py` | **OPERATIONAL** | Desktop UI polls HTTP GET every 1–5s; lacks WebSocket push. Multi-file storage spread across SQLite (`tasks.db`, `memory.db`, `notifications.db`) and loose JSONL files. | **ENHANCE:** Add WebSocket streaming for real-time tick/candle/trade updates and unified telemetry dashboard. |

---

## 3. Exact Source Files and Services Involved

### 3.1 Screening & Live Market Review
- [`multi_stock/scanner.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/multi_stock/scanner.py): `StockScannerStore`, `StockScannerSnapshot`, `StockScannerRow`.
- [`nse_universe/scanner.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/nse_universe/scanner.py): `MarketScanner`, `MarketScannerConfig`.
- [`scripts/publish_live_review_snapshot.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/publish_live_review_snapshot.py): `publish_snapshot()`, `_evaluate_single_symbol_pipeline()`.
- [`desktop/read_models.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/desktop/read_models.py): `build_live_review()`, `build_stock_scanner()`, `LiveReviewPanelState`, `StockScannerPanelState`.

### 3.2 Human Review & Decision Journal
- [`desktop/server.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/desktop/server.py): `POST /api/review`, `POST /api/outcome`, `GET /api/reviews`.
- [`journal/manual_review.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/journal/manual_review.py): `ManualReviewJournal`, `ManualReviewStore`, `ManualReviewRecord`, `ManualOutcomeRecord`.
- [`dashboard/server.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/dashboard/server.py): `record_review()`, `record_outcome()`.
- [`desktop/index.html`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/desktop/index.html): Operator Review Card and Action Modals.

### 3.3 Paper Trading & Position Monitoring
- [`trading/paper/exit_engine.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/trading/paper/exit_engine.py): `PaperExitEngine`, `PaperPosition`, `ExitReason`.
- [`trading/paper/live_loop.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/trading/paper/live_loop.py): `LivePaperEngine`, `LivePaperSessionConfig`.
- [`paper/runtime.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/runtime.py): `PaperTradingRuntime`, `PaperOrder`, `PaperPosition`.
- [`trading/paper/canonical_live_orchestrator.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/trading/paper/canonical_live_orchestrator.py): `CanonicalLivePaperOrchestrator`.
- [`scripts/cert08_paper_soak.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/cert08_paper_soak.py): Headless observation soak harness.

### 3.4 Trade Analysis & Loss Diagnosis
- [`analysis/error_analysis.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/analysis/error_analysis.py): `TradeErrorAnalyzer`, `TradeFinding`, `PatternFinding`, `ErrorAnalysisReport`.
- [`journal/empirical_engine.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/journal/empirical_engine.py): `EmpiricalMetricsEngine`, `TradeOutcomeResult`, `ExecutionCategory`.
- [`learning/experience.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/learning/experience.py): `ExperienceBuilder`, `ExperienceBundle`.

### 3.5 Self-Learning Infrastructure (SL-00..SL-26)
- [`learning/orchestrator.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/learning/orchestrator.py): `SelfLearningOrchestrator`.
- [`learning/retraining.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/learning/retraining.py): `CandidateRetrainer` (SL-23).
- [`learning/lifecycle.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/learning/lifecycle.py): `CandidateLifecycleController` (SL-24).
- [`learning/validation.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/learning/validation.py): `ValidationOrchestrator` (SL-25).
- [`learning/promotion.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/learning/promotion.py): `PromotionController` (SL-26).
- [`learning/champion.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/learning/champion.py): `ChampionController`.

### 3.6 Research Ingestion & News Risk
- [`research/providers/equity_news.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/research/providers/equity_news.py): `EquityNewsRssProvider`.
- [`research/ingestion/pipeline.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/research/ingestion/pipeline.py): `IncrementalIngestionRunner`.
- [`research/storage/checkpoint.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/research/storage/checkpoint.py): `JsonCheckpointStore`, `ProviderCheckpoint`.
- [`research/storage/event_store.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/research/storage/event_store.py): `JsonlEventStore`.
- [`trading/risk/news_risk_gate.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/trading/risk/news_risk_gate.py): `NewsRiskGate`.

### 3.7 Internet Discovery & Macro Context
- [`jarvis/integrations/browser_adapter.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/jarvis/integrations/browser_adapter.py): `BrowserResearchAdapter`, `APPROVED_RESEARCH_DOMAINS`.

### 3.8 Strategy Hypothesis & Experimentation
- [`research/hypothesis/builder.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/research/hypothesis/builder.py): `StrategyHypothesisBuilder`.
- [`research/hypothesis/models.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/research/hypothesis/models.py): `StrategyHypothesis`, `FalsificationCriterion`.
- [`candidate_improvement/engine.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/engine.py): `CandidateImprovementEngine`.
- [`candidate_improvement/promotion_gate.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/promotion_gate.py): `PromotionGate`.

### 3.9 Scheduling, Recovery & Persistence
- [`jarvis/tasks/daemon.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/jarvis/tasks/daemon.py): `BackgroundTaskDaemon`.
- [`jarvis/tasks/journal.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/jarvis/tasks/journal.py): `TaskJournal`.
- [`maahi/orchestrator.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/maahi/orchestrator.py): `MaahiOrchestrator`.

---

## 4. Database and API Integration Gaps

```mermaid
graph LR
    subgraph StorageSilos["Fragmented Storage Layer"]
        DB1[(memory.db)]:::sqlite
        DB2[(tasks.db)]:::sqlite
        DB3[(notifications.db)]:::sqlite
        JL1[(audit.jsonl)]:::jsonl
        JL2[(manual_review_journal.jsonl)]:::jsonl
        JL3[(research_events.jsonl)]:::jsonl
        JL4[(experiments.jsonl)]:::jsonl
        JS1[(operator_snapshot.json)]:::jsonfile
        JS2[(checkpoints.json)]:::jsonfile
    end

    classDef sqlite fill:#4a90e2,stroke:#1a4a82,stroke-width:2px,color:#fff;
    classDef jsonl fill:#f39c12,stroke:#b9770e,stroke-width:2px,color:#fff;
    classDef jsonfile fill:#27ae60,stroke:#196f3d,stroke-width:2px,color:#fff;
```

### Gap 4.1: Human Review Acceptance $\to$ Paper Position Lifecycle Disconnect
- **Issue:** In [`desktop/server.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/desktop/server.py) (lines 1751–1831), calling `POST /api/review` with `action="ACCEPT"` calls `record_review()`, which appends an event to `manual_review_journal.jsonl`. It does **not** communicate with `PaperExitEngine` or `PaperTradingRuntime`.
- **Consequence:** The trade is accepted by the operator on the review desk, but **no active paper trade is actually executed or tracked**. The operator must manually monitor the chart and later manually call `POST /api/outcome`.
- **Fix:** Connect `POST /api/review` directly to an instance of `PaperExitEngine` managed by the desktop server. On `ACCEPT`, create a `PaperPosition` with the signal's `entry_price`, `stop_loss`, `target`, and `symbol`.

### Gap 4.2: Automated Candle Monitoring $\to$ Exit Detection Disconnect
- **Issue:** [`trading/paper/exit_engine.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/trading/paper/exit_engine.py) contains production-grade candle evaluation logic:
  - Intraday session cutoff (closes trades at or before 15:15 IST).
  - Ambiguity resolution (fail-closed: resolves same-candle target and stop touches to `STOP_LOSS`).
  - MAE (Maximum Adverse Excursion) and MFE (Maximum Favorable Excursion) tracking.
  However, this engine is **only run inside offline scripts** (`cert08_paper_soak.py`). It is not subscribed to the live candle updates published by `scripts/publish_live_review_snapshot.py`.
- **Consequence:** Positions accepted in the desktop cannot auto-close on target or stop breach in real time.
- **Fix:** Wire `PaperExitEngine.evaluate()` into the 5-minute candle rollover cycle of `publish_live_review_snapshot.py` and `desktop/server.py`.

### Gap 4.3: Trade Outcome $\to$ Loss Diagnosis Disconnect
- **Issue:** [`analysis/error_analysis.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/analysis/error_analysis.py) provides `TradeErrorAnalyzer.analyze()`, which discovers loss clusters by regime, RVOL, and false breakouts. However, it requires `TradeJournalRecord` (from `journal/models.py`), whereas `ManualReviewJournal` records `ManualOutcomeRecord` (from `journal/manual_review.py`).
- **Consequence:** No automated bridge exists to convert completed manual review outcomes into learning input. Loss diagnosis remains an un-automated manual script task.
- **Fix:** Create a canonical bidirectional mapper: `ManualOutcomeRecord -> TradeJournalRecord -> TradeErrorAnalyzer`.

### Gap 4.4: Disparate Schedulers (`BackgroundTaskDaemon` vs `MaahiOrchestrator`)
- **Issue:** `jarvis/tasks/daemon.py` manages asynchronous background tasks using `tasks.db`. Concurrently, `maahi/orchestrator.py` manages market lifecycle stages (`PRE_OPEN`, `ACTIVE_MARKET`, `MARKET_CLOSE`) using an internal thread loop.
- **Consequence:** Jarvis task daemon is unaware of market hours, and Maahi orchestrator cannot execute Jarvis background tools or track retries/heartbeats in `tasks.db`.
- **Fix:** Register Maahi market lifecycle stages as recurring cron tasks in `BackgroundTaskDaemon`.

---

## 5. Current Test Coverage and Untested Scenarios

### 5.1 Verified Passing Test Suites
An audit of the existing unit and integration test suites demonstrates high test density in mathematical and governance contracts:
- `tests/candidate_improvement/`: 92 passed (Evaluator, Ranking, Promotion Gate, Provenance, Store).
- `tests/learning/`: 189 passed (SL-00 through SL-26 contracts, Experience, Retraining, Lifecycle, Validation, Promotion).
- `tests/analysis/`: 16 passed (Error Analysis, Loss Clusters, Pattern Finding).
- `tests/trading/test_news_risk_regression.py`: 16 passed (Watermarking, fail-closed freshness, advisory locks, idempotency).
- `tests/test_multi_symbol_live_review.py`: 11 passed (Multi-symbol isolation, candle freshness, fallback recovery).
- `tests/jarvis/`: 120+ passed (STT, TTS, Tools, Permissions, Memory, Tasks, Resilience).
- `tests/desktop/`: 60+ passed (Read models, review endpoints, timeline replay, stock scanner explainability).
- **Automated Release Gate (`scripts/run_release_gate.py`):** All 7 release pipeline gates pass with verified SHA-256 manifest.

### 5.2 Critical Untested Scenarios (Integration Blindspots)
1. **End-to-End Desktop Accept $\to$ Paper Execution $\to$ Auto-Exit:**
   - *Untested Scenario:* Operator clicks ACCEPT on `ITC` BUY signal at ₹258.00; live feed advances 3 candles; candle 4 drops to ₹255.00 (breaching SL); verify that position auto-closes, `ManualOutcomeRecord(status=LOSS)` is persisted, and `TradeErrorAnalyzer` flags the loss without desktop UI hang.
2. **Concurrent Multi-Symbol Review Acceptance Under High Feed Velocity:**
   - *Untested Scenario:* Operator accepts `RELIANCE` and `HDFCBANK` simultaneously while websocket feed is receiving 20 ticks/sec across 6 symbols; verify that position creation does not produce race conditions in `PaperExitEngine`.
3. **Network Interruption During Active Position Holding:**
   - *Untested Scenario:* Feed disconnects while position is open; verify that system fails safe, flags `FEED_INTERRUPTED`, and does not calculate false exits on stale timestamps.
4. **Crash Recovery of In-Flight Paper Positions:**
   - *Untested Scenario:* Server process is terminated (`SIGKILL`) while 2 paper positions are open; on restart, verify that positions are rehydrated from disk and evaluated against missed candles without duplicate entries.

---

## 6. Safety and Governance Risks

### 6.1 Broker Execution Invariance
- **Policy:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` must remain strictly enforced across all environments.
- **Verification:** Any new autonomous intelligence component (e.g. automated paper trading or self-learning) must operate strictly within the `paper/` domain. Broker adapters in `trading/live/` must remain locked, and real order submission code paths must raise `PermissionError` if invoked.

### 6.2 Risk Sizing Freeze
- **Policy:** Risk resizing must remain frozen (`RiskConfig(allow_resize=False)`).
- **Verification:** Self-learning algorithms (SL-17) may analyze historical risk drag or suggest optimal stop distance in reports, but **cannot dynamically alter portfolio position sizing, leverage, or stop limits**.

### 6.3 Holdout Partition 4 Integrity
- **Policy:** Partition 4 (`2026-09-16` to `2026-10-24`) must remain sealed (`SEALED_PRISTINE`).
- **Verification:** Retraining routines (SL-23) and hypothesis backtests must validate against `HoldoutGuard` to prevent look-ahead bias and holdout contamination.

### 6.4 Autonomous Model Promotion Boundary
- **Policy:** Automation may propose and validate models, but final promotion into production requires dual attributable human authorization (`LEAD_RESEARCHER` and `RISK_OFFICER`).
- **Verification:** `PromotionController.approve_into_registry()` strictly verifies distinct cryptographic signatures and authorization roles.

---

## 7. Dependencies Between Implementation Phases

The roadmap implementation must follow a strict dependency sequence to avoid architectural dead-ends:

```mermaid
graph TD
    P1[Phase 1: Automated Paper Execution Bridge] --> P2[Phase 2: Closed-Loop Outcome Attribution & Loss Diagnosis]
    P2 --> P3[Phase 3: Live Internet Discovery Engine Search/YouTube/ArXiv]
    P3 --> P4[Phase 4: Autonomous Strategy Hypothesis Generator]
    P1 --> P5[Phase 5: Unified Scheduler & Daemon Integration]
    P2 --> P6[Phase 6: Autonomous Self-Learning Loop SL-27..SL-30]
    P4 --> P6
    P5 --> P6
```

---

## 8. Prioritized Implementation Sequence

### Phase 1: Automated Paper Execution Bridge (Immediate Priority)
- **Goal:** Connect human review ACCEPT/REJECT to real-time simulated trade execution and candle tracking.
- **Work:**
  1. Wire `desktop/server.py` (`POST /api/review`) to instantiate a `PaperPosition` in an in-memory/persisted `PaperExitEngine`.
  2. Subscribe `PaperExitEngine` to live 5m candles generated by `scripts/publish_live_review_snapshot.py`.
  3. Auto-detect Target, Stop-Loss, and 15:15 IST intraday session cutoff breaches.
  4. Automatically record completed trades to `manual_review_journal.jsonl` as `ManualOutcomeRecord`.

### Phase 2: Closed-Loop Outcome Attribution & Loss Diagnosis
- **Goal:** Transform completed paper trades into quantitative error diagnostics.
- **Work:**
  1. Build `OutcomeToJournalAdapter` mapping `ManualOutcomeRecord` to `TradeJournalRecord`.
  2. Implement an automated post-trade diagnostic hook triggering `TradeErrorAnalyzer.analyze()`.
  3. Surface loss clusters (regime failure, false breakout, MAE/MFE anomalies) on the desktop UI under a new "Trade Diagnostics" tab.

### Phase 3: Live Internet Discovery Engine (Web Search, YouTube, ArXiv)
- **Goal:** Replace simulated search snippets with production-grade financial discovery.
- **Work:**
  1. Implement a real search client in `jarvis/integrations/browser_adapter.py` (DuckDuckGo / SearXNG / Serper) with strict domain allowlists.
  2. Implement `YouTubeResearchProvider`: fetch official corporate channel videos, extract transcripts via Whisper/yt-dlp, and summarize management commentary.
  3. Implement `ArXivResearchProvider`: query `q-fin.ST` / `q-fin.TR` for recent quantitative trading papers.
  4. Integrate findings into `ResearchWorkbench` with cryptographic provenance hashing.

### Phase 4: Autonomous Strategy Hypothesis Generator
- **Goal:** Formulate falsifiable hypotheses automatically from loss patterns and research findings.
- **Work:**
  1. Connect Jarvis LLM reasoning loop to analyze `TradeFinding` loss clusters and research corpus.
  2. Programmatically generate valid `StrategyHypothesis` instances targeting identified weak regimes.
  3. Enforce 14.0 bps round-trip friction falsification criteria and register in `registered_hypotheses.jsonl`.
  4. Route generated hypotheses to `CandidateImprovementEngine` for automated backtesting against baseline.

### Phase 5: Unified Continuous Task Scheduler & Recovery
- **Goal:** Unify background tasks and market lifecycle stages into a resilient daemon.
- **Work:**
  1. Register Maahi market hours lifecycle jobs (`PRE_OPEN`, `ACTIVE_MARKET`, `MARKET_CLOSE`) inside `BackgroundTaskDaemon` (`tasks.db`).
  2. Implement a global `SystemCoordinationManager` supporting atomic `PAUSE` and `RESUME` across feeds, pollers, and paper loops.
  3. Add crash-recovery rehydration ensuring open paper positions resume monitoring seamlessly across process restarts.

### Phase 6: Autonomous Self-Learning Loop (SL-27..SL-30)
- **Goal:** Close the full empirical learning loop from loss discovery to candidate champion promotion review.
- **Work:**
  1. Automatically package recurring failure experiences into `ExperienceBundle` (SL-01).
  2. Trigger controlled candidate retraining (SL-23) on updated dataset versions (SL-22).
  3. Orchestrate 5-stage validation (SL-25: `BACKTEST -> LEAKAGE_AUDIT -> OOS -> WALK_FORWARD -> PAPER`).
  4. Submit verified candidate to `PromotionController.review_run()` (SL-26) awaiting human dual-signoff.

---

## 9. Estimated Engineering Effort

| Phase | Description | Complexity | Est. Duration | Target Files Modified / Created |
| :---: | :--- | :---: | :---: | :--- |
| **Phase 1** | Automated Paper Execution Bridge | Medium | 3–4 Days | `desktop/server.py`<br>`trading/paper/exit_engine.py`<br>`desktop/read_models.py` |
| **Phase 2** | Outcome Attribution & Loss Diagnosis | Medium | 2–3 Days | `journal/manual_review.py`<br>`analysis/error_analysis.py`<br>`desktop/server.py` |
| **Phase 3** | Live Internet Discovery (Search/YouTube/ArXiv) | High | 4–5 Days | `jarvis/integrations/browser_adapter.py`<br>`research/providers/`<br>`research/corpus/` |
| **Phase 4** | Autonomous Hypothesis Generator | High | 4–5 Days | `research/hypothesis/builder.py`<br>`candidate_improvement/engine.py` |
| **Phase 5** | Unified Scheduler & Recovery | Medium | 3–4 Days | `jarvis/tasks/daemon.py`<br>`maahi/orchestrator.py` |
| **Phase 6** | Autonomous Self-Learning Loop | High | 5–6 Days | `learning/orchestrator.py`<br>`learning/lifecycle.py` |
| **Total** | **Full Autonomous Intelligence Roadmap** | **High** | **21–27 Days** | Full System Integration |

---

## 10. Phase-by-Phase Acceptance Criteria

### Phase 1 Acceptance Criteria (Phase 1.1 Complete)
- [x] An operator clicking ACCEPT in `POST /api/review` creates a persistent `PaperPosition` record (`trading/paper/review_bridge.py`).
- [x] `PaperExitEngine` ingests real-time 5m candles and updates position MAE/MFE on every bar.
- [x] Breaching target price triggers `ExitReason.TARGET` and records positive PnL.
- [x] Breaching stop price triggers `ExitReason.STOP_LOSS` and records negative PnL.
- [x] Reaching 15:15 IST triggers `ExitReason.SESSION_CLOSE` and closes position at market.
- [x] Same-candle target and stop breaches deterministically fail-closed to `STOP_LOSS`.
- [x] Completed trades are appended to `manual_review_journal.jsonl` without manual API calls.
- [x] Comprehensive test suite passes: `tests/paper/test_desktop_review_paper_execution_bridge.py` (16 tests passed).

### Phase 2 Acceptance Criteria (Phase 2 Complete)
- [x] Completed `ManualOutcomeRecord` and `TradeOutcome` instances are deterministically adapted to canonical `TradeJournalRecord` and `TradeDecisionRecord` (`journal/attribution_adapter.py`).
- [x] Decision-time features, regime, confidence, and provenance are strictly preserved without post-hoc fabrication or backfilling.
- [x] Automated post-trade diagnostic engine (`analysis/outcome_diagnostics.py`) classifies outcomes across 12 conditions (cost drag, regime mismatch, miscalibration, news shock, entry timing, reversal, stop placement, repeatable wins, normal variance).
- [x] Distinguishes genuine decision defects (`is_defect=True`) from statistically valid edge variance (`is_defect=False`).
- [x] Automated closed-loop execution in `PaperReviewBridge.process_candle()` triggers `audit_journal_linkage()`, `TradeErrorAnalyzer`, `TradeLossDiagnoser`, `build_trade_experience()`, and `LearningEngine.learn()`.
- [x] Immutable persistence to append-only JSONL files (`trade_journal.jsonl`, `outcome_diagnostics.jsonl`, `learning_experiences.jsonl`).
- [x] Comprehensive test suite passes: `tests/analysis/test_paper_trade_outcome_learning_integration.py` (12 tests passed).
- [x] Master Phase 2 deliverable report published: `docs/STOCK_BOT_PHASE_2_OUTCOME_INTELLIGENCE_REPORT.md`.

### Phase 3 & Phase 3.1 Acceptance Criteria (Phase 3 Complete & Hardened — ALL CONDITIONS SATISFIED)
- [x] `ResearchSecurityGate` and `WebSearchProvider` execute verified search across approved financial domains with strict SSRF and private IP blocking.
- [x] `YouTubeDiscoveryProvider` discovers official corporate channels and extracts transcripts from earnings calls and investor presentations.
- [x] `ArXivDiscoveryProvider` queries quantitative finance literature (`q-fin.ST`, `q-fin.TR`, `q-fin.PM`, `q-fin.RM`, `q-fin.CP`) with metadata, categories, and abstracts.
- [x] `RegulatoryNewsProvider` discovers SEBI circulars, RBI releases, and NSE filings with symbol mapping and 48-hour freshness compliance.
- [x] `ResearchKnowledgeBase` provides thread-safe persistent document storage with content-hash and URL deduplication and restart rehydration.
- [x] `SemanticRAGRetriever` performs causal hybrid semantic RAG retrieval with recency decay, credibility weighting, and anti-lookahead leakage.
- [x] `ResearchSynthesizer` consolidates multi-source evidence into structured `ResearchSynthesisReport` records with falsifiable conclusions.
- [x] `AutonomousResearchTaskGenerator` generates targeted research tasks from Phase 2 trade outcome loss diagnoses (`TradeDiagnosisResult`).
- [x] `AutonomousResearchEngine` provides unified coordinator orchestration across all discovery channels.
- [x] Comprehensive test suite passes: `tests/research/test_phase3_autonomous_discovery_engine.py` (10 tests passed).
- [x] Master Phase 3 deliverable report published: `docs/STOCK_BOT_PHASE_3_AUTONOMOUS_RESEARCH_REPORT.md`.
- [x] Independent Verification & Acceptance Audit completed: `docs/STOCK_BOT_PHASE_3_INDEPENDENT_AUDIT_REPORT.md`.
- [x] Phase 3.1 Hardening completed: Pre-socket dual-stack DNS resolution, mixed answer rejection, IP pinning (`PinnedHTTPSConnection`/`PinnedHTTPConnection`), peer address verification, 5-hop redirect interception, loop detection, cross-origin credential stripping, and `STOCK_BOT_DISCOVERY_MODE` runtime binding (`sandbox`, `test`, `live_network`).
- [x] Phase 3.1 Security Hardening test suite passes: `tests/research/test_phase3_1_network_security_hardening.py` (51 tests passed).
- [x] Cross-phase regression test suite passes: 122 tests passed across Phase 1, Phase 2, Phase 3, and Phase 3.1.
- [x] Master Phase 3.1 deliverable report published: `docs/STOCK_BOT_PHASE_3_1_NETWORK_SECURITY_HARDENING_REPORT.md`.
- [x] Final Security Acceptance Audit completed: `docs/STOCK_BOT_PHASE_3_1_FINAL_ACCEPTANCE_AUDIT.md`.
- [x] Final Acceptance Verdict: **ACCEPTED** (All security and architectural conditions satisfied).
- [x] Release Gate Pipeline certified: `RELEASE GATE CERTIFICATION: PASS`.

### Phase 4 Acceptance Criteria (Phase 4.1, 4.2, 4.3 & 4.4 Complete — Phase 4.5 Awaiting Authorization)
- [x] Phase 4 Architecture & Gap Assessment complete: [`docs/STOCK_BOT_PHASE_4_ARCHITECTURE_AND_GAP_ASSESSMENT.md`](docs/STOCK_BOT_PHASE_4_ARCHITECTURE_AND_GAP_ASSESSMENT.md).
- [x] Module 4.1: Opportunity Discovery Engine detects and prioritizes opportunities from Phase 2 diagnostics and Phase 3 research synthesis (`research/hypothesis/opportunity.py`, `tests/research/test_phase4_1_opportunity_discovery.py`, `/api/opportunities`).
- [x] Module 4.2: Autonomous Hypothesis Generator synthesizes valid, rule-conditioned `StrategyHypothesis` instances with discrete indicators and falsification criteria (`research/hypothesis/generator.py`, `research/hypothesis/regime_resolver.py`, `research/hypothesis/qualification.py`, `tests/research/test_phase4_2_autonomous_hypothesis_generator.py`).
- [x] Module 4.3: Strategy Experiment Designer & Strategy Lab Engine execute chronological expanding walk-forward windows under 14.0 bps friction (`research/hypothesis/experiment_designer.py`, `tests/research/test_phase4_3_experiment_designer.py`, `docs/STOCK_BOT_PHASE_4_3_EXPERIMENT_DESIGNER_REPORT.md`).
- [x] Module 4.4: Statistical Significance Engine enforces Deflated Sharpe Ratio (DSR >= 0.95) and False Discovery Rate (FDR) multiple-testing corrections (`research/hypothesis/trial_history.py`, `research/hypothesis/return_series.py`, `research/hypothesis/dsr.py`, `research/hypothesis/correlation.py`, `research/hypothesis/fdr.py`, `research/hypothesis/statistical_assessment.py`, `tests/research/test_phase4_4_multiple_testing_defense.py`, `docs/STOCK_BOT_PHASE_4_4_MULTIPLE_TESTING_DEFENSE_REPORT.md`).
- [ ] Module 4.5: Candidate Governance Bridge adapts unfalsified hypotheses to `CandidateImprovementProposal` and submits to `PromotionGate` for dual-signoff.
- [ ] Module 4.6: Desktop Intelligence Workspace displays opportunities, active hypotheses, walk-forward curves, and governance reviews.
- [ ] Zero real broker orders; live broker remains strictly locked (`STOCK_BOT_LIVE_BROKER_ENABLED=false`); Partition 4 sealed (`SEALED_PRISTINE`).

### Phase 5 Acceptance Criteria
- [ ] `BackgroundTaskDaemon` supervises market lifecycle jobs alongside research pollers.
- [ ] Process restart (`SIGTERM`) reloads open positions and re-evaluates missed bars safely.
- [ ] System-wide `PAUSE` halts polling and execution without deadlocks or file lock leaks.

### Phase 6 Acceptance Criteria
- [ ] End-to-end evidence cycle runs from trade loss to candidate model promotion review.
- [ ] Validation orchestrator enforces all 5 required stages (`BACKTEST -> LEAKAGE_AUDIT -> OOS -> WALK_FORWARD -> PAPER`).
- [ ] Candidate model promotion requires dual attributable authorization (`LEAD_RESEARCHER` and `RISK_OFFICER`).
- [ ] Zero real broker orders are placed throughout the entire learning cycle.

---

## First Implementation Task

To initiate the roadmap implementation, the exact starting task is:

**Task 1.1: Implement the Desktop Review-to-Paper Execution Bridge [COMPLETED]**
- **Objective:** Connect `desktop/server.py:POST /api/review` to an active background instance of `PaperExitEngine`, so that accepting a setup on the dashboard immediately creates an active open paper position tracked against incoming 5-minute candles.
- **Implementation:**
  - `trading/paper/review_bridge.py`: Implemented `PaperReviewBridge` connecting human reviews to `PaperExitEngine` with full lifecycle management, validation, idempotency, candle feeding, and persistence (`orders.json`, `paper_positions.json`, `paper_trade_outcomes.json`, `manual_review_journal.jsonl`).
  - `desktop/server.py`: Wired `PaperReviewBridge` singleton into `DesktopHandler` and `create_desktop_server()`, exposing `POST /api/review`, `GET /api/paper`, `GET /api/paper/positions`, `GET /api/paper/outcomes`, and `POST /api/paper/candle`.
  - `desktop/index.html`: Enhanced paper trading table with stop loss, target, mark price, and real-time execution feedback.
- **Verification Evidence:**
  - Test Suite: `tests/paper/test_desktop_review_paper_execution_bridge.py` (16 passed in 1.73s).
  - Regression Test Suite: `tests/desktop/test_review_integration.py` (10 passed in 10.18s).
  - Pre-trade Safety Gaps: Fully verified against gate failures, stale candles, inverted geometry, duplicate orders, and broker execution locks.
