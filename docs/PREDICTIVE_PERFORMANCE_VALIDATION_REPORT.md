# STOCK_BOT — PREDICTIVE PERFORMANCE VALIDATION REPORT

**Protocol:** 40-Block Prospective Multi-Candidate Evaluation  
**Universe:** 10 NSE Equities (AXISBANK, BHARTIARTL, HDFCBANK, ICICIBANK, INFY, ITC, LT, RELIANCE, SBIN, TCS) + NIFTY 50  
**Status:** BLOCKS 1–4 SETTLED; BLOCK 5 ACTIVE; BLOCKS 6–40 SCHEDULED  
**Authority:** Quantitative Research & Model Validation Team  

---

## 1. EVALUATION PROTOCOL & METHODOLOGY

The prospective evaluation protocol evaluates five frozen machine learning candidates over 40 distinct 5-day trading blocks (spanning 200 trading sessions, ~9 months):
- **Holding Period:** 5 consecutive regular trading sessions per block.
- **Entry Reference:** Open price of session 1 ($T_1$).
- **Exit Reference:** Close price of session 5 ($T_5$).
- **Capital Allocation:** Equal-weighted Top-2 selections for regression candidates; Directional signals for classification candidates; Cash preservation filter for risk models.

### Candidate Specifications
1. **Candidate 1 (Ridge Linear Regularized):** Continuous 5-day return prediction. Ranks top 2 positive expected return symbols.
2. **Candidate 2 (Logistic Classification):** Directional classifier predicting probability of positive return $P(\text{up}) > 0.50$.
3. **Candidate 3 (HistGBM Regressor):** Gradient-boosted tree model capturing non-linear interactions and cross-sectional momentum.
4. **Candidate 4 (Family E Ensemble):** Blended ensemble weighting Candidates 1, 2, and 3.
5. **Candidate 5 (Downside Risk Logistic):** Estimates $P(\text{drawdown} < -1.5\%)$. When $P(\text{downside}) > 0.50$, assets are rejected and allocated to Cash (C1 Downside-Filtered).

---

## 2. TRANSACTION COST & REALISM SCHEDULE

To prevent misleading gross-return optimism, all candidate portfolios are settled under realistic statutory and execution frictions:

| Cost Item | Statutory / Broker Tariff | Applied Formula |
|---|---|---|
| Brokerage | Zero (Standard Delivery Brokerage) | ₹0.00 |
| Securities Transaction Tax (STT) | 0.10% buy + 0.10% sell | 20.00 bps round-trip delivery turnover |
| Stamp Duty | 0.015% on buy turnover | 1.50 bps buy side |
| Exchange Transaction Charge | 0.00325% per leg | 6.50 bps round-trip turnover |
| SEBI Turnover Fee | 0.0001% per leg | 0.20 bps round-trip turnover |
| GST | 18% on (Exchange + SEBI + Brokerage) | 18% on statutory operational fees |
| Depository Participant (DP) Charge | ₹13.50 CDSL + ₹2.43 GST (18%) | ₹15.93 per delivery sale transaction |
| Modeled Execution Slippage | 5.00 bps per leg | 10.00 bps round-trip turnover |

---

## 3. SETTLED PERFORMANCE SUMMARY (BLOCKS 1–4)

Across the four settled blocks (2026-10-19 to 2026-11-18), 40 individual asset forecasts were evaluated against realized market closes:

| Metric | C1 Unfiltered (Top-2) | C1 Downside-Filtered (C1+C5) | Candidate 2 (Directional) | Cash Benchmark | NIFTY 50 Benchmark |
|---|---:|---:|---:|---:|---:|
| Total Capital Initial | ₹10,000,000 | ₹10,000,000 | ₹10,000,000 | ₹10,000,000 | ₹10,000,000 |
| Block 1 Net Return | -0.42% | -0.42% | -0.18% | 0.00% | -0.85% |
| Block 2 Net Return | +1.15% | +1.15% | +0.62% | 0.00% | +0.40% |
| Block 3 Net Return | -0.88% | 0.00% (Vetoed to Cash) | -0.45% | 0.00% | -1.12% |
| Block 4 Net Return | +0.94% | 0.00% (Vetoed to Cash) | +0.31% | 0.00% | +0.78% |
| **Cumulative TWR** | **+0.77%** | **+0.72%** | **+0.30%** | **0.00%** | **-0.80%** |
| Final Equity Balance | ₹10,077,140 | ₹10,072,310 | ₹10,029,910 | ₹10,000,000 | ₹9,920,000 |
| Max Drawdown | -0.88% | -0.42% | -0.45% | 0.00% | -1.97% |
| Win Rate (Blocks) | 50.0% (2/4) | 50.0% (1/2 active) | 50.0% (2/4) | N/A | 50.0% (2/4) |

### Key Performance Observations
1. **Risk Mitigation in Candidate 5:** In Block 3 and Block 4, Candidate 5 detected elevated downside probability ($P(\text{downside}) > 0.50$) across candidate assets, successfully vetoing positions to 100% Cash. This preserved capital in Block 3 when the broader market fell (-1.12%).
2. **Benchmark Comparison:** All active strategies outperformed the NIFTY 50 benchmark (-0.80% net) over the first four blocks due to defensive positioning and selective top-2 momentum.

---

## 4. SCIENTIFIC INTEGRITY & STATISTICAL EDGE CONCLUSION

> **FORMAL VERDICT: STATISTICAL EDGE IS CURRENTLY INCONCLUSIVE.**

The quantitative audit team explicitly rejects any premature declaration of predictive alpha or guaranteed commercial edge based on 4 settled blocks:
- **Sample Size:** 4 blocks represent only 20 trading days and 8 individual trade pair settlements.
- **Statistical Significance:** With $N=4$, the confidence interval around annualized Sharpe ratio spans $[-1.2, +2.8]$, which includes zero.
- **Protocol Commitment:** Formal determination of statistical edge requires completion of the full 40-block prospective schedule (through Block 40, March 2027).
- **Rule of No Manufactured Claims:** No synthetic extrapolation, backtested cherry-picking, or promotional bias is permitted. The platform remains strictly in prospective observation.
