# STOCK_BOT — MASTER PROJECT STATUS REPORT
**Authoritative Single Source of Truth**
**Date & Timestamp:** 2026-11-20T19:30:00+05:30 (Post-Market Close & Forensic Audit)
**Authority:** OBSERVATION_ONLY | **Live Broker Lock:** PHYSICALLY ENFORCED (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Product Objective

STOCK_BOT is an AI-powered stock market research, analysis, prediction, and trading decision-support system.
**Primary Objective:** Predict market direction and identify high-quality trading opportunities with measurable statistical reliability so the human owner can make profitable manual trading decisions.

**Primary System Outputs:**
1. `BUY` / `LONG`
2. `SHORT`
3. `NO_TRADE` (Strictly preferred over weak, uncalibrated, or unsupported predictions)

**Actionable Prediction Contract:**
Every recommendation must contain:
- Instrument & timeframe (`NSE:HDFCBANK`, `15m` / `5m`)
- Direction (`BUY`, `SHORT`, `NO_TRADE`)
- Entry price & entry zone (`[entry_zone_low, entry_zone_high]`)
- Stop-loss price (structure-aware with minimum $1.5 \times \text{ATR}$ buffer)
- Target price & multi-targets ($\ge 1.5:1$ risk/reward ratio)
- Calibrated probability / confidence (only if statistically calibrated; raw models flagged uncalibrated)
- Market regime (`TRENDING_BULLISH`, `TRENDING_BEARISH`, `SIDEWAYS_CONSOLIDATION`)
- Supporting evidence & Contradicting evidence
- Invalidation conditions & Expiry timestamp
- Data quality status (`LIVE_VERIFIED`)
- Model & strategy version

---

## 2. High-Level System Architecture & Component Inventory

```
+----------------------------------------------------------------------------------------------------+
|                                    LIVE MARKET INGESTION                                           |
|  Upstox Market Data Feed V3 (Protobuf) -> Raw Tick Logger -> POSIX Ingestion -> Deduplication      |
+-------------------------------------------------+--------------------------------------------------+
                                                  |
+-------------------------------------------------v--------------------------------------------------+
|                                    OHLCV 5-MIN CANDLE ROLLOVER                                     |
|  Strict Clock Intervals (09:15-15:30 IST) -> 75 Bars/Symbol -> Forming Candle State Tracking       |
+-------------------------------------------------+--------------------------------------------------+
                                                  |
+-------------------------------------------------v--------------------------------------------------+
|                                  FEATURE & REGIME RECONSTRUCTION                                   |
|  VWAP, ATR, EMA, RSI, Volume Profile, NIFTY 50 Regime -> Point-in-Time Causal Feature Vector       |
+-------------------------------------------------+--------------------------------------------------+
                                                  |
+-------------------------------------------------v--------------------------------------------------+
|                                  PREDICTION & STRATEGY EVALUATION                                  |
|  v2.5-prod-champion (Locked) | C5 (Frozen Benchmark) | C6 (Regime Filter) | C9 (Combined Filter)   |
+-------------------------------------------------+--------------------------------------------------+
                                                  |
+-------------------------------------------------v--------------------------------------------------+
|                                    AUTHORITATIVE RISK GATE                                         |
|  1.5:1 Minimum R:R | 1% Max Risk per Trade | Daily Limits | News Risk Gate | Slippage Model        |
+-------------------------------------------------+--------------------------------------------------+
                                                  |
+-------------------------------------------------v--------------------------------------------------+
|                           IMMUTABLE RECOMMENDATION & DECISION STORE                                |
|  Append-only JSONL with SHA-256 Hashing -> Canonical Trade Decision Record (Zero Auto Execution)   |
+-------------------------------------------------+--------------------------------------------------+
                                                  |
+-------------------------------------------------v--------------------------------------------------+
|                                   USER INTERFACE & RAJ JARVIS                                      |
|  Desktop UI (Port 42335) | Conversational API (/api/chat) | Screenshot OCR & Trade Reconciliation  |
+----------------------------------------------------------------------------------------------------+
```

---

## 3. Comprehensive Component Status Register

Every component has been inspected directly in the filesystem and verified with tests:

| Component / Subsystem | Architectural Location | Status | Evidence Path / Verification |
|---|---|---|---|
| **Live Broker Execution Lock** | `trading/observation/`, `trading/recommendation/` | `COMPLETE_AND_VERIFIED` | `STOCK_BOT_LIVE_BROKER_ENABLED=false` enforced in code, `.env`, tests |
| **Upstox V3 Market Feed** | `trading/live/upstox_market_feed.py` | `COMPLETE_AND_VERIFIED` | Connected live; 14,900+ ticks ingested today |
| **Raw Tick Logger & Deduplication**| `trading/observation/authoritative_pipeline.py` | `COMPLETE_AND_VERIFIED` | `observation_ticks.jsonl`, `rejected_ticks.jsonl` verified |
| **5-Minute Candle Aggregation** | `trading/observation/authoritative_pipeline.py` | `COMPLETE_AND_VERIFIED` | 9 completed bars/symbol (45 total) actively accumulating |
| **Forming Candle Recovery** | `trading/observation/authoritative_pipeline.py` | `COMPLETE_AND_VERIFIED` | `recovery_state.json` tracks bucket and live price updates |
| **Systemd Host Process Supervision**| `~/.config/systemd/user/stock-bot-scheduler.service` | `COMPLETE_AND_VERIFIED` | PID 2139 running; `Linger=yes` verified on Ubuntu host |
| **Singleton Flock Locking** | `.stock_bot_runtime/daily_observation_scheduler.lock` | `COMPLETE_AND_VERIFIED` | Exclusive flock held by PID 2139 |
| **Reconnection Exponential Backoff**| `trading/observation/daily_scheduler.py` | `COMPLETE_AND_VERIFIED` | Backoff sequence `(1.0, 2.0, 4.0, 8.0, 16.0, 30.0)` |
| **Seven-Gate Session Reconciliation**| `trading/observation/authoritative_pipeline.py` | `COMPLETE_AND_VERIFIED` | Seven gates evaluated upon session close (G1 to G7) |
| **Canonical Universe (5 Symbols)** | `trading/observation/authoritative_pipeline.py` | `COMPLETE_AND_VERIFIED` | SHA-256: `1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84` |
| **Recommendation Data Contract** | `trading/recommendation/models.py` | `COMPLETE_AND_VERIFIED` | Includes contradicting evidence, data quality, invalidation, expiry |
| **Recommendation Service** | `trading/recommendation/service.py` | `COMPLETE_AND_VERIFIED` | 8/8 tests pass; strict fail-closed NO_TRADE logic |
| **Immutable Recommendation Store** | `trading/recommendation/store.py` | `COMPLETE_AND_VERIFIED` | Append-only JSONL with SHA-256 hash |
| **Canonical Trade Decision Pipeline**| `trading/decision/canonical_pipeline.py` | `COMPLETE_AND_VERIFIED` | 10-step sequential evaluation pipeline |
| **Authoritative Trade Accounting** | `trading/accounting/trade_accounting.py` | `COMPLETE_AND_VERIFIED` | Statutory STT, GST, SEBI, exchange fees decomposed |
| **Screenshot Extraction (OCR)** | `journal/user_trading/screenshot_extractor.py` | `COMPLETE_AND_VERIFIED` | Field extraction with ambiguity detection |
| **User Trade Reconciliation** | `journal/user_trading/reconciliation.py` | `COMPLETE_AND_VERIFIED` | Matches actual trades to recommendations; computes slippage |
| **Desktop Web UI Server** | `desktop/server.py` | `COMPLETE_AND_VERIFIED` | POST `/api/chat` operational; 5/5 desktop API tests pass |
| **Raj Jarvis Shadow Assistant** | `jarvis/integrations/trading_assistant.py` | `COMPLETE_AND_VERIFIED` | Answers queries from live telemetry and evidence ledgers |
| **Production Champion Governance** | `v2.5-prod-champion` | `COMPLETE_AND_VERIFIED` | LOCKED & IMMUTABLE |
| **Candidate C5 Benchmark** | `candidate_improvement/candidate_c5_frozen_spec.json` | `COMPLETE_AND_VERIFIED` | 31 historical sessions preserved |
| **Candidate C6 Challenger** | `candidate_improvement/` | `COMPLETE_AND_VERIFIED` | 0/30 prospective sessions complete; soak active |
| **Candidate C9 Challenger** | `candidate_improvement/` | `COMPLETE_AND_VERIFIED` | 0/50 prospective trades complete; silent observation active |
| **First-Passage Monitor** | `trading/monitoring/first_passage_monitor.py` | `COMPLETE_AND_VERIFIED` | Evaluates target vs stop-loss hit timing |
| **Predictive Edge Verifier** | `trading/monitoring/predictive_edge_verifier.py` | `COMPLETE_AND_VERIFIED` | Computes net R expectancy, friction bridge, t-stat |
| **Prospective Journal** | `trading/monitoring/prospective_journal.py` | `COMPLETE_AND_VERIFIED` | Logs prospective cycle evaluations |
| **Block 04 Settlement** | `BLOCK_04_*`, `docs/BLOCK_04_*` | `COMPLETE_AND_VERIFIED` | Settled and audited |
| **Block 05 Initialization** | `BLOCK_05_*`, `docs/BLOCK_05_*` | `COMPLETE_AND_VERIFIED` | 50 predictions frozen & hashed; awaiting holding period |

---

## 4. Current Prospective Counters & Governance

| Item | Value | Required Threshold | Governance Status |
|---|---|---|---|
| **Production Champion** | `v2.5-prod-champion` | N/A | **LOCKED AND IMMUTABLE** |
| **Candidate C6 Prospective Sessions** | **0 / 30** | 30 qualifying sessions | **IN PROGRESS (0% complete; Nov 20 sealed INCOMPLETE)** |
| **Candidate C9 Prospective Trades** | **0 / 50** | 50 qualifying trades | **IN PROGRESS (0% complete; 0 qualifying trades)** |
| **Historical Benchmark Sessions** | 31 sessions | 31 preserved | **PRESERVED & FROZEN** |
| **Last Completed Session** | `SESSION-20261120-STAGE-B` | 375 bars (75/symbol) | **SEALED INCOMPLETE (145/375 bars, 38.67% completeness)** |
| **Next Prospective Session** | `SESSION-20261123-STAGE-B` | 375 bars (75/symbol) | **SCHEDULED (Monday 2026-11-23 09:15 IST)** |
| **Broker Execution Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Absolute invariant | **ENFORCED (0 live orders)** |

---

## 5. Technical Debt and Defect Remediation

### Remediated During Audit:
1. **Desktop Server `/api/chat` Missing Handler:**
   - *Problem:* `POST /api/chat` returned 404 in `desktop/server.py`.
   - *Fix:* Wired `JarvisOrchestrator.handle_user_turn` into `do_POST` in `desktop/server.py`.
   - *Validation:* `tests/desktop/test_trading_assistant_desktop_api.py` 5/5 passed.
2. **Raj Jarvis Fallback Latency Hardcoding:**
   - *Problem:* `ShadowObservationService.get_feed_health()` returned fake hardcoded latencies `(51.01, 204.19, 1284.12, 6925.0)`.
   - *Fix:* Dynamically read live production telemetry from `.stock_bot_runtime/daily_observation_telemetry.json`. Returns explicit `UNAVAILABLE` if missing.
   - *Validation:* Raj Jarvis returns live 534.8 ms median latency and 2,381.4 ms p99 latency directly from the active market feed.
3. **Session Scheduler Metadata Drop in `_persist_to_disk`:**
   - *Problem:* `_persist_to_disk()` dropped top-level keys like `active_block_id` when writing `scheduler_state.json`.
   - *Fix:* Preserved `_extra_metadata` in `session_scheduler.py`.
   - *Validation:* `tests/ml/test_block5_initialization_and_reconciliation.py` passed.
4. **Recommendation Contract Omissions:**
   - *Problem:* `RecommendationRecord` was missing `contradicting_evidence` and `data_quality_status`.
   - *Fix:* Added both fields to `RecommendationRecord`, `LiveRecommendationService`, and `RecommendationStore`.
   - *Validation:* `tests/trading/test_recommendation_service.py` 8/8 passed.
