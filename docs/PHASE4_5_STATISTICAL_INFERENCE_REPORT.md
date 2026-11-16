# STOCK_BOT — Phase 4.5: Statistical Inference & Dependence Audit Report

**Document ID:** `DOC-PHASE4-5-STAT-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Quantitative Researcher, Financial Statistician, ML Risk Architect  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Target Strategy:** Frozen RSI(14) < 35 Mean-Reversion (5-Day Horizon, 35 bps Delivery Friction)  
**Dataset:** Phase 4.4.1 Certified Research Partition (`phase4_4_1_eligible_bars.parquet`)  

---

## 1. Executive Summary

This report establishes the formal statistical properties of the frozen RSI mean-reversion strategy on the Phase 4.4.1 certified expanded universe.

In financial machine learning, standard independent and identically distributed (I.I.D.) assumptions severely overstate statistical significance due to:
1. **Label Overlap:** Five-day forward returns evaluated daily generate a moving-average error structure with an MA(4) / MA(5) autocovariance profile.
2. **Serial Clustering:** RSI dip events occur in multi-day bursts during sharp market corrections, causing consecutive trades to sample nearly identical underlying return trajectories.
3. **Cross-Sectional Correlation:** Systemic market shocks affect multiple equities on identical dates, violating cross-sectional independence.

When rigorous corrections (Newey-West HAC, Moving-Block Bootstrap, Stock-Clustering, and Random-Entry Benchmarking) are applied, the strategy exhibits **no statistically significant edge** under either execution policy.

---

## 2. Statistical Inference Summary Matrix

### 2.1 Policy A: Overlapping Entries ($N = 1,503$ Trades)

| Statistical Estimator | Standard Error (bps) | Test Statistic ($t$ / $z$) | $p$-Value | 95% Confidence Interval (bps) | Inference Determination |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Naive I.I.D. Normal** | 12.26 | $t = -0.89$ | $p = 0.3729$ | `[-34.98, +13.12]` | Statistically Insignificant |
| **Newey-West HAC ($L=5$)** | **22.97** | $t = -0.48$ | $p = 0.6343$ | `[-55.97, +34.11]` | **Completely Insignificant** |
| **Stock-Clustered ($S=7$)** | 17.23 | $t = -0.63$ | $p = 0.5494$ | `[-53.11, +31.25]` | Statistically Insignificant |
| **Moving-Block Bootstrap** | — | — | — | **`[-51.32, +31.14]`** | $P(\mu > 0) = 30.7\%$ |
| **Random-Entry Benchmark** | 9.39 | $z = -1.25$ | $p = 0.8870$ | `[-17.23, +19.59]` | **Inferior to Random (11.3th Pct)** |

### 2.2 Policy B: Discrete Single-Position Lockout ($N = 454$ Trades)

| Statistical Estimator | Standard Error (bps) | Test Statistic ($t$) | $p$-Value | 95% Confidence Interval (bps) | Inference Determination |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Naive I.I.D. Normal** | 21.86 | $t = +0.08$ | $p = 0.9330$ | `[-41.12, +44.80]` | Statistically Indistinguishable from Zero |
| **Stationary Bootstrap** | — | — | — | **`[-42.08, +43.78]`** | $P(\mu > 0) = 54.2\%$ (Coin Toss) |
| **Random-Entry Benchmark** | 14.86 | $z = -0.02$ | $p = 0.5100$ | `[-25.89, +32.38]` | **Identical to Random (49.0th Pct)** |

---

## 3. Mathematical Methodology

### 3.1 Newey-West Heteroskedasticity and Autocorrelation Consistent (HAC) Variance
Because trades use a 5-day holding period sampled daily, return observations $r_t$ and $r_{t+k}$ share overlapping calendar days for $k \in \{1, 2, 3, 4\}$. The Newey-West estimator corrects the variance of the sample mean:

$$\widehat{\text{Var}}_{\text{HAC}}(\bar{r}) = \frac{1}{N} \left[ \hat{\gamma}_0 + 2 \sum_{l=1}^L w(l, L) \hat{\gamma}_l \right]$$

Where:
- $\hat{\gamma}_l = \frac{1}{N} \sum_{t=l+1}^N (r_t - \bar{r})(r_{t-l} - \bar{r})$ is the sample autocovariance at lag $l$.
- $w(l, L) = 1 - \frac{l}{L+1}$ is the Bartlett triangular kernel.
- The lag truncation parameter was set to $L = 5$, exactly matching the forward holding horizon.

**Empirical Result:**
The Bartlett weights inflate the standard error from $12.26\text{ bps}$ (I.I.D.) to $22.97\text{ bps}$ (HAC) — an **87.4% standard error expansion** due to the positive autocorrelation of overlapping trades. The resulting $t$-statistic is $-0.48$ ($p = 0.6343$).

### 3.2 Moving-Block Bootstrap
To preserve the empirical dependency structure without parametric assumptions, a moving-block bootstrap was implemented:
- **Block Length:** $b = 5$ days (capturing the full duration of each overlapping trade).
- **Number of Blocks:** $K = \lfloor N / b \rfloor = 300$ blocks per resample.
- **Iterations:** $B = 1,000$ independent pseudo-series.

For each iteration $k \in \{1, \dots, 1000\}$:
$$\bar{r}^{*(k)} = \frac{1}{N} \sum_{j=1}^K \mathbf{b}_j^{*(k)}$$

**Empirical Result:**
The 95% empirical bootstrap confidence interval spans from **-51.32 bps to +31.14 bps**. The proportion of bootstrap resamples with positive net expectancy is only **30.7%**. This conclusively confirms that a positive mean cannot be claimed at any conventional confidence level ($90\%$, $95\%$, or $99\%$).

### 3.3 Random-Entry Permutation Benchmarking
To test whether the RSI signal extracts genuine predictive alpha beyond passive market participation, we executed a paired Monte Carlo permutation test:
- **Null Hypothesis ($H_0$):** The expected return of RSI < 35 entries is less than or equal to an unguided random entry drawn from the same underlying universe and evaluation dates.
- **Methodology:** On each iteration $s \in \{1, \dots, 1000\}$, a random sample of $N = 1,503$ observations was drawn without replacement from all available 5-day forward return windows.
- **Friction:** Exactly 35.0 bps deduction applied to each trade.

**Empirical Distribution:**
- Random Entry Mean Net Expectancy: **+0.77 bps**
- Random Entry Standard Deviation: **9.39 bps**
- Random Entry 95% Confidence Interval: `[-17.23 bps, +19.59 bps]`
- Strategy Net Expectancy: **-10.93 bps**
- **Strategy Percentile in Random Distribution:** **11.3th percentile**
- **Empirical $p$-Value:** $P(\bar{r}_{\text{random}} \ge \bar{r}_{\text{RSI}}) = \mathbf{0.8870}$

The strategy underperforms unguided random entry by nearly $12\text{ bps}$, and 88.7% of random portfolios outperform the frozen RSI strategy.

---

## 4. Cross-Sectional and Stock-Clustered Inference

To evaluate whether cross-sectional correlation across stocks inflates significance, we computed Cameron-Gelbach-Miller stock-clustered standard errors:

$$\widehat{\text{Var}}_{\text{cluster}}(\bar{r}) = \frac{S}{S-1} \frac{1}{N^2} \sum_{s=1}^S \left( \sum_{i \in \mathcal{C}_s} (r_{s, i} - \bar{r}) \right)^2$$

Where $S = 7$ clusters correspond to the eligible securities.
- Clustered Standard Error: **17.23 bps**
- Clustered $t$-statistic: **-0.63** ($p = 0.5494$).

---

## 5. Statistical Verdict

Across all rigorous statistical frameworks:
1. Under **Newey-West HAC**, the strategy yields $p = 0.6343$.
2. Under **Moving-Block Bootstrap**, the 95% confidence interval spans deeply negative territory (`[-51.32, +31.14]` bps).
3. Under **Random-Entry Monte Carlo**, the strategy ranks at the 11.3th percentile ($p = 0.8870$).
4. Under **Discrete Single-Position Lockout**, net expectancy is +1.84 bps ($p = 0.5100$ vs random).

**Conclusion:** The frozen RSI mean-reversion strategy contains **no statistically detectable or defensible net economic alpha**.
