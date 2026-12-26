# STOCK_BOT — Phase 4.3: Discrepancy & Anomaly Register

**Document ID:** `DOC-PHASE4-3-DISCREPANCY-REG-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Quantitative Researcher, Independent Model Auditor, Financial ML Engineer  
**Audit Target:** Phase 4 Swing Signal Viability Research (`DOC-PHASE4-SWING-RESEARCH-001`)  
**Status:** Authoritative Reconciliation Ledger  

---

## 1. Executive Summary

This register documents the verified discrepancies, algorithmic ambiguities, and mathematical root causes discovered during the independent reproducibility audit of Phase 4 swing research.

All discrepancies have been resolved through independent empirical recalculation from underlying certified daily data (`derived_adjusted_daily_pilot_v2.parquet`).

---

## 2. Comprehensive Discrepancy Register

### Discrepancy 1: Walk-Forward OOS Trade Count Mismatch (643 vs 1,671)

- **Reported Phenomenon:**  
  Section 5 of the Phase 4 report listed `Mean_Reversion_RSI35` with **643 total trades**, but Section 6 (Walk-Forward Validation) reported **1,671 OOS trades** across Folds 1–3 with net expectancy of **-13.93 bps**.
- **Severity:** HIGH (Creates severe confusion regarding whether RSI was profitable or unprofitable in walk-forward validation).
- **Root Cause Investigation:**  
  Inspection of `scratch/research_phase4_swing.py` line 265 revealed that Section 5's walk-forward validation script evaluated `Trend_Following + Momentum` (`price_to_sma50 > 0 & ret_10d > 0`):
  ```python
  signal_test = d_test[(d_test['price_to_sma50'] > 0) & (d_test['ret_10d'] > 0)]['fwd_ret_5d']
  ```
  The script evaluated Trend+Momentum across 2017 ($N=606$), 2018 ($N=558$), and 2019 ($N=507$), yielding exactly $606 + 558 + 507 = 1,671$ OOS trades. The walk-forward section was testing a different strategy than the benchmark table.
- **Independent Resolution:**  
  We implemented the genuine walk-forward evaluation for `RSI < 35` across the identical 3 expanding folds:
  - **Fold 1 (2017):** 157 OOS trades | Gross +18.55 bps | Net@35bps **-16.45 bps** (Net PF 0.86)
  - **Fold 2 (2018):** 174 OOS trades | Gross +78.74 bps | Net@35bps **+43.74 bps** (Net PF 1.40)
  - **Fold 3 (2019):** 150 OOS trades | Gross +90.18 bps | Net@35bps **+55.18 bps** (Net PF 1.51)
  - **Total Genuine OOS (2017–2019):** **481 trades** | Gross **+62.66 bps** | Net@35bps **+27.66 bps** (Net PF 1.25)
  - The remaining $643 - 481 = 162$ trades occurred in the 2016 in-sample training window (152 after 50-day warm-up).

---

### Discrepancy 2: Identical Metrics for Buy-and-Hold and Monte Carlo Baseline (+35.85 bps)

- **Reported Phenomenon:**  
  In the Phase 4 benchmark table, `Buy_and_Hold` and `Random Entry Baseline (Monte Carlo)` reported identical metrics across all friction levels (Gross +35.85 bps, Net +0.85 bps, PF 1.01).
- **Severity:** MEDIUM (Methodological artifact).
- **Root Cause Investigation:**  
  In `scratch/research_phase4_swing.py` line 211:
  ```python
  mc_means = [df_eval['fwd_ret_5d'].sample(n_sample, replace=True, random_state=seed).mean() for seed in range(500)]
  mc_random_mean_bps = float(np.mean(mc_means) * 10000)
  ```
  Because `df_eval['fwd_ret_5d']` was simultaneously the entire cross-sectional population and the `Buy_and_Hold` series, the expectation of uniform random sampling converges identically to the population mean (+35.85 bps).
- **Independent Resolution:**  
  We constructed a rigorous, independent 1,000-simulation Monte Carlo benchmark with fixed seed 42, sampling $N=643$ trade entry points without replacement across all valid trading days:
  - **Random Entry Gross Distribution:** Mean = +35.26 bps, Std = 11.34 bps, 95% CI = $[+14.38, +56.48]\text{ bps}$.
  - **Random Entry Net Distribution (@35bps):** Mean = +0.26 bps, Std = 11.34 bps, 95% CI = $[-20.62, +21.48]\text{ bps}$.
  - **RSI Strategy Position:** Sits at the **97.90th percentile** ($z = +1.95$), with an empirical $p$-value of **$0.0210$** against random entry.

---

### Discrepancy 3: Overlapping Trades vs Discrete Single-Position Execution

- **Reported Phenomenon:**  
  The 643 reported trades treated every daily bar where RSI < 35 as an independent 5-day forward trade.
- **Severity:** HIGH (Violates single-position capital allocation rules; consecutive bars in an oversold dip create multi-position clustering).
- **Root Cause Investigation:**  
  When a stock experiences a severe pullback, RSI typically remains below 35 for 2 to 5 consecutive sessions. Without a position lockout rule, the strategy opens a new 5-day position each day.
- **Independent Resolution:**  
  We implemented a discrete execution engine enforcing a 5-day lockout per symbol:
  - **Discrete Trade Count:** **203 trades** (a $3.17\times$ compression from 643).
  - **Discrete Gross Expectancy:** **+64.31 bps** (higher than overlapping +57.40 bps, because the initial entry captures the sharpest rebound).
  - **Discrete Net Expectancy (@35bps):** **+29.31 bps** (Net PF 1.27, Gross PF 1.70).
  - **Annual Breakdown (Discrete):**
    - 2016: 44 trades | Gross +29.36 bps | Net -5.64 bps
    - 2017: 51 trades | Gross +21.55 bps | Net -13.45 bps
    - 2018: 55 trades | Gross +74.89 bps | Net **+39.89 bps**
    - 2019: 53 trades | Gross +123.49 bps | Net **+88.49 bps**

---

### Discrepancy 4: RSI Smoothing Implementation (SMA vs Wilder's EWM)

- **Reported Phenomenon:**  
  The Phase 4 script used a simple rolling average (SMA) for RSI calculation:
  ```python
  avg_gain = gain.rolling(period, min_periods=period).mean()
  ```
- **Severity:** LOW (Indicator definition convention).
- **Root Cause Investigation:**  
  Classical Welles Wilder RSI utilizes exponential smoothing with $\alpha = 1 / 14$ (`adjust=False`), whereas the Phase 4 script implemented Cutler's RSI (SMA-based).
- **Comparative Audit:**
  - **SMA-based RSI (<35):** 643 trades (with 50d dropna) | Gross +57.40 bps | Net +22.40 bps.
  - **Wilder-based RSI (<35):** 321 trades | Gross **+128.67 bps** | Net **+93.67 bps** | Net PF 1.84.
  - *Finding:* Wilder's exponential smoothing is slower to exit oversold territory, selecting deeper, higher-conviction pullbacks that exhibit even stronger gross and net rebounds.

---

### Discrepancy 5: Naive IID $p$-value (0.0859) vs Autocorrelated HAC $p$-value (0.2711)

- **Reported Phenomenon:**  
  Phase 4 reported $p=0.0859$ for the RSI net expectancy, claiming marginal statistical significance.
- **Severity:** CRITICAL (Statistical inference failure).
- **Root Cause Investigation:**  
  The $p=0.0859$ was calculated assuming independent and identically distributed (i.i.d.) observations ($N=643$). Because each trade has a 5-day holding period, consecutive trades on the same stock share 4 overlapping days of returns, violating the i.i.d. assumption.
- **Independent Resolution:**
  - **Newey-West HAC ($L=5$):** Standard error expands from 13.02 bps to **20.34 bps**; $t$-statistic collapses from 1.72 to **1.10**; $p$-value jumps to **0.2711**.
  - **Date-Clustering ($D=445$ sessions):** Standard error is 13.99 bps; $t=1.60$; $p=0.1101$.
  - **Moving-Block Bootstrap ($B=1,000$, block length 5):** 95% Confidence Interval is **$[-20.18, +62.77]\text{ bps}$**, which crosses zero into negative expectancy.
  - *Conclusion:* The net edge of RSI mean-reversion is **NOT statistically significant** at the 5% level ($p > 0.05$) or 10% level ($p > 0.10$) when properly adjusted for serial autocorrelation.

---

## 3. Reconciliation Summary Matrix

| Discrepancy Item | Phase 4 Claim | Audited Reality | Impact on Strategy Viability |
| :--- | :--- | :--- | :--- |
| **Walk-Forward Trade Count** | 1,671 trades (-13.9 bps) | 481 RSI OOS trades (+27.7 bps) | **Positive:** Genuine RSI walk-forward is net positive in 2/3 folds. |
| **Random Entry Baseline** | Identical to Buy & Hold | 1,000 Monte Carlo sims | **Positive:** RSI beats random baseline at 97.9th percentile ($p=0.021$). |
| **Position Overlap** | 643 unconstrained trades | 203 discrete trades (+29.3 bps) | **Positive:** Discrete trades preserve +29.3 bps net edge (PF 1.27). |
| **RSI Algorithm** | Cutler SMA RSI | Wilder EWM RSI gives +93.7 bps | **Neutral/Positive:** Strategy is robust across RSI formulations. |
| **Statistical Significance** | Marginal $p=0.0859$ | HAC $p=0.2711$, Bootstrap crosses 0 | **Critical Flaw:** Edge is statistically unconfirmed under serial dependence. |
| **Stock Uniformity** | Assumed uniform | INFY (+98 bps) vs ITC (-34 bps) | **Critical Flaw:** Severe stock heterogeneity; fails in secular downtrends. |
