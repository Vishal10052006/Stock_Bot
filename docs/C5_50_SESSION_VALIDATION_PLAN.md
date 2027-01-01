# STOCK_BOT — CANDIDATE C5: 50-SESSION LIVE SHADOW & FORWARD PAPER VALIDATION PLAN

**Document ID:** `PLAN-C5-50-SESSION-VALIDATION-V1`  
**Challenger Strategy ID:** `STRAT-C5-COMPOSITE-CHAMPION-V3`  
**Frozen Spec SHA-256:** `ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df`  
**Active Production Champion:** `v2.5-prod-champion` (Strategy A / Strategy B baseline preserved)  
**Governance State:** `FORWARD_VALIDATION_IN_PROGRESS` | `LIVE_BROKER_LOCKED=true`  
**Author:** Principal Quantitative Researcher, CTO & Senior Algorithmic Trading Systems Engineer  

---

## 1. EXECUTIVE SUMMARY & NON-NEGOTIABLE SAFETY CONSTRAINTS

### 1.1 Objective
Candidate C5 (*Champion Dual Leaders* — `HDFCBANK` & `BHARTIARTL`) emerged from the Expectancy Optimization Engine and Statistical Robustness Phase as the only statistically viable candidate producing a positive point expectancy (+0.066R) and positive out-of-sample performance (+0.053R). However, block bootstrap resampling and Monte Carlo permutation testing revealed an empirical 95% confidence interval for net expectancy spanning `[-0.093R, +0.251R]`, indicating that the probability of true positive edge is approximately 78.4%.

The objective of this plan is to subject Candidate C5 to an exhaustive, multi-session observation protocol spanning **50 live NSE market sessions** under realistic market conditions, observing tick-level market structure dynamics, simulated broker queue execution, and cross-regime behavior without risking real capital.

### 1.2 Non-Negotiable Safety Constraints
1. **Physical Broker Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` is enforced at the system environment and runtime level. Under no circumstances may any order instruction be submitted to any broker API (Upstox / Zerodha / Interactive Brokers).
2. **Zero Modification to Active Production Champion:** The production champion (`v2.5-prod-champion`) remains 100% active and unmutated. Candidate C5 executes strictly as an isolated challenger in shadow and paper modes.
3. **Specification Immutability:** Candidate C5 is frozen with SHA-256 hash `ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df`. Any code, parameter, or threshold modification will invalidate the validation protocol and require a complete restart.
4. **Honest Empirical Accounting:** No synthetic market data or manufactured positive results are permitted. If market sessions are quiet or non-trending, "no trade" is recorded as a valid outcome. Sessions with missing or corrupt market data must be quarantined and cannot count toward the 50 valid sessions.
5. **Observation Milestone Only:** Reaching 50 sessions is a minimum observation threshold, not an automatic entitlement to live deployment. Promotion requires passing all multi-dimensional statistical gates.

---

## 2. FROZEN TECHNICAL SPECIFICATION (CANDIDATE C5)

```json
{
  "strategy_id": "STRAT-C5-COMPOSITE-CHAMPION-V3",
  "spec_sha256": "ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df",
  "universe": ["HDFCBANK", "BHARTIARTL"],
  "trading_window": {
    "start_ist": "10:00:00",
    "end_ist": "14:30:00",
    "timezone": "Asia/Kolkata"
  },
  "market_structure_rules": {
    "stage_1_structure": "Valid swing high / swing low break or demand/supply zone reaction",
    "stage_2_obstacle": "Obstacle-free path >= 1.5R to major opposing structural zone",
    "stage_3_confirmation": "Candle close confirmation in signal direction"
  },
  "volume_filter": {
    "rvol_minimum": 1.0,
    "rvol_baseline_period": 20
  },
  "risk_management": {
    "stop_loss_type": "Structural swing extreme with minimum 1.5 ATR (14-period)",
    "target_multiple": 2.0,
    "max_holding_bars": 12,
    "bars_timeframe": "5-minute",
    "max_holding_duration_mins": 60
  },
  "execution_assumptions": {
    "commission_rate": 0.0003,
    "slippage_rate": 0.0005,
    "total_friction_roundtrip": 0.0008,
    "nominal_risk_per_trade_inr": 10000.0
  }
}
```

---

## 3. ARCHITECTURE OF THE THREE PARALLEL EVALUATION STREAMS

To ensure unbiased attribution, the validation architecture runs three parallel streams concurrently on the identical incoming live market data feed:

```mermaid
flowchart TD
    MarketFeed["Live Upstox Market Feed (5-minute OHLCV + Ticks)"] --> IngestionGuard["Data Quality & Health Sentinel"]
    IngestionGuard --> Stream1["Stream 1: Production Champion (Strategy A Baseline)\n- Raw Prediction Engine\n- Fixed ATR SL/TP\n- Full 5-Stock Universe"]
    IngestionGuard --> Stream2["Stream 2: Structural Benchmark (Strategy B Baseline)\n- Market-Structure-Gated\n- Structural SL\n- Full 5-Stock Universe"]
    IngestionGuard --> Stream3["Stream 3: Challenger (Candidate C5 Frozen)\n- Dual Leader Universe (HDFCBANK, BHARTIARTL)\n- 10:00-14:30 IST Session Filter\n- 3-Stage Confirmation + RVOL >= 1.0\n- Min 1.5 ATR SL + 2.0R TP + Max 12-bar Exit"]
    
    Stream1 --> StreamLogger["Comparative Attribution Engine"]
    Stream2 --> StreamLogger
    Stream3 --> PaperExecutor["Realistic Paper Execution Simulator\n(Queue Latency, Slippage, Fees)"]
    PaperExecutor --> StreamLogger
    
    StreamLogger --> ExperienceMemory[".stock_bot_runtime/trade_intelligence/\nc5_forward_experience_memory.jsonl"]
    StreamLogger --> PaperLedger["data/paper/\nc5_forward_paper_trading_ledger.json"]
    StreamLogger --> DailyReport["Daily & Weekly Governance Reports"]
```

### 3.1 Stream 1: Production Champion (Strategy A Baseline)
- **Role:** Control baseline representing unconstrained prediction-driven entries.
- **Universe:** 5 core stocks (`HDFCBANK`, `RELIANCE`, `TCS`, `INFY`, `BHARTIARTL`).
- **Logic:** Raw ML/trend direction, fixed ATR stop-loss and 1.5R target, 09:15–15:30 IST window.
- **Execution:** Shadow observation.

### 3.2 Stream 2: Production Benchmark (Strategy B Baseline)
- **Role:** Structural reference representing 5-stock market structure gating without leader universe pruning.
- **Universe:** 5 core stocks.
- **Logic:** Stage 1 & 2 market structure gating, structural swing stop-loss, 2.0R target.
- **Execution:** Shadow observation.

### 3.3 Stream 3: Challenger (Candidate C5 Frozen)
- **Role:** challenger evaluating the frozen dual-leader hypothesis under realistic execution friction.
- **Universe:** `HDFCBANK`, `BHARTIARTL` strictly.
- **Logic:** 3-stage market structure confirmation, RVOL $\ge 1.0$, 10:00–14:30 IST execution window, minimum 1.5 ATR structural stop-loss, 2.0R target, 12-bar max holding limit.
- **Execution:** Full Paper Execution Simulator with realistic queue matching, fill slippage, and brokerage.

---

## 4. DATA HEALTH MONITORING & INGESTION SAFEGUARDS

Every incoming session must be validated by the **Data Quality & Health Sentinel** prior to being counted as an official validation session.

### 4.1 Ingestion Gates & Thresholds
1. **Candle Completeness:** An NSE normal trading day consists of exactly 75 5-minute candles (09:15 to 15:30 IST). A session is declared `HEALTHY_OHLCV_VERIFIED` only if all 75 candles are present for both monitored symbols.
2. **Timestamp Monotonicity:** Candle timestamps must be strictly sequential with 5-minute step intervals. Any backwards timestamp, out-of-order tick, or duplicate timestamp triggers immediate quarantine.
3. **Price Range Sanity:** High $\ge$ Open, Low $\le$ Open, High $\ge$ Close, Low $\le$ Close, High $\ge$ Low, Volume $\ge 0$. Any violation causes immediate candle rejection.
4. **Stale Data Detection:** If consecutive ticks have identical timestamps or no tick arrives within 15 seconds during market hours, the feed is flagged as `STALE_FEED`. Signals generated during stale intervals are discarded.
5. **Quarantine & Session Disqualification:** If any session suffers $> 2$ missing candles or $> 15$ minutes of unrecoverable feed disconnection, that session is archived as `QUARANTINED_INVALID` and cannot count toward the 50 required validation sessions.

---

## 5. PAPER EXECUTION SIMULATOR & TRANSACTION FRICTION MODEL

Candidate C5 is evaluated under institutional-grade execution simulation rules designed to eliminate optimistic backtest bias:

### 5.1 Order Generation & Fill Protocol
- **Signal Generation:** Evaluated strictly at candle close (e.g., bar close at 10:15:00 IST).
- **Simulated Latency:** Order reaches simulated exchange matching engine at `bar_close + 250ms` (next bar open).
- **Fill Price Model:**
  $$\text{Fill Price}_{\text{LONG}} = \text{Open}_{\text{next}} \times (1 + \text{Slippage Rate})$$
  $$\text{Fill Price}_{\text{SHORT}} = \text{Open}_{\text{next}} \times (1 - \text{Slippage Rate})$$
  where default slippage rate is 5.0 bps (0.05%).
- **Adverse Gap Check:** If the next bar opens beyond the stop-loss level, the order is cancelled as `INVALIDATED_AT_OPEN`.

### 5.2 Transaction Costs & Accounting Model
- **Nominal Risk Per Trade ($R$):** ₹10,000.00.
- **Position Sizing:**
  $$\text{Shares} = \left\lfloor \frac{R}{\left|\text{Entry Price} - \text{Stop Loss Price}\right|} \right\rfloor$$
- **Brokerage & Statutory Charges:** 3.0 bps (0.03%) on turnover (covering brokerage, STT, exchange transaction charges, SEBI turnover fees, and stamp duty).
- **Execution Slippage:** 5.0 bps (0.05%) on turnover.
- **Total Round-Trip Friction:** 8.0 bps (0.08%) on total trade turnover.

### 5.3 Outcome Determination Hierarchy
At each subsequent 5-minute bar, price trajectory is evaluated against three exit conditions:
1. **Stop Loss Hit:** Price touches or breaches stop-loss level $\rightarrow$ Outcome = `STOP_LOSS_HIT`, Loss = $-1.0R - \text{Friction}$.
2. **Target 2.0R Reached:** Price touches or exceeds target level $\rightarrow$ Outcome = `TARGET_REACHED`, Win = $+2.0R - \text{Friction}$.
3. **Bar 12 Expiration:** If neither SL nor TP is triggered within 12 bars (60 minutes), the trade is forcefully liquidated at the close of bar 12 $\rightarrow$ Outcome = `EXPIRED`, P&L = $(\text{Close}_{12} - \text{Entry}) / \text{Risk} - \text{Friction}$.

---

## 6. MARKET REGIME TAXONOMY & ATTRIBUTION METHODOLOGY

Every session is benchmarked against the broader market index (NIFTY 50) using a 4-state regime classifier:

| Regime ID | Classification Criteria | Expected C5 Behavior |
| :--- | :--- | :--- |
| **BULL_TREND** | NIFTY return $\ge +0.50\%$ with directional range | High conviction for LONG setups; selective SHORT avoidance |
| **BEAR_TREND** | NIFTY return $\le -0.50\%$ with directional range | High conviction for SHORT setups; selective LONG avoidance |
| **VOLATILE_CHOP** | NIFTY intraday range $\ge 0.80\%$ but net return between $-0.50\%$ and $+0.50\%$ | Strict 3-stage gating; rejection of low-RVOL breakouts |
| **COMPRESSED_RANGE** | NIFTY intraday range $< 0.80\%$ and net return between $-0.50\%$ and $+0.50\%$ | Low signal count; preservation of capital |

---

## 7. MONITORING CADENCE & GOVERNANCE REPORTING

### 7.1 Daily Session Review (At 16:00 IST post-market close)
- Ingest and verify session OHLCV completeness.
- Compute daily P&L, win rate, turnover, slippage, and brokerage.
- Verify that live broker lock remained active throughout the session.
- Document any anomalous candle behavior or operational incidents.
- Produce `docs/C5_DAILY_SESSION_REPORTS/SESSION_XX_YYYYMMDD.md`.

### 7.2 Weekly Review (Every 5 completed sessions)
- Consolidate cumulative 5-session performance.
- Compare Challenger C5 against Stream 1 and Stream 2 baselines.
- Update rolling drawdown and win-rate trajectories.
- Audit slippage against empirical tick spreads.
- Produce `docs/C5_WEEKLY_REVIEW_REPORTS/WEEK_XX_REVIEW.md`.

---

## 8. STATISTICAL EVALUATION FRAMEWORK & GOVERNANCE GATES

At the completion of the observation milestone, Candidate C5 must satisfy all six quantitative gates before any live capital allocation can be recommended:

| Gate | Metric | Minimum Threshold | Rationale |
| :---: | :--- | :---: | :--- |
| **G1** | Trade Sample Size | $\ge 50$ completed trades | Ensures statistical test power |
| **G2** | Net Expectancy ($E$) | $> +0.05R$ net of 8 bps friction | Confirms economically viable edge |
| **G3** | Profit Factor | $\ge 1.25$ | Buffers against adverse volatility clustering |
| **G4** | Max Drawdown | $\le 10.0R$ | Enforces capital preservation bounds |
| **G5** | Block Bootstrap 95% CI Lower Bound | $> -0.05R$ (Target: $> 0.00R$) | Bounds probability of net negative true expectancy |
| **G6** | Active Production Safety | Zero regression | Baseline champion must remain fully intact |

### 8.1 Governance Escalation Protocol
- If cumulative drawdown breaches $8.0R$ at any point during the validation period, a mandatory **Technical Pause** is triggered to investigate structural degradation.
- If cumulative drawdown breaches $12.0R$, Candidate C5 is formally classified as **REJECTED_STRUCTURAL_FAILURE** and validation terminates.
- If all gates pass, Candidate C5 enters **TIER-1 CONTROLLED CANARY ALLOCATION** (maximum ₹50,000 risk allocation under human oversight).

---
*Signed and Approved for Execution: Principal Quantitative Researcher & CTO, STOCK_BOT Trading Systems.*
