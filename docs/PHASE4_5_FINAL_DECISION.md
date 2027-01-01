# STOCK_BOT — Phase 4.5: Final Strategy Decision Gate Memorandum

**Document ID:** `MEMO-PHASE4-5-GATE-001`  
**Date:** 2026-11-15  
**From:** Principal Quantitative ML Engineer, Statistical Auditor, Portfolio Risk Architect  
**To:** Investment Committee, Model Risk Governance, Quantitative Architecture Group  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Audit Target:** Frozen RSI(14) < 35 Mean-Reversion Swing Strategy (Phase 4 / Phase 4.3)  
**Research Data:** Phase 4.4.1 Certified Research Partition (`phase4_4_1_eligible_bars.parquet`)  

---

## 1. Formal Decision Gate Determination

Pursuant to Section 11 of the Phase 4.5 Mandate, the system returns exactly one formal primary verdict:

```
========================================================================================
                               PRIMARY AUDIT VERDICT:
                       EDGE DISAPPEARS ON EXPANDED UNIVERSE
========================================================================================
```

### Official Decision Status: **`REJECTED FOR PRODUCTION AND ALLOCATION`**

The frozen RSI(14) < 35 mean-reversion swing strategy is **formally rejected**. It possesses no repeatable, statistically defensible, or economically viable net edge on the certified expanded equity universe.

---

## 2. Definitive Quantitative Evidence Supporting Rejection

The verdict is established by six independent quantitative pillars:

```mermaid
flowchart TD
    A["Primary Verdict: EDGE DISAPPEARS ON EXPANDED UNIVERSE"] --> B["1. Negative Portfolio Net Alpha<br/>(-10.93 bps net, PF 0.93 across 1,503 trades)"]
    A --> C["2. Failure on New Certified Equities<br/>(AXIS & SBIN: -35.85 bps net, PF 0.82 across 860 trades)"]
    A --> D["3. Discrete Lockout Neutrality<br/>(+1.84 bps net, p=0.5100 vs random entry)"]
    A --> E["4. Walk-Forward Breakdown<br/>(3 of 6 folds fail; 2026 Reserve loses -84.73 bps)"]
    A --> F["5. Underperforms Benchmarks<br/>(Ranks 11.3th pct of random entry; worse than Buy-and-Hold)"]
    A --> G["6. Statistical Insignificance<br/>(Newey-West HAC p=0.6343; Bootstrap spans -51 to +31 bps)"]
```

### 2.1 Evidence Pillar 1: Collapse of Net Expectancy
On the certified 7-stock expanded universe (10,254 bars, 2016–2026), the strategy generates 1,503 overlapping trades:
- **Gross Expectancy:** +24.07 bps (down from +57.40 bps on the pilot).
- **Net Expectancy @ 35bps Delivery Friction:** **-10.93 bps (NEGATIVE)**.
- **Net Profit Factor:** **0.93 (< 1.0)**.
- **Net Win Rate:** **48.0% (< 50%)**.

### 2.2 Evidence Pillar 2: Severe Failure on New Certified Stocks
The two newly added certified securities (`AXISBANK` and `SBIN`) generated 860 trades:
- **Combined Net Expectancy:** **-35.85 bps**.
- **Combined Net Profit Factor:** **0.82**.
- `SBIN` alone produced 459 trades losing **-49.09 bps** net per trade (PF 0.74, net loss of -22,534 bps), conclusively proving that mean-reversion fails in debt-laden, cyclical sectors.

### 2.3 Evidence Pillar 3: Discrete Single-Position Policy Eliminates Alpha
When multi-day cluster trades are eliminated via discrete 5-day lockouts:
- **Discrete Trades:** 454 trades.
- **Net Expectancy @ 35bps:** **+1.84 bps**.
- **Net Profit Factor:** **1.01**.
- **Permutation Significance:** Sits at the **49.0th percentile** of random entries ($p = 0.5100$). A strategy that matches a random coin toss has zero economic value.

### 2.4 Evidence Pillar 4: Walk-Forward Breakdown & Reserve Holdout Loss
In chronological expanding-window walk-forward testing:
- **3 of 6 out-of-sample folds were unprofitable** (Fold 1: -7.38 bps, Fold 4: -219.05 bps, Fold 6: -11.58 bps).
- **Untouched 2026 Reserve Period:** Lost **-84.73 bps** net across 90 trades with a profit factor of **0.50**.

### 2.5 Evidence Pillar 5: Benchmark Underperformance
- **Passive Buy-and-Hold:** +0.98 bps net.
- **Random Entry Baseline (1,000 Sims):** +0.77 bps net.
- **RSI Mean-Reversion:** **-10.93 bps net**.
- The strategy ranks in the **11.3th percentile** of random entries ($p = 0.8870$). Unguided random buying outperforms the strategy.

### 2.6 Evidence Pillar 6: Rigorous Statistical Insignificance
- **Newey-West HAC ($L=5$):** $SE = 22.97\text{ bps}$, $t = -0.48$, $p = 0.6343$.
- **Moving-Block Bootstrap 95% CI:** `[-51.32 bps, +31.14 bps]`.
- **Probability Net Alpha > 0:** Only **30.7%**.

---

## 3. Root Causes of Strategy Failure

The independent audit identified four root causes explaining why the pilot showed apparent promise while the expanded universe failed:
1. **Pilot Sample Bias:** The original 5-stock pilot was heavily dominated by IT services (`INFY`, +97.98 bps net), which thrived in a secular software export boom during 2016–2019. This masked underlying structural weaknesses in domestic cyclical equities.
2. **Falling Knife Trap:** In 91.4% of instances, RSI broke below 35 while price was already in an established downtrend ($P \le \text{SMA}_{50}$). Buying into downtrends without a trend-filter or regime conditioning exposed the strategy to relentless downward momentum.
3. **Delivery Transaction Cost Friction:** In the Indian cash equity market, round-trip delivery costs (statutory STT of 10 bps on buy and sell, exchange fees, GST, stamp duty, and execution slippage) total at least 28 to 35 bps. A gross edge of +24 bps is mechanically insufficient to overcome this structural hurdle.
4. **Corporate-Action Quarantine Distortion:** Corporate action quarantines post-2019 excluded 80% of stocks, leaving only banking shares active during the 2020 COVID shock, where unconstrained dip-buying suffered historic drawdown.

---

## 4. Governance Sign-Off & Status of System State

- **`STOCK_BOT_LIVE_BROKER_ENABLED`**: Remains strictly **`false`**.
- **Execution Authority**: Remains strictly **`OBSERVATION_ONLY`**.
- **Live Trading Dispatches**: **0 orders**.
- **Model Promotion**: **Zero models promoted to production**.
- **Certified 5-Stock Pilot Dataset**: Retained bit-for-bit in `data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet` (433,735 bytes, SHA-256 verified).
- **Master Audit Results**: Persisted to `docs/PHASE4_5_VALIDATION_RESULTS.json`.
- **Automated Regression Suite**: 180 passed in 1.89s across `tests/ml/`, `tests/risk/`, and `tests/data/`.

---

## 5. Strategic Directives for Phase 5

1. **Retire Standalone RSI Strategies:** Cease further investigation of single-indicator mean-reversion triggers on daily cash equities.
2. **Regime-Conditioned Swing Research:** In future research, all swing signals must incorporate macro/trend regime conditioning (e.g. $P > \text{SMA}_{50}$ or $P > \text{SMA}_{200}$), volume exhaustion confirmation, and dynamic ATR-based trailing stops.
3. **Corporate Action Resolution Sprint:** Ingest official circular PDFs for the 173 pending cash dividends and 6 unresolved complex corporate actions (Reliance, Bharti Airtel, ITC, LT) to un-quarantine the remaining 50+ NIFTY constituents and eliminate sector concentration bias.
