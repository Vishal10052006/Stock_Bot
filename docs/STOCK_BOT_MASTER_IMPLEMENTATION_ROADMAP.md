# STOCK_BOT — MASTER IMPLEMENTATION ROADMAP
**Document Identifier:** `ROADMAP-STOCKBOT-2026-V1`  
**Prioritization Framework:** P0 (Safety/Integrity) -> P1 (Prediction/Data) -> P2 (Evaluation/Risk) -> P3 (Monitoring) -> P4 (Enhancements)

---

## 1. Roadmap Dependency Matrix

```
[P0.1 Live Broker Safety Lock] ──────> Enforced across all modules
[P0.2 Reconnection Resilience] ─────> Enables qualifying full sessions (375 bars)
                                             │
                                             ▼
[P1.1 Point-in-Time 5m Ingestion] ──> [P1.2 Real Model Parity Hook]
                                             │
                                             ▼
[P1.3 Multi-Timeframe Alignment] ───> [P1.4 Calibrated NO_TRADE Filtering]
                                             │
                                             ▼
[P2.1 Walk-Forward Validation] ─────> [P2.2 Economic Net Expectancy Calculation]
                                             │
                                             ▼
[P3.1 Raj Jarvis Evidence Hook] ────> [P3.2 Desktop Advisory Desk]
```

---

## 2. P0: Safety, Data Integrity & Critical Resilience (COMPLETED & ACTIVE)

### Task P0.1: Live Broker Safety Enforcement
- **Problem:** Prevent any possibility of automated live order placement.
- **Solution:** Physically enforce `STOCK_BOT_LIVE_BROKER_ENABLED=false` and `OBSERVATION_ONLY` authority.
- **Status:** `COMPLETE_AND_VERIFIED`.

### Task P0.2: Reconnection Exponential Backoff
- **Problem:** On Nov 19, a single DNS resolution glitch at 12:28 IST aborted the observation loop.
- **Solution:** Add exponential backoff retry loop `(1.0, 2.0, 4.0, 8.0, 16.0, 30.0)` in `run_daily_observation_session` to withstand temporary ISP/DNS blips.
- **Status:** `COMPLETE_AND_VERIFIED`.

### Task P0.3: Session Scheduler State Metadata Preservation
- **Problem:** `_persist_to_disk()` dropped `active_block_id` and block metadata.
- **Solution:** Preserved `_extra_metadata` during serialization.
- **Status:** `COMPLETE_AND_VERIFIED`.

---

## 3. P1: Prediction Quality & Market-Data Reliability (IN PROGRESS)

### Task P1.1: Live 5-Minute Candle Accumulation
- **Objective:** Collect continuous 75 completed candles per symbol (375 total bars) across `HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, and `TCS`.
- **Target:** First qualifying prospective observation session (`SESSION-20261120-STAGE-B`).
- **Dependencies:** Active Upstox V3 feed, systemd supervision (`Linger=yes`).
- **Status:** `IN_PROGRESS` (Active live session accumulating bars).

### Task P1.2: Causal Feature Vector Reconstruction
- **Objective:** Verify that technical indicators (VWAP, ATR, EMA 20, RSI, SuperTrend) are calculated strictly on closed candles with zero forward-looking data leakage.
- **Status:** `COMPLETE_AND_VERIFIED`.

### Task P1.3: Real Model Candidate Parity Scoring
- **Objective:** Wire candidate models C5 (Frozen Benchmark), C6 (Regime Filter), and C9 (Combined Filter) to score every completed 5-minute candle point-in-time, replacing static placeholders.
- **Target Files:** `trading/observation/candidate_evaluator.py`, `trading/observation/authoritative_pipeline.py`.
- **Status:** `IN_PROGRESS`.

### Task P1.4: Recommendation Contract Completeness
- **Objective:** Ensure every recommendation contains direction, entry zone, stop-loss, targets, risk/reward, calibrated confidence, regime, supporting/contradicting evidence, invalidation, expiry, and data quality status.
- **Target Files:** `trading/recommendation/models.py`, `trading/recommendation/service.py`.
- **Status:** `COMPLETE_AND_VERIFIED`.

---

## 4. P2: Model Evaluation & Risk Management

### Task P2.1: Out-of-Sample Walk-Forward Validation
- **Objective:** Evaluate candidate models using strictly chronological expanding or rolling window validation.
- **Methodology:** Train on past sessions, validate on out-of-sample forward sessions. Avoid random $k$-fold cross-validation.
- **Status:** `COMPLETE_AND_VERIFIED` in Block 04; Block 05 initialized awaiting 5 elapsed sessions.

### Task P2.2: Realistic Transaction Cost & Slippage Bridge
- **Objective:** Decompose gross market return from statutory fees (STT, NSE charges, SEBI, stamp duty, GST) and adverse slippage (2 bps entry, 2 bps exit).
- **Status:** `COMPLETE_AND_VERIFIED` in `trading/accounting/trade_accounting.py`.

### Task P2.3: Calibrated Uncertainty & NO_TRADE Gating
- **Objective:** Optimize abstention rate so that predictions are generated only when the expected net return exceeds $2 \times$ total friction and calibrated confidence is high.
- **Status:** `COMPLETE_AND_VERIFIED` in `LiveRecommendationService`.

---

## 5. P3: Monitoring, Usability & Raj Jarvis

### Task P3.1: Raj Jarvis Live Evidence Query Interface
- **Objective:** Connect Raj Jarvis directly to `.stock_bot_runtime/daily_observation_telemetry.json` and `paper/sessions/session_evidence_ledger.jsonl`.
- **Status:** `COMPLETE_AND_VERIFIED`.

### Task P3.2: Desktop UI Conversational API (`/api/chat`)
- **Objective:** Support natural language conversation on the web dashboard via `JarvisOrchestrator`.
- **Status:** `COMPLETE_AND_VERIFIED`.

### Task P3.3: User Trade Screenshot Extraction & Reconciliation
- **Objective:** Provide automated OCR extraction of Groww/broker trade screenshots and side-by-side reconciliation with recommendations.
- **Status:** `COMPLETE_AND_VERIFIED` in `journal/user_trading/`.

---

## 6. P4: Enhancements & Governance Milestones

### Milestone P4.1: Candidate C6 Prospective Soak
- **Requirement:** 30 qualifying prospective sessions with $\ge 95\%$ candle completeness.
- **Current Counter:** **0 / 30**.
- **Action:** Continue supervised daily observation without modifying the frozen model.

### Milestone P4.2: Candidate C9 Prospective Trade Accumulation
- **Requirement:** 50 qualifying prospective trades.
- **Current Counter:** **0 / 50**.
- **Action:** Silent observation in prospective sessions.

### Milestone P4.3: Model Promotion Governance Review
- **Requirement:** Block 01 to Block 40 prospective evaluation completed (4 settled, 36 remaining).
- **Status:** `STRICTLY_BLOCKED` until all milestones are empirically satisfied.
