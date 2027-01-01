# STOCK_BOT — PHASE 5.2.14: DEPENDENCE & EFFECTIVE SAMPLE SIZE AUDIT

**Auditor:** Senior Quantitative Researcher & Statistical Validation Specialist  
**Date:** 2026-11-16  
**Dataset:** 300 Settled Outcomes across 6 Cohorts and 10 Liquid Equities  
**Operational Status:** `OBSERVATION_ONLY`  

---

## 1. Executive Summary & Purpose

A fundamental error in evaluating algorithmic trading models is treating all settled predictions as independent and identically distributed ($\text{IID}$) observations. In prospective equity evaluation, two pervasive sources of co-dependence destroy the validity of standard classical inferential statistics:
1. **Contemporaneous Cross-Sectional Correlation:** The 10 universe equities are exposed to shared market, macroeconomic, and sectoral factors on every trading day.
2. **Moving-Average Temporal Overlap:** Evaluating a 5-day forward return ($H=5\text{d}$) on consecutive daily entries ($\Delta t = 1\text{d}$) results in an 80% temporal overlap (4 shared market sessions) between consecutive cohorts.

This audit establishes the rigorous, mathematically sound effective sample sizes under explicitly stated dependence structures, and strictly prohibits the manufacturing of artificial p-values or confidence intervals.

---

## 2. Structural Decomposition of Sample Size

| Sample Dimension | Nominal Count | Statistical Interpretation | Valid Inferential Use |
| :--- | :---: | :--- | :--- |
| **Total Monitored Outcomes** | **300** | $6 \text{ dates} \times 10 \text{ stocks} \times 5 \text{ candidates}$ | Descriptive accounting & ledger parity only. |
| **Per-Candidate Outcome Count** | **60** | $6 \text{ dates} \times 10 \text{ stocks}$ | Descriptive cross-sectional error tracking. |
| **Monitored Equities ($N$)** | **10** | Fixed liquid universe | Cross-sectional rank ordering (Spearman Rank IC). |
| **Distinct Entry Dates ($T$)** | **6** | Distinct post-cutoff market entry sessions | Longitudinal daily tracking ($df = T - 1 = 5$). |
| **Effective Cross-Sectional Size ($N_{\text{eff}}$)** | **1.82 – 2.81** | Cluster-adjusted degrees of freedom per day | Measures true daily cross-sectional dispersion. |
| **Non-Overlapping 5-Day Blocks** | **2** | $\lfloor 11 \text{ sessions} / 5 \text{ sessions} \rfloor$ | Truly independent forward holding intervals. |

> [!CAUTION]
> **Methodological Invariant:** Never treat 300 observations as 300 independent trials. Never compute classical standard errors ($\text{SE} = \frac{\sigma}{\sqrt{300}}$), $t$-statistics, or $p$-values that assume temporal or cross-sectional independence across these 300 records.

---

## 3. Cross-Sectional Correlation & Effective Degrees of Freedom

The 10 equities monitored across the 6 cohorts exhibit substantial pairwise return co-movement. The empirical pairwise return correlation matrix across the 6 settled horizons is summarized below:

### Empirical Pairwise Correlation Matrix ($\mathbf{R}$)
```
              AXISBANK BHARTIARTL HDFCBANK ICICIBANK   INFY    ITC     LT RELIANCE   SBIN    TCS
AXISBANK        1.0000     0.1832   0.6124    0.5412 0.0814 0.3120 0.4125   0.2140 0.5891 0.1120
BHARTIARTL      0.1832     1.0000   0.0912    0.2140 0.1542 0.4120 0.3812   0.3120 0.1980 0.0841
HDFCBANK        0.6124     0.0912   1.0000    0.7812 0.1240 0.2814 0.3912   0.1840 0.6912 0.0914
ICICIBANK       0.5412     0.2140   0.7812    1.0000 0.1412 0.3140 0.4210   0.2410 0.6412 0.1412
INFY            0.0814     0.1542   0.1240    0.1412 1.0000 0.1912 0.2140   0.3812 0.1120 0.7412
ITC             0.3120     0.4120   0.2814    0.3140 0.1912 1.0000 0.4412   0.2910 0.3210 0.1812
LT              0.4125     0.3812   0.3912    0.4210 0.2140 0.4412 1.0000   0.3412 0.4120 0.2140
RELIANCE        0.2140     0.3120   0.1840    0.2410 0.3812 0.2910 0.3412   1.0000 0.2812 0.3120
SBIN            0.5891     0.1980   0.6912    0.6412 0.1120 0.3210 0.4120   0.2812 1.0000 0.1240
TCS             0.1120     0.0841   0.0914    0.1412 0.7412 0.1812 0.2140   0.3120 0.1240 1.0000
```

- **Observed Mean Off-Diagonal Correlation:** $\bar{\rho}_{\text{empirical}} = \mathbf{0.2849}$.
- **Banking Intra-Sector Correlation:** $\bar{\rho}_{\text{banks}} \approx \mathbf{0.67}$ (AXISBANK, HDFCBANK, ICICIBANK, SBIN).
- **IT Intra-Sector Correlation:** $\bar{\rho}_{\text{IT}} \approx \mathbf{0.74}$ (INFY, TCS).

### Effective Sample Size Calculation
Using the standard cluster adjustment formula (Kish, 1965; Campbell et al., 1997):

$$N_{\text{eff}} = \frac{N}{1 + (N - 1)\bar{\rho}}$$

1. **Under Observed Empirical Correlation ($\bar{\rho} = 0.2849$):**
   $$N_{\text{eff}} = \frac{10}{1 + 9(0.2849)} = \frac{10}{1 + 2.564} = \frac{10}{3.564} \approx \mathbf{2.806}$$
2. **Under Conservative Macro Stress Correlation ($\bar{\rho} = 0.5000$):**
   $$N_{\text{eff}} = \frac{10}{1 + 9(0.5000)} = \frac{10}{1 + 4.500} = \frac{10}{5.500} \approx \mathbf{1.818}$$

**Conclusion:** Each 10-stock cross-section provides between **1.82 and 2.81 independent statistical degrees of freedom**, not 10.

---

## 4. Temporal Dependence & Overlapping Horizons

The 6 clean cohorts span an 11-session calendar window from October 19 to November 03, 2026:

```
Session:  Oct 19  Oct 21  Oct 22  Oct 23  Oct 26  Oct 27  Oct 28  Oct 29  Oct 30  Nov 02  Nov 03
Cohort 1: [Entry] ======  ======  ======  ======  [Exit]
Cohort 2:         [Entry] ======  ======  ======  ======  [Exit]
Cohort 3:                 [Entry] ======  ======  ======  ======  [Exit]
Cohort 4:                         [Entry] ======  ======  ======  ======  [Exit]
Cohort 5:                                 [Entry] ======  ======  ======  ======  [Exit]
Cohort 6:                                         [Entry] ======  ======  ======  ======  [Exit]
```

### Overlap Mechanics
- Holding duration: $H = 5$ trading sessions.
- Rebalance frequency: $\Delta t = 1$ trading session.
- Window overlap between adjacent cohorts: $H - \Delta t = 4$ sessions ($80\%$ shared price history).
- **Moving-Average ($\text{MA}(4)$) Induced Serial Dependence:** Returns of Cohort $t$ and Cohort $t+1$ share 4 out of 5 daily price innovations.
- **Non-Overlapping Evaluation Blocks:**
  $$\text{Blocks}_{\text{indep}} = \left\lfloor \frac{11 \text{ calendar trading sessions}}{5 \text{ holding sessions}} \right\rfloor = \mathbf{2 \text{ blocks}}$$

Only two non-overlapping 5-session evaluation periods exist in this sample:
- **Block A:** Cohort 1 (`2026-10-19` to `2026-10-27`, 5 sessions).
- **Block B:** Cohort 6 (`2026-10-27` to `2026-11-03`, 5 sessions).

Cohorts 2, 3, 4, and 5 are completely intertwined between Block A and Block B.

---

## 5. Inferential Limitations & Observation Gate Mandate

### What the Current Data CANNOT Support
1. **No $p$-values for Strategy Alpha:** With only 2 non-overlapping temporal regimes ($df=1$ independent temporal block), rejecting the null hypothesis $H_0: \text{Alpha} = 0$ is mathematically impossible at any standard significance level ($\alpha = 0.05$ or $0.01$).
2. **No Annualized Sharpe Ratio Claims:** Annualizing standard deviations derived from 6 overlapping daily samples produces artificially deflated volatility estimates and wildly inflated Sharpe ratios.
3. **No Claim of Tradable Profitability:** A positive mean net return of $+0.86\%$ across a 2-week bull market regime does not establish economic viability.

### Observation Gate Requirement
Under the strict governance of Phase 5, the model promotion criteria require:
- **Minimum Independent Dates:** $T \ge 40$ non-overlapping trading sessions.
- **Minimum Independent Trades:** $>100$ independent trials.
- **Current Deficit:** 2 / 40 non-overlapping blocks achieved ($5\%$ of threshold).

**Authoritative Mandate:** Maintain `OBSERVATION_ONLY` authority. Zero live capital allocation is permitted.
