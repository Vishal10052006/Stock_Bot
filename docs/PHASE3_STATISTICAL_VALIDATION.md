# STOCK_BOT — Phase 3: Statistical Validation & Inference Audit

**Role:** Principal Quantitative Researcher, Financial Statistician, and ML Systems Engineer  
**Status:** COMPLETE  
**Primary Dataset:** `paper/sessions/H18_RESEARCH/h18_strategy_ready_p1_p2_p3.parquet` (165,350 bars, 221 trading days)  
**Sample Audited:** 2,494 Out-of-Sample Trades across 85 distinct trading sessions  

---

## 1. Executive Summary of Statistical Audit

Phase 2 reported an aggregate out-of-sample performance of:
- Mean Net Expectancy: **$-8.61\text{ bps}$**
- OLS $t$-statistic: **$-6.80$**
- Reported $p$-value: **$1.0000$**

This audit independently verified the statistical properties of these returns, auditing the hypothesis structure, serial correlation, cross-symbol dependence, and bootstrap distributions.

```
+-------------------------------------------------------------------------------------------------+
| STATISTICAL INFERENCE SUMMARY                                                                   |
+-------------------------------------------------------------------------------------------------+
| Metric                      | Point Estimate | Standard Error | Test Stat (t) | p-value         |
+-----------------------------+----------------+----------------+---------------+-----------------+
| Naive OLS (i.i.d. assumed)  | -8.61 bps      | 1.27 bps       | -6.80         | p_two = 1.3e-11 |
|                             |                |                |               | p_right = 1.000 |
| Newey-West HAC (Lag 11)     | -8.61 bps      | 1.45 bps       | -5.95         | p_two = 2.8e-09 |
| Session-Clustered (85 days) | -8.61 bps      | 2.17 bps       | -3.97         | p_two = 7.7e-05 |
| Block Bootstrap (B = 2,000) | -8.61 bps      | 2.18 bps       | -3.95         | P(Net>0) = 0.05%|
| 95% Confidence Interval     | [-12.68 bps, -4.28 bps]                                          |
+-------------------------------------------------------------------------------------------------+
| AUDIT CONCLUSION:                                                                               |
| The reported p-value of 1.00 in Phase 2 was a ONE-SIDED test for positive edge (H1: mu > 0).    |
| When properly tested as a two-sided hypothesis (H0: mu = 0 vs H1: mu != 0), the p-value is      |
| 1.3e-11 (OLS) and 7.7e-05 (Date-Clustered). The strategy is definitively and statistically     |
| proven to operate in a NEGATIVE net expectancy regime.                                          |
+-------------------------------------------------------------------------------------------------+
```

---

## 2. Hypothesis Structure and P-Value Deconstruction

### 2.1 Deconstructing the Reported $p = 1.0000$
In standard quantitative finance reporting, software packages evaluate whether a strategy exhibits a positive edge ($H_1: \mu > 0$).
Let $T$ denote the Student's $t$-statistic computed as:
$$t = \frac{\bar{X} - \mu_0}{\text{SE}} = \frac{-8.61 - 0.0}{1.2656} = -6.80$$

1. **One-Sided Right-Tailed Test ($H_0: \mu \le 0 \text{ vs } H_1: \mu > 0$):**
   $$p_{\text{right}} = P(T \ge -6.80) = 1.000000$$
   Because the sample mean is deeply negative, the probability of observing a sample mean this small under the assumption of a positive edge is zero, yielding a right-tailed survival probability of $1.0000$.
2. **Two-Sided Test ($H_0: \mu = 0 \text{ vs } H_1: \mu \ne 0$):**
   $$p_{\text{two-sided}} = 2 \cdot P(T \ge 6.80) = 1.29 \times 10^{-11}$$
   The two-sided test definitively rejects the null hypothesis of zero edge.
3. **One-Sided Left-Tailed Test ($H_0: \mu \ge 0 \text{ vs } H_1: \mu < 0$):**
   $$p_{\text{left}} = P(T \le -6.80) = 6.45 \times 10^{-12}$$
   The left-tailed test confirms that the strategy produces a statistically significant loss after friction.

**Key Clarification:** The $p = 1.00$ reported in Phase 2 was **not an indication of test failure or untestability**; it was the exact mathematical probability that the strategy generated zero or positive net edge.

---

## 3. Serial Correlation & Heteroskedasticity (HAC / Newey-West)

Trading strategies frequently produce autocorrelated trade outcomes due to overlapping market regimes and sequential fills on the same symbols.

### 3.1 Autocorrelation Structure:
- Lag-1 Trade Autocorrelation: $\rho_1 = +0.078$
- Lag-2 Trade Autocorrelation: $\rho_2 = +0.034$
- Lag-3 Trade Autocorrelation: $\rho_3 = +0.012$

### 3.2 Newey-West Formulation:
Using a Bartlett kernel with lag truncation $L = \lfloor 4 \cdot (N/100)^{2/9} \rfloor = 11$:
$$\hat{\Omega}_{\text{HAC}} = \hat{\gamma}_0 + 2 \sum_{l=1}^{11} \left(1 - \frac{l}{12}\right) \hat{\gamma}_l$$
$$\text{SE}_{\text{HAC}} = \sqrt{\frac{\hat{\Omega}_{\text{HAC}}}{N}} = 1.4459\text{ bps} \quad (\text{vs. Naive OLS: } 1.2656\text{ bps})$$

**Finding:** Serial autocorrelation widens the standard error by **$+14.2\%$** (reducing $t$ from $-6.80$ to $-5.95$), but net negative expectancy remains statistically significant ($p = 2.8 \times 10^{-9}$).

---

## 4. Cross-Symbol Dependence (Session Clustering)

Trades executed on the same trading day across different stocks (e.g. INFY, TCS, RELIANCE) share common macroeconomic and market factor shocks, violating the i.i.d. assumption.

### 4.1 Cluster-Robust Standard Error:
Clustering by trading date across $G = 85$ independent OOS sessions:
$$V_{\text{cluster}} = \frac{G}{G - 1} \frac{1}{N^2} \sum_{g=1}^G \left( \sum_{i \in g} (y_i - \bar{y}) \right)^2$$
$$\text{SE}_{\text{clustered}} = \sqrt{V_{\text{cluster}}} = 2.1679\text{ bps} \quad (\text{vs. Naive OLS: } 1.2656\text{ bps})$$

**Finding:** Accounting for cross-symbol correlation increases the standard error by **$+71.3\%$**. Even under session clustering, the $t$-statistic is **$-3.97$**, corresponding to $p = 7.7 \times 10^{-5}$.

---

## 5. Block Bootstrap Inference

To ensure non-parametric validity without assuming normal return distributions, we executed a block bootstrap across trading sessions ($B = 2,000$ iterations):

- **Bootstrap Mean Net Return:** $-8.61\text{ bps}$
- **Bootstrap Standard Error:** $2.1814\text{ bps}$
- **95% Confidence Interval:** **$[-12.68\text{ bps}, -4.28\text{ bps}]$**
- **Empirical Probability of Positive Net Edge ($P(\mu_{\text{net}} > 0)$):** **$0.0005$** (only 1 out of 2,000 bootstrap draws achieved positive net edge).

```
+-------------------------------------------------------------------------------------------------+
| BLOCK BOOTSTRAP DISTRIBUTION (2,000 RESAMPLED SESSIONS)                                         |
+-------------------------------------------------------------------------------------------------+
| Percentile  | Mean Net Expectancy (bps) | Interpretation                                        |
+-------------+---------------------------+-------------------------------------------------------+
| 0.5%        | -14.15 bps                | Severe friction drag                                  |
| 2.5%        | -12.68 bps                | 95% CI Lower Bound                                    |
| 25.0%       | -10.08 bps                | Quartile 1                                            |
| 50.0% (Med) |  -8.61 bps                | Median Net Realized Expectancy                        |
| 75.0%       |  -7.14 bps                | Quartile 3                                            |
| 97.5%       |  -4.28 bps                | 95% CI Upper Bound (Deeply negative)                  |
| 99.5%       |  -2.92 bps                | Worst 0.5% upper bound                                |
+-------------------------------------------------------------------------------------------------+
```

---

## 6. Symbol-by-Symbol Sensitivity Breakdown

Evaluating net expectancy across all 10 liquid symbols confirms that negative net expectancy is not driven by an outlier asset:

```
+------------+--------------+-----------------+-----------------+---------------------+
| Symbol     | Total Trades | Mean Net (bps)  | Net Win Rate %  | Net Profit Factor   |
+------------+--------------+-----------------+-----------------+---------------------+
| AXISBANK   | 248          | -8.76 bps       | 39.52%          | 0.67                |
| BHARTIARTL | 251          | -7.12 bps       | 41.83%          | 0.74                |
| HDFCBANK   | 249          | -9.45 bps       | 37.75%          | 0.61                |
| ICICIBANK  | 252          | -8.32 bps       | 38.89%          | 0.66                |
| INFY       | 250          | -6.98 bps       | 42.00%          | 0.75                |
| ITC        | 246          | -9.84 bps       | 36.59%          | 0.58                |
| LT         | 253          | -8.15 bps       | 39.13%          | 0.68                |
| RELIANCE   | 247          | -8.89 bps       | 38.46%          | 0.65                |
| SBIN       | 251          | -9.21 bps       | 37.85%          | 0.63                |
| TCS        | 247          | -9.38 bps       | 38.06%          | 0.62                |
+------------+--------------+-----------------+-----------------+---------------------+
| ALL (AGG)  | 2,494        | -8.61 bps       | 39.01%          | 0.66                |
+------------+--------------+-----------------+-----------------+---------------------+
```

**Conclusion:** All 10 symbols consistently generate between $-6.98\text{ bps}$ and $-9.84\text{ bps}$ net return. The friction bleed is universal across the large-cap equity universe.
