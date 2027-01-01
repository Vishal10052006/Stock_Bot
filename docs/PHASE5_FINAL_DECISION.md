# STOCK_BOT — Phase 5: Final Strategy Decision Gate Memorandum

**Document ID:** `MEMO-PHASE5-GATE-001`  
**Date:** 2026-11-15  
**From:** Principal Quantitative ML Engineer, Statistical Auditor, Portfolio Risk Architect  
**To:** Investment Committee, Model Risk Governance, Quantitative Trading Architecture Group  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Audit Target:** Phase 5 Market Signal Discovery & Predictive Edge Suite across 5 Signal Families & 4 Horizons  
**Evaluation Dataset:** Phase 4.4.1 Certified Research Partition (`phase4_4_1_eligible_bars.parquet`)  

---

## 1. Formal Decision Gate Determination

Pursuant to Section 11 of the Phase 5 Mandate, the system returns exactly one formal primary verdict:

```
========================================================================================
                               PRIMARY AUDIT VERDICT:
              PREDICTIVE INFORMATION EXISTS BUT IS NOT ECONOMICALLY VIABLE
========================================================================================
```

### Official System Action: **`REJECTED FOR STANDALONE PRODUCTION SWING ALLOCATION`**

No model or signal family from Phase 5 is approved for live trading or capital deployment.

---

## 2. Quantitative Justification of the Verdict

```mermaid
flowchart TD
    A["Primary Verdict: PREDICTIVE INFORMATION EXISTS BUT IS NOT ECONOMICALLY VIABLE"] --> B["1. Statistical Information Confirmed<br/>(14 features survive Benjamini-Hochberg FDR at q=0.05, p < 0.001)"]
    A --> C["2. Delivery Friction Barrier<br/>(35 bps round-trip statutory costs destroy h=1d, 2d, 3d swings)"]
    A --> D["3. Walk-Forward Regime Instability<br/>(Fails during macro shocks: -116 to -144 bps net in 2020-21)"]
    A --> E["4. Development Reserve Failure<br/>(2026 holdout loses -102.63 bps net with PF 0.44)"]
```

### 2.1 Why "Predictive Information Exists":
The empirical evidence decisively refutes the hypothesis that Indian equity markets are an unpredictable random walk at daily scales:
1. **Spearman Rank Correlations:** 14 of 24 pre-registered technical indicators achieve Information Coefficients between $|IC| = 0.025$ and $|IC| = 0.056$ ($p < 0.001$).
2. **Multiple-Testing Control:** In the formal Benjamini-Hochberg False Discovery Rate procedure ($q = 0.05$), moving-average distance (`price_to_sma50`), moving-average ratio (`sma20_sma50_ratio`), multi-period momentum (`ret_10d`, `ret_20d`), and cross-sectional relative strength (`stock_rel_strength_20d`) easily survive the critical bound ($p < 10^{-4}$).
3. **Serial Dependence Invariance:** Even after Newey-West HAC adjustments with lag truncation $L = 5$, test statistics for moving-average distance and cross-sectional strength remain above $t_{\text{HAC}} = 3.3$ ($p_{\text{HAC}} < 0.001$).
4. **Directional Classifiers:** Logistic regression and gradient-boosted trees achieve out-of-sample ROC AUC scores between 0.510 and 0.522 with Brier score losses of ~0.248.

### 2.2 Why "Not Economically Viable":
Despite genuine statistical predictability, the signals fail to generate net trading profit after delivery transaction costs:
1. **The 35 bps Delivery Friction Hurdle:** Under Indian tax law and exchange regulations, cash delivery equity trades incur 20 bps in round-trip Securities Transaction Tax (STT), plus exchange fees, stamp duty, GST, DP fees, and 10 bps execution slippage, totaling **35.0 bps** per trade.
2. **Short-Horizon Impossibility ($h \le 3$ Days):** At 1, 2, and 3 trading days, gross return spreads are only +5 to +20 bps. After 35 bps friction, net expectancy is deeply negative across all models:
   - $h = 1\text{d}$: Net expectancy is **-25.47 bps** (LR) and **-35.06 bps** (HGB).
   - $h = 2\text{d}$: Net expectancy is **-23.12 bps** (LR) and **-28.03 bps** (HGB).
   - $h = 3\text{d}$: Net expectancy is **-10.27 bps** (LR) and **-31.18 bps** (HGB).
3. **Temporal Breakdown at $h = 5$ Days:** While 5-day regression models achieve positive gross spreads in trending bull markets, walk-forward evaluation across the 2017–2026 continuum reveals extreme temporal fragility:
   - During the 2020 COVID shock, models collapsed, losing **-116.18 bps** (Trend) and **-144.24 bps** (Mean Reversion).
   - During the 2026 development holdout, the multi-feature model lost **-102.63 bps net** with a disastrous profit factor of **0.44**.
4. **No Family Generalizes Independently:** None of the 5 signal families achieved consistent profitability across all 6 walk-forward folds.

---

## 3. Governance Sign-Off & System State

- **`STOCK_BOT_LIVE_BROKER_ENABLED`**: Remains strictly **`false`**.
- **Execution Authority**: Remains strictly **`OBSERVATION_ONLY`**.
- **Broker Dispatches**: **0 orders**.
- **Model Promotion**: **Zero models promoted to live or shadow production**.
- **Reference Datasets**: `data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet` and `data/certified/phase4_4_1_eligible_bars.parquet` preserved bit-for-bit.
- **Master Audit Results**: Persisted to `docs/PHASE5_EXPERIMENT_RESULTS.json`.
- **Automated Regression Suite**: **187 passed in 1.70s** across all test suites.

---

## 4. Strategic Directives for Phase 6 Research

1. **Abandon Daily Cash Delivery Swing Strategies ($h \le 3$ Days):** Cease researching short-horizon swing strategies under delivery product types. Friction mathematically guarantees negative net expectancy.
2. **Evaluate Intraday (MIS) Product Mechanics:** Test whether the discovered short-horizon predictive signals (e.g. cross-sectional relative strength and mean-reversion pullbacks) are economically viable under intraday product types where STT is negligible (2.5 bps) and round-trip friction is $\approx 5\text{ to }8\text{ bps}$.
3. **Extend Holding Horizons for Delivery to $\ge 10-20$ Days:** For cash delivery strategies, evaluate holding horizons of 10, 15, and 20 trading days where expected gross trends ($\ge 150-250\text{ bps}$) substantially exceed statutory delivery friction.
4. **Mandatory Regime & Breadth Gating:** Implement market-level filters ($Close > \text{SMA}_{50}$ on benchmark indices) to disable long swing exposure during macro transitions.
5. **Data Acquisition Sprint:** Ingest primary circular PDFs for the 173 pending cash dividends and resolve the 6 complex corporate actions to un-quarantine the broader 50-stock NIFTY universe.
