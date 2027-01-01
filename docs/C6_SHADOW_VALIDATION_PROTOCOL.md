# STOCK_BOT — CANDIDATE C6 & C9 PROSPECTIVE SHADOW VALIDATION PROTOCOL
## Dual-Stream Challenger Shadow Observation, Independent Ledgering & Execution Realism Standards

**Document ID:** `PROT-SHADOW-2026-C6-C9-V1`  
**Classification:** Quantitative Systems Operations & Forward Shadow Paper Trading Protocol  
**Author:** Principal Quantitative Researcher, CTO & Senior Algorithmic Trading Systems Engineer  
**Primary Active Challenger:** Candidate C6 (`EXP-C6-REGIME-ELIGIBILITY-V1`)  
**Experimental Challenger:** Candidate C9 (`EXP-C9-COMBINED-CHALLENGER-V1`)  
**Frozen Benchmark Control:** Candidate C5 (`STRAT-C5-COMPOSITE-CHAMPION-V3`)  
**Active Production Champion:** `v2.5-prod-champion` (100% Intact & Untouched)  
**Safety Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Physical Execution Lock strictly maintained)  
**Prospective Observation Start Date:** `2026-09-16 09:15:00 IST` (All sessions $\le$ 2026-09-15 are historical)  

---

## 1. PURPOSE & NON-NEGOTIABLE SAFETY CONSTRAINTS

### 1.1 Purpose
Following the Phase 4.5 Statistical Audit, Candidate C6 demonstrated practical trading suitability, an 85.8% increase in cumulative net returns (+7.60R vs +4.09R), a 65.3% reduction in peak drawdown (2.13R vs 6.14R), and resilience to top-3 outlier removal (+0.0578R w/o top 3 wins). However, because paired session testing against C5 yielded $p = 0.1067$, statistical superiority cannot be declared from historical data alone.

This protocol governs the **prospective shadow-paper observation** of Candidate C6 alongside Benchmark C5 (and Experimental Challenger C9) across forward NSE market sessions under live streaming market feeds.

### 1.2 Non-Negotiable Safety Constraints
1. **Physical Broker Execution Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` is enforced at the core system configuration level. Zero order instructions may be sent to any broker API (Upstox / Zerodha / Interactive Brokers).
2. **Production Champion Immutability:** `v2.5-prod-champion` remains active in production without any parameter, weight, or model changes.
3. **Candidate Specification Freezing:** Candidates C5, C6, and C9 are frozen with immutable SHA-256 fingerprints. No parameter tuning or threshold adjustments are permitted during prospective observation.
4. **Strict Prospective Accounting:**
   $$\text{Session Date} \le \text{2026-09-15} \implies \text{HISTORICAL BENCHMARK (Excluded from prospective milestones)}$$
   $$\text{Session Date} > \text{2026-09-15} \implies \text{PROSPECTIVE SHADOW SESSION (Eligible toward observation count)}$$
   Holidays, truncated sessions ($< 70$ bars), and sessions with data staleness $> 15$ mins are quarantined and do not count.

---

## 2. PARALLEL SHADOW ARCHITECTURE & INDEPENDENT LEDGERING

All three candidate models receive identical market data feeds in real-time, evaluate setups concurrently, and write to independent ledgers:

```mermaid
flowchart TD
    MarketFeed["Live Upstox Market Feed (5-minute OHLCV + Ticks)"] --> IngestionSentinel["Data Health & Timestamp Sentinel\n(Enforces completed candles, lag <= 15m)"]
    
    IngestionSentinel --> Stream1["Stream 1: Candidate C5 (Frozen Benchmark Control)\n- HDFCBANK & BHARTIARTL\n- 10:00-14:30 IST Window\n- 3-Stage MS + RVOL >= 1.0\n- Min 1.5 ATR SL + 2.0R TP + Bar 12 Exit"]
    IngestionSentinel --> Stream2["Stream 2: Candidate C6 (Primary Research Challenger)\n- Baseline C5 Rules\n- Point-in-Time NIFTY Regime != BEAR_TREND\n- Rejection Reason: REJECTED_PIT_BEAR_TREND"]
    IngestionSentinel --> Stream3["Stream 3: Candidate C9 (Experimental Challenger)\n- Baseline C5 Rules\n- PIT Regime != BEAR_TREND\n- Obstacle Clearance >= 2.0R\n- Entry before 13:00 IST"]
    
    Stream1 --> Ledger1["data/shadow/c5_shadow_ledger.json"]
    Stream2 --> Ledger2["data/shadow/c6_shadow_ledger.json"]
    Stream3 --> Ledger3["data/shadow/c9_shadow_ledger.json"]
    
    Stream1 --> Registry["data/shadow/shadow_observation_registry.json\n(Tracks prospective session & trade milestones)"]
    Stream2 --> Registry
    Stream3 --> Registry
```

### 2.1 State Isolation Guarantees:
- **No Shared State:** Each candidate maintains its own order list, trade counter, and rejection history.
- **Counterfactual Telemetry:** When Candidate C6 rejects a trade that Candidate C5 executes, Candidate C6 logs the exact decision ID, rejection reason (`REJECTED_PIT_BEAR_TREND`), and the counterfactual simulated outcome in its rejection ledger.
- **Auditability:** Every signal record includes the point-in-time NIFTY return, range, MA spread, and classifier reason codes.

---

## 3. REALISTIC PAPER EXECUTION & COST ACCOUNTING MODEL

To eliminate paper-trading optimism and ensure parity with real broker fills:
- **Signal Timestamp:** Evaluated strictly at 5-minute candle close.
- **Fill Timing:** Order simulated at the open of the subsequent 5-minute candle with a 250ms simulated queue latency.
- **Transaction Friction:**
  - Brokerage & Statutory Taxes: 3.0 bps (0.03%) on turnover.
  - Exchange Execution Slippage: 5.0 bps (0.05%) on turnover.
  - Total Round-Trip Friction: **8.0 bps (0.08%)** on trade value.
- **Risk Budgeting:** ₹10,000 nominal risk per trade ($R$).

---

## 4. MILESTONE ACCOUNTING & OBSERVATION GATES

| Candidate | Milestone Objective | Target Milestone Metric | Rationale |
| :--- | :--- | :---: | :--- |
| **Candidate C6** | Formal Paired Statistical Review | **$\ge 30$ Prospective Sessions** | Accumulate prospective paired divergence sessions to test $H_0: \mu_{\Delta} \le 0$ with adequate statistical power. |
| **Candidate C9** | Sample Sufficiency Milestone | **$\ge 50$ Prospective Trades** | Expand sample size from $N=13$ to $N \ge 50$ to overcome low statistical power and evaluate persistence. |
| **Candidate C5** | Benchmark Control Soak | **Concurrent 30 Sessions** | Serves as the immutable control baseline for all paired differential calculations. |

---

## 5. DAILY AND WEEKLY REPORTING CADENCE

### 5.1 Daily Session Review (16:00 IST post-market close)
1. Verify candle completeness for `HDFCBANK`, `BHARTIARTL`, and `NIFTY 50`.
2. Process prospective shadow orders and counterfactual rejections.
3. Compute daily P&L, cumulative R, drawdown, and win rate.
4. Output markdown report to [docs/C6_SHADOW_DAILY_REPORTS/](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/C6_SHADOW_DAILY_REPORTS/).

### 5.2 Weekly Consolidation Review (Every 5 completed prospective sessions)
1. Consolidate rolling 5-session P&L and paired differential ($\Delta_s = R_{s,C6} - R_{s,C5}$).
2. Update rolling block bootstrap and probability of non-positive expectancy.
3. Audit rejected trades to ensure causal filtering effectiveness is maintained.
4. Output markdown report to [docs/C6_SHADOW_WEEKLY_REPORTS/](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/C6_SHADOW_WEEKLY_REPORTS/).

---
*Protocol Approved for Execution by Principal Quantitative Researcher & CTO, STOCK_BOT.*
