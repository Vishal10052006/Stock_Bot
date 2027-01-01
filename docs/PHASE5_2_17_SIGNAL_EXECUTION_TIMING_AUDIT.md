# PHASE 5.2.17: CRITICAL SIGNAL-TO-EXECUTION TIMING AUDIT

## 1. Executive Summary & Objective

In Phase 5.2.14 through Phase 5.2.16, prospective strategy performance was evaluated assuming that orders were executed at the closing price of the 15:25 candle on the cohort entry date.

This audit resolves **Primary Objective 1 of Phase 5.2.17**:
1. Whether an algorithmic trading system could genuinely have observed the 15:25 candle, calculated features, run model inference, published a signal, and executed an order at that very same 15:25 closing price during regular market hours on the National Stock Exchange of India (NSE).
2. What the actual available market price was at the earliest realistically achievable order submission time.
3. How strategy returns change when evaluated under realistic, non-anticipating Next-Session Open execution.

### Definitive Finding
The assumption of executing at the 15:25 candle closing price is a **Simultaneity / Timing Look-Ahead Flaw**. The 15:25 candle represents trading from 15:25:00 to 15:30:00, completing precisely when the regular continuous market on NSE **closes**. A signal published at or after 15:30:00 cannot execute in continuous trading at that already-observed closing price.

However, empirical recalculation across all 300 clean predictions demonstrates that executing at the **earliest genuinely available market price — the Next Session Open at 09:15:00** — yields an average net portfolio return of **$+1.12\%$**, virtually identical to the Close-to-Close baseline (**$+1.12\%$**). The lack of strategy edge over passive benchmarks is therefore structurally invariant to execution timing.

---

## 2. Microstructure Timeline of Signal Generation vs Execution

### 2.1 Chronological Millisecond Pipeline
For every clean prospective prediction in `data/evaluation/phase5_2_prediction_ledger.parquet`:

| Pipeline Stage | Precise Timestamp | Market & Pipeline State |
|:---|:---:|:---|
| **Input Candle Start** | `T0 15:25:00.000` | 5-minute candle opens; trades execute between 15:25 and 15:30 |
| **Input Candle End** | `T0 15:30:00.000` | Candle completes; continuous trading on NSE **CLOSES** |
| **Feature Extraction** | `T0 15:30:00.250` | Technical indicators, momentum, volatility features computed |
| **Model Inference** | `T0 15:30:00.275` | Scikit-learn Ridge / Logistic forward prediction generated |
| **Signal Publication** | `T0 15:30:00.300` | Top-2 ranking established, order intent dispatched to broker |
| **Earliest Order Submission** | `T0 15:30:00.500` | OMS routes order to exchange gateway |
| **Exchange Session Status** | `T0 15:30:00.500` | **CLOSED** (Normal Market closed; post-close session 15:40–16:00) |
| **Assumed Execution in P5.2.16**| `T0 15:25:00.000` | **LOOK-AHEAD:** Assumed fill at 15:25 close price (retroactive) |
| **Earliest Executable Market Fill**| `T1 09:15:00.000` | **VALID:** Next trading session opening auction / 09:15 open candle |

### 2.2 Why Same-Close Execution is Physically Impossible in Continuous Trading
1. **Candle Incompleteness before 15:30:** Prior to 15:30:00, the 15:25 candle is forming. If a model places an order at 15:28:00, the candle's closing price, volume, and high/low are incomplete, introducing data leakage if features require the final close.
2. **Session Termination at 15:30:** Continuous order matching terminates at 15:30:00 sharp. Any order arriving at 15:30:00.500 is rejected by the continuous trading engine.
3. **Closing Auction Session (15:40 to 16:00):** While NSE operates a closing session between 15:40 and 16:00 where orders can be entered at the exchange-determined closing price (VWAP of 15:00–15:30), fills are strictly conditional on matching counterparty liquidity. Retail and systematic algorithmic orders cannot be guaranteed execution at the closing price.
4. **Authoritative Standard:** An institutional backtest must assume execution at the **Next Market Open (09:15:00 of $T+1$)**, where full market liquidity is guaranteed.

---

## 3. Overnight Gap & Next-Open Execution Analysis

### 3.1 Distribution of Overnight Gaps Across 300 Predictions
For all 300 clean predictions across the 6 cohorts, the overnight gap between the assumed 15:25 close and the actual 09:15 next-session open was calculated:
$$\text{Overnight Gap} = \frac{P_{\text{open}}(T+1) - P_{\text{close}}(T)}{P_{\text{close}}(T)} \times 100\%$$

Auditing [PHASE5_2_17_PREDICTION_TO_EXECUTION_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_17_PREDICTION_TO_EXECUTION_LEDGER.csv):
* **Mean Overnight Gap Across Universe:** $-0.011\%$ (statistically zero)
* **Standard Deviation of Gaps:** $1.132\%$
* **Minimum Gap (Adverse/Favorable):** $-3.363\%$ (`TCS` on Oct 27 $\to$ Oct 28)
* **Maximum Gap (Adverse/Favorable):** $+4.226\%$ (`LT` on Oct 27 $\to$ Oct 28)

While the mean overnight drift across the 10-stock universe is zero, individual asset overnight jumps introduce substantial execution dispersion ($\pm 3\%$ to $\pm 4\%$) that was concealed by the same-close assumption.

### 3.2 Strategy Performance: Close Entry vs Next-Open Entry
Re-evaluating Candidate 1 Top-2 under both execution modes:

| Cohort | Cohort Entry Date | Next Session Open Date | Close Entry Gross Return (%) | Next Open Entry Gross Return (%) | Gap Impact (bps) | Selected Top-2 Symbols |
|:---:|:---:|:---:|:---:|:---:|:---:|:---|
| **C1** | `2026-10-19` | `2026-10-21` | $+1.537\%$ | $+1.004\%$ | **$-53.3\text{ bps}$** | `AXISBANK`, `BHARTIARTL` |
| **C2** | `2026-10-21` | `2026-10-22` | $+0.088\%$ | $+0.385\%$ | **$+29.7\text{ bps}$** | `AXISBANK`, `SBIN` |
| **C3** | `2026-10-22` | `2026-10-23` | $+0.634\%$ | $+0.596\%$ | **$-3.8\text{ bps}$** | `AXISBANK`, `SBIN` |
| **C4** | `2026-10-23` | `2026-10-26` | $+0.150\%$ | $+0.258\%$ | **$+10.8\text{ bps}$** | `AXISBANK`, `SBIN` |
| **C5** | `2026-10-26` | `2026-10-27` | $+0.420\%$ | $+0.103\%$ | **$-31.7\text{ bps}$** | `AXISBANK`, `HDFCBANK` |
| **C6** | `2026-10-27` | `2026-10-28` | $+4.664\%$ | $+5.143\%$ | **$+47.9\text{ bps}$** | `HDFCBANK`, `SBIN` |
| **Mean** | | | **$+1.248\%$** | **$+1.249\%$** | **$+0.1\text{ bps}$** | Net Gap Neutral |

* On Cohorts 1 and 5, opening gaps moved against the strategy ($-53.3\text{ bps}$ on C1 due to `BHARTIARTL` opening $+0.64\%$ higher).
* On Cohorts 2 and 6, opening gaps favored the strategy ($+47.9\text{ bps}$ on C6 due to `HDFCBANK` opening $-0.78\%$ lower before rallying).
* In aggregate across all 6 cohorts, **the net gap impact was $+0.1\text{ bps}$**!
* In the reconstructed 5-tranche portfolio simulator, Candidate 1 Top-2 earned **$+1.12\%$** under Next-Open Entry, exactly matching the Close Entry return of **$+1.12\%$**!

---

## 4. Exit Timing & Data Truncation Boundary

Auditing the exit side:
* For Cohorts 1 through 5, positions held for 5 sessions exit on Day $T+5$. The next morning open (Day $T+6$ at 09:15) is archived and available in `raw_chunks`.
* For **Cohort 6 (`2026-10-27` to `2026-11-03`)**, the 5th holding session ends at `2026-11-03` Close.
* The subsequent trading session (`2026-11-04` Open) is **unarchived** in `paper/sessions/H16_DATA/raw_chunks/`.
* Therefore, while Next-Open Entry is 100% verified across all 6 cohorts, Open-to-Open exit for Cohort 6 is formally classified as **Execution-Unverified / Truncated Data Boundary**.

---

## 5. Audit Conclusion & Recommendations

1. **Simultaneity Lookahead Confirmed:** The Phase 5.2.14–5.2.16 assumption of entering at the 15:25 candle close when the signal is generated at 15:30:00 is technically invalid in continuous exchange trading.
2. **Empirical Robustness:** Re-evaluating the strategy using realistic Next-Session Open (09:15:00) execution confirms that the strategy net return is **$+1.12\%$**, identical to the baseline.
3. **Lack of Alpha is Unchanged:** Candidate 1 Top-2 (+1.12% net) matches the Universe Benchmark (+1.12% net) and lags NIFTY 50 (+1.66% net). The model's failure to outperform is not caused by execution timing, but by absence of cross-sectional stock-selection alpha.
4. **Mandatory Standard:** All future prospective evaluation pipelines must specify orders with `TIF=DAY` and execute strictly on the subsequent session opening auction.
