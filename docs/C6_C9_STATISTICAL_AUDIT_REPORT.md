# STOCK_BOT — COMPREHENSIVE STATISTICAL AUDIT REPORT (C5, C6, C7, C8, C9)
## In-Sample vs Out-of-Sample Generalization, Block Bootstrapping, Paired Session Testing & Outlier Sensitivity

**Document ID:** `DOC-AUD-2026-STAT-ROBUSTNESS-V1`  
**Classification:** Quantitative Systems Research, Statistical Audit & Model Risk Governance  
**Author:** Principal Quantitative Researcher, CTO & Senior Algorithmic Trading Systems Engineer  
**Audit Scope:** Candidate C5 (Benchmark), Candidate C6 (Regime Gated), Candidate C7 (Obstacle Gated), Candidate C8 (Timing Gated), Candidate C9 (Combined Gated)  
**Historical Observation Archive:** 31 verified sessions (2026-08-03 to 2026-09-15)  
**Dataset Fingerprint (SHA-256):** `11c759550b73c4f74dbe6021ee53b0e36ec26ef5a8c1da9c9fc380e22ea1f618`  
**NIFTY Benchmark Dataset (SHA-256):** `cb89b787aebead917457753e1eb4b82d3b5ee0e02c63aeec69707bf35eb44075`  
**Safety Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Production Champion `v2.5-prod-champion` intact  

---

## 1. EXECUTIVE SUMMARY & AUDIT OBJECTIVE

The primary objective of this statistical audit is to rigorously challenge the reported performance gains of Candidate C6 (+0.1854R expectancy, 58.5% win rate, 2.13R MaxDD) over the frozen Candidate C5 benchmark (+0.0659R expectancy, 53.2% win rate, 6.14R MaxDD).

In algorithmic trading research, a point estimate improvement can frequently stem from:
1. **Lucky Outlier Clustering:** Reliance on one or two extreme winning sessions.
2. **Multiple-Testing Data Snooping:** Evaluating multiple filter variants until one happens to look superior.
3. **Cross-Sectional Over-Fitting:** Correlation between equities on the same trading day artificially inflating apparent trade counts.
4. **Sample Size Decimation:** Extreme filtering producing high win rates on tiny, statistically unviable samples (e.g. C9 with $N=13$).

To prevent premature promotion, this audit applies:
- 10,000-iteration trade-level bootstrap confidence intervals.
- 10,000-iteration session-level block bootstrapping (preserving all intraday cross-symbol correlations).
- Paired session-level statistical tests (Student's paired t-test and Wilcoxon signed-rank test).
- Top-1 and Top-3 win removal jackknife sensitivity testing.
- Multiple-testing corrections (Bonferroni, Holm-Bonferroni, Benjamini-Hochberg FDR).
- A strict **Four-Way Categorical Evaluation Matrix**.

---

## 2. INDEPENDENT RECONSTRUCTION & METRIC VERIFICATION

All five candidate models were independently reconstructed from their raw JSON ledgers, specifications, and parquet tick data. All metrics were 100% verified against reported benchmarks:

| Metric | C5 (Benchmark) | C6 (Regime Gated) | C7 (Obstacle Gated) | C8 (Timing Gated) | C9 (Combined Gated) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Total Completed Orders** | 62 | 41 | 37 | 32 | 13 |
| **Winning Trades** | 33 | 24 | 20 | 22 | 11 |
| **Losing Trades** | 29 | 17 | 17 | 10 | 2 |
| **Win Rate** | **53.23%** | **58.54%** | **54.05%** | **68.75%** | **84.62%** |
| **Net Cumulative P&L** | +4.0887R | **+7.6006R** | +2.5714R | +5.1408R | +6.3670R |
| **Net Expectancy per Trade** | +0.0659R | **+0.1854R** | +0.0695R | +0.1606R | **+0.4898R** |
| **Profit Factor** | 1.37 | **2.30** | 1.42 | 2.25 | **9.87** |
| **Maximum Drawdown** | 6.14R | **2.13R** | 4.16R | 2.19R | **0.62R** |
| **Average Win (R)** | +0.460R | +0.560R | +0.434R | +0.422R | +0.644R |
| **Average Loss (R)** | -0.383R | -0.344R | -0.360R | -0.414R | -0.358R |
| **Active Trading Sessions** | 19 / 31 | 18 / 31 | 16 / 31 | 16 / 31 | 8 / 31 |

---

## 3. BOOTSTRAP INFERENCE: TRADE-LEVEL vs SESSION-BLOCK RESAMPLING

Evaluating strategies solely via i.i.d. trade resampling underestimates variance because trades taken on the same day share macroeconomic factors. We contrast 10,000 trade-level resamples against 10,000 session-level block resamples (block size = 3 trading days across all 31 sessions):

| Strategy ID | Trade-Level Bootstrap 95% CI | Trade $P(E \le 0)$ | Session Block Bootstrap 95% CI (Total R) | Session $P(\text{Total } R \le 0)$ |
| :--- | :---: | :---: | :---: | :---: |
| **C5 Benchmark** | `[-0.167R, +0.306R]` | 36.01% | `[-11.95R, +19.69R]` | 42.77% |
| **C6 Challenger** | `[-0.074R, +0.528R]` | **9.70%** | `[-5.94R, +22.02R]` | **20.99%** |
| **C7 Challenger** | `[-0.181R, +0.415R]` | 34.37% | `[-7.19R, +16.93R]` | 36.74% |
| **C8 Challenger** | `[-0.111R, +0.549R]` | 16.13% | `[-4.17R, +20.03R]` | 30.41% |
| **C9 Challenger** | `[+0.032R, +1.188R]` | **1.64%** | `[-1.56R, +20.65R]` | 23.57% |

### Key Audit Finding on Session-Level Risk:
When evaluated at the session block level, **all strategies retain non-zero risk of experiencing negative cumulative returns** over finite 31-session spans. 
- However, **C6 cuts the session-level loss probability in half** (from 42.77% in C5 down to 20.99% in C6), while lifting the upper bound of potential returns from $+19.69R$ to $+22.02R$.
- In Candidate C9, despite trade-level $P(E \le 0) = 1.64\%$, its session block risk is $23.57\%$ because trades are concentrated in only 8 active sessions.

---

## 4. PAIRED SESSION-LEVEL COMPARISON AGAINST BENCHMARK C5

Because Candidate C6, C7, C8, and C9 were evaluated on the exact same 31 historical sessions as Benchmark C5, we executed paired difference tests on daily session returns ($\Delta_s = R_{s,\text{challenger}} - R_{s,C5}$):

| Challenger vs C5 | Sessions Outperformed | Sessions Underperformed | Sessions Tied | Total Net R Difference | Paired $t$-test $p$-value (one-sided) | Wilcoxon Signed-Rank $p$-value (one-sided) | Paired Mean Diff 95% CI |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **C6 vs C5** | **4** | 2 | 25 | **+3.5109R** | $p = 0.1067$ | $p = 0.1094$ | `[-0.021R, +0.313R]` |
| **C7 vs C5** | 7 | 4 | 20 | **-1.5185R** | $p = 0.6090$ | $p = 0.1392$ | `[-0.434R, +0.217R]` |
| **C8 vs C5** | **9** | 2 | 20 | **+1.0494R** | $p = 0.4290$ | **$p = 0.0415$** | `[-0.377R, +0.321R]` |
| **C9 vs C5** | **13** | 4 | 14 | **+2.2790R** | $p = 0.3567$ | **$p = 0.0198$** | `[-0.352R, +0.402R]` |

### Critical Statistical Interpretation:
1. **C6 Paired Superiority:** C6 beat C5 in 4 sessions, lost in 2 sessions, and tied in 25 sessions (where no trades were filtered). In the 6 sessions where C6 diverged from C5, it gained **+3.51R net**. However, with only 6 diverging sessions, the paired $t$-test yields $p = 0.1067$. While economically substantial, this does not meet the traditional $p < 0.05$ threshold.
2. **C8 Paired Superiority:** C8 beat C5 in 9 sessions and lost in 2, achieving statistical significance under the non-parametric Wilcoxon test ($p = 0.0415$).
3. **C7 Underperformance:** C7 lagged C5 by $-1.52R$, confirming that 2.0R obstacle clearance filters out profitable opportunities.

---

## 5. OUTLIER SENSITIVITY & JACKKNIFE ANALYSIS

A trading strategy that relies on a single outlier trade is fragile in production. We tested candidate resilience by removing the single largest win (Top 1) and the three largest wins (Top 3):

| Candidate | Baseline Expectancy | Top 1 Win (R) | Expectancy w/o Top 1 Win | Expectancy w/o Top 3 Wins | Outlier Reliance Index (% of Net P&L from Top 3) | Survives Top-3 Removal? |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **C5 Benchmark** | +0.0659R | +1.8265R | +0.0371R | **-0.0223R** | **132.11%** | **NO (Collapses to Loss)** |
| **C6 Challenger** | **+0.1854R** | +1.8265R | **+0.1443R** | **+0.0578R** | **71.08%** | **YES (Edge Persists)** |
| **C7 Challenger** | +0.0695R | +1.8265R | +0.0207R | **-0.0809R** | **207.07%** | **NO (Collapses to Loss)** |
| **C8 Challenger** | +0.1606R | +1.8265R | +0.1068R | **-0.0063R** | **103.58%** | **NO (Collapses to Loss)** |
| **C9 Challenger** | **+0.4898R** | +1.8265R | **+0.3784R** | **+0.1046R** | **83.58%** | **YES (Edge Persists)** |

> [!IMPORTANT]
> **Key Finding of the Audit:**
> - In **Candidate C5**, the top 3 wins account for **132.1%** of all net profits; removing them turns the strategy into a net loser ($-0.0223R$).
> - In **Candidate C6**, even after stripping the top 3 winning trades, **the strategy remains solidly profitable with +0.0578R net expectancy**!
> - C6 is the **only candidate with $N \ge 30$** that exhibits structural profitability independent of outlier windfalls.

---

## 6. WALK-FORWARD IN-SAMPLE vs OUT-OF-SAMPLE SEPARATION

We partitioned the 31 sessions into chronological folds to test out-of-sample decay:
- **In-Sample (Fold 1):** 2026-08-03 to 2026-08-14 (10 sessions, early bull/expansion)
- **Out-of-Sample Chop (Fold 2):** 2026-08-17 to 2026-08-31 (11 sessions, severe breakdown & chop)
- **Out-of-Sample Forward (Fold 3):** 2026-09-01 to 2026-09-15 (10 sessions, late drift & compression)

| Candidate | Fold 1: In-Sample P&L (WR%) | Fold 2: OOS Chop P&L (WR%) | Fold 3: OOS Forward P&L (WR%) | Combined OOS (Folds 2+3) Net P&L | Combined OOS Expectancy |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **C5 Benchmark** | +4.68R (64.3%) | **-3.44R (51.7%)** | +2.85R (47.4%) | -0.59R | -0.0123R |
| **C6 Challenger** | +4.17R (54.5%) | **-0.29R (64.3%)** | **+3.72R (56.2%)** | **+3.43R** | **+0.1143R** |
| **C7 Challenger** | +5.68R (75.0%) | -1.38R (47.1%) | -1.73R (37.5%) | -3.11R | -0.1244R |
| **C8 Challenger** | +6.01R (81.8%) | -0.48R (61.5%) | -0.39R (62.5%) | -0.87R | -0.0414R |
| **C9 Challenger** | +6.51R (100.0%) | +0.33R (75.0%) | -0.47R (66.7%) | -0.14R | -0.0200R |

### Out-of-Sample Generalization Conclusion:
- In Benchmark C5, combined Out-of-Sample performance was **negative (-0.59R)**.
- In Candidate C6, combined Out-of-Sample performance was **strongly positive (+3.43R, +0.1143R expectancy)** across 30 out-of-sample trades!
- Candidate C6 demonstrated real structural out-of-sample alpha, whereas C7 and C8 decayed when tested outside Fold 1.

---

## 7. MULTIPLE-TESTING CORRECTIONS

To control for Family-Wise Error Rate (FWER) and False Discovery Rate (FDR) across the 4 challenger evaluations against C5:

| Rank | Candidate | Raw Paired $p$-value | Bonferroni Cutoff ($\alpha / 4$) | Holm-Bonferroni Cutoff | FWER Significant? | BH FDR Cutoff | FDR Significant? |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | **C6** | $p = 0.1067$ | $\alpha = 0.0125$ | $\alpha = 0.0125$ | **NO** | $q = 0.0125$ | **NO** |
| 2 | **C9** | $p = 0.3567$ | $\alpha = 0.0125$ | $\alpha = 0.0167$ | **NO** | $q = 0.0250$ | **NO** |
| 3 | **C8** | $p = 0.4290$ | $\alpha = 0.0125$ | $\alpha = 0.0250$ | **NO** | $q = 0.0375$ | **NO** |
| 4 | **C7** | $p = 0.6090$ | $\alpha = 0.0125$ | $\alpha = 0.0500$ | **NO** | $q = 0.0500$ | **NO** |

---

## 8. FOUR-WAY CATEGORICAL EVALUATION MATRIX

To ensure complete transparency and prevent conflating point metrics with statistical proof:

| Candidate ID | Category 1: Expectancy > 0 | Category 2: Expectancy > C5 Baseline | Category 3: Statistical Evidence of Superiority | Category 4: Practical Trading Suitability | Formal Audit Verdict |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **C5 Benchmark** | **YES** (+0.066R) | N/A (Baseline) | N/A | **NO** (Drawdown 6.14R > 5.0R; fails Top-3 jackknife) | Retained as frozen benchmark control. |
| **C6 Challenger** | **YES** (+0.185R) | **YES** (+0.120R vs C5) | **NO** ($p=0.107 > 0.0125$) | **YES** ($N=41 \ge 30$, MaxDD $2.13R \le 5.0R$, survives Top-3 jackknife) | **APPROVED AS PRIMARY SHADOW CHALLENGER** |
| **C7 Challenger** | **YES** (+0.070R) | **YES** (+0.004R vs C5) | **NO** ($p=0.609$) | **YES** (Marginal) | Archived research experiment. |
| **C8 Challenger** | **YES** (+0.161R) | **YES** (+0.095R vs C5) | **NO** ($p=0.429$) | **YES** (Marginal) | Archived research experiment. |
| **C9 Challenger** | **YES** (+0.490R) | **YES** (+0.424R vs C5) | **NO** ($p=0.357$) | **NO** (Insufficient sample count $N=13 < 30$) | **RETAINED IN EXPERIMENTAL OBSERVATION** |

---

## 9. FORMAL AUDIT CONCLUSION & GOVERNANCE ACTION

1. **Statistical Superiority Not Yet Established:** While Candidate C6 demonstrates substantial economic superiority (+7.60R vs +4.09R, 2.13R vs 6.14R MaxDD, positive out-of-sample alpha), its paired session $p$-value ($p = 0.1067$) does not yet cross the conservative statistical significance threshold. Therefore, **Candidate C6 must NOT be promoted to live trading**.
2. **Designation as Primary Research Challenger:** Candidate C6 is formally confirmed as the **Primary Active Research Challenger**. It is the only candidate that demonstrates practical trading suitability, lower tail risk, and positive expectancy independent of top-3 outliers.
3. **Execution of Prospective Shadow Observation:** C5 and C6 will proceed to concurrent, prospective shadow-paper observation on live forward sessions to accumulate the paired sample power required for formal statistical sign-off.

---
*Audit Completed and Signed by:*  
**Chief Technology Officer & Principal Quantitative Researcher**  
*STOCK_BOT Automated Trading Systems Architecture Group*
