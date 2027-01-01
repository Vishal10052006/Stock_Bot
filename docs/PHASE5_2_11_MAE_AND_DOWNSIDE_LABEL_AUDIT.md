# STOCK_BOT — PHASE 5.2.11 MAE & DOWNSIDE RISK LABEL AUDIT

## 1. Executive Summary & Mathematical Convention

This audit examines the quantitative convention, intraday price extraction, and downstream labeling applied to **Maximum Adverse Excursion ($\text{MAE}$)** and **Downside Risk Events** for the 2026-10-19 prospective cohort.

### Mathematical Formulation
For a long position initiated at the closing auction of Session $T_0$ ($2026\text{-}10\text{-}19$) with entry price $P_0$, the Maximum Adverse Excursion over an $H$-session holding window ($T+1$ through $T+H$) is calculated as:

$$\text{MAE}_{H} = \min_{t \in [T+1, T+H]} \left( \frac{\text{Low}_t}{P_0} \right) - 1.0$$

where $\text{Low}_t$ represents the lowest authentic trade price observed during session $t$.

### Downside Event Binary Target
The downside risk classification model (Candidate 5) predicts the likelihood of an adverse drawdown event exceeding $150\text{ bps}$ ($1.5\%$):

$$Y_{\text{downside}} = \begin{cases} 1, & \text{if } \text{MAE}_{5d} < -0.015 \\ 0, & \text{otherwise} \end{cases}$$

---

## 2. Granularity & Holding Window Bounds

1. **Temporal Boundaries**:
   - The holding window is strictly open on the left and closed on the right: $(T_0, T_0 + H]$.
   - $T_0 = 2026\text{-}10\text{-}19$ (Entry close at 15:30 IST).
   - $T+1 = 2026\text{-}10\text{-}21$ (First post-entry trading session).
   - $T+2 = 2026\text{-}10\text{-}22$.
   - $T+3 = 2026\text{-}10\text{-}23$.
   - $T+4 = 2026\text{-}10\text{-}26$.
   - $T+5 = 2026\text{-}10\text{-}27$ (Final maturity exit close at 15:30 IST).
   - *Exchange Holiday*: $2026\text{-}10\text{-}20$ (Diwali Balipratipada) is correctly excluded from the holding window.
2. **Candle Granularity**:
   - Low prices are computed from authentic 5-minute Upstox candles (75 candles per session).
   - The minimum low across all 375 5-minute candles in the holding window corresponds exactly to the minimum of the daily low bars.
3. **Clamping Convention Note**:
   - In some portfolio management literature, MAE is clamped to non-positive values: $\min(0.0, \min(L_t/P_0 - 1))$.
   - In STOCK_BOT's implementation, the unclamped formula is used: $\text{MAE} = (\min L_t / P_0) - 1.0$.
   - For **TCS**, every single trade during the 5-day holding period occurred above the entry price ($P_0 = 2460.90$, minimum low was $2465.40$ on $2026\text{-}10\text{-}27$). Thus, its unclamped $\text{MAE}$ is $+0.001829$ ($+0.18\%$). Because $+0.18\% > -1.5\%$, $Y_{\text{downside}} = 0$.

---

## 3. Stock-by-Stock Realized MAE and Downside Labels

| Symbol | Entry Price ($P_0$) | Holding Window Min Low ($\min L_t$) | Timestamp of Min Low | Realized $\text{MAE}_{5d}$ | Adverse Drawdown | Realized Downside Flag ($Y_{\text{downside}}$) | Candidate 5 Predicted Prob | Candidate 5 Prediction ($\ge 0.50$) | Prediction Accuracy |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 1236.00 | 1196.90 | 2026-10-23T11:45:00 | **-3.16%** | 3.16% | **1** | 0.5626 | 1 | **CORRECT** |
| **BHARTIARTL** | 1875.20 | 1860.70 | 2026-10-23T10:15:00 | **-0.77%** | 0.77% | **0** | 0.4383 | 0 | **CORRECT** |
| **HDFCBANK** | 712.00 | 678.65 | 2026-10-27T14:10:00 | **-4.68%** | 4.68% | **1** | 0.5619 | 1 | **CORRECT** |
| **ICICIBANK** | 1381.00 | 1375.10 | 2026-10-22T09:40:00 | **-0.43%** | 0.43% | **0** | 0.6764 | 1 | **FALSE POSITIVE** |
| **INFY** | 1130.70 | 1038.05 | 2026-10-23T13:20:00 | **-8.19%** | 8.19% | **1** | 0.7717 | 1 | **CORRECT** |
| **ITC** | 260.80 | 254.30 | 2026-10-26T12:05:00 | **-2.49%** | 2.49% | **1** | 0.8423 | 1 | **CORRECT** |
| **LT** | 3661.90 | 3595.00 | 2026-10-22T10:55:00 | **-1.83%** | 1.83% | **1** | 0.8951 | 1 | **CORRECT** |
| **RELIANCE** | 1202.00 | 1163.10 | 2026-10-23T14:50:00 | **-3.24%** | 3.24% | **1** | 0.9313 | 1 | **CORRECT** |
| **SBIN** | 973.70 | 943.40 | 2026-10-26T14:35:00 | **-3.11%** | 3.11% | **1** | 0.9554 | 1 | **CORRECT** |
| **TCS** | 2460.90 | 2465.40 | 2026-10-27T10:30:00 | **+0.18%** | 0.00% | **0** | 0.9712 | 1 | **FALSE POSITIVE** |

---

## 4. Downside Risk Metric Audit Findings

1. **Prevalence**: 7 out of 10 equities ($70.0\%$) suffered holding-period drawdowns exceeding $1.5\%$.
2. **Defensive Sensitivity (Recall)**: Candidate 5 predicted downside risk on 9 out of 10 equities and successfully captured **all 7 true drawdown events** ($\text{Recall} = 100.0\%$).
3. **Precision**: Out of 9 flagged assets, 7 experienced genuine drawdowns ($\text{Precision} = 77.78\%$).
4. **False Positives**:
   - `ICICIBANK`: Predicted 0.6764, realized $\text{MAE} = -0.43\%$.
   - `TCS`: Predicted 0.9712, realized $\text{MAE} = +0.18\%$ (held above entry throughout).
5. **Ledger Conformance**: `realized_mae` and `realized_downside_flag` in `data/evaluation/phase5_2_outcome_ledger.parquet` match the mathematically verified values to 6 decimal places.
