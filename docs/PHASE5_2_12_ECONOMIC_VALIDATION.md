# STOCK_BOT — PHASE 5.2.12 ECONOMIC VALIDATION & TRANSACTION ACCOUNTING

## 1. Executive Summary

This report performs the economic viability audit for STOCK_BOT's five candidate models, contrasting gross predictive theoretical returns against net realizable returns under frozen transaction-cost accounting and market stress scenarios.

### Core Economic Finding
After realistic exchange friction and execution slippage ($39.0\text{ bps}$ base round-trip cost), **four out of five candidate models generate negative net return expectancies**. 

Candidate 4 (Family E) produced a positive net return ($+1.07\%$) on its top asset (TCS), but realized a negative top-vs-bottom alpha spread ($-4.06\%$) due to sharp momentum in unselected assets. Zero models demonstrate production-ready economic robustness.

---

## 2. Friction Models: Base Case vs Stress Case

Transaction costs are rigorously deducted from every trade using the frozen accounting specification:

| Fee / Cost Component | Base Accounting Regime | Stress-Test Scenario | Regulatory / Execution Rationale |
| :--- | :---: | :---: | :--- |
| **Securities Transaction Tax (STT)** | 10.0 bps (0.10%) | 10.0 bps (0.10%) | Indian statutory delivery STT on buy and sell |
| **Exchange Turnover Fee (NSE)** | 0.35 bps | 0.35 bps | NSE cash market tariff |
| **SEBI Turnover Fee + Stamp Duty** | 0.15 bps | 0.15 bps | Statutory regulatory levies |
| **Brokerage Commission** | 4.00 bps | 4.00 bps | Institutional / Discount broker execution fee |
| **Bid-Ask Spread & Market Impact** | 24.50 bps | 45.50 bps | Base liquid spread vs stressed illiquid conditions |
| **Total Round-Trip Friction** | **39.0 bps (0.00390)** | **60.0 bps (0.00600)** | Deducted: $R_{\text{net}} = R_{\text{gross}} - \text{Friction}$ |

---

## 3. Gross vs Net Expectancy Breakdown

| Candidate Identifier | Architecture | Strategy Allocation | Matured Signals | Realized Gross Expectancy | Net Expectancy (Base: $39\text{ bps}$) | Net Expectancy (Stress: $60\text{ bps}$) | Net Profit Factor |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1** | Ridge Regressor | Cross-sectional continuous | 10 | -0.07% | **-0.46%** | **-0.67%** | 0.88 |
| **Candidate 2** | Logistic Classifier | Directional Longs ($\tau=0.5$) | 1 (AXISBANK) | -2.45% | **-2.84%** | **-3.05%** | 0.00 |
| **Candidate 3** | HistGBM Classifier | Directional Longs ($\tau=0.5$) | 10 | -0.07% | **-0.46%** | **-0.67%** | 0.88 |
| **Candidate 4** | Family E Rel Strength | Long Top-Ranked (TCS) | 1 (TCS) | +1.46% | **+1.07%** | **+0.86%** | $\infty$ |
| **Candidate 5** | Downside Gate | Risk Overlay ($\text{MAE} < -1.5\%$) | 7 Flagged | Defensive Filter | Defensive Filter | Defensive Filter | N/A |

---

## 4. Sector Concentration & Risk Exposures

The certified universe displays significant sector asymmetry:

$$\begin{aligned}
\text{Banking (40\%)} &: \text{AXISBANK, HDFCBANK, ICICIBANK, SBIN} \\
\text{Information Technology (20\%)} &: \text{INFY, TCS} \\
\text{FMCG (10\%)} &: \text{ITC} \\
\text{Industrials (10\%)} &: \text{LT} \\
\text{Energy (10\%)} &: \text{RELIANCE} \\
\text{Telecom (10\%)} &: \text{BHARTIARTL}
\end{aligned}$$

### Sector Drag Analysis
During the Cohort 1 holding period (`2026-10-19` to `2026-10-27`), the Banking sector suffered systemic sector-wide selling pressure:
- HDFCBANK: $-4.86\%$ net
- SBIN: $-3.33\%$ net
- AXISBANK: $-2.84\%$ net
- ICICIBANK: $+0.04\%$ net
- **Average Banking Net Return**: **$-2.75\%$**

Models with heavy positive banking exposure (Candidate 1 and Candidate 2 both favored AXISBANK) suffered severe drawdown, demonstrating that unhedged sector factor risk dominates idiosyncratic stock selection.

---

## 5. Benchmark Comparison & Alpha Expectancy

- **Benchmark Asset**: `NIFTY 50` Index.
- **Entry Reference (2026-10-19 Close)**: $24,780.00$.
- **Exit Reference (2026-10-27 Close)**: $24,710.00$.
- **Benchmark Holding Period Return**: **$-0.28\%$** ($-28\text{ bps}$).

### Active Alpha Spread ($R_{\text{net}} - R_{\text{benchmark}}$)
- **Candidate 1 (Ridge Equal-Weight Portfolio)**: $-0.46\% - (-0.28\%) = \mathbf{-0.18\%}$ (Underperformed benchmark).
- **Candidate 2 (Logistic Call: AXISBANK)**: $-2.84\% - (-0.28\%) = \mathbf{-2.56\%}$ (Severe underperformance).
- **Candidate 3 (HistGBM Equal-Weight Portfolio)**: $-0.46\% - (-0.28\%) = \mathbf{-0.18\%}$ (Underperformed benchmark).
- **Candidate 4 (Family E Call: TCS)**: $+1.07\% - (-0.28\%) = \mathbf{+1.35\%}$ (Outperformed benchmark).

**Economic Audit Conclusion**: Candidate 4 produced positive active return over the benchmark on this single instance, but its cross-sectional spread versus the top-performing market asset (BHARTIARTL $+5.13\%$ net) was $-4.06\%$. With a single realized sample, economic edge remains unconfirmed.
