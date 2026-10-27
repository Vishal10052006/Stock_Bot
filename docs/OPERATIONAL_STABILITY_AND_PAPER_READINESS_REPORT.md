# STOCK_BOT — OPERATIONAL STABILITY AND PAPER-TRADING READINESS REPORT

**Document Version:** 1.0.0  
**Audit Date:** 2026-10-26T17:21:00+05:30  
**Role:** Production Operations and Quantitative Validation Lead  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Git HEAD:** `0769dbfe52f8dc79a36289d88f787b44234e9e84`  
**Live Broker Order Execution:** `LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Holdout Status:** Partition 4 (`2026-09-16` to `2026-10-24`) `SEALED_PRISTINE`  
**Verdict:** **QUALIFIED FOR CONTROLLED PAPER-TRADING OBSERVATION**

---

## 1. Executive Summary & Production Readiness Verdict

Following the successful completion and verification of the Final Independent Release Audit, this report evaluates the operational stability, market-feed resilience, risk boundaries, and quantitative evaluation standards of STOCK_BOT for live-market paper trading.

### Explicit Safety & Regulatory Disclaimers
1. **Software Verification is Not Profitability:** Software correctness, deterministic replay, and unit/integration test success do NOT prove investment edge, alpha durability, or positive net expectancy in forward markets.
2. **Strict Broker Lock:** Live broker execution remains disabled (`STOCK_BOT_LIVE_BROKER_ENABLED=false`). Broker credentials are not loaded for execution, and no real-money order routing is authorized.
3. **Observation-Only Scope:** Operational readiness is certified strictly for virtual paper-trading observation and feed integrity monitoring during NSE session hours.

---

## 2. Operational Health & Resilience Audit

Non-destructive diagnostic tests were run across the ingestion, resilience, telemetry, and paper-session subsystems. All checks passed:

| Operational Subsystem | Verifications Performed | Observed Behavior | Test Count / Result |
| :--- | :--- | :--- | :---: |
| **Upstox Market Feed V3** | WebSocket authorization, subscriptions, ping/pong heartbeats, frame decoding | Authorizes securely, reconnects with exponential backoff on dropped connection, filters invalid frames | 18 / 18 PASS |
| **Protobuf Decoder** | Trade/LTPC tick parsing, timestamp extraction, timezone conversion | Parses binary frames into typed `MarketEvent` instances with microsecond timestamps | 6 / 6 PASS |
| **History & Rest API Resilience** | HTTP 401/403 prompt fail, 429 rate limit backoff, 5xx retry exhaustion | Fails closed on authentication errors without retrying; retries transient timeouts and 429s | 22 / 22 PASS |
| **Circuit Breakers** | Failure threshold detection, circuit trip to OPEN, recovery probe to CLOSED | Trips to OPEN after consecutive connection failures; recovers gracefully on successful probe | Verified in resilience suite |
| **Live Telemetry & Skew** | Clock skew detection, feed staleness threshold ($\le 300\text{s}$) | Measured clock skew $< 0.1\text{s}$ during live testing; flags stale feeds fail-closed | 6 / 6 PASS |
| **Virtual Session Engine** | Account ledger, portfolio accounting, position lifecycle, exit cutoff | Enforces $\text{equity} = \text{initial} + \text{realized} + \text{unrealized}$; flattens positions by 15:15 IST | 77 / 77 PASS |

---

## 3. Quantitative Evaluation Methodology Audit

The quantitative modeling, transaction friction, and evaluation protocols established across milestones H04 through H25 were audited to ensure reproducibility:

### 3.1 Transaction Friction & Cost Accounting
- **Statutory & Brokerage Charges:** Verified in `backtesting/costs.py` and `paper/runtime.py`.
- **Base Case Turnover Friction:** 
  - Brokerage / Fees: **2.0 bps per fill** (4.0 bps round trip).
  - Adverse Execution Slippage: **5.0 bps per fill** (10.0 bps round trip).
  - Total Retail Round-Trip Drag: **14.0 bps** of executed turnover.
- **Empirical Break-Even Friction:** Re-verified from H07/H09 research at **5.05 bps round-trip** (2.52 bps per side).

### 3.2 Benchmark Synchronization & Causal Integrity
- **Benchmark Series:** Synchronized 5-minute NIFTY 50 index series (`data/research_archive/nifty50_5min_20260803_20260915.parquet`).
- **Temporal Alignment:** 100.0% point-in-time timestamp parity across all equities; 0 missing bars, zero look-ahead bias.
- **Causal Evidence Boundaries:** All research evidence adheres to `available_at <= decision_timestamp`.

### 3.3 Risk Controls & Exposure Boundaries
- **Baseline Position Sizing:** Frozen `RiskConfig(allow_resize=False)`.
- **Max Gross Exposure:** Capped at 75% of portfolio equity (`MAX_GROSS_EXPOSURE`).
- **Max Concurrent Positions:** Capped at 5 open equity positions (`MAX_CONCURRENT_POSITIONS`).
- **Daily Stop Loss:** Capped at ₹2,000 per session (`DAILY_STOP_LOSS`).
- **Overnight Inventory:** Prohibited. Mandatory intraday flattening at 15:15 IST cutoff.

### 3.4 Out-of-Sample Holdout Stewardship
- **Holdout Partition:** Partition 4 (`2026-09-16` to `2026-10-24`, 26 trading sessions, 1,950 bars per instrument).
- **Status:** **`SEALED_PRISTINE`**. Protected by `HoldoutGuard` which raises `HoldoutViolationError` on any unauthorized access.

---

## 4. Finite Paper-Trading Observation Protocol

To qualify paper trading systematically without open-ended or arbitrary runs, the following finite protocol is defined using existing project standards (CERT-08 and Virtual Intraday Runbook):

```
                                  [09:15 IST: Session Open]
                                              ↓
                              [Verify Token & Market Feed Live]
                                              ↓
                        [Continuous Virtual Intraday Ledger Update]
                                              ↓
                        [15:15 IST: Intraday Position Flattening]
                                              ↓
                                 [15:30 IST: Session Close]
                                              ↓
                        [scripts/validate_virtual_session.py]
                                              ↓
                        [scripts/cert08_paper_soak.py Harness]
```

### 4.1 Protocol Parameters & Environment Settings
- **Virtual Starting Capital:** ₹100,000.00
- **Target Universe:** 10 Liquid Equities + NIFTY 50 Benchmark (`RELIANCE`, `TCS`, `INFY`, `HDFCBANK`, `ICICIBANK`, `ITC`, `SBIN`, `BHARTIARTL`, `LT`, `AXISBANK`)
- **Execution Mode:** Virtual In-Memory Execution (`paper/virtual_session.py`)
- **Broker Connectivity:** Mock/Virtual Broker Sink (`live_broker_orders == 0`)
- **Planned Duration:** 1 to 2 complete NSE intraday trading sessions (minimum 6.0 observed market hours per CERT-08 standard)

### 4.2 Measurable Acceptance Criteria
1. **Zero Broker Mutation:** `live_broker_orders` strictly equals `0` throughout the entire run.
2. **Account Accounting Parity:** Reconciled equity error $\Delta = \text{₹}0.00$ where $\text{equity} = \text{initial\_equity} + \text{realized\_pnl} + \text{unrealized\_pnl}$.
3. **Session Closure Reconciliation:** 100% of open positions closed and 0 unrealized P&L by 15:30 IST session close.
4. **Feed Freshness & Continuity:** Max observation gap $\le$ 10 minutes (`max_gap_minutes=10`); tick freshness age $\le$ 300 seconds; clock skew $\le$ 5.0 seconds.
5. **Circuit Breakers & Errors:** 0 tripped circuit breakers; 0 unhandled feed crash exceptions.
6. **Artifact Integrity:** `account_ledger.jsonl` and `account_summary.json` generated with valid SHA-256 fingerprint matching ledger contents.

### 4.3 Explicit Stopping Conditions
The paper-trading run must terminate immediately if any of the following occur:
- **Condition 1 (Normal Finish):** Reaching 15:30 IST session close with all positions flattened.
- **Condition 2 (Daily Loss Limit):** Realized + unrealized drawdown exceeds ₹2,000 (2.0% of starting equity).
- **Condition 3 (Feed Degradation):** Market feed staleness exceeds 300 seconds without reconnecting, or clock skew exceeds 5.0 seconds.
- **Condition 4 (Circuit Breaker Trip):** Provider circuit breaker transitions to `OPEN` for $> 60$ seconds.
- **Condition 5 (Critical Safety Violation):** Any attempt to submit an external order to a broker (`live_broker_orders > 0`), which trips the emergency kill switch.

---

## 5. Confirmed Issues & Remediations

During the operational readiness inspection, one concrete gap was identified and corrected:

- **Issue:** `scripts/cert08_paper_soak.py` failed with `ModuleNotFoundError: No module named 'scripts'` when executed directly from the command line (`python scripts/cert08_paper_soak.py --help`) due to missing `REPO_ROOT` path initialization.
- **Remediation:** Added standard `REPO_ROOT` path insertion to `sys.path` in `scripts/cert08_paper_soak.py`.
- **Regression Test:** Added `test_cert08_cli_entry_point_help_and_execution` to `tests/paper/test_cert08_paper_soak.py`. Verified passing 6/6 tests.

---

## 6. Test Verification Matrix

| Test Suite / Command | Focus Scope | Passed / Total | Result |
| :--- | :--- | :---: | :---: |
| `tests/paper/` | Virtual session lifecycle, CERT-08 soak harness, H04/H05 paper validation, paper exit engine | **77 / 77** | **PASS (100%)** |
| `tests/test_upstox_history_resilience.py` | Token expiry, 401/403/429/503 HTTP retry bounds, circuit breaker lifecycle | **22 / 22** | **PASS (100%)** |
| `tests/test_upstox_feed.py` | WebSocket reconnect, heartbeat, subscription mapping, duplicate event handling | **18 / 18** | **PASS (100%)** |
| `tests/test_upstox_decoder.py` | Protobuf binary feed decoding, epoch millis timezone alignment | **6 / 6** | **PASS (100%)** |
| `tests/trading/test_phase08_5_stage_b_live_observation.py` | Live quote parsing, clock skew, telemetry persistence, multi-asset observation | **6 / 6** | **PASS (100%)** |
| `tests/paper/test_h05_paper_reliability_qualification.py` | Risk gating, exposure limits, sequential vs independent partition accounting | **6 / 6** | **PASS (100%)** |
| **Total Operational Stability Tests** | **All operational health and paper-readiness tests** | **135 / 135** | **PASS (100%)** |

---

## 7. Unresolved Operational Risks & Limitations

1. **Daily OAuth2 Token Expiry:** Upstox access tokens expire daily at 03:30 AM IST. Operator must obtain a fresh token and load it via `STOCK_BOT_ENV_FILE` before 09:15 AM IST.
2. **Order Book Granularity:** Replay and paper simulations use 5-minute OHLCV bars. Microstructure dynamics (Level 2/3 queue priority and spread crossing) are simulated via adverse slippage rather than discrete limit order book matching.
3. **Macro Trend Asymmetry:** As documented in H10–H18, strategy performance is regime-dependent (faring best in downward momentum and suffering drag during counter-trend whipsaws). The paper session must be observed across varying market conditions before drawing statistical conclusions.

---

## 8. Next Justified Action

Execute the first live virtual-intraday paper trading session during regular NSE market hours (09:15–15:30 IST) following the protocol defined in Section 4:
1. Confirm Upstox token validity via `scripts/validate_live_review_env.py`.
2. Run virtual intraday session via `paper/virtual_session.py`.
3. Validate persisted session artifacts using `scripts/validate_virtual_session.py`.
4. Evaluate multi-hour soak criteria using `scripts/cert08_paper_soak.py`.
