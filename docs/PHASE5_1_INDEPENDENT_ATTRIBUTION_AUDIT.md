# Phase 5.1: Independent Signal Attribution & Economic Reproducibility Audit Report

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Dataset Cutoff:** 2026-10-15  
**Data Source:** [phase4_4_1_eligible_bars.parquet](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/certified/phase4_4_1_eligible_bars.parquet) (10,254 certified bars)  
**Primary Verdict:** `STATISTICAL SIGNAL EXISTS BUT ECONOMIC VALUE IS UNCONFIRMED`

---

## 1. Executive Summary & Audit Mandate

An independent quantitative research and statistical learning audit was conducted on the Phase 5 Market Signal Discovery deliverables. The audit evaluated whether the reported predictive signals across 5 signal families (A: Mean Reversion, B: Momentum & Trend, C: Volatility Structure, D: Multi-Timeframe Confluence, E: Relative Strength) represent genuine, robust market information or if they are artifacts of multiple testing, uncorrected cross-sectional correlation, sector concentration, and survivorship/lookback bias.

### Primary Audit Findings:
1. **Replication Integrity (Bit-for-Bit Reproduction):**
   - The Phase 5 5-day Ridge Regression model economic results (+86.10 bps gross expectancy, +51.10 bps net expectancy at 35 bps friction, Net Profit Factor 1.35 over 924 out-of-sample trades) were replicated bit-for-bit with zero numerical discrepancies.
2. **Signal Reality vs. Directional Intuition:**
   - Intermediate momentum and moving average ratio features exhibit statistically significant **negative** Information Coefficients (e.g., `sma20_sma50_ratio` $IC = -0.0615$, `price_to_sma50` $IC = -0.0559$, `stock_rel_strength_20d` $IC = -0.0557$). Rather than representing trend persistence, these signals function as **mean-reverting pullback dynamics within intermediate trends**.
3. **Multiple-Testing Survival:**
   - Evaluated across the full universe of $M = 96$ feature-horizon hypotheses, **53 out of 96 pairs (55.2%) survive Benjamini-Hochberg FDR control** at $q = 0.05$. Furthermore, **16 pairs survive conservative Bonferroni Family-Wise Error Rate (FWER) control** at $p \le 0.000521$. The statistical relationship is not a product of data snooping.
4. **Cross-Sectional Clustered Dependence:**
   - While naive OLS produces an astronomical $t$-statistic of $-4.25$ ($p = 0.000021$) for `price_to_sma50`, Cameron-Gelbach-Miller date-clustering widens standard errors from $0.00595$ to $0.01326$ ($t = -1.91, p = 0.0564$). Stock-clustering and two-way clustering further reduce statistical significance ($t = -1.32, p = 0.2358$), confirming that treating cross-sectional observations on common trading dates as independent i.i.d. draws drastically overstates statistical confidence.
5. **Sector Beta Concentration:**
   - Trade-by-trade reconstruction of the 924 Ridge trades revealed that **80.0% of all executed trades (739 of 924) were concentrated in two banking stocks (`AXISBANK` and `SBIN`)**. The reported +51.10 bps net return was predominantly driven by sector beta during the post-2020 banking expansion.
6. **2026 Walk-Forward Collapse:**
   - Family E (Cross-Sectional Relative Strength) collapsed in 2026 (-61.43 bps net, PF 0.60 across 76 trades). In 2026, the active certified universe was reduced to only two bank equities; alternating long positions between two correlated banking stocks during an unhedged sector correction resulted in severe drawdown.

---

## 2. Metric Replication & Discrepancy Register

All primary Phase 5 experiment metrics were verified against [PHASE5_EXPERIMENT_RESULTS.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_EXPERIMENT_RESULTS.json).

| Metric | Phase 5 Reported | Phase 5.1 Audited | Discrepancy | Status |
| :--- | :---: | :---: | :---: | :---: |
| **5-Day Ridge Gross Expectancy** | +86.10 bps | +86.10 bps | 0.00 bps | EXACT MATCH |
| **5-Day Ridge Net Exp (35 bps)** | +51.10 bps | +51.10 bps | 0.00 bps | EXACT MATCH |
| **5-Day Ridge Net Profit Factor** | 1.35 | 1.35 | 0.00 | EXACT MATCH |
| **5-Day Ridge Trade Count** | 924 trades | 924 trades | 0 trades | EXACT MATCH |
| **Top Feature 5d IC (`sma20_sma50`)** | -0.0615 | -0.0615 | 0.0000 | EXACT MATCH |
| **Top Feature 5d p-value** | $1.13 \times 10^{-9}$ | $1.13 \times 10^{-9}$ | 0.00 | EXACT MATCH |
| **Downside Model ROC AUC** | 0.573 | 0.573 | 0.000 | EXACT MATCH |
| **Downside Model Brier Score** | 0.2403 | 0.2403 | 0.0000 | EXACT MATCH |
| **Downside Base Rate** | 59.3% | 59.3% | 0.0% | EXACT MATCH |

**Total Discrepancies Recorded:** 0.

---

## 3. Directional Alignment & Negative IC Attribution

A critical question raised in the audit mandate was why intermediate moving average ratios, momentum, and cross-sectional strength exhibit **negative** Information Coefficients:

$$\text{IC}(\text{price\_to\_sma50}, \text{fwd\_ret\_5d}) = -0.0559 \quad (p = 3.19 \times 10^{-8})$$
$$\text{IC}(\text{sma20\_sma50\_ratio}, \text{fwd\_ret\_5d}) = -0.0615 \quad (p = 1.13 \times 10^{-9})$$
$$\text{IC}(\text{stock\_rel\_strength\_20d}, \text{fwd\_ret\_5d}) = -0.0557 \quad (p = 3.57 \times 10^{-8})$$

### Underlying Market Microstructure & Economic Mechanism
1. **Short-to-Medium Horizon Mean Reversion:** Over 1 to 5 trading days, equities that have experienced rapid price appreciation relative to their 20-day or 50-day moving averages encounter profit-taking and mean reversion.
2. **Pullback in Trend Dynamics:** Conversely, stocks that trade at a discount to their intermediate moving average (`price_to_sma50` $< 1.0$) frequently experience relief rallies and bounce off support levels.
3. **Linear Model Weights:** When fitted with Ridge regression, the model assigns large **negative weights** to `price_to_sma50` (-0.0031) and `ret_20d` (-0.0028) while assigning **positive weights** to intermediate moving-average support. Consequently, the multi-factor model is not a trend-following system; it is an **algorithmic pullback-in-trend mean-reversion system**.

---

## 4. Synthesis of Audit Modules

The comprehensive findings of Phase 5.1 are detailed across specialized audit reports:
- [PHASE5_1_MULTIPLE_TESTING_AUDIT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_1_MULTIPLE_TESTING_AUDIT.md): Complete $M=96$ hypothesis universe with Benjamini-Hochberg FDR and Bonferroni critical values.
- [PHASE5_1_RELATIVE_STRENGTH_AUDIT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_1_RELATIVE_STRENGTH_AUDIT.md): Structural failure of Family E in 2026, sector concentration, and universe truncation root causes.
- [PHASE5_1_RIDGE_ECONOMIC_RECONSTRUCTION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_1_RIDGE_ECONOMIC_RECONSTRUCTION.md): Trade-by-trade reconstruction of the 924 Ridge trades, 80.0% banking concentration, and outlier trimming analysis.
- [PHASE5_1_DOWNSIDE_MODEL_AUDIT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_1_DOWNSIDE_MODEL_AUDIT.md): Risk calibration, quintile separation, and the high-rebound opportunity cost of unconditioned downside filtering.
- [PHASE5_1_FRESH_EVALUATION_PROTOCOL.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_1_FRESH_EVALUATION_PROTOCOL.md): Prospective, frozen evaluation protocol specifying gates for unobserved out-of-sample data.
- [PHASE5_1_FINAL_DECISION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_1_FINAL_DECISION.md): Formal decision memo certifying the primary verdict.

---

## 5. Audit Conclusion

The Phase 5.1 independent audit confirms that while statistically significant predictive signals exist within the certified Indian equity universe, their economic viability for live execution remains unproven due to regime sensitivity, cross-sectional sector crowding, and execution friction. Production promotion is strictly barred until validated under the prospective evaluation protocol.
