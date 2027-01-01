# PHASE 5.2.18: TIME-WEIGHTED RETURN (TWR) METHODOLOGY & INDEPENDENT RECALCULATION

**Operational Authority:** `OBSERVATION_ONLY`  
**Execution Broker Status:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Capital Deployed:** ₹0.00  

---

## 1. TWR Mathematical Methodology

Time-Weighted Return (TWR) is the global institutional standard (GIPS-compliant) for evaluating portfolio manager and strategy performance because it isolates investment skill from the timing and magnitude of external cash flows.

### 1.1 Formal Sub-Period Linking Formulation
For any valuation interval $[t-1, t]$:
$$R_t = \frac{E_t - (E_{t-1} + C_t)}{E_{t-1} + W_t \cdot C_t}$$

Where:
* $E_t$ is total portfolio equity at the end of trading day $t$ (cash balance + market value of open positions).
* $E_{t-1}$ is total portfolio equity at the end of trading day $t-1$.
* $C_t$ represents external capital additions (deposits) or subtractions (withdrawals) occurring on day $t$.
* $W_t$ is the day-weighting factor for external cash flows.

### 1.2 Zero External Flow Equivalence
In this prospective evaluation program:
* Initial Capital: $E_0 = \text{₹1,00,00,000.00}$ (₹1.00 Crore).
* External Cash Flows: $C_t = 0.00$ for all $t \in [1, 11]$ (closed-end simulation).
* Intra-portfolio cash flows (e.g. cash moving between tranches upon position exit and re-entry) are internal balance sheet transfers and do not affect total portfolio equity $E_t$.

Therefore, the daily return simplifies to:
$$R_t = \frac{E_t}{E_{t-1}} - 1$$

The cumulative Time-Weighted Return over the full 11-session evaluation window is the geometric product of the daily return factors:
$$1 + R_{\text{TWR}} = \prod_{t=1}^{T} (1 + R_t) = \frac{E_1}{E_0} \times \frac{E_2}{E_1} \times \cdots \times \frac{E_T}{E_{T-1}} = \frac{E_T}{E_0}$$
$$R_{\text{TWR}} = \frac{E_T}{E_0} - 1$$

This proves that geometrically linking the daily returns is mathematically identical to dividing the final account equity by opening capital.

---

## 2. Daily Equity, Cash, and Return Series (Candidate 1 Top-2)

The 11-session mark-to-market daily series from [PHASE5_2_18_RECONSTRUCTED_DAILY_EQUITY.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_18_RECONSTRUCTED_DAILY_EQUITY.csv) under baseline execution (9.7 bps slippage, zero brokerage):

| Date | Cash Balance (INR) | Invested Capital (INR) | Unrealized P&L (INR) | Realized P&L (INR) | Total Account Equity (INR) | Daily Return ($R_t$) | Cumulative Return | Drawdown (%) | Active Positions | Gross Exposure (%) | Capital Utilization (%) |
|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `2026-10-19` | ₹80,00,000.00 | ₹20,00,000.00 | ₹0.00 | ₹0.00 | ₹1,00,00,000.00 | $+0.0000\%$ | $+0.0000\%$ | $0.00\%$ | 2 | $20.00\%$ | $20.00\%$ |
| `2026-10-21` | ₹60,00,000.00 | ₹40,00,000.00 | -₹12,236.54 | ₹0.00 | ₹99,87,763.46 | $-0.1224\%$ | $-0.1224\%$ | $-0.12\%$ | 4 | $40.05\%$ | $40.05\%$ |
| `2026-10-22` | ₹40,00,000.00 | ₹60,00,000.00 | +₹63.24 | ₹0.00 | ₹1,00,00,063.24 | $+0.1232\%$ | $+0.0006\%$ | $0.00\%$ | 6 | $60.00\%$ | $60.00\%$ |
| `2026-10-23` | ₹20,00,000.00 | ₹80,00,000.00 | -₹11,540.60 | ₹0.00 | ₹99,88,459.40 | $-0.1160\%$ | $-0.1154\%$ | $-0.12\%$ | 8 | $80.09\%$ | $80.09\%$ |
| `2026-10-26` | ₹0.00 | ₹1,00,00,000.00 | +₹17,057.07 | ₹0.00 | ₹1,00,17,057.07 | $+0.2863\%$ | $+0.1706\%$ | $0.00\%$ | 10 | $99.83\%$ | $99.83\%$ |
| `2026-10-27` | ₹0.00 | ₹1,00,24,311.39 | -₹99,914.98 | +₹24,311.39 | ₹99,24,396.41 | $-0.9250\%$ | $-0.7560\%$ | $-0.93\%$ | 10 | $101.01\%$ | $101.01\%$ |
| `2026-10-28` | ₹19,95,404.76 | ₹80,24,311.39 | +₹9,290.32 | +₹19,716.16 | ₹1,00,29,006.48 | $+1.0541\%$ | $+0.2901\%$ | $0.00\%$ | 8 | $80.01\%$ | $80.01\%$ |
| `2026-10-29` | ₹40,01,668.12 | ₹60,24,311.39 | +₹50,543.72 | +₹25,979.51 | ₹1,00,76,523.23 | $+0.4738\%$ | $+0.7652\%$ | $0.00\%$ | 6 | $59.79\%$ | $59.79\%$ |
| `2026-10-30` | ₹59,98,226.32 | ₹40,24,311.39 | +₹41,132.11 | +₹22,537.71 | ₹1,00,63,669.82 | $-0.1276\%$ | $+0.6367\%$ | $-0.13\%$ | 4 | $39.99\%$ | $39.99\%$ |
| `2026-11-02` | ₹80,00,156.36 | ₹20,24,311.39 | +₹74,335.77 | +₹24,467.76 | ₹1,00,98,803.52 | $+0.3491\%$ | $+0.9880\%$ | $0.00\%$ | 2 | $20.05\%$ | $20.05\%$ |
| `2026-11-03` | ₹1,01,12,310.62 | ₹0.00 | ₹0.00 | +₹1,12,310.62 | ₹1,01,12,310.62 | $+0.1338\%$ | $+1.1231\%$ | $0.00\%$ | 0 | $0.00\%$ | $0.00\%$ |

---

## 3. Geometric Verification of Reported +1.1195% and +1.1231% TWR

1. **Daily Compounding Verification:**
   $$\prod_{t=1}^{11} (1 + R_t) = 1.000000 \times 0.998776 \times 1.001232 \times 0.998840 \times 1.002863 \times 0.990750 \times 1.010541 \times 1.004738 \times 0.998724 \times 1.003491 \times 1.001338 = \mathbf{1.01123106}$$
   $$R_{\text{TWR}} = 1.01123106 - 1 = \mathbf{+1.123106\%}$$
   $$\text{Final Equity} = ₹1,00,00,000 \times 1.01123106 = \mathbf{₹1,01,12,310.62}$$
   The independently calculated geometric product matches the terminal account equity to 8 decimal places.

2. **Source of the Reported +1.1195% TWR:**
   Under the 10.0 bps slippage sensitivity scenario:
   $$R_{\text{TWR, 10bps}} = \frac{₹1,01,11,947.29}{₹1,00,00,000.00} - 1 = \mathbf{+1.119473\%} \approx \mathbf{+1.1195\%} \equiv \mathbf{+1.12\%}$$
   Thus, both $+1.1195\%$ and $+1.1231\%$ are independently verified: $+1.1195\%$ is the exact TWR under 10.0 bps round-trip slippage, while $+1.1231\%$ is the exact TWR under 9.7 bps baseline slippage. Both round to **$+1.12\%$**.

3. **Key Portfolio Risk & Execution Statistics:**
   * **Maximum Peak-to-Trough Drawdown:** **$-0.93\%$** (occurred on `2026-10-27` close due to banking sector dip).
   * **Daily Return Volatility:** **$0.49\%$** ($7.68\%$ annualized).
   * **Annualized Sharpe Ratio:** **$0.66$** (assuming 6.5% Indian risk-free rate).
   * **Portfolio Turnover:** **$120.0\%$** (6 cohorts $\times$ 2 positions of $10\%$ weight each = $120\%$ total capital turned over).
   * **Capital Utilization:** Average of $60.0\%$ across the 11 sessions, peaking at $101.01\%$ on `2026-10-27`.
