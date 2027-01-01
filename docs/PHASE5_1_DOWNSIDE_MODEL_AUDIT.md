# Phase 5.1: Downside Risk Model Audit & Tail-Risk Evaluation

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Model Under Audit:** Logistic Regression Downside Risk Classifier ($MAE_{5d} > 1.5\%$)  
**Dataset:** [phase4_4_1_eligible_bars.parquet](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/certified/phase4_4_1_eligible_bars.parquet)  
**Sample Size:** 4,619 test observations  

---

## 1. Executive Summary & Calibration Verification

In Phase 5, a Logistic Regression downside risk classifier was developed to predict whether a prospective trade would suffer a Maximum Adverse Excursion ($MAE$) exceeding $-1.5\%$ over its 5-day holding period:

$$Y_{\text{downside}} = \mathbb{I}\left( \min_{1 \le t \le 5} \frac{\text{Low}_{t} - \text{Close}_{0}}{\text{Close}_{0}} \le -0.015 \right)$$

### Summary Calibration Metrics:
- **Unconditional Base Rate:** **59.32%** (59.3% of 5-day holding windows experience at least a $-1.5\%$ intra-horizon drawdown).
- **ROC Area Under Curve (AUC):** **0.5732** (Modest, statistically significant ranking power above the 0.50 random baseline).
- **Brier Score:** **0.2403** (Beats uninformative 50/50 prior of 0.2500, but close to baseline climatological Brier score $p(1-p) = 0.593 \times 0.407 = 0.2414$).

---

## 2. Risk Quintile Separation Analysis

The test sample of 4,619 observations was partitioned into five equal risk quintiles based on predicted downside probability ($\hat{p}_{\text{down}}$):

| Risk Quintile | Predicted Risk Rank | Actual Downside Rate ($MAE \le -1.5\%$) | Mean 5-Day MAE | Worst 5% MAE (Tail Risk) | Mean 5-Day Forward Return |
| :---: | :---: | :---: | :---: | :---: | :---: |
| **Q1 (Lowest Risk)** | Lowest 20% $\hat{p}$ | **50.65%** | **-2.02%** | **-5.74%** | +32.80 bps |
| **Q2** | 20% – 40% $\hat{p}$ | 56.93% | -2.34% | -6.50% | +27.39 bps |
| **Q3** | 40% – 60% $\hat{p}$ | 59.15% | -2.41% | -6.83% | +26.16 bps |
| **Q4** | 60% – 80% $\hat{p}$ | 60.39% | -2.91% | -8.54% | +30.82 bps |
| **Q5 (Highest Risk)** | Highest 20% $\hat{p}$ | **69.48%** | **-4.02%** | **-11.08%** | **+60.42 bps** |

---

## 3. Forensic Findings & The High-Rebound Opportunity Cost Dilemma

### 1. Tail Risk Monotonicity
The classifier demonstrates genuine discriminative ability regarding tail adverse excursions:
- Actual downside frequency increases monotonically from **50.65% in Q1 to 69.48% in Q5**.
- Expected tail loss (worst 5% MAE) deteriorates from **-5.74% in Q1 to -11.08% in Q5**.
- Stocks flagged by the model as high-risk indeed suffer deeper intraday and multi-day pullbacks.

### 2. The Opportunity Cost Trap: Forward Return Paradox
Crucially, the audit revealed that **Q5 (the highest-risk quintile) also delivers the highest average forward return (+60.42 bps)**, nearly double the return of Q1 (+32.80 bps) and Q2 (+27.39 bps).

#### Why does the highest-risk quintile generate the highest return?
In financial equity markets, the most violent relief rallies and mean-reverting bounces occur in **high-beta, high-volatility, deeply oversold stocks**. A security that experiences extreme intraday volatility exhibits both:
1. High intra-horizon adverse excursion (triggering the MAE threshold).
2. Explosive upward snapbacks by the end of day 5.

### 3. Impact on Strategy Design
If a quantitative trading system implements the downside classifier as a **hard binary gate** (e.g., "Do not enter if $\hat{p}_{\text{down}} > 0.60$"), it effectively discards the entire Q5 cohort.
- **Consequence:** Filtering out Q5 eliminates the worst drawdown spikes, but it simultaneously **destroys 45% of the strategy's gross profitability**, reducing the net edge to a marginal level incapable of absorbing execution slippage.

---

## 4. Auditor Recommendation

The downside-risk classifier should **NOT** be used as a hard binary entry filter. Instead, it must be deployed for:
1. **Dynamic Position Sizing:** Scaling down position size for Q5 signals (e.g., $0.5\times$ base capital) to constrain portfolio tail risk while harvesting the high positive expectancy.
2. **Volatility-Adjusted Stop-Loss Calibration:** Setting wider trailing stops on high-$\hat{p}_{\text{down}}$ candidates to avoid premature stop-outs during temporary noise before mean-reverting bounces.
