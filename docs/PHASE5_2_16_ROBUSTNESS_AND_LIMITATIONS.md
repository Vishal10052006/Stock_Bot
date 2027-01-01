# PHASE 5.2.16: STATISTICAL ROBUSTNESS, CAPITAL ALLOCATION & SAMPLE LIMITATIONS

## 1. Executive Summary & Objective

This audit synthesizes the statistical, structural, and capital constraints governing the prospective performance results across Phase 5.2.14, Phase 5.2.15, and Phase 5.2.16.

While Candidate 1 demonstrates a statistically positive cross-sectional Information Coefficient ($\text{Rank IC} = +0.2081$), translating that predictive correlation into an investable strategy equity curve exposes four critical limitations:
1. **Compounding Overstatement:** Naive compounding in Phase 5.2.15 inflated perceived returns by $4.6\times$ ($+5.18\%$ naive vs $+1.12\%$ investable).
2. **Capital Drag & Overlapping Sizing:** In a non-leveraged 5-tranche portfolio, capital utilization is constrained to $20\%$ per cohort, dampening portfolio returns.
3. **Severe Sector Concentration:** $91.67\%$ allocation to Banking reveals that strategy returns reflect Indian banking beta rather than idiosyncratic stock-picking skill.
4. **Sample Insufficiency:** With only 7 distinct calendar entry sessions ($T_{\text{eff}} \approx 1.8$ independent blocks), statistical significance cannot be established. The $T \ge 40$ non-overlapping temporal-block gate remains firmly closed.

---

## 2. Capital Utilization, Exposure & Cash Drag

### 2.1 The Cash Drag Reality in Rolling Portfolios
In Phase 5.2.15, each cohort's return was treated as if $100\%$ of account capital earned that return. In reality:
* An investor starting on `2026-10-19` with ₹1,00,00,000 deploys ₹20,00,000 to Cohort 1 ($20\%$ invested, $80\%$ cash).
* On `2026-10-21`, another ₹20,00,000 is deployed ($40\%$ invested, $60\%$ cash).
* Full $100\%$ capital utilization is only reached on Day 5 (`2026-10-26`), lasting for exactly two sessions before tranches begin unwinding.

Auditing the reconstructed daily portfolio equity ([PHASE5_2_16_DAILY_PORTFOLIO_EQUITY.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_16_DAILY_PORTFOLIO_EQUITY.csv)):

| Strategy | Average Gross Exposure (%) | Average Cash Balance (%) | Peak Exposure (%) | Peak Capital Needed |
|:---|:---:|:---:|:---:|:---:|
| **Candidate 1 Top-1 Long** | $60.0\%$ | $40.0\%$ | $100.0\%$ | ₹1,00,00,000 (1x) |
| **Candidate 1 Top-2 Long** | $60.0\%$ | $40.0\%$ | $100.0\%$ | ₹1,00,00,000 (1x) |
| **Candidate 1 Top-3 Long** | $60.0\%$ | $40.0\%$ | $100.0\%$ | ₹1,00,00,000 (1x) |
| **Candidate 1 Long/Short** | $60.0\%$ | $40.0\%$ | $100.0\%$ | Theoretical (125% margin ignored) |
| **Candidate 2 Logistic Long** | $60.0\%$ | $40.0\%$ | $100.0\%$ | ₹1,00,00,000 (1x) |
| **Candidate 1 + C5 Risk Filter** | **$18.2\%$** | **$81.8\%$** | **$40.0\%$** | High cash drag |
| **Benchmark: Equal-Weight Universe**| $60.0\%$ | $40.0\%$ | $100.0\%$ | ₹1,00,00,000 (1x) |
| **Benchmark: NIFTY 50 Index** | $60.0\%$ | $40.0\%$ | $100.0\%$ | ₹1,00,00,000 (1x) |

* Across all rolling strategies evaluated under the 5-tranche framework, average invested exposure was **$60.0\%$**, with **$40.0\%$ held in cash reserves** on average across the 11-day window.
* For the Candidate 5 Risk Filter strategy, defensive vetoes reduced average capital utilization to just **$18.2\%$**, leaving $81.8\%$ in cash. While it avoided drawdowns (Max DD $-0.02\%$), it missed substantial market upside.

---

## 3. Comparative Benchmark Alignment

To conduct a fair, scientific comparison, all strategies and benchmarks were evaluated under **identical capital allocation rules** (5 tranches of 20% capital, identical entry/exit dates):

| Strategy / Benchmark | Investable Portfolio TWR (%) | Daily Max DD (%) | Daily Return Volatility (%) | Cost Contribution (bps) | Net Alpha vs Universe (%) | Net Alpha vs NIFTY 50 (%) |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| **Candidate 1 Top-1 Long** | $+0.61\%$ | $-1.24\%$ | $0.62\%$ | $32.0\text{ bps}$ | **$-0.49\%$** | **$-0.94\%$** |
| **Candidate 1 Top-2 Long** | $+1.12\%$ | $-0.93\%$ | $0.46\%$ | $32.0\text{ bps}$ | **$+0.02\%$** | **$-0.43\%$** |
| **Candidate 1 Top-3 Long** | $+1.51\%$ | $-0.89\%$ | $0.39\%$ | $32.0\text{ bps}$ | **$+0.41\%$** | **$-0.04\%$** |
| **Candidate 1 Long/Short (Theor.)**| $+1.32\%$ | $-2.10\%$ | $0.58\%$ | $40.0\text{ bps}$ | $+0.22\%$ | $-0.23\%$ |
| **Candidate 2 Logistic Long** | $+1.07\%$ | $-0.91\%$ | $0.45\%$ | $32.0\text{ bps}$ | **$-0.03\%$** | **$-0.48\%$** |
| **Candidate 3 HistGBM Top-2** | $-0.03\%$ | $-1.14\%$ | $0.34\%$ | $32.0\text{ bps}$ | $-1.13\%$ | $-1.58\%$ |
| **Candidate 4 Family E Top-2** | $-1.49\%$ | $-3.58\%$ | $0.48\%$ | $32.0\text{ bps}$ | $-2.59\%$ | $-3.04\%$ |
| **Candidate 1 + C5 Risk Filter** | $+1.19\%$ | $-0.02\%$ | $0.32\%$ | $10.7\text{ bps}$ | $+0.09\%$ | $-0.36\%$ |
| **Benchmark: Equal-Weight Universe**| **$+1.10\%$** | $-0.97\%$ | $0.45\%$ | $32.0\text{ bps}$ | **$0.00\%$** | **$-0.45\%$** |
| **Benchmark: NIFTY 50 Index** | **$+1.55\%$** | **$-0.52\%$** | $0.45\%$ | $32.0\text{ bps}$ | **$+0.45\%$** | **$0.00\%$** |
| **Benchmark: Random Top-2 (Seed 42)**| **$+1.75\%$** | $-0.64\%$ | $0.54\%$ | $32.0\text{ bps}$ | **$+0.65\%$** | **$+0.20\%$** |
| **Benchmark: Cash (No-Trade)** | $0.00\%$ | $0.00\%$ | $0.00\%$ | $0.0\text{ bps}$ | $-1.10\%$ | $-1.55\%$ |

Dataset reference: [PHASE5_2_16_UPDATED_STRATEGY_BENCHMARK_RESULTS.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_16_UPDATED_STRATEGY_BENCHMARK_RESULTS.csv).

### Key Takeaway
* When measured on an actual investor account basis, **Candidate 1 Top-2 earns $+1.12\%$**, generating essentially **zero net alpha ($+2\text{ bps}$)** over the passive Equal-Weight Universe ($+1.10\%$).
* It **trails the NIFTY 50 Index ($+1.55\%$) by $-43\text{ bps}$** and **trails Random Selection ($+1.75\%$) by $-63\text{ bps}$**.
* This proves conclusively that positive Rank IC (+0.2081) did not produce economic outperformance in portfolio trading.

---

## 4. Slippage Sensitivity & Friction Stress Testing

The strategy equity curves were recalculated across four slippage scenarios ($5.0$, $10.0$, $15.0$, and $25.0\text{ bps}$ round-trip) ([PHASE5_2_16_SLIPPAGE_SENSITIVITY.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_16_SLIPPAGE_SENSITIVITY.csv)):

| Strategy / Benchmark | Return @ 5 bps Slip | Return @ 10 bps Slip | Return @ 15 bps Slip | Return @ 25 bps Slip | Return Drop (5 $\to$ 25 bps) |
|:---|:---:|:---:|:---:|:---:|:---:|
| **Candidate 1 Top-1** | $+0.67\%$ | $+0.61\%$ | $+0.55\%$ | $+0.43\%$ | $-0.24\%$ |
| **Candidate 1 Top-2** | $+1.18\%$ | $+1.12\%$ | $+1.06\%$ | $+0.94\%$ | $-0.24\%$ |
| **Candidate 1 Top-3** | $+1.57\%$ | $+1.51\%$ | $+1.45\%$ | $+1.33\%$ | $-0.24\%$ |
| **Candidate 1 Long/Short** | $+1.44\%$ | $+1.32\%$ | $+1.20\%$ | $+0.95\%$ | $-0.49\%$ (Double leg) |
| **Candidate 2 Logistic Long**| $+1.12\%$ | $+1.06\%$ | $+1.00\%$ | $+0.88\%$ | $-0.24\%$ |
| **Candidate 3 HistGBM Top-2**| $+0.03\%$ | $-0.03\%$ | $-0.09\%$ | $-0.21\%$ | $-0.24\%$ |
| **Candidate 4 Family E Top-2**| $-1.44\%$ | $-1.50\%$ | $-1.56\%$ | $-1.68\%$ | $-0.24\%$ |
| **Candidate 1 + C5 Filter** | $+1.21\%$ | $+1.19\%$ | $+1.17\%$ | $+1.13\%$ | **$-0.08\%$** (Low turnover) |
| **Benchmark: Universe** | $+1.16\%$ | $+1.10\%$ | $+1.04\%$ | $+0.92\%$ | $-0.24\%$ |
| **Benchmark: NIFTY 50** | $+1.60\%$ | $+1.54\%$ | $+1.48\%$ | $+1.36\%$ | $-0.24\%$ |

### Finding
Candidate 1 Top-2 tracks the Universe Benchmark within $\pm 2\text{ bps}$ across every single slippage scenario. The lack of excess alpha is invariant to execution friction assumptions.

---

## 5. Non-Negotiable Evidence Gate

Under the authoritative Stock Bot Quantitative Governance Roadmap:
* **The $T \ge 40$ Non-Overlapping Temporal-Block Gate REMAINS FIRMLY CLOSED.**
* The current observation window spans 11 trading days ($T_{\text{eff}} \approx 1.8$ independent blocks).
* No model may be promoted to paper trading, live shadow execution, or broker routing until:
  1. A minimum of 40 non-overlapping cohorts are observed and settled.
  2. Diverse market regimes (drawdown, high volatility, sector rotation away from financials) are tested.
  3. The strategy proves statistically significant net excess return over passive benchmarks.
