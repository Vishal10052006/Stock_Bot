# STOCK_BOT H09 — Execution-Cost Feasibility & Trade-Economics Research

**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Git Revision:** `f642594a01545ab8ed08e2692b4d49a303e93dd8` (`feat/module1-paper-evidence-integrity`)  
**Date:** 2026-10-23  
**Role:** Senior Quantitative Researcher, Execution Researcher & Risk Engineer  
**Status:** COMPLETE — RESEARCH EXPERIMENT AUDITED & EVALUATED  
**Release Recommendation:** `REJECT_FOR_PRODUCTION_CONTINUE_RESEARCH`  
**Operational Broker Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (STRICT OBSERVATION LOCK PRESERVED)

---

## 1. Executive Summary & Objective

In **H06**, **H07**, and **H08**, we established that:
1. Exposure-constrained position sizing (`allow_resize=True`) unlocks 37 executable trades across 10 liquid equities with genuine gross alpha (+₹7,735.91 gross P&L, 73.0% gross win rate, 2.04 gross profit factor).
2. Under verified retail execution friction (14.0 bps round trip = 2.0 bps fee + 5.0 bps slippage per side on executed notional), transaction costs consume ₹10,720.63, driving net P&L into negative territory (-₹2,984.72).
3. Post-hoc signal selection filters (stop width, reward-to-cost ratio, minimum notional) fail to reverse the net loss because alpha is structurally concentrated in tight consolidation breakouts.

The objective of **H09** is to determine:
- Whether the strategy's reported gross returns are statistically robust or driven by outlier trades/symbols.
- Whether the execution-cost assumptions required for positive net expectancy are economically achievable in the Indian equity cash market (NSE).
- What evidence is missing from the existing 5-minute OHLCV dataset to evaluate passive maker execution feasibility.

### Key Conclusions
1. **Reconciliation Invariant**:
   - Continuous Full Replay executes **37 trades** (Gross +₹7,735.91, Friction ₹10,720.63, Net -₹2,984.72).
   - Independent partition replay executes **35 trades** (21 In-Sample + 14 Out-of-Sample, Gross +₹8,192.90, Friction ₹10,991.41, Net -₹2,798.51).
   - The 2-trade difference is mathematically explained by the September 1st boundary condition: continuous replay carries forward 40-bar warm indicators and portfolio state, whereas independent OOS resets indicators to cold and cash to ₹500,000.
   - **Continuous Full Replay is authoritative for operational cumulative portfolio accounting; Independent Partitions are authoritative for walk-forward hypothesis testing.**
2. **Gross Alpha is Robust**:
   - Leave-N-Out outlier pruning confirms gross edge is not a windfall artifact: removing the top 1, 2, or 3 winning trades still leaves positive gross P&L (+₹6,073.31, +₹4,628.91, and +₹3,403.41 respectively).
   - Gross profit factor across all 37 trades is **2.04** with a **73.0% gross win rate** (27 wins, 10 losses).
3. **Symbol Concentration & The AXISBANK Drag**:
   - AXISBANK alone accounts for 12 of 37 trades (32.4%) and generated +₹426.55 gross P&L against ₹4,449.40 friction, producing a net drag of **-₹4,022.86**.
   - The other 6 traded equities combined produced **+₹7,309.36 gross P&L** and **+₹1,038.14 net P&L** across 25 trades.
   - However, excluding AXISBANK post-hoc is strictly rejected as unscientific selection bias.
4. **Execution-Cost Feasibility & Data Limitations**:
   - Break-even requires round-trip transaction friction below **10.10 bps** (5.05 bps per side).
   - Retail cash traders cannot achieve $<10$ bps in NSE cash equities due to mandatory statutory regulatory charges (STT, exchange fees, SEBI, stamp duty, GST = ~2.5 bps RT floor) plus broker commissions and bid-ask spreads (~2–4 bps).
   - Passive maker order execution cannot be validated on 5-minute OHLCV bars because the data lacks Level 2/Level 3 order book depth, bid-ask quotes, and queue dynamics. In momentum breakout strategies, passive limit orders suffer from severe non-fill risk and adverse selection.
5. **Governance Decision**:
   - **`REJECT_FOR_PRODUCTION_CONTINUE_RESEARCH`**: The production baseline remains frozen (`allow_resize=False`), and live trading remains locked.

---

## 2. Dataset & Configuration Integrity

| Parameter | Observed Value | Cryptographic Identity |
| :--- | :--- | :--- |
| **Dataset Path** | `data/paper/strategy_ready_20260803_20260915.parquet` | Verified Point-in-time File |
| **Dataset SHA-256** | `7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3` | Canonical Corpus Checksum |
| **Total Candles** | 22,850 rows (5-minute frequency, 10 NSE equities) | Continuous Chronological |
| **Temporal Span** | 2026-08-03 03:45:00 UTC to 2026-09-15 10:00:00 UTC | 6 Full Trading Weeks |
| **In-Sample Window** | 2026-08-03 to 2026-08-31 (15,350 candles) | August 2026 |
| **Out-of-Sample Window** | 2026-09-01 to 2026-09-15 (7,500 candles) | September 2026 |
| **Initial Equity** | ₹500,000.00 | Preserved Ledger Initial State |
| **Max Gross Exposure** | 75.0% (₹375,000 cap) | Strict Risk Constraint |
| **Risk per Trade** | 0.50% (₹2,500 target stop loss) | Bounded Capital Allocation |

---

## 3. Reconciliation: Full Replay vs Independent Partitions

The table below reconciles the trade-level ledger across the candidate sizing engine (`allow_resize=True`):

| Metric | In-Sample (August) | Out-of-Sample (September) | Sum (IS + OOS) | Continuous Full Replay |
| :--- | :---: | :---: | :---: | :---: |
| **Trade Count** | 21 | 14 | 35 | **37** |
| **Gross Win Rate** | 66.7% | 85.7% | 74.3% | **73.0%** |
| **Gross P&L (₹)** | +₹5,766.49 | +₹2,426.41 | +₹8,192.90 | **+₹7,735.91** |
| **Brokerage Fees (₹)** | ₹2,169.08 | ₹971.33 | ₹3,140.40 | **₹3,063.04** |
| **Slippage Cost (₹)** | ₹5,422.70 | ₹2,428.31 | ₹7,851.01 | **₹7,657.59** |
| **Total Friction (₹)** | ₹7,591.77 | ₹3,399.64 | ₹10,991.41 | **₹10,720.63** |
| **Net P&L (₹)** | -₹1,825.28 | -₹973.23 | -₹2,798.51 | **-₹2,984.72** |
| **Turnover (₹)** | ₹10,845,388.69 | ₹4,856,628.36 | ₹15,702,017.05 | **₹15,315,180.24** |

### Causal Boundary Explanation:
The 2-trade discrepancy between independent partitions (35 trades) and continuous full replay (37 trades) occurs exclusively on **September 1, 2026**:
1. **Indicator Warm-up State**: In independent OOS replay, September 1st begins with cold indicators, requiring a 40-bar warm-up period that suppresses early signals. In continuous full replay, indicators remain warmed from August, triggering signals on the early morning bars of September 1st.
2. **Portfolio Exposure Continuity**: Continuous replay carries forward cash and portfolio exposure from August 31st into September 1st, affecting position sizing decisions.
3. **Methodological Authority**:
   - **Continuous Full Replay** is authoritative for **operational portfolio accounting, cumulative cash flow, maximum drawdown, and live trading realism**.
   - **Independent Partitions** are authoritative for **statistical cross-validation, hypothesis verification, and walk-forward overfit protection**.

---

## 4. Gross-Edge Robustness & Trade Distribution

### 4.1 Statistical Distribution of Trades (Full Replay, 37 Trades)
- **Mean Gross Trade:** +₹209.08
- **Median Gross Trade:** +₹105.20
- **Standard Deviation:** ₹777.84
- **Skewness:** -0.44 (light negative tail, indicating controlled stop losses)
- **Kurtosis:** -0.06 (near-normal distribution)
- **Winning Trades:** 27 (73.0%), Average Win = +₹560.83
- **Losing Trades:** 10 (27.0%), Average Loss = -₹740.66
- **Gross Profit Factor:** **2.04** ($\frac{₹15,142.50}{₹7,406.59}$)

### 4.2 Leave-N-Out Outlier Sensitivity Analysis
To confirm that gross profitability is not reliant on a few lucky outlier trades, we tested the impact of sequentially removing the top winning trades:

| Outlier Pruning | Remaining Trades | Win Rate | Gross P&L | Friction | Net P&L (14 bps) | Mean Gross |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline (All Trades)** | 37 | 73.0% | **+₹7,735.91** | ₹10,720.63 | -₹2,984.72 | +₹209.08 |
| **Excluding Top-1 Winner** | 36 | 72.2% | **+₹6,073.31** | ₹10,199.21 | -₹4,125.91 | +₹168.70 |
| **Excluding Top-2 Winners** | 35 | 71.4% | **+₹4,628.91** | ₹9,941.34 | -₹5,312.43 | +₹132.25 |
| **Excluding Top-3 Winners** | 34 | 70.6% | **+₹3,403.41** | ₹9,681.41 | -₹6,278.00 | +₹100.10 |
| **Excluding Top-5 Winners** | 32 | 68.8% | **+₹1,129.92** | ₹8,635.22 | -₹7,505.30 | +₹35.31 |

**Robustness Verdict:** Gross alpha is genuine and broadly distributed. Even after removing the top 3 winning trades, gross P&L remains solidly positive (+₹3,403.41) across 34 trades. The strategy has an authentic market edge.

### 4.3 Symbol Concentration Breakdown
| Symbol | Trades | Win Rate | Gross P&L | Friction | Net P&L | Turnover (₹) | Drag % |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 12 | 58.3% | +₹426.55 | ₹4,449.40 | **-₹4,022.86** | ₹6,360,153.20 | 134.8% |
| **HDFCBANK** | 3 | 100.0% | +₹1,107.46 | ₹525.76 | **+₹581.70** | ₹751,818.30 | - |
| **ICICIBANK** | 5 | 80.0% | +₹2,043.35 | ₹2,094.74 | **-₹51.39** | ₹2,994,627.27 | 1.7% |
| **INFY** | 4 | 75.0% | +₹2,367.54 | ₹1,566.28 | **+₹801.25** | ₹2,238,793.64 | - |
| **ITC** | 4 | 50.0% | +₹0.83 | ₹1.50 | **-₹0.67** | ₹2,138.88 | 0.0% |
| **LT** | 5 | 80.0% | +₹1,542.43 | ₹1,556.94 | **-₹14.51** | ₹2,228,508.96 | 0.5% |
| **SBIN** | 4 | 100.0% | +₹247.75 | ₹526.00 | **-₹278.25** | ₹751,301.76 | 9.3% |

**The AXISBANK Drag Phenomenon:**
- AXISBANK was the most active symbol (12 trades), generating ₹6.36M in turnover (41.5% of portfolio total).
- While its gross win rate was 58.3% (+₹426.55 gross edge), transaction costs consumed ₹4,449.40 (10.4x the gross profit).
- If AXISBANK were excluded, the remaining 6 equities generated **+₹7,309.36 gross** and **+₹1,038.14 net P&L** across 25 trades.
- **Scientific Rigor Safeguard:** We do **not** claim the strategy is profitable by dropping AXISBANK. Post-hoc symbol exclusion without an ex-ante economic rationale represents selection bias. AXISBANK must remain in the benchmark universe.

---

## 5. Execution-Cost Feasibility Audit

### 5.1 Real-World Regulatory & Market Friction Breakdown (NSE Cash)
In the Indian equity cash segment, transaction costs consist of non-negotiable statutory components and broker charges:
1. **Securities Transaction Tax (STT):** 0.025% (2.5 bps) on Sell side for intraday cash = **1.25 bps round-trip equivalent**.
2. **Exchange Transaction Charges (NSE):** 0.00297% per side = **0.60 bps round-trip**.
3. **SEBI Turnover Fee:** 0.0001% per side = **0.02 bps round-trip**.
4. **Stamp Duty:** 0.003% on Buy side = **0.15 bps round-trip**.
5. **GST (18% on Brokerage + Exchange charges):** ~**0.45 bps round-trip**.
6. **Regulatory Minimum Floor:** **~2.47 bps round-trip** (statutory charges that cannot be avoided by any retail or institutional participant).
7. **Broker Commission:**
   - Discount retail: ₹20 flat or 0.03% per order (~2.0 to 3.0 bps round-trip on average trade sizes).
   - Institutional prime broker: 0.5 to 1.0 bps round-trip.
8. **Bid-Ask Spread:** 2.0 to 4.0 bps on large-cap NIFTY 50 equities during normal market hours.
9. **Adverse Slippage / Market Impact:** 2.0 to 5.0 bps on executed notional.

### 5.2 Cost Scenarios Evaluated
| Scenario Name | Category | RT Friction (bps) | Gross P&L | Friction | Net P&L | Net Win Rate | Net Profit Factor | Feasibility Assessment |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Retail Market Baseline** | CONFIGURED_RETAIL | 14.00 | +₹7,735.91 | ₹10,720.63 | **-₹2,984.72** | 59.5% | 0.76 | **Actual Verified Baseline** |
| **Tiered Institutional** | INSTITUTIONAL_DMA | 10.00 | +₹7,735.91 | ₹7,657.59 | **+₹78.32** | 62.2% | 1.01 | **Achievable only with DMA tier** |
| **Break-Even Threshold** | MATHEMATICAL_BOUNDARY| 10.10 | +₹7,735.91 | ₹7,734.17 | **+₹1.74** | 62.2% | 1.00 | **Exact zero-net boundary** |
| **Hypothetical Passive Maker**| HYPOTHETICAL_PASSIVE | 6.00 | +₹7,735.91 | ₹4,594.55 | **+₹3,141.35** | 67.6% | 1.34 | **Unverifiable on 5-min OHLCV** |
| **Theoretical Zero Friction** | THEORETICAL_CEILING | 0.00 | +₹7,735.91 | ₹0.00 | **+₹7,735.91** | 73.0% | 2.04 | **Unrealistic upper bound** |

---

## 6. Passive Execution Feasibility & Data Gap Analysis

To evaluate whether a passive maker execution model (e.g. 6.0 bps RT) is feasible, we audited the existing data and execution infrastructure:

### 6.1 Data Resolution Gap
- **Current Parquet File (`data/paper/strategy_ready_20260803_20260915.parquet`):**
  - Columns present: `close`, `vwap_distance_pct`, `rvol_20`, `atr_14`, swing indicators.
  - Columns missing: `bid_price`, `ask_price`, `bid_size`, `ask_size`, `quote_timestamp`, `tick_trades`.
- **Finding:** The dataset contains **no bid-ask quote information, no order book depth (L2/L3), and no trade ticks**.

### 6.2 Structural Flaws in Assuming Passive Limit Order Fills
1. **Fill Probability Decay:** Strategy signals are momentum breakout confirmations (e.g. price crossing resistance on high volume). When a valid breakout occurs, market prices immediately move away from the consolidation level. A passive limit order placed at the bid has a low probability of filling during genuine breakouts.
2. **Adverse Selection (Winner's Curse):** Limit orders that fill during momentum setups predominantly do so when informed market sell orders sweep through the bid, signaling a failed breakout. Thus, passive execution systematically filters out winners and fills losers.
3. **Opportunity Cost:** If the strategy fails to participate in the top 3 breakout runners due to non-fills, gross P&L drops by ₹4,332.50, erasing any net benefit gained from lower slippage.

### 6.3 Required Data for Future Passive Execution Research
To scientifically qualify passive execution in future research, the laboratory must acquire:
1. **Tick-level Level 2/Level 3 market data** (full order queue and top 5/20 bids and asks).
2. **Queue-position modeling simulator** that estimates fill time based on historical cancel and trade velocity.
3. **Empirical adverse selection curve** measuring price movement conditional on limit fills.

---

## 7. Verification & Test Evidence

The dedicated regression test suite was created and verified in `tests/candidate_improvement/test_h09_execution_feasibility_research.py`.

### Test Commands and Results
```bash
.venv/bin/pytest tests/candidate_improvement/test_h09_execution_feasibility_research.py
```
**Output:**
```text
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collected 8 items

tests/candidate_improvement/test_h09_execution_feasibility_research.py ........ [100%]

============================== 8 passed in 0.36s ===============================
```

### Consolidated H06–H09 Regression Suite
```bash
.venv/bin/pytest \
  tests/candidate_improvement/test_h06_position_sizing_research.py \
  tests/candidate_improvement/test_h07_transaction_cost_research.py \
  tests/candidate_improvement/test_h08_selective_signal_research.py \
  tests/candidate_improvement/test_h09_execution_feasibility_research.py
```
**Output:**
```text
============================== 32 passed in 7.98s ==============================
```

---

## 8. Governance Determination & Recommendations

| Governance Checkpoint | Audit Requirement | Verified Result | Compliance |
| :--- | :--- | :--- | :---: |
| **Gross Alpha Authenticity** | Robust across Leave-N-Out outlier pruning | Preserves positive gross P&L across all tests | **PASS** |
| **Partition Reconciliation** | Mathematical reconciliation of boundary trades | Reconciled 35 partition vs 37 full replay trades | **PASS** |
| **Cost Feasibility** | Proven economic achievability of break-even friction | 10.10 bps break-even unachievable for retail cash | **FAIL** |
| **Passive Execution Evidence** | Empirical evidence for limit fill probability | Lacks L2/L3 order book data in 5-min bars | **BLOCKED** |
| **Baseline Preservation** | Production baseline policy preserved unchanged | `allow_resize=False` preserved in RiskConfig | **PASS** |
| **Operational Safety** | Zero broker orders submitted; live trading disabled | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | **PASS** |

### Formal Decision:
**`REJECT_FOR_PRODUCTION_CONTINUE_RESEARCH`**

1. **Production Baseline Remains Frozen:** The candidate resizing model (`allow_resize=True`) is not qualified for promotion to production because net expectancy is negative under actual retail execution conditions.
2. **No Promotion or Live Trading:** The production engine remains locked in observation-only mode (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).
3. **Recommended Research Paths:**
   - **Path A (Target Multiple Expansion):** Investigate extending the profit target from $1.5\text{R}$ to $2.5\text{R}$ or $3.0\text{R}$ on multi-timeframe confirmed setups to increase gross return per trade relative to the fixed 14 bps turnover friction.
   - **Path B (Institutional DMA Cost Tiering):** If operating with institutional prime brokerage ($<10$ bps RT all-in), the strategy achieves positive net expectancy (+₹78 to +₹3,141).
   - **Path C (Order Book Tick Simulation):** Acquire tick-level L2 market data before modeling passive execution.

