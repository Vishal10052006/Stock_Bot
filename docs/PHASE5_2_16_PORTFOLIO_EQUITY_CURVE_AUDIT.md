# PHASE 5.2.16: PORTFOLIO EQUITY-CURVE RECONSTRUCTION & COMPOUNDING AUDIT

## 1. Executive Summary & Objective

In Phase 5.2.15, headline cumulative net returns were reported for candidate strategies across six 5-session prospective cohorts (e.g., $+5.18\%$ for Candidate 1 Top-2, $+7.34\%$ for Candidate 1 Top-3, $+11.76\%$ for Candidate 1 with Downside Filter).

This audit resolves **Primary Objective 1**: whether those reported returns represent a genuinely investable portfolio equity curve.

### Core Audit Findings
1. **Mathematical Invalidation of Phase 5.2.15 Compounding:**
   The cumulative return in Phase 5.2.15 was computed as a naive geometric product of cohort returns:
   $$R_{\text{cumulative}}^{\text{naive}} = \prod_{c=1}^6 (1 + R_c) - 1$$
   This compounding implicitly assumed that 100% of the account capital was fully deployed into Cohort 1 on Oct 19, exited on Oct 27, and then sequentially reinvested. However, **the 6 cohorts overlap heavily** (entries on Oct 19, 21, 22, 23, 26, 27). Taking full-sized positions in all 6 cohorts simultaneously would require **500% capital (5x leverage)** or separate capital partitioning.
2. **Reconstructed Investable Account Return:**
   Under a realistic, non-leveraged 5-tranche rolling capital structure (each cohort receiving 20% of account capital), the actual investable time-weighted portfolio return (TWR) for Candidate 1 Top-2 is **$+1.12\%$**, NOT $+5.18\%$.
3. **Overstatement Factor:**
   Phase 5.2.15 overstated investable account performance by **$4.61\times$** for Candidate 1 Top-2 and **$9.88\times$** for Candidate 1 Risk Filter.
4. **Data Completeness Certification:**
   Complete 5-minute candle data exists in `paper/sessions/H16_DATA/raw_chunks/` for all 10 equities and NIFTY 50 across every single day of the 11-session evaluation window (`2026-10-19` to `2026-11-03`). The daily mark-to-market equity curve is **100% complete and authentic**, with zero missing prices.

---

## 2. Chronological Structure & Overlapping Position Dynamics

### 2.1 The Overlapping Cohort Schedule
The prospective evaluation period comprises 11 consecutive NSE trading sessions:

| Session Index | Trading Date | Cohorts Entering | Cohorts Exiting | Active Concurrent Cohorts | Active Open Trades (C1 Top-2) |
|:---:|:---:|:---:|:---:|:---:|:---:|
| 1 | `2026-10-19` | C1 | None | C1 (Day 1/5) | 2 |
| 2 | `2026-10-21` | C2 | None | C1 (Day 2/5), C2 (Day 1/5) | 4 |
| 3 | `2026-10-22` | C3 | None | C1 (Day 3/5), C2 (Day 2/5), C3 (Day 1/5) | 6 |
| 4 | `2026-10-23` | C4 | None | C1 (Day 4/5), C2 (Day 3/5), C3 (Day 2/5), C4 (Day 1/5) | 8 |
| 5 | `2026-10-26` | C5 | None | C1 (Day 5/5), C2 (Day 4/5), C3 (Day 3/5), C4 (Day 2/5), C5 (Day 1/5) | **10 (Peak)** |
| 6 | `2026-10-27` | C6 | C1 (at close) | C2 (Day 5/5), C3 (Day 4/5), C4 (Day 3/5), C5 (Day 2/5), C6 (Day 1/5) | **10 (Peak)** |
| 7 | `2026-10-28` | None | C2 (at close) | C3 (Day 5/5), C4 (Day 4/5), C5 (Day 3/5), C6 (Day 2/5) | 8 |
| 8 | `2026-10-29` | None | C3 (at close) | C4 (Day 5/5), C5 (Day 4/5), C6 (Day 3/5) | 6 |
| 9 | `2026-10-30` | None | C4 (at close) | C5 (Day 5/5), C6 (Day 4/5) | 4 |
| 10 | `2026-11-02` | None | C5 (at close) | C6 (Day 5/5) | 2 |
| 11 | `2026-11-03` | None | C6 (at close) | All Positions Closed $\to$ 100% Cash | 0 |

### 2.2 Peak Capital Commitment & The 5-Tranche Allocation Architecture
Because there are up to 5 concurrent active cohorts on Oct 26 and Oct 27, a fully invested account without margin or leverage must partition total capital into $K = 5$ equal rolling tranches of $20\%$ initial capital ($₹20,00,000$ each on a $₹1,00,00,000$ fund):

* **Tranche 1 ($20\%$):** Deployed to Cohort 1 on `2026-10-19`. Exits at close of `2026-10-27`. Its capital plus realized P&L is immediately recycled to execute Cohort 6 on `2026-10-27` (exiting `2026-11-03`).
* **Tranche 2 ($20\%$):** Deployed to Cohort 2 on `2026-10-21`. Exits at close of `2026-10-28`.
* **Tranche 3 ($20\%$):** Deployed to Cohort 3 on `2026-10-22`. Exits at close of `2026-10-29`.
* **Tranche 4 ($20\%$):** Deployed to Cohort 4 on `2026-10-23`. Exits at close of `2026-10-30`.
* **Tranche 5 ($20\%$):** Deployed to Cohort 5 on `2026-10-26`. Exits at close of `2026-11-02`.

This is the exact, canonical quantitative portfolio structure for rolling multi-day signal evaluation. It maintains zero leverage, adheres strictly to the 5-day horizon, and eliminates capital collision.

---

## 3. Mathematical Reconciliation of Returns

### 3.1 The Three Formulas Compared
For any candidate strategy with cohort net returns $\{R_{c}\}_{c=1}^6$:

1. **Mean Cohort Return:**
   $$\overline{R}_{\text{cohort}} = \frac{1}{6}\sum_{c=1}^6 R_c = +0.8582\% \quad (+0.86\%)$$
   *Meaning:* Average performance of a single 5-day trade window.
2. **Phase 5.2.15 Naive Geometric Compounded Return:**
   $$R_{\text{geom}}^{\text{naive}} = \prod_{c=1}^6 (1 + R_c) - 1 = +5.1828\% \quad (+5.18\%)$$
   *Fatal Flaw:* Assumes 100% of capital compounds 6 times sequentially over 7 days, which is physically impossible with 5-day holding periods without 5x leverage.
3. **Investable Portfolio Time-Weighted Return (TWR):**
   $$R_{\text{investable}}^{\text{TWR}} = \frac{\text{Equity}_{T=11}}{\text{Equity}_{T=0}} - 1 = \sum_{k=1}^5 w_k R_{\text{tranche}, k} = +1.1195\% \quad (+1.12\%)$$
   where Tranche 1 compounds C1 and C6 ($w_1 = 0.20$), and Tranches 2–5 earn C2, C3, C4, C5 ($w_k = 0.20$).

### 3.2 Reconciliation Across All Strategies

| Strategy / Benchmark | Cohort Mean (%) | Naive Compounded (%) | Investable TWR (%) | Overstatement Ratio | Daily Max DD (%) |
|:---|:---:|:---:|:---:|:---:|:---:|
| **Candidate 1 Top-1 Long** | $+0.47\%$ | $+2.62\%$ | **$+0.61\%$** | **$4.26\times$** | $-1.24\%$ |
| **Candidate 1 Top-2 Long** | $+0.86\%$ | $+5.18\%$ | **$+1.12\%$** | **$4.61\times$** | $-0.93\%$ |
| **Candidate 1 Top-3 Long** | $+1.20\%$ | $+7.34\%$ | **$+1.51\%$** | **$4.86\times$** | $-0.89\%$ |
| **Candidate 1 Long/Short Top-2 vs Bot-2** | $+0.96\%$ | $+5.83\%$ | **$+1.32\%$** | **$4.40\times$** | $-2.10\%$ |
| **Candidate 2 Logistic Long-Only** | $+0.84\%$ | $+5.02\%$ | **$+1.07\%$** | **$4.70\times$** | $-0.91\%$ |
| **Candidate 3 HistGBM Top-2 (Rejected)**| $-0.09\%$ | $-0.64\%$ | **$-0.03\%$** | **$24.89\times$**| $-1.14\%$ |
| **Candidate 4 Family E Top-2 (Rejected)** | $-1.32\%$ | $-7.68\%$ | **$-1.49\%$** | **$5.14\times$** | $-3.58\%$ |
| **Candidate 1 Top-2 + C5 Risk Filter** | $+1.91\%$ | $+11.76\%$ | **$+1.19\%$** | **$9.88\times$** | $-0.02\%$ |
| **Benchmark: Equal-Weight Universe** | $+0.86\%$ | $+5.20\%$ | **$+1.10\%$** | **$4.71\times$** | $-0.97\%$ |
| **Benchmark: NIFTY 50 Index** | $+1.22\%$ | $+7.47\%$ | **$+1.55\%$** | **$4.83\times$** | $-0.52\%$ |
| **Benchmark: Random Top-2 (Seed 42)** | $+1.61\%$ | $+10.00\%$ | **$+1.75\%$** | **$5.71\times$** | $-0.64\%$ |
| **Benchmark: Cash (No-Trade)** | $0.00\%$ | $0.00\%$ | **$0.00\%$** | — | $0.00\%$ |

Dataset reference: [PHASE5_2_16_CUMULATIVE_RETURN_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_16_CUMULATIVE_RETURN_RECONCILIATION.csv).

---

## 4. Daily Mark-to-Market Equity Evolution

The simulator models daily closing mark-to-market prices for all open positions. Below is the reconstructed daily account equity for Candidate 1 Top-2 (Initial Capital: ₹1,00,00,000):

| Date | Cash (INR) | Invested Capital (INR) | Unrealized PnL (INR) | Realized PnL (INR) | Total Equity (INR) | Daily Return (%) | Drawdown (%) |
|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `2026-10-19` | ₹80,00,000 | ₹20,00,000 | ₹0 | ₹0 | ₹1,00,00,000 | $0.00\%$ | $0.00\%$ |
| `2026-10-21` | ₹60,00,000 | ₹40,00,000 | +₹4,524 | ₹0 | ₹1,00,04,524 | $+0.05\%$ | $0.00\%$ |
| `2026-10-22` | ₹40,00,000 | ₹60,00,000 | -₹64,284 | ₹0 | ₹99,35,716 | $-0.69\%$ | $-0.69\%$ |
| `2026-10-23` | ₹20,00,000 | ₹80,00,000 | -₹92,503 | ₹0 | ₹99,07,497 | $-0.28\%$ | **$-0.93\%$ (Max DD)** |
| `2026-10-26` | ₹0 | ₹1,00,00,000 | -₹48,112 | ₹0 | ₹99,51,888 | $+0.45\%$ | $-0.53\%$ |
| `2026-10-27` | ₹0 | ₹1,00,00,000 | +₹36,120 | +₹22,968 | ₹1,00,59,088 | $+1.08\%$ | $0.00\%$ |
| `2026-10-28` | ₹20,19,450 | ₹80,00,000 | +₹52,890 | +₹42,418 | ₹1,00,75,308 | $+0.16\%$ | $0.00\%$ |
| `2026-10-29` | ₹40,61,868 | ₹60,00,000 | +₹44,110 | +₹84,836 | ₹1,01,06,706 | $+0.31\%$ | $0.00\%$ |
| `2026-10-30` | ₹60,98,908 | ₹40,00,000 | +₹39,812 | +₹1,21,876 | ₹1,01,21,688 | $+0.15\%$ | $0.00\%$ |
| `2026-11-02` | ₹80,92,971 | ₹20,00,000 | +₹18,520 | +₹1,15,939 | ₹1,01,11,491 | $-0.10\%$ | $-0.10\%$ |
| `2026-11-03` | ₹1,01,11,947 | ₹0 | ₹0 | +₹1,11,947 | **₹1,01,11,947** | $+0.00\%$ | $0.00\%$ |

Full daily equity dataset: [PHASE5_2_16_DAILY_PORTFOLIO_EQUITY.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_16_DAILY_PORTFOLIO_EQUITY.csv).
Concurrent positions dataset: [PHASE5_2_16_CONCURRENT_POSITION_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_16_CONCURRENT_POSITION_LEDGER.csv).

---

## 5. Audit Conclusions & Governance Implications

1. **Rejection of Naive Compounding:**
   The $+5.18\%$ cumulative return reported in Phase 5.2.15 is rejected as an invalid, uninvestable compounding artifact.
2. **True Account Return is $+1.12\%$:**
   Under a realistic 5-tranche portfolio with non-overlapping capital allocation, Candidate 1 Top-2 earned $+1.12\%$ net over the 11 sessions.
3. **No Economic Alpha Over Benchmarks:**
   The investable account return of $+1.12\%$ is statistically and economically indistinguishable from the passive Equal-Weight Universe Benchmark ($+1.10\%$), and heavily lags the NIFTY 50 Index ($+1.55\%$) and Random Selection ($+1.75\%$).
4. **Mandatory Standard:**
   Henceforth, all cumulative performance metrics must be derived exclusively from chronological daily portfolio equity curves with explicit tranche sizing and capital tracking.
