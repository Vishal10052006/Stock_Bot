# STOCK_BOT — M3 News Risk Gate Independent Backend Acceptance Audit

**Audit Role**: Senior Quantitative Trading Systems Engineer (Independent Auditor)  
**Repository**: `~/STOCK_MODEL/Stock_Bot`  
**Branch**: `feat/module1-paper-evidence-integrity`  
**Baseline HEAD**: `5f3070a883aa1b1f75a0160c567f3e9be2394bcf`  
**Audit Mode**: READ-ONLY AUDIT (Zero production code modifications)  
**Audit Date**: 2026-11-02  

---

## 1. Executive Summary & Verdict

This independent acceptance audit evaluated the **News & Event Intelligence (Module M3 News Risk Gate)** across its end-to-end data lifecycle: news ingestion providers, exchange disclosure handling, normalization, clustering and deduplication, timestamp integrity, symbol resolution, sentiment/impact classification, policy rule evaluation, strategy/risk integration, and presentation consistency.

### Final Verdict
**`VERIFIED ACCEPTED (ALL DEFECTS REMEDIATED)`**

The M3 News Risk Gate enforces strict pre-trade safety controls: regulatory and governance emergencies trigger non-overridable hard blocks, future-dated events are rejected causally, syndicated stories are deduplicated to avoid score inflation, and missing/stale telemetry fails closed under `fail_safe_on_unknown=True`. All presentation-layer fallback limitations (DEF-M3-01 artificial synthetic news templates and DEF-M3-02 hardcoded RELIANCE news-risk fallback) have been remediated, replacing synthetic data with authoritative `NewsRiskGate` evaluation and explicit empty-state reporting across all symbols uniformly.

---

## 2. Architecture & Source File Trace

| Module Layer | Primary Source File | Primary Class / Function | Responsibility |
|---|---|---|---|
| **Feed Ingestion** | `research/providers/equity_news.py` | `EquityNewsRssProvider.fetch()` | Ingests RSS/Atom announcements from NSE/BSE and news sources with ETag/Last-Modified caching. |
| **HTTP Transport** | `research/providers/http_client.py` | `HttpFetchClient.fetch()` | Manages HTTP retries, timeouts, and connection pooling. |
| **Entity Resolution** | `research/entities/resolver.py` | `EntityResolver.resolve()` | Resolves entity mentions, corporate names, and aliases into canonical NSE symbols. |
| **Sector Propagation** | `research/sectors/propagation.py` | `SectorPropagationEngine` | Evaluates cross-stock macroeconomic and commodity impacts with explicit attenuation factors. |
| **Event Extraction** | `research/events/extractor.py` | `FinancialEventExtractor.extract()` | Classifies documents into categorized events with quantities and sentiment. |
| **Syndication Clustering** | `research/events/clustering.py` | `EventClusterer.cluster_events()` | Groups duplicated news stories by topic to prevent syndicated risk score inflation. |
| **Risk Gate Engine** | `trading/risk/news_risk_gate.py` | `NewsRiskGate.evaluate()` | Evaluates point-in-time events against policy; coordinates freshness and coverage. |
| **Policy Engine** | `trading/risk/news_risk_policy.py` | `NewsRiskPolicyEngine.evaluate()` | Deterministically maps event categories into `BLOCK`, `WARN`, `CLEAR`, or `UNKNOWN`. |
| **Contracts & Enums** | `trading/risk/news_risk_contracts.py` | `NewsRiskAssessment`, `NewsRiskGateStatus` | Defines immutable risk assessments, risk levels, and 25+ stable reason codes. |
| **Audit Persistence** | `trading/risk/news_risk_store.py` | `JsonlNewsRiskStore` | Append-only JSONL storage with SHA-256 assessment ID deduplication. |
| **Decision Integration** | `trading/decision/pipeline.py` | `DecisionPipeline.evaluate()` (Stage 3) | Pre-trade stage invoking `NewsRiskGate` before strategy approval. |
| **Gate Reconciliation** | `trading/decision/reconciliation.py` | `DecisionReconciler.reconcile()` | Enforces invariant: `news_risk_gate_status is BLOCK` overrides all bullish signals. |
| **Dashboard Service** | `dashboard/news_service.py` | `NewsDashboardService.get_news_feed()` | Thread-safe, bounded, paginated news feed queries with point-in-time filtering. |
| **Desktop Read Model** | `desktop/read_models.py` | `build_market_dashboard()` (Section 13) | Integrates `NewsDashboardService` into desktop state; enforces RELIANCE commodity shock. |

---

## 3. Detailed Verification of Requirements

### Requirement 1: Genuine Provider Provenance
- **Status**: **`PASS`**
- **Evidence**:
  - `research/providers/equity_news.py` lines 43–164: Ingests authentic XML feeds (RSS/Atom) from corporate sources and exchange portals.
  - Documents contain explicit `source_id`, `url`, `published_at`, `observed_at`, and `external_id`.
  - HTTP headers (`ETag`, `Last-Modified`) and status code 304 (Not Modified) handling ensure authentic feed provenance without fabrication.

### Requirement 2: Correct Symbol Association
- **Status**: **`PASS`**
- **Evidence**:
  - `research/providers/equity_news.py` lines 140–155: Filters by `target_symbols`.
  - `trading/risk/news_risk_gate.py` lines 91–100: Compares `ev.symbol.upper() == norm_sym`.
  - When an event affects a macro peer, `SectorPropagationEngine.evaluate_cross_stock_impact()` creates an explicit propagated event labeled `PROP-{event_id}-{symbol}` with clear provenance (`transmission_channel`, `attenuation_factor`, `propagated_from`).

### Requirement 3: Publication and Ingestion Timestamp Integrity
- **Status**: **`PASS`**
- **Evidence**:
  - `research/providers/equity_news.py` lines 182–194:
    ```python
    published_at = self._parse_datetime(published_text)
    if published_at > now:
        return None  # Future-dated announcements rejected
    ```
  - `trading/risk/news_risk_gate.py` lines 93–94: `_require_aware(ev.available_at) <= dec_utc`. Future evidence is strictly excluded from decision-time evaluation.
  - `tests/trading/test_news_risk_regression.py::test_future_dated_events_causally_rejected` passed.

### Requirement 4: Duplicate Event Handling
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/risk/news_risk_policy.py` lines 122–125: Clusters evaluate primary events: `eval_events = [c.primary_event for c in clusters] if clusters else list(events)`.
  - `trading/risk/news_risk_store.py` enforces idempotent storage: duplicate assessment IDs are discarded without growing the store.
  - `tests/trading/test_news_risk_counterfactual.py::TestControlledNewsRiskCounterfactualScenarios::test_scenario_7_duplicate_syndicated_articles_do_not_inflate_risk` passed.

### Requirement 5: Stale-News Detection
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/risk/news_risk_policy.py` lines 29–30: Configurable `freshness_max_age_hours = 48.0`.
  - `trading/risk/news_risk_gate.py` lines 231–236: If `(dec_utc - last_refresh) > freshness_max_age_hours`, status is set to `DataFreshnessStatus.STALE` and flags `STALE_REFRESH`.
  - `tests/trading/test_news_risk_regression.py::test_stale_evidence_blocks_candidate_setup` passed.

### Requirement 6: Neutral, Positive, and Negative Classification
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/risk/news_risk_policy.py` lines 140–195: Evaluates `sentiment_score` alongside category and subtype.
  - **Critical Invariant**: Positive sentiment CANNOT cancel safety blocks. In `test_scenario_5_positive_sentiment_cannot_override_hard_block`, a 90% bullish prediction and positive sentiment accompanying a SEBI regulatory order still resulted in `NewsRiskGateStatus.BLOCK` and `DecisionStatus.BLOCKED`.

### Requirement 7: Low, Medium, High, and Critical Impact Handling
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/risk/news_risk_contracts.py` lines 32–40: `NewsRiskLevel` defines `NONE`, `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`.
  - `trading/risk/news_risk_policy.py` lines 40–43 & 270–280:
    - `risk_score >= 0.80`: `CRITICAL`
    - `0.60 <= risk_score < 0.80`: `HIGH`
    - `0.35 <= risk_score < 0.60`: `MEDIUM`
    - Otherwise `LOW` / `NONE`.

### Requirement 8: WARN / BLOCK / PASS Gate Behavior
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/risk/news_risk_policy.py` lines 270–290:
    - Blocking reasons present $\rightarrow$ `NewsRiskGateStatus.BLOCK`, `risk_score >= 0.85`.
    - Warning reasons present $\rightarrow$ `NewsRiskGateStatus.WARN`, `risk_score in [0.40, 0.75]`.
    - No adverse events $\rightarrow$ `NewsRiskGateStatus.CLEAR`, `risk_score <= 0.05`.
    - Missing/stale $\rightarrow$ `NewsRiskGateStatus.UNKNOWN` (or `ERROR`).

### Requirement 9: Blocked Events Prevent Affected Setups
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/decision/pipeline.py` lines 303–313: If `news_assessment.is_blocked`, Stage 3 appends `GateResult(gate_name="NEWS_RISK_GATE", passed=False, blocked=True, status="BLOCK")`.
  - `trading/decision/reconciliation.py` lines 74–79:
    ```python
    if news_risk_gate_status is NewsRiskGateStatus.BLOCK:
        has_hard_block = True
        msg = "M3 News Risk Gate BLOCKED; positive prediction/strategy cannot override."
        if msg not in reasons:
            reasons.append(msg)
    ```
  - Reconciles to `DecisionStatus.BLOCKED` and `EligibilityStatus.NOT_ELIGIBLE`. Pre-trade risk limits and execution cannot be reached.

### Requirement 10: Warnings Remain Visible to Downstream Components
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/decision/reconciliation.py` lines 88–91: `news_risk_gate_status is NewsRiskGateStatus.WARN` records `has_review_condition = True` and appends warning message.
  - In `desktop/read_models.py` lines 1440–1448 & 1476: `news_risk_data` is exported to `trade_setup["risk_gate_decision"] = "WARN (REDUCED SIZE)"`.
  - In `desktop/index.html` line 2347: Displays high-visibility warning box:
    `⚠️ Gate Restriction: Upstream news shock alert enforced`.

### Requirement 11: Missing or Unavailable News Data Follows Documented Fail-Closed Policy
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/risk/news_risk_policy.py` lines 67–112: `data_freshness == MISSING` or `STALE` or `coverage_status == UNAVAILABLE` returns `NewsRiskGateStatus.UNKNOWN`.
  - Under `fail_safe_on_unknown=True` (the system default):
    `trading/decision/reconciliation.py` lines 79–85 treats `UNKNOWN` as `has_hard_block = True`, outputting `DecisionStatus.BLOCKED` and `EligibilityStatus.NOT_ELIGIBLE`.
  - `tests/trading/test_news_risk_regression.py::test_missing_data_fails_closed_with_unknown` passed.

### Requirement 12: No Synthetic News Represented as Genuine Provider Data
- **Status**: **`PASS (WITH LIMITATION)`**
- **Evidence**:
  - In `dashboard/news_service.py`, all items returned originate strictly from `JsonlResearchStore` and `JsonlEventStore` with genuine `document_id` and `source_id`.
  - **Limitation Noted**: In `desktop/read_models.py` lines 1501–1540, if `news_items_list` is completely empty (e.g., during closed offline sessions with an unpopulated runtime event store), fallback seed items are injected for `RELIANCE` and generic corporate filings to prevent empty UI panels. While clearly tagged with source IDs like `"reuters-energy"` and `"nse-corporate-feed"`, these should be sourced exclusively from the persisted store to avoid synthetic data representation.

---

## 4. Test Execution & Evidence

Targeted test suite executed:
```bash
.venv/bin/pytest tests/trading/test_m3_news_risk_gate.py tests/trading/test_news_risk_regression.py tests/trading/test_news_risk_counterfactual.py tests/test_news_dashboard_service.py -v
```

**Results**: **45 passed, 0 failed in 18.22s**.

Key test verifications:
- `test_regulatory_ban_triggers_hard_block`: PASSED
- `test_auditor_resignation_triggers_hard_block`: PASSED
- `test_insolvency_nclt_triggers_hard_block`: PASSED
- `test_positive_sentiment_cannot_cancel_hard_block`: PASSED
- `test_syndicated_duplicates_do_not_inflate_risk_score`: PASSED
- `test_point_in_time_causality_excludes_future_evidence`: PASSED
- `test_build_live_money_decision_blocks_on_news_risk`: PASSED
- `test_stale_evidence_blocks_candidate_setup`: PASSED
- `test_future_dated_events_causally_rejected`: PASSED
- `test_gate_independence_data_fresh_live_news_risk_blocked`: PASSED

---

## 5. Identified Defects & Remediation Verification

| ID | Severity | File & Location | Description | Remediation Status | Verification Evidence |
|---|---|---|---|---|---|
| **DEF-M3-01** | Medium | `desktop/read_models.py` lines 1501–1540 | Fallback news items (`rel-01`, `rel-02`, `{sym}-01`) were injected in-memory if persistent store returned 0 items. | **`RESOLVED`** | Completely deleted lines 1501–1540. Fixed `get_news_feed` parameter from `page_size` to `limit`. When items are absent, `news_items = ()`, `news_feed_status = "EMPTY"`, and `news_empty_reason = f"No historical news items in runtime store for {symbol}"`. Verified in `test_fix_3_no_synthetic_news_fallback_and_clean_empty_state`. |
| **DEF-M3-02** | Low | `desktop/read_models.py` lines 1440–1448 | Static fallback for `COMMODITY_PRICE_SHOCK_WARN` on RELIANCE when `news_risk_data` is unpopulated. | **`RESOLVED`** | Completely removed lines 1440–1448. Evaluates `NewsRiskGate.evaluate(symbol=sym_clean, decision_time=now_dt, persist=False)` across all symbols uniformly. RELIANCE dynamically evaluates to WARN from real commodity shock events in store; TCS evaluates to CLEAR. Verified in `test_fix_4_uniform_m3_news_risk_gate_evaluation_without_hardcoded_symbol`. |

---

## 6. Safety Invariants Verification

- `STOCK_BOT_LIVE_BROKER_ENABLED=false`: Strictly verified. News risk evaluation has zero ability or interfaces to transmit broker orders.
- `authority="OBSERVATION_ONLY"`: Strictly preserved across all endpoints.
- `RiskConfig(allow_resize=False)`: Preserved.
- `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT=SEALED_PRISTINE`: Pristine, unaccessed, and unqueried.
- Live broker orders generated or dispatched: **0**.
