# Phase 5.1: Multiple-Testing & Clustered Inference Audit

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Dataset:** [phase4_4_1_eligible_bars.parquet](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/certified/phase4_4_1_eligible_bars.parquet) (10,254 certified bars)  
**Evaluatable Records:** 9,785 clean observations  

---

## 1. Multiple-Testing Framework & Hypothesis Reconstruction

In data-mining and quantitative feature exploration, testing multiple features across multiple horizons creates severe risk of data snooping and false discovery. 

In Phase 5, 24 engineered features were evaluated across 4 forward holding horizons ($h \in \{1, 2, 3, 5\}$ trading days). The complete hypothesis space comprises:

$$M = 24 \text{ features} \times 4 \text{ horizons} = 96 \text{ statistical hypotheses}$$

### Multiple Testing Controls:
1. **Benjamini-Hochberg False Discovery Rate (FDR):**
   Controls the expected proportion of false discoveries among rejected hypotheses at level $q = 0.05$:
   $$p_{(k)} \le \frac{k}{M} q$$
2. **Bonferroni Family-Wise Error Rate (FWER):**
   Controls the probability of even a single false positive across the entire family at significance level $\alpha = 0.05$:
   $$p \le \frac{\alpha}{M} = \frac{0.05}{96} \approx 0.0005208$$

---

## 2. Hypothesis Universe Test Results

Out of $M = 96$ statistical tests:
- **Surviving Benjamini-Hochberg FDR ($q=0.05$):** **53 of 96 (55.2%)**
- **Surviving Bonferroni FWER ($\alpha=0.05$):** **16 of 96 (16.7%)**

### Top 20 Statistically Significant Hypotheses

| Rank | Feature | Horizon | Information Coeff (IC) | Nominal $p$-value | B-H Critical Bound | B-H Survived? | Bonferroni Survived? |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | `sma20_sma50_ratio` | $h=5$d | -0.0615 | $1.13 \times 10^{-9}$ | 0.000521 | **YES** | **YES** |
| 2 | `price_to_sma50` | $h=5$d | -0.0559 | $3.19 \times 10^{-8}$ | 0.001042 | **YES** | **YES** |
| 3 | `stock_rel_strength_20d` | $h=5$d | -0.0557 | $3.57 \times 10^{-8}$ | 0.001563 | **YES** | **YES** |
| 4 | `stock_rel_strength_20d` | $h=3$d | -0.0458 | $5.83 \times 10^{-6}$ | 0.002083 | **YES** | **YES** |
| 5 | `price_to_sma50` | $h=3$d | -0.0432 | $1.92 \times 10^{-5}$ | 0.002604 | **YES** | **YES** |
| 6 | `sma20_sma50_ratio` | $h=3$d | -0.0421 | $3.14 \times 10^{-5}$ | 0.003125 | **YES** | **YES** |
| 7 | `ret_20d` | $h=5$d | -0.0410 | $4.93 \times 10^{-5}$ | 0.003646 | **YES** | **YES** |
| 8 | `price_to_sma20` | $h=5$d | -0.0404 | $6.43 \times 10^{-5}$ | 0.004167 | **YES** | **YES** |
| 9 | `rsi_14` | $h=5$d | -0.0393 | $1.01 \times 10^{-4}$ | 0.004688 | **YES** | **YES** |
| 10 | `stock_rel_strength_20d` | $h=2$d | -0.0390 | $1.14 \times 10^{-4}$ | 0.005208 | **YES** | **YES** |
| 11 | `bb_pct_b` | $h=5$d | -0.0382 | $1.56 \times 10^{-4}$ | 0.005729 | **YES** | **YES** |
| 12 | `z_score_20` | $h=5$d | -0.0382 | $1.56 \times 10^{-4}$ | 0.006250 | **YES** | **YES** |
| 13 | `price_to_sma50` | $h=2$d | -0.0378 | $1.83 \times 10^{-4}$ | 0.006771 | **YES** | **YES** |
| 14 | `rsi_14` | $h=3$d | -0.0355 | $4.44 \times 10^{-4}$ | 0.007292 | **YES** | **YES** |
| 15 | `sma20_sma50_ratio` | $h=2$d | -0.0353 | $4.77 \times 10^{-4}$ | 0.007813 | **YES** | **YES** |
| 16 | `ret_10d` | $h=5$d | -0.0352 | $4.97 \times 10^{-4}$ | 0.008333 | **YES** | **YES** |
| 17 | `z_score_20` | $h=3$d | -0.0332 | $1.04 \times 10^{-3}$ | 0.008854 | **YES** | No |
| 18 | `bb_pct_b` | $h=3$d | -0.0332 | $1.04 \times 10^{-3}$ | 0.009375 | **YES** | No |
| 19 | `price_to_sma20` | $h=3$d | -0.0331 | $1.07 \times 10^{-3}$ | 0.009896 | **YES** | No |
| 20 | `ret_20d` | $h=3$d | -0.0328 | $1.19 \times 10^{-3}$ | 0.010417 | **YES** | No |

### Multiple-Testing Findings:
1. **Strong Evidence Against the Null Hypothesis:** Even under the ultra-conservative Bonferroni bound, 16 distinct feature-horizon combinations reject the null hypothesis of zero predictive information ($p < 0.000521$).
2. **Horizon Consistency:** The predictive strength monotonically increases with the forward horizon: $h=5\text{d} > h=3\text{d} > h=2\text{d} > h=1\text{d}$. At 1-day holding periods, transaction costs overwhelm the microscopic gross signal.
3. **Signal Congruence:** The 16 Bonferroni survivors belong exclusively to the **pullback-in-trend mean reversion** cluster: intermediate trend extension metrics (`sma20_sma50_ratio`, `price_to_sma50`, `stock_rel_strength_20d`, `rsi_14`, `ret_20d`).

---

## 3. Clustered Inference & Dependence Controls

Standard OLS standard errors assume that observations $(x_{it}, y_{it})$ are independent and identically distributed (i.i.d.). In financial panel data, this assumption is severely violated due to:
1. **Cross-Sectional Dependence:** Multiple stocks on the same calendar date $t$ share common market-wide macroeconomic shocks.
2. **Serial Dependence:** Overlapping 5-day forward return windows induce moving-average correlation across consecutive days.

To assess whether statistical significance holds when accounting for clustering, Cameron-Gelbach-Miller (2011) cluster-robust variance estimators were computed for the primary feature `price_to_sma50` against 5-day forward return:

$$\beta = -0.02530$$

| Inference Method | Effective Clusters | Standard Error ($SE$) | $t$-statistic | Two-Sided $p$-value | Significance ($\alpha=0.05$) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Naive OLS (i.i.d.)** | 9,785 | 0.00595 | -4.25 | $2.13 \times 10^{-5}$ | **YES** |
| **Date-Clustered (CGM)** | 2,600 dates | 0.01326 | -1.91 | 0.0564 | Marginal ($p \approx 0.056$) |
| **Stock-Clustered (CGM)** | 7 stocks | 0.01755 | -1.44 | 0.1995 | No ($p > 0.05$) |
| **Two-Way Clustered (Date + Stock)** | 2,600 $\times$ 7 | 0.01921 | -1.32 | 0.2358 | No ($p > 0.05$) |

### Interpretation & Impact:
- **Standard Error Inflation:** Date-clustering increases the standard error by a factor of $2.23\times$ ($0.00595 \to 0.01326$).
- **Cross-Sectional Confounding:** Because the certified universe contains only 7 stocks (and only 2 stocks in 2026), clustering at the stock level reflects the limited degrees of freedom in cross-sectional cross-validation.
- **Auditor Assessment:** The apparent statistical certainty ($p < 10^{-7}$) under naive OLS is substantially inflated by cross-sectional co-movement. While the point estimates remain negative across individual stocks, the effective degrees of freedom are far lower than the headline sample size of 9,785 bars implies.
