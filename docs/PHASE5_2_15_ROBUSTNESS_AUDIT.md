# PHASE 5.2.15: STATISTICAL ROBUSTNESS & RISK AUDIT

## 1. Executive Summary

This audit assesses the statistical validity, sample constraints, and concentration risks of the prospective evaluation results obtained in Phase 5.2.14 and Phase 5.2.15.

While Candidate 1 demonstrates a positive cross-sectional Information Coefficient ($\text{Rank IC} = +0.2081$), rigorous econometric auditing reveals three primary vulnerabilities:
1. **Severe Overlapping Window Autocorrelation:** The 6 cohorts span only 7 trading sessions, reducing effective independent statistical observations to $T_{\text{eff}} \approx 1.8$.
2. **Extreme Sector Concentration:** $91.7\%$ of Candidate 1 Top-2 long positions were concentrated in a single sector (Banking/Financials).
3. **Small-Sample Observational Insufficiency:** A sample of $T = 6$ cohorts is statistically inadequate to establish a repeatable, persistent economic edge over benchmarks.

---

## 2. Overlapping Holding Period Analysis & Serial Correlation

### 2.1 Timeline Overlap Matrix
The 6 prospective cohorts span the entry window from `2026-10-19` to `2026-10-27`, each holding positions for 5 subsequent exchange sessions:

| Cohort | Entry Date | Exit Date | Active Holding Window | Overlapping Cohorts |
|:---:|:---:|:---:|:---|:---:|
| **C1** | 2026-10-19 | 2026-10-26 | Oct 20, 21, 22, 23, 26 (5 sessions) | C2, C3, C4 |
| **C2** | 2026-10-21 | 2026-10-28 | Oct 22, 23, 26, 27, 28 (5 sessions) | C1, C3, C4, C5, C6 |
| **C3** | 2026-10-22 | 2026-10-29 | Oct 23, 26, 27, 28, 29 (5 sessions) | C1, C2, C4, C5, C6 |
| **C4** | 2026-10-23 | 2026-10-30 | Oct 26, 27, 28, 29, 30 (5 sessions) | C1, C2, C3, C5, C6 |
| **C5** | 2026-10-26 | 2026-11-02 | Oct 27, 28, 29, 30, Nov 02 (5 sessions) | C2, C3, C4, C6 |
| **C6** | 2026-10-27 | 2026-11-03 | Oct 28, 29, 30, Nov 02, Nov 03 (5 sessions)| C2, C3, C4, C5 |

### 2.2 Effective Degrees of Freedom
Because adjacent cohorts share up to 4 trading sessions, daily market shocks and price movements are replicated across multiple cohort returns.

Using the Hansen-Hodrick / Newey-West adjustment for overlapping horizons of length $h = 5$:
$$T_{\text{eff}} \approx \frac{T_{\text{calendar}}}{h} = \frac{7\text{ distinct calendar days}}{5\text{ days}} \approx 1.4 - 1.8$$

Treating the 6 cohorts as 6 independent observations dramatically inflates statistical confidence. Under $df \approx 1.5$, any apparent Sharpe ratio or t-statistic is statistically indistinguishable from zero at standard $95\%$ significance levels.

---

## 3. Sector Concentration & Single-Asset Sensitivity

### 3.1 Allocation Breakdown for Candidate 1 Top-2
Auditing the trade-level ledger (`docs/PHASE5_2_15_TRADE_LEVEL_LEDGER.csv`) across all 6 cohorts (12 total positions):

| Sector | Positions Selected | Allocation Percentage | Selected Symbols |
|:---|:---:|:---:|:---|
| **Banking / Financials** | **11** | **$91.67\%$** | `HDFCBANK.NS` (6), `ICICIBANK.NS` (2), `KOTAKBANK.NS` (2), `SBIN.NS` (1) |
| **Conglomerate / Energy** | **1** | **$8.33\%$** | `RELIANCE.NS` (1) |
| **Capital Goods** | 0 | $0.00\%$ | None (`LT.NS` never selected in Top-2) |
| **Technology** | 0 | $0.00\%$ | None (`INFY.NS`, `TCS.NS` never selected) |
| **FMCG** | 0 | $0.00\%$ | None (`ITC.NS` never selected) |

### 3.2 The Banking Factor Bet
Candidate 1 did not operate as a diversified stock-picking engine. In reality, it functioned almost entirely as a **NIFTY Bank sector proxy**.

During this late-October 2026 period:
* Indian private and public sector banks experienced a strong earnings-driven tailwind.
* `HDFCBANK` gained $+3.54\%$ on average; `ICICIBANK` gained $+1.90\%$.
* Consequently, Candidate 1 Top-2 performance (+0.86% net) was not idiosyncratic stock selection alpha, but systemic sector beta.

### 3.3 The `LT.NS` Blind Spot
The highest-performing single stock across all 6 cohorts was `LT.NS` (Larsen & Toubro), delivering an average gross return of $+5.17\%$ (+4.78% net).

Because Candidate 1's frozen feature weights favored financial momentum features, it consistently ranked `LT.NS` between 5th and 7th. 
* A simple random selection of two stocks (`Seed 42`) happened to pick `LT.NS` twice, generating a net return of **$+1.61\%$**, easily outperforming Candidate 1's **$+0.86\%$**!
* This demonstrates how factor concentration and asset blind spots can impair portfolio returns even when rank correlation is positive.

---

## 4. Evidence Accumulation Gate Requirements

To transition any model from prospective observation to paper trading or capital consideration, the following econometric gates must be satisfied:

1. **Non-Overlapping Cohort Sample Size:**
   * Minimum $T \ge 40$ non-overlapping cohorts (or $T \ge 120$ overlapping cohorts with Newey-West adjusted standard errors).
2. **Multi-Regime Verification:**
   * Must include at least one sustained market drawdown regime (NIFTY drawdown $> -5\%$).
   * Must evaluate performance during a Banking sector selloff to verify whether downside risk controls function.
3. **Sector-Neutral Alpha Demonstration:**
   * Model must demonstrate positive excess return after neutralizing sector exposures (e.g., sector-demeaned Rank IC $> +0.10$).
4. **Execution Slippage Stress Testing:**
   * Strategy must remain net profitable when execution friction is stressed up to $60.0\text{ bps}$ delivery / $120.0\text{ bps}$ long-short.

---

## 5. Audit Conclusion

Candidate 1's preliminary positive returns reflect favorable sector tailwinds in Indian banking during a brief, highly correlated 7-day window. While predictive signal exists, there is currently **no statistically robust evidence of an enduring, unconstrained net economic edge**. 

Continued observation across expanded regimes is mandatory under the governance framework.
