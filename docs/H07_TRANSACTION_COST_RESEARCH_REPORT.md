# STOCK_BOT H07 — Transaction-Cost-Aware Strategy Research Report

**Document Version:** 1.0  
**Audit Date:** 2026-10-23  
**Auditor / Role:** Senior Quantitative Researcher & Trading-Systems Engineer  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Current Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Dataset SHA-256:** `7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3` (`data/paper/strategy_ready_20260803_20260915.parquet`)  
**Live Broker Order Execution:** `LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  

---

## 1. Executive Summary & Core Mandate

The objective of milestone **H07** is to audit the H06 candidate replay results and determine whether the strategy's apparent gross edge survives correctly calculated transaction fees and slippage across separate In-Sample and untouched Out-of-Sample periods.

### Key Conclusions:
1. **Gross Alpha is Empirically Real and Consistent**:
   - In the zero-friction scenario, the strategy produces positive gross profits across both In-Sample (+₹5,808.26, 63.6% win rate, Profit Factor 2.21) and Out-of-Sample (+₹2,440.61, 86.7% win rate, Profit Factor 1.92), with +₹8,264.23 total gross P&L.
2. **Fee & Slippage Conventions Clarified & Proven**:
   - `fee_bps` (2.0 bps) and `slippage_bps` (5.0 bps) apply **per side / per fill** to the actual execution notional and reference price respectively.
   - Consequently, round-trip fee impact is **4.0 bps** and round-trip slippage impact is **10.0 bps**, establishing a total round-trip friction of **14.0 bps** of trade turnover.
3. **Frictional Drag Exceeds Downsized Edge Under Retail Base Case**:
   - In the standard base case (14.0 bps round-trip), total friction (₹10,991.42 across partitions / ₹10,720.63 full continuous) consumes **134.1%** of gross profit, driving net P&L negative:
     - In-Sample Net P&L: **-₹1,825.28** (Net Expectancy: -₹86.92/trade)
     - Out-of-Sample Net P&L: **-₹973.23** (Net Expectancy: -₹69.52/trade)
     - Full Continuous Net P&L: **-₹2,984.72** (Net Expectancy: -₹80.67/trade)
4. **Viability Threshold Identified**:
   - Under an institutional / maker cost structure (6.0 bps round-trip: 1.0 bps fee, 2.0 bps slippage per side), the candidate is solidly net profitable:
     - In-Sample Net P&L: **+₹2,526.88** (Profit Factor: 1.40)
     - Out-of-Sample Net P&L: **+₹973.91** (Profit Factor: 1.31)
     - Full Continuous Net P&L: **+₹3,169.00** (Profit Factor: 1.34)
   - The strategy's empirical break-even friction threshold is **5.05 bps round-trip** (~2.52 bps per side).
5. **Governance Recommendation**:
   - **`REJECT_FOR_PRODUCTION_CONTINUE_RESEARCH`**.
   - The frozen production baseline remains locked in production. The candidate cannot be promoted for live deployment under standard retail cost models without selective signal filtering (e.g. minimum stop distance thresholding to widen target moves relative to fixed turnover friction).

---

## 2. Environment & Safety Invariants

| Invariant Check | Required State | Verified State | Audit Evidence |
| :--- | :--- | :--- | :--- |
| **Git Working Tree** | Clean / No destructive operations | Preserved untouched | No branch change, no reset, no clean, no stash, no force-push |
| **Live Broker Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Verified `false` | `.env`, environment assert, `test_h07_live_broker_lock_integrity` passed |
| **Authority Mode** | `OBSERVATION_ONLY` | Verified `OBSERVATION_ONLY` | System read models verify observation-only mode |
| **Snapshot Publisher** | Undisturbed, publishing continuously | Active (PID host) | `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` age < 5.0s |
| **Host Loopback Bind** | Local interface only (127.0.0.1) | Verified loopback | `_validate_loopback_host` strictly enforces 127.0.0.1 |

---

## 3. Cost Accounting Specification & Mathematical Proofs

A critical instruction of H07 is to independently audit the source code in [`backtesting/costs.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/backtesting/costs.py), [`backtesting/fills.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/backtesting/fills.py), [`paper/runtime.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/runtime.py), and [`trading/paper/lifecycle.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/trading/paper/lifecycle.py) to determine whether fee and slippage rates apply per fill, per side, or round trip, and whether any double-counting occurs.

### 3.1 Fee Calculation Model
In `paper/runtime.py` (entry) and `backtesting/engine.py` (exit):
```python
# Entry Fee (paper/runtime.py line 243-244):
entry_notional = fill_price * quantity
entry_fees = entry_notional * fee_bps / 10_000.0

# Exit Fee (backtesting/engine.py line 594-601):
exit_fill = FillModel(FillConfig(slippage_bps=slippage_bps)).fill(price=price, quantity=qty, direction=exit_dir)
exit_fees = TransactionCostModel(CostConfig(brokerage_bps=fee_bps)).calculate(
    price=exit_fill.fill_price, quantity=qty
).total
```
- **Finding**: Brokerage fees apply **per fill (per side)** on the executed fill notional ($P_{\text{fill}} \times Q$).
- **Round-Trip Fee Impact**:
  $$\text{Total Fees} = \left(\text{Notional}_{\text{entry}} + \text{Notional}_{\text{exit}}\right) \times \frac{\text{fee\_bps}}{10,000}$$
  For `fee_bps = 2.0`, the fee paid across entry and exit is **4.0 bps** of one-way position notional (or exactly 2.0 bps of total two-sided turnover).

### 3.2 Directional Slippage Model
In `backtesting/fills.py` and `paper/runtime.py`:
- Directional rate: $r_{\text{slip}} = \frac{\text{slippage\_bps}}{10,000}$.
- **Entry Fill**:
  - `LONG`: $P_{\text{entry\_fill}} = P_{\text{req}} \times (1 + r_{\text{slip}})$ (adverse upward execution)
  - `SHORT`: $P_{\text{entry\_fill}} = P_{\text{req}} \times (1 - r_{\text{slip}})$ (adverse downward execution)
  - $\text{Entry Slippage Cost} = P_{\text{req}} \times Q \times r_{\text{slip}} = |P_{\text{entry\_fill}} - P_{\text{req}}| \times Q$
- **Exit Fill**:
  - `LONG` Position Exit (Order is `SHORT`): $P_{\text{exit\_fill}} = P_{\text{ref}} \times (1 - r_{\text{slip}})$ (adverse downward sale)
  - `SHORT` Position Exit (Order is `LONG`): $P_{\text{exit\_fill}} = P_{\text{ref}} \times (1 + r_{\text{slip}})$ (adverse upward buy)
  - $\text{Exit Slippage Cost} = P_{\text{ref}} \times Q \times r_{\text{slip}} = |P_{\text{exit\_fill}} - P_{\text{ref}}| \times Q$
- **Finding**: Slippage applies **per fill (per side)** to the reference price.
- **Round-Trip Slippage Impact**: For `slippage_bps = 5.0`, entry slippage is 5.0 bps and exit slippage is 5.0 bps, resulting in **10.0 bps** total slippage drag.

### 3.3 Zero Double-Counting Proof
In `trading/paper/lifecycle.py` (lines 190-210):
- Decision/reference market prices ($P_{\text{req\_entry}}$ and $P_{\text{ref\_exit}}$) are used to compute `gross_pnl`:
  $$\text{gross\_pnl} = (P_{\text{ref\_exit}} - P_{\text{req\_entry}}) \times Q \quad (\text{for LONG})$$
- Slippage cost and fees are explicitly added to `TradeOutcome`:
  $$\text{net\_pnl} = \text{gross\_pnl} - \text{fees} - \text{slippage\_cost}$$
- Substituting the definitions:
  $$\begin{aligned}
  \text{net\_pnl} &= (P_{\text{ref\_exit}} - P_{\text{req\_entry}}) \times Q - \text{fees} - \left(|P_{\text{entry\_fill}} - P_{\text{req\_entry}}| + |P_{\text{exit\_fill}} - P_{\text{ref\_exit}}|\right) \times Q \\
  &= (P_{\text{exit\_fill}} - P_{\text{entry\_fill}}) \times Q - \text{fees}
  \end{aligned}$$
- **Verification**: This proves that gross P&L represents the unpolluted price move, execution slippage is not hidden inside gross P&L, and slippage is not deducted twice.

---

## 4. Trade-by-Trade Reconciliation of H06 Results

### 4.1 Partition Overview (Verified Base Case: 2.0 bps fee, 5.0 bps slippage per side)

| Partition | Candle Count | Trades | Win Rate | Gross P&L (₹) | Fees (₹) | Slippage (₹) | Total Friction (₹) | Net P&L (₹) | Turnover (₹) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **In-Sample** (Aug 3–31) | 15,350 | 21 | 52.4% | +5,766.49 | 2,169.08 | 5,422.70 | 7,591.77 | **-1,825.28** | 10,845,389 |
| **Out-of-Sample** (Sep 1–15) | 7,500 | 14 | 64.3% | +2,426.41 | 971.33 | 2,428.31 | 3,399.64 | **-973.23** | 4,856,628 |
| **Sum of Partitions** | 22,850 | 35 | 57.1% | +8,192.90 | 3,140.41 | 7,851.01 | 10,991.42 | **-2,798.51** | 15,702,017 |
| **Continuous Full Replay** | 22,850 | 37 | 59.5% | +7,735.91 | 3,063.04 | 7,657.59 | 10,720.63 | **-2,984.72** | 15,315,180 |

### 4.2 Reconciliation of the Partition Discrepancy (35 vs 37 Trades)
Our independent trace revealed why the sum of independent partition trades (21 IS + 14 OOS = 35) differs by 2 trades from continuous Full replay (37 trades):
1. **Identical In-Sample Execution**: Every single one of the 21 In-Sample trades matches bit-for-bit in timestamp, symbol, quantity, fill prices, and P&L between `CANDIDATE_IS` and `CANDIDATE_FULL`.
2. **Boundary Capital & Cash State**:
   - In independent OOS, the simulation begins on 2026-09-01 with exactly ₹500,000.00 cash and 0 historical indicator state.
   - In continuous Full replay, the simulation enters 2026-09-01 with ₹498,174.72 cash (carrying forward the -₹1,825.28 August loss) and full multi-day indicator memory.
3. **Pacing on 2026-09-01**:
   - In continuous replay, `SBIN SHORT` enters at 07:40 UTC and takes a partial target exit at 07:55 UTC and full exit at 08:40 UTC.
   - In independent OOS, `SBIN SHORT` enters 5 minutes later at 07:45 UTC and exits at 08:15 UTC.
   - This slight shift in order timing alters the remaining exposure capacity for subsequent signals on September 1 and September 9, resulting in 16 trades during September in Full continuous replay vs 14 trades in cold-started OOS.
   - **Conclusion**: This is an expected artifact of path-dependent portfolio exposure tracking and cold-start partition boundary initialization, not data corruption or an accounting defect.

---

## 5. Transaction Cost Sensitivity Matrix

Simulations were executed across **5 distinct cost scenarios** using identical signals, risk constraints, and data partitions:

### Candidate Sensitivity Summary (Exposure-Constrained, `allow_resize=True`)

| Scenario ID | Fee (bps/side) | Slip (bps/side) | Total Round-Trip | In-Sample Net P&L (₹) | In-Sample Win Rate | Out-of-Sample Net P&L (₹) | Out-of-Sample Win Rate | Full Replay Net P&L (₹) | Full Replay Profit Factor | Full Replay Max DD (%) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ZERO_FRICTION`** | 0.0 | 0.0 | **0.0 bps** | **+5,808.26** | 63.6% | **+2,440.61** | 86.7% | **+8,264.23** | 2.10 | 0.54% |
| **`LOW_FRICTION`** | 1.0 | 2.0 | **6.0 bps** | **+2,526.88** | 63.6% | **+973.91** | 76.5% | **+3,169.00** | 1.34 | 0.62% |
| **`VERIFIED_BASE_CASE`** | 2.0 | 5.0 | **14.0 bps** | **-1,825.28** | 52.4% | **-973.23** | 64.3% | **-2,984.72** | 0.76 | 0.96% |
| **`MODERATE_FRICTION`** | 3.0 | 7.5 | **21.0 bps** | **-5,572.34** | 56.5% | **-2,673.92** | 57.1% | **-8,215.49** | 0.46 | 1.80% |
| **`HIGH_FRICTION`** | 5.0 | 10.0 | **30.0 bps** | **-10,386.86** | 44.0% | **-4,835.74** | 35.7% | **-15,128.14** | 0.21 | 3.05% |

### Frozen Baseline Sensitivity Summary (`allow_resize=False`)

| Scenario ID | Total Round-Trip | In-Sample Trades | In-Sample Net P&L (₹) | Out-of-Sample Trades | Out-of-Sample Net P&L (₹) | Full Replay Net P&L (₹) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`ZERO_FRICTION`** | 0.0 bps | 1 | -2,488.20 | 0 | 0.00 | -2,488.20 |
| **`LOW_FRICTION`** | 6.0 bps | 1 | -2,702.92 | 0 | 0.00 | -2,702.92 |
| **`VERIFIED_BASE_CASE`** | 14.0 bps | 1 | -2,989.22 | 0 | 0.00 | -2,989.22 |
| **`MODERATE_FRICTION`** | 21.0 bps | 1 | -3,239.73 | 0 | 0.00 | -3,239.73 |
| **`HIGH_FRICTION`** | 30.0 bps | 1 | -3,561.81 | 0 | 0.00 | -3,561.81 |

---

## 6. Microstructural Analysis: The Expectancy Bottleneck

### 6.1 The Mechanics of Frictional Drag on Downsized Quantities
Why does positive gross alpha (+₹7,735.91) turn into a net loss (-₹2,984.72) under 14.0 bps friction?
1. **Downsized Quantity Reduces Rupee Edge Proportionately**:
   - When a signal requests 500 shares ($₹1.25\text{M}$ notional) to satisfy a ₹2,500 risk budget with a tight 5-point stop, the exposure cap reduces the quantity to 150 shares ($₹375,000$ notional).
   - The trade's gross profit target of 8 points generates $150 \times 8 = ₹1,200$ gross gain.
2. **Friction is a Fixed Percentage of Total Turnover**:
   - Total round-trip turnover for the trade is $150 \times 2,500 \times 2 = ₹750,000$.
   - A 14.0 bps friction rate costs $750,000 \times 0.0014 = ₹1,050$.
   - The friction consumes $₹1,050 / ₹1,200 = 87.5\%$ of the gross gain!
   - On losing trades (where the stop is hit for a 5-point loss of $150 \times 5 = -₹750$), the $₹1,050$ friction expands the loss to $-₹1,800$ (a 140% loss inflation).
3. **Turnover Velocity**:
   - Across the 37 trades, turnover reached ₹15,315,180 (30.6x portfolio equity turnover in 30 trading days).
   - Average holding time was only 32.4 minutes.
   - High portfolio velocity with narrow price moves is highly sensitive to transaction friction.

### 6.2 Empirical Break-Even Friction Threshold
$$\text{Break-Even Round-Trip Friction} = \frac{\text{Total Gross Profit}}{\text{Total Turnover}} = \frac{₹7,735.91}{₹15,315,180} = 0.000505 = \mathbf{5.05\text{ bps}}$$
- If all-in round-trip execution costs are below 5.05 bps (i.e. below ~2.5 bps per side), the strategy produces positive net expectancy.
- At 6.0 bps (institutional maker tier), net P&L is +₹3,169.00.
- At 14.0 bps (retail broker tier), net P&L is -₹2,984.72.

---

## 7. Regression & Test Suite Verification

### 7.1 Focused H07 Test Suite
A dedicated test suite was implemented in [`tests/candidate_improvement/test_h07_transaction_cost_research.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/candidate_improvement/test_h07_transaction_cost_research.py):
```bash
.venv/bin/python -m pytest tests/candidate_improvement/test_h07_transaction_cost_research.py -v
============================== 8 passed in 4.83s ===============================
```
- `test_h07_entry_and_exit_fee_calculation`: **PASSED** (Per-fill fee on execution notional verified)
- `test_h07_directional_slippage_calculation`: **PASSED** (Adverse directional slippage verified)
- `test_h07_trade_level_reconciliation_identity`: **PASSED** (`net_pnl == gross_pnl - fees - slippage` verified to $10^{-9}$)
- `test_h07_per_side_vs_round_trip_friction_conventions`: **PASSED** (2 bps fee + 5 bps slip per side = 14 bps round-trip)
- `test_h07_rejected_orders_produce_zero_portfolio_drift`: **PASSED** (0 drift on blocked authorizations)
- `test_h07_deterministic_replay_and_fingerprint_invariance`: **PASSED** (Bit-for-bit replay idempotency)
- `test_h07_cost_sensitivity_monotonicity`: **PASSED** (Gross invariant, friction monotonic, net degrading)
- `test_h07_live_broker_lock_integrity`: **PASSED** (`STOCK_BOT_LIVE_BROKER_ENABLED=false` enforced)

### 7.2 Full Candidate Improvement & Paper Suites
```bash
.venv/bin/python -m pytest tests/candidate_improvement/ tests/research/ -q
97 passed in 8.85s
```

---

## 8. Release Decision & Governance Recommendation

### Formal Decision:
**`REJECT_FOR_PRODUCTION_CONTINUE_RESEARCH`**

### Rationale:
1. Under the authoritative production cost model (2.0 bps fee, 5.0 bps slippage per side = 14.0 bps round-trip), the strategy does not produce positive net expectancy (-₹2,984.72 full, -₹1,825.28 IS, -₹973.23 OOS).
2. The gross edge is legitimate and reproducible across both In-Sample and Out-of-Sample partitions (win rate 63.6%–86.7%), proving that the feature engineering and signal generation are sound.
3. Promoting this candidate to production without structural changes would result in continuous frictional capital erosion.

### Actionable Next Steps for Quantitative Research:
1. **Selective Signal Filtering**:
   - Filter signals with a minimum stop-distance threshold (e.g. stop distance $\ge 12\text{ points}$). Widen the profit target distance relative to the fixed 14 bps turnover friction so that gross wins outpace execution drag.
2. **Execution Optimization (Maker Orders / Passive Fills)**:
   - Investigate limit/passive order execution to capture maker fee rebates and reduce adverse slippage from 5.0 bps down to 1.0–2.0 bps, bringing round-trip friction below the 5.05 bps break-even threshold.
3. **Preserve Production Baseline**:
   - Maintain the frozen production baseline policy. Do not modify production contracts or authorize live trading.

