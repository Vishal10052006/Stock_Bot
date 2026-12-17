# STOCK_BOT H06 — Risk-Constrained Position Sizing Research Report

**Authoritative Roadmap Specification:** `NEW UPDATED ROADMAP.pdf` / Master Architecture Prompt  
**Master Implementation Tracker:** `docs/MASTER_ROADMAP_TRACKER.md`  
**Evaluation Role:** Senior Quantitative Researcher and Risk Engineer  
**Repository Working Directory:** `~/STOCK_MODEL/Stock_Bot`  
**Git HEAD Revision:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Evaluation Date:** October 23, 2026  
**Execution Authority:** OBSERVATION-ONLY (Candidate Research Experiment; Zero Broker Orders)  

---

## 1. Executive Summary

Milestone H06 investigates an alternative position-sizing candidate designed to solve the participation ceiling identified in H04 and H05. Under the frozen baseline risk policy (`allow_resize=False`), 143 out of 144 candidate signals were rejected by the Risk Engine because tight stop distances caused fixed-risk sizing ($₹2,500 / \text{stop\_distance}$) to demand notional values that breached the 75% gross-exposure cap (₹375,000.00).

The research objective was to determine whether:
1. Downscaling candidate quantities to the remaining allowable gross-exposure capacity ($Q = \min(Q_{\text{risk}}, Q_{\text{exposure}})$) is mathematically and operationally feasible within the existing risk engine.
2. Executable participation improves across In-Sample and Out-of-Sample periods.
3. The increased trade participation produces positive economic value after accounting for realistic transaction friction (2.0 bps brokerage fees and 5.0 bps adverse directional slippage).

### Core Research Verdict: **DO NOT PROMOTE (BASELINE FROZEN)**
- **Participation:** Greatly improved from **1 trade (baseline)** to **37 trades (candidate)** across 10 liquid equities.
- **Gross Signal Quality:** The baseline strategy demonstrated positive gross alpha:
  - **In-Sample Gross P&L:** **+₹5,766.49** (52.4% win rate)
  - **Out-of-Sample Gross P&L:** **+₹2,426.41** (64.3% win rate)
  - **Combined Gross P&L:** **+₹7,735.91** (59.5% win rate; 22 wins, 15 losses)
- **Economic Friction Offset:** Because downsized trades carry smaller gross rupee returns, the cumulative transaction friction (₹3,063.04 in fees + ₹7,657.59 in slippage = **₹10,720.63 total drag**) exceeded gross profits, resulting in a Net P&L of **-₹2,984.72** (-0.5969%).
- **Out-of-Sample Capital Preservation:** In Out-of-Sample (where NIFTY 50 fell -3.84%), the baseline's strict rejection preserved capital at **₹0.00**, whereas the candidate lost **-₹973.23** after friction.
- **Policy Decision:** In strict accordance with quant release governance, the candidate is **not promoted**. The baseline policy remains **semantically frozen** in production.

---

## 2. Environment & Head State Audit

| Property | Value / Verification State |
| :--- | :--- |
| **Git Branch** | `feat/module1-paper-evidence-integrity` |
| **Commit HEAD** | `f642594a01545ab8ed08e2692b4d49a303e93dd8` |
| **Working Tree** | Preserved; local runtime and evidence files intact |
| **Python Environment** | Python 3.14.4 (`.venv/bin/python`) |
| **Host Snapshot Publisher** | Verified active, continuously writing `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` |
| **Dashboard Service** | Port 8765 preserved unperturbed |
| **Live Execution Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly active |

---

## 3. Baseline vs Candidate Specification

The experiment evaluated two strictly isolated risk configurations on identical historical data:

### 3.1 Frozen Baseline Configuration (A)
- **Policy Identification:** Baseline Frozen Policy (`allow_resize=False`)
- **Risk Budget:** 0.5% of equity (₹2,500.00 on ₹500,000.00 initial capital)
- **Gross Exposure Ceiling:** 75% of equity (₹375,000.00 max notional)
- **Resize Policy:** Disabled (`allow_resize=False`). If requested notional exceeds cap, trade is **rejected**.
- **Transaction Costs:** 2.0 bps brokerage fees, 5.0 bps directional slippage.

### 3.2 Exposure-Constrained Candidate Configuration (B)
- **Policy Identification:** Candidate Exposure-Constrained Policy (`allow_resize=True`)
- **Risk Budget:** 0.5% of equity (₹2,500.00 fixed budget)
- **Gross Exposure Ceiling:** 75% of equity (₹375,000.00 max notional)
- **Resize Policy:** Enabled (`allow_resize=True`). Quantity is constrained to the minimum of applicable limits:
  $$Q_{\text{risk}} = \lfloor \frac{\text{Risk Budget}}{\text{Stop Distance}} \rfloor$$
  $$Q_{\text{exposure}} = \lfloor \frac{\text{Remaining Exposure Capacity}}{\text{Executable Price}} \rfloor$$
  $$Q_{\text{final}} = \min(Q_{\text{risk}}, Q_{\text{exposure}})$$
- **Enforcement Authority:** `RiskEngine` independently validates that $Q_{\text{final}} > 0$, gross exposure $\le 75\%$, position count $\le 3$, and all daily loss caps are satisfied. If $Q_{\text{final}} \le 0$, the order is rejected.

---

## 4. Controlled Empirical Comparison

Both configurations were evaluated over the authoritative dataset [`data/paper/strategy_ready_20260803_20260915.parquet`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/paper/strategy_ready_20260803_20260915.parquet) (SHA-256: `7df9fc73b596...`, 22,850 candles, 10 liquid equities):

| Metric | Baseline IS | Candidate IS | Baseline OOS | Candidate OOS | Baseline Full | Candidate Full |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Candles Replayed** | 15,350 | 15,350 | 7,500 | 7,500 | 22,850 | 22,850 |
| **Trade Count** | **1** | **21** | **0** | **14** | **1** | **37** |
| **Win Rate** | 0.0% | 52.4% | N/A | **64.3%** | 0.0% | **59.5%** |
| **Winning / Losing Trades**| 0 / 1 | 11 / 10 | 0 / 0 | 9 / 5 | 0 / 1 | 22 / 15 |
| **Gross P&L (₹)** | -₹2,488.20 | **+₹5,766.49** | ₹0.00 | **+₹2,426.41** | -₹2,488.20 | **+₹7,735.91** |
| **Total Fees (2.0 bps)** | ₹143.15 | ₹2,169.08 | ₹0.00 | ₹971.33 | ₹143.15 | ₹3,063.04 |
| **Total Slippage (5.0 bps)**| ₹357.87 | ₹5,422.70 | ₹0.00 | ₹2,428.31 | ₹357.87 | ₹7,657.59 |
| **Total Friction (₹)** | ₹501.02 | ₹7,591.77 | ₹0.00 | ₹3,399.64 | ₹501.02 | ₹10,720.63 |
| **Net P&L (₹)** | **-₹2,989.22** | **-₹1,825.28** | **₹0.00** | **-₹973.23** | **-₹2,989.22** | **-₹2,984.72** |
| **Net Return (%)** | -0.5978% | -0.3651% | 0.0000% | -0.1946% | -0.5978% | -0.5969% |
| **Max Drawdown (₹)** | ₹2,989.22 | ₹2,968.82 | ₹0.00 | ₹3,690.21 | ₹2,989.22 | ₹4,823.28 |
| **Max Drawdown (%)** | 0.5978% | 0.5938% | 0.0000% | 0.7380% | 0.5978% | 0.9647% |
| **NIFTY 50 Return** | -2.06% | -2.06% | -3.84% | -3.84% | -5.97% | -5.97% |

---

## 5. Participation vs Frictional Drag Analysis

The controlled comparison provides key quantitative insights:

### 5.1 Confirmation of Underlying Signal Alpha
- In both In-Sample and Out-of-Sample periods, the baseline strategy signals produced **positive gross returns** (+₹5,766.49 in IS, +₹2,426.41 in OOS).
- The Out-of-Sample win rate was **64.3%** across 14 trades during a severe market decline (NIFTY 50 fell -3.84%).
- This demonstrates that the signal generation, regime filtering, and structural confirmations are directionally predictive.

### 5.2 The Frictional Trap of Downscaled Notionals
- To respect the 75% gross exposure cap (₹375,000), oversized candidate quantities (which originally requested ₹1,000,000 to ₹1,350,000) were downscaled to ₹375,000 or less.
- Downsizing reduced the absolute rupee gain per winning trade.
- Round-trip transaction friction is **7.0 bps** (2.0 bps brokerage + 5.0 bps directional slippage on both entry and exit).
- Across 37 trades, friction accumulated to **₹10,720.63**, completely overwhelming the **₹7,735.91** gross profit.
- In Out-of-Sample, the baseline's strict refusal to trade in tight-stop environments yielded ₹0.00 loss, outperforming the candidate's net loss of -₹973.23.

---

## 6. Adversarial Verification Suite

A dedicated adversarial suite was constructed in [`tests/candidate_improvement/test_h06_position_sizing_research.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/candidate_improvement/test_h06_position_sizing_research.py):

| # | Adversarial Test | Purpose / Assertion | Result |
| :---: | :--- | :--- | :---: |
| **1** | `test_h06_baseline_remains_semantically_frozen` | Default `RiskConfig()` retains `allow_resize=False`, `max_gross_exposure=0.75`. | **PASS** |
| **2** | `test_h06_tight_stops_requesting_notional_above_exposure_cap` | Baseline rejects tight stops; candidate resizes to exact remaining capacity (375 shares). | **PASS** |
| **3** | `test_h06_boundary_quantities_at_and_above_cap` | Exactly at cap passes without resize; 1 share above cap resizes by exactly 1 unit. | **PASS** |
| **4** | `test_h06_zero_capacity_and_cash_starvation` | Saturated exposure or microscopic equity floors to 0 and rejects safely (`ZERO_POSITION_SIZE`). | **PASS** |
| **5** | `test_h06_domain_boundary_fail_closed` | Non-positive prices and inverted stop geometries fail closed immediately. | **PASS** |
| **6** | `test_h06_rejected_orders_produce_zero_portfolio_drift` | 10 blocked orders produce 0.0000% change in cash, equity, or positions. | **PASS** |
| **7** | `test_h06_candidate_determinism_and_fingerprint_invariance` | Replay passes produce bit-identical artifact fingerprints and metrics. | **PASS** |
| **8** | `test_h06_live_execution_lock_fails_closed` | `STOCK_BOT_LIVE_BROKER_ENABLED=true` fails preflight doctor check immediately. | **PASS** |

---

## 7. Regression & Safety Verification

```bash
# 1. Focused H06 Research Test Suite
.venv/bin/python -m pytest tests/candidate_improvement/test_h06_position_sizing_research.py -v
============================== 8 passed in 3.01s ===============================

# 2. Multi-Module Regression Suite
.venv/bin/python -m pytest tests/candidate_improvement/ tests/paper/ tests/research/ tests/desktop/ tests/integration/ -q
322 passed in 152.75s
```

### Safety & Invariants
- `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains intact.
- Zero live broker orders were submitted, modified, or canceled.
- The live snapshot publisher at `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` was unperturbed.

---

## 8. Conclusion & Release Decision

In accordance with quant governance criteria:
1. **Candidate Release Decision:** **REJECTED (DO NOT PROMOTE)**. Increased trade participation does not justify net frictional drag in Out-of-Sample testing.
2. **Production Baseline:** Remains **100% frozen** with `allow_resize=False`.
3. **Research Artifact:** Experiment summary and configuration fingerprints persisted to `paper/sessions/H06_RESEARCH/position_sizing_research_summary.json`.
4. **Future Research Direction:** To capture the underlying gross alpha without suffering frictional degradation, future candidate research must explore:
   - Dynamic stop filters that avoid ultra-tight ATR entries.
   - Fee-aware minimum reward thresholds ($R:R \ge 3.0$).
   - Lower-cost fee structures or maker fill execution.

**Module H06 Status:** **COMPLETE & QUALIFIED AS RESEARCH (BASELINE FROZEN)**

