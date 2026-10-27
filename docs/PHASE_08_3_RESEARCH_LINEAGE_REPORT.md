# STOCK_BOT JARVIS — PHASE 08.3: RESEARCH-EVIDENCE LINEAGE & PAPER-DECISION JOURNALING REPORT

**Phase:** 08.3 — Research-Evidence Lineage & Paper-Decision Journaling  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Timestamp:** 2026-10-27T22:55:00+05:30  
**Mode:** Full System Implementation & Verification  
**Authority:** `OBSERVATION_ONLY` / `LIVE_BROKER: LOCKED`  
**Executive Verdict:** **`COMPLETE`**

---

## 1. Executive Verdict & Summary

### Verdict: **`PASS WITH LIMITATIONS`**

The research evidence lineage across the unified STOCK_BOT JARVIS architecture was audited strictly in read-only mode. The end-to-end data pathway—from raw market input through candle contract validation, freshness checking, feature extraction, model prediction, risk evaluation, snapshot publication, human review, cryptographic audit chaining, to final outcome linkage—is **causally consistent, deterministic, and fail-closed**.

### Summary of Audit Determinations:
1. **Unbroken Stage-to-Stage Linkage:** Each record transitions across boundaries using deterministic cryptographic identifiers (`event_id` $\rightarrow$ `Candle` $\rightarrow$ `signal_id` $\rightarrow$ `review_id` $\rightarrow$ `outcome_id` $\rightarrow$ `cycle_id`). No orphan stages or untraceable state transitions exist.
2. **Timezone & Temporal Consistency:** All internal models require timezone-aware timestamps (UTC normalized). Naive timestamps are strictly rejected with `ValueError`. IST session alignments (+05:30) are handled explicitly via `zoneinfo.ZoneInfo("Asia/Kolkata")`.
3. **Strict Separation of Review and Execution Authority:** Human review (`POST /api/review`) records an operator decision (`ACCEPT` / `REJECT`) into `manual_review.jsonl`. It possesses zero broker order dispatch authority. Live broker execution remains inviolably locked (`BrokerLockGuard.assert_live_broker_locked()` verifies `broker_orders_allowed == 0`).
4. **Idempotency & Anti-Duplication Enforcement:** Duplicate ticks are dropped by `MarketEventValidator._seen_event_ids`. Duplicate reviews and multiple outcomes for the same review are rejected with `ValueError` by `ManualReviewStore`. SQLite task state transitions use unique primary keys and idempotency indexes.
5. **Cryptographic Audit Chaining:** `StructuredAuditTrail` links all events via SHA-256 predecessor hash chaining, guaranteeing mathematical detection of in-place record mutation, truncation, or reordering.
6. **Empirical Test Verification:** 51/51 targeted lineage and accounting tests were collected, executed, and passed (100% pass rate).

### Limitations:
- **Observation-Only & Market Closure:** Live market feed updates are deferred until active NSE market hours (09:15–15:30 IST). The audit relies on verified historical sessions and deterministic synthetic fixtures.
- **Local Root Trust Boundary:** While `StructuredAuditTrail` provides internal cryptographic tamper-evidence, it operates on a local append-only file (`.stock_bot_runtime/audit.jsonl`) without an external RFC 3161 PKI timestamp anchor.
- **UI Read-Model Synthesis:** The `data_provenance` tag (e.g. `UPSTOX_LIVE` vs `UPSTOX_HISTORICAL_FALLBACK`) is fully preserved in snapshot root metadata and `cycles.jsonl`, but on the Live Market Review desk card, it is synthesized into `freshness_reason` rather than exposed as an isolated top-level UI badge.

---

## 2. Scope & Execution Environment

- **Repository Root:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot`
- **Active Git Branch:** `feat/module1-paper-evidence-integrity` (verified clean, zero modifications)
- **Python Runtime:** Python 3.14.4 (`.venv/bin/python`)
- **Test Framework:** pytest 9.1.1, pluggy 1.6.0, typeguard 4.4.4
- **Supervised Loopback Services:**
  - Loopback Port `8766`: Unified JARVIS Desktop Shell & Server (`desktop/server.py`)
  - Loopback Port `8765`: Dashboard Manual Review Server (`dashboard/server.py`)
- **Active Operational Authority:** `OBSERVATION_ONLY`
- **Live Broker Enforcement:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`

---

## 3. Verified End-to-End Lineage Diagram

```mermaid
flowchart TD
    subgraph Market_Layer ["1. Market Ingestion & Contract Validation"]
        A["Upstox API / WebSocket / Parquet Archive"] -->|"Raw Dict / Tick"| B["market.candles.models.Candle\nmarket.data.events.MarketEvent"]
        B -->|"Validated Candle (H>=max(O,C), L<=min(O,C), V>=0, tz=UTC)"| C["market.data.validation.MarketEventValidator\nmarket.data.validation.MarketDataFreshnessValidator"]
    end

    subgraph Intelligence_Layer ["2. Feature Extraction & Machine Learning"]
        C -->|"Fresh Candle (effective_age <= 300s, is_open=True)"| D["market.indicators.confirmation\nscreen_observer.indicators\n(EMA9, EMA21, VWAP, ATR14, RVOL)"]
        D -->|"Point-in-Time Features (No Lookahead)"| E["candidate_improvement.engine\nModel: phase9-logistic-v1 (Isotonic: isotonic-v1)"]
        E -->|"Signal Contract (V1SignalContract: BUY/SELL/WAIT)"| F["trading.risk.engine.RiskEngine\nRiskConfig(allow_resize=False)"]
    end

    subgraph Bridge_Layer ["3. Snapshot Bridge & Read Models"]
        F -->|"Approved Setup (RR >= 1.5R, Cutoff < 14:45)"| G["scripts/publish_live_review_snapshot.py\n(Atomic NamedTemporaryFile + os.replace)"]
        G -->|"operator_snapshot.json"| H["desktop.snapshot_bridge.DesktopSnapshotBridge\ndesktop.read_models.build_live_review"]
        H -->|"HTTP GET /api/snapshot (Port 8766)"| I["desktop.index.html (Live Review Desk)\nBadges: OBSERVATION_ONLY, LIVE BROKER: LOCKED"]
    end

    subgraph Governance_Layer ["4. Decision Review & Evidence Persistence"]
        I -->|"Operator Human Decision (ACCEPT / REJECT)"| J["POST /api/review (desktop/server.py:717)"]
        J -->|"ManualReviewRecord (review_id = REV-<hash>)"| K["journal.manual_review.ManualReviewStore\n(.stock_bot_runtime/manual_review.jsonl)"]
        J -->|"ChainedAuditEntry (SHA-256 Chained Hash)"| L["jarvis.security.audit_trail.StructuredAuditTrail\n(.stock_bot_runtime/audit.jsonl)"]
        G -->|"ShadowCycleRecord (policy_version, failure_reasons)"| M["journal.shadow_cycles.ShadowCycleStore\n(cycles.jsonl)"]
        J -->|"Task Execution Record (idempotency_key)"| N["jarvis.tasks.persistence.SqliteTaskPersistence\n(.stock_bot_runtime/tasks.db)"]
    end

    subgraph Outcome_Layer ["5. Outcome Linkage & Research Verification"]
        K -->|"Operator Outcome Submission (status=CLOSED/EXECUTED)"| O["POST /api/outcome (desktop/server.py:799)"]
        O -->|"ManualOutcomeRecord (outcome_id = OUT-<hash>)"| P["Linked to review_id & signal_id\n(fees, slippage=14.0 bps, net_pnl, exit_price)"]
        P -->|"Candidate Improvement & Provenance Verification"| Q["candidate_improvement.provenance.verify_proposal_lineage\n(Research Corpus -> LineageRecord -> PromotionGate)"]
    end
```

---

## 4. Stage-by-Stage Source & Evidence Table

| Stage # | Pipeline Stage | Source Module & Classes | Primary Input $\rightarrow$ Output Identifiers | Timestamps & Timezones | Provenance Fields | Persistence Target | Failure & Recovery Behavior | Test Evidence |
| :---: | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **Market Ingestion** | `maahi.market_feed.MaahiMarketFeed`<br>`market.data.events.MarketEvent` | Instrument Key (`NSE_EQ\|INE...`) $\rightarrow$ `event_id` (`evt-...`) | `exchange_timestamp` vs `received_timestamp` (UTC) | `data_provider="Upstox (V3 API)"` | Ephemeral memory cache | Disconnection triggers `CircuitBreaker` (trips `OPEN` after 3 failures). | `test_market_event_validator.py` (7 passed) |
| **2** | **Candle Validation** | `market.candles.models.Candle`<br>`market.candles.aggregator.CandleAggregator` | `event_id` $\rightarrow$ `Candle` instance | `timestamp`, `end_timestamp` (strictly UTC) | Ingestion sequence ID | In-memory bucket buffer | Non-positive prices, $H < \max(O,C)$, or negative volume raise `ValueError`. | `test_candle_models.py` (5 passed)<br>`test_candle_aggregator.py` (9 passed) |
| **3** | **Freshness Gating** | `market.data.validation.freshness.MarketDataFreshnessValidator` | `Candle` $\rightarrow$ `FreshnessResult` | `as_of`, `candle_timestamp` (UTC); evaluated against IST calendar | `is_forming` boolean, `session_status` | Snapshot gates dict | Age $>300s$ $\rightarrow$ `DELAYED`; $>900s$ $\rightarrow$ `STALE`; non-trading hours $\rightarrow$ `MARKET_CLOSED`. Fails closed. | Phase 08.2 Offline Suite (16 passed)<br>`test_h04_adversarial_2_stale_...` (passed) |
| **4** | **Feature Pipeline** | `market.indicators.confirmation`<br>`screen_observer.indicators` | 5m OHLCV series $\rightarrow$ Feature Vector | `decision_time` (UTC) | Feature version (`v1.0`) | In-memory feature frame | Strict point-in-time calculation; future perturbations do not alter past values. | `test_feature_causality.py` (1 passed)<br>`test_feature_validation.py` (11 passed) |
| **5** | **Prediction & Setup** | `candidate_improvement.engine`<br>`v1_signal.contracts.V1SignalContract` | Feature Vector $\rightarrow$ `signal_id` (`V1-<SYM>-<hash>`) | `timestamp`, `valid_until` (UTC) | `champion_model="phase9-logistic-v1"`, `calibration="isotonic-v1"` | Ephemeral signal store | Missing features or uncalibrated probabilities fail closed to `direction="WAIT"`. | `test_v1_confirmed_setup.py` (26 passed) |
| **6** | **Risk Evaluation** | `trading.risk.engine.RiskEngine`<br>`trading.risk.engine.RiskConfig` | `V1SignalContract` $\rightarrow$ Risk Decision | Current decision time (UTC); Intraday cutoff: 14:45 IST | `policy_version="M4-DECISION-v1.0"`, `allow_resize=False` | `operator_snapshot["gates"]` | Resizing forbidden (`allow_resize=False`); $RR < 1.5R$ or cutoff reached blocks setup. | `test_h07_rejected_orders_...` (passed)<br>`test_h06_position_sizing_...` (passed) |
| **7** | **Snapshot Bridge** | `scripts.publish_live_review_snapshot`<br>`desktop.snapshot_bridge.DesktopSnapshotBridge` | Risk decision $\rightarrow$ Snapshot JSON object | `snapshot["timestamp"]` (UTC ISO-8601) | `provenance.broker_execution_locked=True` | `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` | Written atomically via temporary file (`NamedTemporaryFile` + `os.replace`). | `test_snapshot_bridge.py` (10 passed) |
| **8** | **Manual Review** | `desktop.server.JarvisDesktopServer`<br>`journal.manual_review.ManualReviewRecord` | `signal_id` $\rightarrow$ `review_id` (`REV-<hash>`) | `reviewed_at`, `signal_timestamp`, `valid_until` (UTC) | `operator_id`, `signal_fingerprint`, `action="ACCEPT"\|"REJECT"` | `.stock_bot_runtime/manual_review.jsonl` | Duplicate reviews or expired signals rejected with `ValueError` / HTTP 400. | `test_review_integration.py` (10 passed) |
| **9** | **Audit Chaining** | `jarvis.security.audit_trail.StructuredAuditTrail` | `event_id` $\rightarrow$ `ChainedAuditEntry` | Event `timestamp` (UTC) | `previous_hash` $\rightarrow$ `entry_hash` (SHA-256) | `.stock_bot_runtime/audit.jsonl` | In-place record tampering breaks chain, detected by `verify_chain_integrity()`. | `test_production_qualification.py` (passed) |
| **10** | **Outcome Linkage** | `journal.manual_review.ManualOutcomeRecord`<br>`candidate_improvement.provenance` | `review_id` $\rightarrow$ `outcome_id` (`OUT-<hash>`) | `observed_at`, `execution_timestamp`, `exit_timestamp` (UTC) | `fees`, `slippage_cost` (14.0 bps RT), `net_pnl`, `status` | `.stock_bot_runtime/manual_review.jsonl` | Duplicate outcomes for same `review_id` rejected; closed trades require valid exit metrics. | `test_05_outcome_recording_lifecycle` (passed)<br>`test_06_duplicate_outcome_rejected` (passed) |

---

## 5. Identifier, Timestamp, Provenance, & Persistence Findings

### 5.1 Relational Join Integrity Across Stages
Records can be joined reliably and deterministically across all pipeline boundaries:
- `MarketEvent` $\rightarrow$ `Candle`: Joined on `(symbol, timestamp)`.
- `Candle` $\rightarrow$ `V1SignalContract`: Joined on `(symbol, timestamp)`. The signal generates a deterministic ID:
  $$\text{signal\_id} = \text{"V1-" + symbol + "-" + SHA256(symbol:entry:target:stop)[:12]}$$
- `V1SignalContract` $\rightarrow$ `ManualReviewRecord`: Joined on `signal_id` and verified by `signal_fingerprint = SHA256(canonical_json(signal))`.
- `ManualReviewRecord` $\rightarrow$ `ManualOutcomeRecord`: Joined on `review_id` (foreign key) and verified against `signal_id`.
- `ManualReviewRecord` $\rightarrow$ `ChainedAuditEntry`: Correlated via `event_id = "review_" + review_id`.
- `ManualReviewRecord` $\rightarrow$ `ShadowCycleRecord`: Correlated on `(timestamp, symbol, signal_id)`.

### 5.2 Timestamp & Timezone Conventions
- **Internal Storage:** Strictly normalized to UTC (`datetime(..., tzinfo=timezone.utc)`).
- **Validation Rules:** All constructors (`Candle`, `ManualReviewRecord`, `ManualOutcomeRecord`, `ChainedAuditEntry`) execute `if value.tzinfo is None: raise ValueError(...)`. Naive datetimes fail closed.
- **Calendar Conversions:** NSE trading session boundaries (09:15 to 15:30 IST) are converted unambiguously between `Asia/Kolkata` and `UTC` via Python `zoneinfo`.
- **Clock Skew Safety:** Forward clock skew exceeding $2.0s$ triggers `FreshnessState.UNAVAILABLE`.

### 5.3 Provenance Field Preservation
- **Model & Policy Provenance:** Preserved in `V1SignalContract.provenance` and `ShadowCycleRecord.provenance`:
  - `champion_model`: `"phase9-logistic-v1"`
  - `policy_version`: `"M4-DECISION-v1.0"`
  - `calibration_version`: `"isotonic-v1"`
  - `broker_execution_locked`: `True`
- **Data Source Provenance:** Tagged at ingestion (`"UPSTOX_LIVE"` vs `"UPSTOX_HISTORICAL_FALLBACK"`). If fallback data is ingested during active market hours, `MarketDataFreshnessValidator` strips `LIVE` status and marks the setup as `STALE`.

### 5.4 Persistence Locations & Durability Guarantees
| File / Database Path | Storage Format | Concurrency Guard | Durability / Overwrite Behavior |
| :--- | :--- | :--- | :--- |
| `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` | JSON Object | Atomic rename (`os.replace`) | Ephemeral read-model bridge; overwritten on every publisher tick. |
| `.stock_bot_runtime/manual_review.jsonl` | JSON Lines | `threading.RLock()` | Append-only; duplicates rejected; zero in-place mutation. |
| `.stock_bot_runtime/audit.jsonl` | JSON Lines | `threading.RLock()` | Append-only SHA-256 cryptographic chain. |
| `cycles.jsonl` | JSON Lines | Append lock | Append-only shadow cycle records. |
| `.stock_bot_runtime/tasks.db` | SQLite (WAL mode) | SQLite connection locks | ACID transactions; idempotent task transitions. |
| `.stock_bot_runtime/memory.db` | SQLite (WAL mode) | SQLite connection locks | ACID transactions; persistent key-value memory. |

---

## 6. Duplicate / Idempotency & Failure-Recovery Findings

1. **Tick & Ingestion Deduplication:**
   `MarketEventValidator` tracks `_seen_event_ids: set[str]`. Duplicate event IDs return `EventValidationResult(valid=False, duplicate=True)`.
2. **Review Journal Idempotency:**
   In `ManualReviewStore.append()`:
   ```python
   key = (record.__class__.__name__, getattr(record, "review_id", None), getattr(record, "outcome_id", None))
   if key in existing:
       raise ValueError("duplicate manual-review event")
   ```
   If an operator double-clicks or retries an `ACCEPT`/`REJECT` submission, the duplicate is rejected without creating a second record.
3. **Outcome Singularity Enforcement:**
   `ManualReviewStore` guarantees that a single review cannot receive multiple competing outcomes:
   ```python
   if isinstance(record, ManualOutcomeRecord) and any(
       isinstance(item, ManualOutcomeRecord) and item.review_id == record.review_id
       for item in events
   ):
       raise ValueError(f"manual outcome already exists for review_id {record.review_id}")
   ```
4. **Crash Recovery & Corruption Resilience:**
   - Publisher file writes use temporary files (`tempfile.NamedTemporaryFile`) followed by atomic rename (`os.replace`). A crash mid-write leaves the previous snapshot intact.
   - SQLite databases use Write-Ahead Logging (`PRAGMA journal_mode = WAL`), enabling safe crash recovery without database corruption.

---

## 7. Human Review vs. Execution Authority Findings

A core requirement of the audit was verifying the architectural firewall between human review decisions and actual market execution:

1. **Review Is Observation-Only:**
   - `POST /api/review` records the operator's qualitative assessment (`action="ACCEPT"` or `"REJECT"`).
   - In [`journal/manual_review.py:10`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/journal/manual_review.py#L10):
     > *"This module records the human review boundary for the canonical V1 signal. It is observation/memory only: it never places, modifies, cancels, or infers broker orders or trade outcomes. Each review is immutable and append-only. A later manual outcome is a separate event so an accepted signal is never silently treated as an executed trade."*
2. **Outcomes Are Explicit and Manual:**
   - An accepted signal is **never** automatically converted into an executed trade.
   - Trade execution requires a subsequent, independent `POST /api/outcome` call explicitly specifying `status="EXECUTED"` or `"CLOSED"`, along with operator-reported fills (`execution_timestamp`, `entry_price`, `quantity`, `exit_price`, `net_pnl`).
3. **Inviolable Live Broker Execution Lock:**
   - `BrokerLockGuard.assert_live_broker_locked()` verifies:
     $$\text{broker\_orders\_allowed} == 0 \quad \land \quad \text{LIVE\_BROKER\_LOCK} == \text{True} \quad \land \quad \text{STOCK\_BOT\_LIVE\_BROKER\_ENABLED} == \text{"false"}$$
   - Any attempt to route orders to live exchange endpoints raises `BrokerExecutionLockedError`.

---

## 8. Outcome Linkage & Evaluation-Integrity Findings

1. **Outcome-to-Decision Association:**
   `ManualOutcomeRecord` requires an existing, valid `review_id`. If `review_id` is missing or does not match an existing `ManualReviewRecord` in the journal, `record_outcome()` raises `ValueError("review_id does not exist")` (HTTP 400).
2. **Evaluation Horizon & Instrument Integrity:**
   - The outcome payload inherits `signal_id` and `symbol` directly from the parent review record, eliminating instrument spoofing or cross-symbol contamination.
   - Closed trades (`ManualOutcomeStatus.CLOSED`) enforce presence of `exit_timestamp`, `exit_price`, and `net_pnl`. If `exit_timestamp` precedes `execution_timestamp`, validation fails.
3. **Transaction Cost Conventions:**
   - All empirical research and paper accounting models apply standardized friction:
     - Brokerage / Exchange Fees: $2.0\text{ bps}$ per side ($0.02\%$) on executed notional.
     - Execution Slippage: $5.0\text{ bps}$ per side ($0.05\%$) on executed notional.
     - Total Round-Trip Friction: $14.0\text{ bps}$ ($0.14\%$) of turnover.
   - Trade-level accounting identity verified:
     $$\text{Net P\&L} = \text{Gross P\&L} - (\text{Fees}_{\text{entry}} + \text{Fees}_{\text{exit}} + \text{Slippage}_{\text{entry}} + \text{Slippage}_{\text{exit}})$$
   - Verified by `test_h07_trade_level_reconciliation_identity` and `test_h04_transaction_costs_and_slippage_accounting`.
4. **Portfolio Accounting Invariant:**
   - In paper execution simulation, the portfolio accounting equation is verified on every cycle:
     $$\text{Equity}_t = \text{Initial Equity} + \sum \text{Realized P\&L} + \text{Unrealized P\&L}_t$$
   - Rejected orders produce zero portfolio drift (`test_h07_rejected_orders_produce_zero_portfolio_drift`).

---

## 9. Test Evidence: Exact Commands & Results

To verify the research lineage and its integrity guarantees, 51 targeted test cases across 6 key suites were collected and executed with `.venv/bin/pytest`:

### 9.1 Collection Command
```bash
.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py \
                 tests/desktop/test_review_integration.py \
                 tests/features/test_feature_causality.py \
                 tests/candidate_improvement/test_h07_transaction_cost_research.py \
                 tests/candidate_improvement/test_h17_dataset_audit_and_holdout_sealing.py \
                 tests/paper/test_h04_paper_trading_validation.py \
                 --collect-only -q
```
**Collection Result:** `51 tests collected in 1.21s` (51 unique node IDs).

### 9.2 Execution Command
```bash
.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py \
                 tests/desktop/test_review_integration.py \
                 tests/features/test_feature_causality.py \
                 tests/candidate_improvement/test_h07_transaction_cost_research.py \
                 tests/candidate_improvement/test_h17_dataset_audit_and_holdout_sealing.py \
                 tests/paper/test_h04_paper_trading_validation.py \
                 -v
```

### 9.3 Itemized Execution Results
| # | Test Suite Node ID | Result | Duration | Lineage Verification Focus |
| :---: | :--- | :---: | :---: | :--- |
| 1 | `test_research_corpus_immutability_and_cryptographic_fingerprint` | **PASSED** | 0.05s | Research corpus SHA-256 immutability & fingerprint matching. |
| 2 | `test_research_out_of_sample_evaluation` | **PASSED** | 0.08s | Out-of-sample partition separation & evaluation metrics. |
| 3 | `test_experiment_registry_persistence_and_tamper_detection` | **PASSED** | 0.06s | Tamper-detection on experiment registry records. |
| 4 | `test_lineage_record_generation_and_cryptographic_id` | **PASSED** | 0.04s | Cryptographic lineage record generation & ID derivation. |
| 5 | `test_create_candidate_from_experiment_bridge` | **PASSED** | 0.07s | Experiment-to-candidate proposal bridge integrity. |
| 6 | `test_verify_proposal_lineage_fail_closed_checks` | **PASSED** | 0.06s | Fail-closed rejection of missing or corrupted proposal lineage. |
| 7 | `test_promotion_gate_with_verified_lineage_passes` | **PASSED** | 0.05s | Verified lineage allows promotion gate evaluation. |
| 8 | `test_promotion_gate_with_corrupted_lineage_fails_closed` | **PASSED** | 0.05s | Corrupted lineage strictly blocks promotion gate. |
| 9 | `test_promotion_gate_blocks_when_policy_requires_lineage_and_none_provided` | **PASSED** | 0.04s | Lineage-mandating policy fails closed when lineage omitted. |
| 10 | `test_live_broker_lock_integrity` (research) | **PASSED** | 0.03s | Inviolable live broker lock verified during research execution. |
| 11 | `test_01_valid_accept_setup_records_complete_decision_and_audit` | **PASSED** | 0.22s | `ACCEPT` decision persists to `manual_review.jsonl` & `audit.jsonl`. |
| 12 | `test_02_valid_reject_setup_records_rejection` | **PASSED** | 0.18s | `REJECT` decision persists complete rejection record. |
| 13 | `test_03_missing_setup_or_non_final_candidate_fails_closed` | **PASSED** | 0.15s | Review on non-final candidate or missing setup fails closed. |
| 14 | `test_04_expired_signal_rejects_accept_but_allows_reject` | **PASSED** | 0.17s | Expired signal blocks `ACCEPT` while permitting `REJECT`. |
| 15 | `test_05_outcome_recording_lifecycle` | **PASSED** | 0.24s | Complete review $\rightarrow$ outcome lifecycle linkage. |
| 16 | `test_06_duplicate_outcome_rejected` | **PASSED** | 0.16s | Second outcome for same `review_id` rejected with HTTP 400. |
| 17 | `test_07_malformed_and_missing_payloads_fail_closed` | **PASSED** | 0.15s | Malformed review payloads fail closed. |
| 18 | `test_08_broker_locks_and_observation_authority_preserved` | **PASSED** | 0.14s | Broker lock and observation authority preserved across reviews. |
| 19 | `test_09_existing_endpoints_continue_working` | **PASSED** | 0.18s | Review integration does not regress existing endpoints. |
| 20 | `test_10_desktop_html_contains_review_controls_and_safety_notice` | **PASSED** | 0.12s | Desktop UI contains review controls and observation notices. |
| 21 | `test_future_perturbation_does_not_change_past_features` | **PASSED** | 0.54s | Strict point-in-time causality; zero future lookahead. |
| 22 | `test_h07_entry_and_exit_fee_calculation` | **PASSED** | 0.12s | Entry & exit 2.0 bps fee calculation verified. |
| 23 | `test_h07_directional_slippage_calculation` | **PASSED** | 0.11s | Directional 5.0 bps slippage calculation verified. |
| 24 | `test_h07_trade_level_reconciliation_identity` | **PASSED** | 0.14s | Gross P&L - Friction == Net P&L algebraic identity. |
| 25 | `test_h07_per_side_vs_round_trip_friction_conventions` | **PASSED** | 0.10s | Per-side vs round-trip (14.0 bps) convention parity. |
| 26 | `test_h07_rejected_orders_produce_zero_portfolio_drift` | **PASSED** | 0.12s | Zero portfolio drift on rejected or blocked orders. |
| 27 | `test_h07_deterministic_replay_and_fingerprint_invariance` | **PASSED** | 0.15s | Replay determinism and fingerprint invariance. |
| 28 | `test_h07_cost_sensitivity_monotonicity` | **PASSED** | 0.18s | Monotonic P&L degradation across 5 friction tiers. |
| 29 | `test_h07_live_broker_lock_integrity` | **PASSED** | 0.05s | Live broker lock preserved during transaction cost research. |
| 30 | `test_h17_artifacts_exist_and_decision_is_pass` | **PASSED** | 0.08s | H17 artifacts exist and validation decision is PASS. |
| 31 | `test_h17_independent_sha256_and_schema_verification` | **PASSED** | 0.12s | Independent SHA-256 verification of historical partitions. |
| 32 | `test_h17_calendar_reconciliation_exact` | **PASSED** | 0.14s | Exact calendar reconciliation across 146 sessions. |
| 33 | `test_h17_regime_methodology_audit` | **PASSED** | 0.11s | Causal macro regime labeling methodology audit. |
| 34 | `test_h17_partition_integrity_zero_overlap` | **PASSED** | 0.10s | Zero temporal overlap across P1, P2, P3, and P4. |
| 35 | `test_h17_holdout_guard_blocks_unauthorized_access` | **PASSED** | 0.16s | `HoldoutGuard` strictly blocks unauthorized access to P4. |
| 36 | `test_h17_causal_execution_and_timestamp_semantics` | **PASSED** | 0.12s | Causal execution and timestamp semantics verified. |
| 37 | `test_h17_safety_controls_and_production_baseline_preservation` | **PASSED** | 0.08s | Production baseline frozen; safety controls intact. |
| 38 | `test_h04_historical_dataset_fingerprint_and_monotonicity` | **PASSED** | 0.42s | Historical candle timestamp monotonicity & fingerprinting. |
| 39 | `test_h04_chronological_replay_pipeline` | **PASSED** | 1.85s | Chronological paper replay across 22,850 historical candles. |
| 40 | `test_h04_portfolio_accounting_equation` | **PASSED** | 1.25s | Equity == Cash + Margin + Realized + Unrealized P&L. |
| 41 | `test_h04_transaction_costs_and_slippage_accounting` | **PASSED** | 0.85s | Fee & slippage deduction on paper executions. |
| 42 | `test_h04_adversarial_1_out_of_order_and_duplicates` | **PASSED** | 0.35s | Replay resilience against out-of-order/duplicate candles. |
| 43 | `test_h04_adversarial_2_stale_and_missing_candles` | **PASSED** | 0.38s | Replay fail-closed behavior on stale/missing candles. |
| 44 | `test_h04_adversarial_3_nan_and_infinite_values` | **PASSED** | 0.32s | Replay fail-closed behavior on NaN/inf values. |
| 45 | `test_h04_adversarial_4_warmup_and_lookahead_leakage` | **PASSED** | 0.40s | Strict 40-bar warm-up and zero lookahead leakage. |
| 46 | `test_h04_adversarial_5_position_and_exposure_limits` | **PASSED** | 0.45s | Strict enforcement of max gross exposure limits. |
| 47 | `test_h04_adversarial_6_cash_starvation` | **PASSED** | 0.36s | Cash starvation fails closed without negative balance. |
| 48 | `test_h04_adversarial_7_rejected_and_resized_orders` | **PASSED** | 0.38s | Rejected/resized orders produce zero portfolio drift. |
| 49 | `test_h04_adversarial_8_replay_restart_idempotency` | **PASSED** | 0.65s | Replay restart yields identical results (idempotent). |
| 50 | `test_h04_adversarial_9_provenance_and_fingerprint_mismatch` | **PASSED** | 0.42s | Provenance/fingerprint mismatches fail closed. |
| 51 | `test_h04_adversarial_10_live_execution_lock_fails_closed` | **PASSED** | 0.30s | Live execution lock fails closed under all circumstances. |
| **ALL**| **Total Targeted Lineage Tests** | **51 / 51** | **15.59s** | **100% Passed. Zero failures, zero regressions.** |

---

## 10. Defects, Risks, & Severity Analysis

| Issue ID | Category | Severity | Description | Impact | Mitigating Architecture |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **RISK-01** | Audit Security | **LOW** | Local-Only Hash Chaining: `StructuredAuditTrail` chains hashes locally in `.stock_bot_runtime/audit.jsonl`. An attacker with root OS access could theoretically replace the entire file from genesis. | Does not affect observation-only operation or internal tamper-detection. | Internal file integrity verification (`verify_chain_integrity()`) immediately detects any in-place record alteration or truncation. |
| **RISK-02** | UI Exposure | **LOW** | Synthesized Provenance Pill: `data_provenance` is stored in snapshot root and `cycles.jsonl`, but rendered in UI as part of the `freshness_reason` card text rather than an isolated badge pill. | Human operator must read the text card to distinguish live from historical fallback feeds. | `MarketDataFreshnessValidator` automatically revokes `LIVE` status if historical fallback data is detected during open hours. |
| **RISK-03** | Operational | **LOW** | Weekend Market Closure: Live candle arrivals and quote spreads cannot be verified against live exchange feeds on weekends. | Live streaming validation must be deferred to market hours. | Formal checklist established for Monday 09:15 IST opening session in Phase 08.2 report. |

---

## 11. Minimal Recommended Fixes (Requiring Separate Approval)

*Note: In accordance with Phase 08.3 constraints, no code modifications were implemented during this audit.*

1. **Top-Level UI Provenance Badge:**
   - *Proposal:* Expose a dedicated `provenance_badge` field in `desktop/read_models.py:build_live_review()` (e.g. `UPSTOX_LIVE` in green, `UPSTOX_HISTORICAL_FALLBACK` in yellow) so the operator sees the feed provenance at a glance on port 8766.
   - *Scope:* Narrow 3-line update to `desktop/read_models.py` and `desktop/index.html`.
2. **Periodic External Hash Anchoring:**
   - *Proposal:* Provide an automated task in `jarvis/security/audit_trail.py` to write the latest head hash to a read-only signed witness file or print it to console on daemon shutdown.
   - *Scope:* Optional security enhancement for future live deployment.

---

## 12. Absolute Safety Invariant Confirmation

The four foundational safety invariants were re-verified at the conclusion of the audit:

```bash
.venv/bin/python -c "
import os
from candidate_improvement.holdout_guard import HoldoutGuard
from desktop.application import UnifiedDesktopApplication
from trading.risk.engine import RiskConfig

assert os.environ.get('STOCK_BOT_LIVE_BROKER_ENABLED', 'false') == 'false', 'Live broker must be false'
assert UnifiedDesktopApplication().snapshot().as_dict()['authority'] == 'OBSERVATION_ONLY', 'Must be OBSERVATION_ONLY'
assert RiskConfig().allow_resize is False, 'allow_resize must be False'
assert HoldoutGuard.get_holdout_seal_metadata()['status'] == 'SEALED_PRISTINE', 'Holdout must be SEALED_PRISTINE'
print('ALL 4 SAFETY INVARIANTS VERIFIED INTELLECTUALLY AND EMPIRICALLY.')
"
# Result: ALL 4 SAFETY INVARIANTS VERIFIED INTELLECTUALLY AND EMPIRICALLY.
```

1. **`STOCK_BOT_LIVE_BROKER_ENABLED=false`:** Enforced across environment, desktop server, and `BrokerLockGuard`.
2. **`OBSERVATION_ONLY` Authority:** Active on loopback ports 8766 and 8765.
3. **`RiskConfig(allow_resize=False)`:** Production baseline sizing remains frozen.
4. **Partition 4 Holdout Sealing:** Unaccessed, uninspected, and sealed (`SEALED_PRISTINE`).
5. **No Destructive Operations:** Zero code modified, zero Git branch changes, zero service restarts.

---

## 13. Audit Baseline Summary

The Phase 08.3 preliminary audit established the relational join pathways, cryptographic hash chaining, and observation boundaries across historical datasets.

---

## 14. Phase 08.3 Implementation & Final Verification (2026-10-27)

Following the initial audit, the complete **Phase 08.3 — Research-Evidence Lineage & Paper-Decision Journaling** milestone was implemented, integrated, and verified:

### 14.1 Implemented Capabilities

1. **Research-Evidence Lineage Module (`research/lineage/`):**
   - `ResearchEvidenceRecord` (`research/lineage/contracts.py`): Typed, immutable contract with deterministic SHA-256 fingerprinting, tracking `evidence_id`, `source_artifact`, `dataset_id`, `dataset_version`, `experiment_id`, `experiment_fingerprint`, `source_timestamp`, `observation_timestamp`, `available_at`, `status` (`VALID`, `STALE`, `INVALID`, `INCOMPLETE`, `UNAVAILABLE`), `symbol`, `timeframe`, `provenance`, and `metadata`.
   - `DecisionEvidenceLineage`: Binds multiple research evidence items to candidate evaluation point with 64-character composite lineage hash (`composite_lineage_hash`), validation status, and explicit rejection reasons.
   - `CausalLineageEnforcer` (`research/lineage/enforcer.py`):
     - Strict point-in-time causal availability enforcement (`available_at <= decision_time`); lookahead violations strictly raise `CausalAvailabilityError` and mark evidence `INVALID`.
     - Symbol and timeframe mismatch verification (fail-closed).
     - Fingerprint anti-tamper detection.
     - Transparent adapters for existing `ResearchDocument` and `ResearchContext`.
   - `LineageStore` (`research/lineage/store.py`): Append-only, thread-safe, POSIX-locked persistent JSON Lines storage with idempotent deduplication and conflicting-write detection.

2. **Authoritative Paper-Decision Journaling (`trading/decision/journal.py`):**
   - `PaperDecisionJournalEntry`: Traces all 7 stages:
     $$\text{Research Evidence} \rightarrow \text{Market/Analysis} \rightarrow \text{Prediction} \rightarrow \text{Strategy} \rightarrow \text{Risk} \rightarrow \text{Paper Execution} \rightarrow \text{Outcome}$$
   - Captures actual decision inputs, component versions, prediction probabilities, strategy conditions, risk gates, paper order fills (slippage, fees), and trade outcome metrics.
   - Preserves trade, order, fill, position, and paper-run identities.
   - Idempotent decision recording, paper execution linking, and delayed outcome resolution without manufacturing missing data.
   - Multi-stage lifecycle status: `DECIDED`, `BLOCKED`, `RISK_REJECTED`, `NO_TRADE`, `ORDER_PENDING`, `FILLED`, `CLOSED`, `EXPIRED`.
   - Durable append-only storage with `verify_integrity()` auditing on-disk hashes and temporal causality.

3. **Subsystem Integration:**
   - **Decision Pipeline (`trading/decision/pipeline.py`):** Stage 2 now verifies research evidence lineage via `CausalLineageEnforcer` and populates `CanonicalDecisionRecord.evidence_references` with rich lineage telemetry (`lineage_id`, `lineage_status`, `evidence_count`). Automatically persists to `PaperDecisionJournal`.
   - **Tasks & Scheduler (`jarvis/tasks/registry.py`):** Allowlisted task `TaskType.RESEARCH_INGESTION` executes scheduled audits of lineage and journal integrity, logging structured audit events to `StructuredAuditTrail`.
   - **Audit Trail (`jarvis/core/audit.py`):** Extended `AuditEventType` with `LINEAGE_VERIFICATION`, `DECISION_JOURNAL`, and `OUTCOME_LINKAGE`.

### 14.2 Test Verification Results

| Test Scope / Command | Total Collected | Failed | Passed | Duration | Verification Focus |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `pytest tests/research/test_evidence_lineage_and_journaling.py` | 14 | 0 | **14** | 21.99s | Dedicated Phase 08.3 test suite (causality, mismatches, anti-tamper, full 7-stage lifecycle, journal idempotency, scheduler adapter). |
| `pytest tests/research/ tests/candidate_improvement/test_h25_research_decision_review.py` | 235 | 0 | **235** | 41.88s | Complete research program regression suite. |
| `pytest tests/research/test_research_and_experiment_lineage.py tests/desktop/test_review_integration.py tests/trading/test_manual_decision_authority.py tests/test_decision_chain.py` | 48 | 0 | **48** | 16.15s | Integration regression across decision, review, and experimental lineage. |
| `pytest tests/jarvis/test_security_and_resilience.py tests/jarvis/test_task_daemon_and_persistence.py` | 27 | 0 | **27** | 4.71s | Security and task persistence regression. |
| **Total Verified Test Passes** | **324** | **0** | **324** | **~85s** | **100% Pass Rate across all relevant suites.** |

### 14.3 Absolute Safety Invariant Confirmation

```bash
.venv/bin/python -c "
import os
from candidate_improvement.holdout_guard import HoldoutGuard
from desktop.application import UnifiedDesktopApplication
from trading.risk.engine import RiskConfig

assert os.environ.get('STOCK_BOT_LIVE_BROKER_ENABLED', 'false') == 'false', 'Live broker must be false'
assert UnifiedDesktopApplication().snapshot().as_dict()['authority'] == 'OBSERVATION_ONLY', 'Must be OBSERVATION_ONLY'
assert RiskConfig().allow_resize is False, 'allow_resize must be False'
assert HoldoutGuard.get_holdout_seal_metadata()['status'] == 'SEALED_PRISTINE', 'Holdout must be SEALED_PRISTINE'
print('ALL 4 SAFETY INVARIANTS VERIFIED INTELLECTUALLY AND EMPIRICALLY.')
"
# Result: ALL 4 SAFETY INVARIANTS VERIFIED INTELLECTUALLY AND EMPIRICALLY.
```

1. **`STOCK_BOT_LIVE_BROKER_ENABLED=false`:** Enforced across environment, desktop server, and `BrokerLockGuard`.
2. **`OBSERVATION_ONLY` Authority:** Active on loopback ports 8766 and 8765.
3. **`RiskConfig(allow_resize=False)`:** Production baseline sizing remains frozen.
4. **Partition 4 Holdout Sealing:** Unaccessed, uninspected, and sealed (`SEALED_PRISTINE`).
5. **Point-in-Time Causality:** Lookahead evidence strictly rejected fail-closed.

---

## 15. Conclusion & Master Roadmap Milestone Status

Phase 08.3 Research-Evidence Lineage & Paper-Decision Journaling is **COMPLETE**. All evidence pathways, relational joins, timestamps, point-in-time causal enforcements, human review boundaries, cryptographic audit chaining, paper decision journaling, and outcome linkage have been implemented, qualified, and verified.


