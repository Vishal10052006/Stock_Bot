# PHASE 5.2.15: SIGNAL-TO-TRADE SPECIFICATION

## 1. Overview & Principles

This specification defines the deterministic, reproducible rules governing the transformation of raw prospective model predictions into trade-level portfolio allocations.

In adherence to strict quantitative methodology:
* **Execution Authority:** `OBSERVATION_ONLY`.
* **Zero Discretion:** Portfolio construction rules are deterministic and parameterized identically across all cohorts.
* **Point-in-Time Alignment:** Predictions generated at cohort entry $T$ determine allocations for the forward 5-session holding period $[T, T+5]$.
* **No Information Leakage:** Exit prices and intermediate prices are strictly excluded from allocation decisions.

---

## 2. Portfolio Construction Specifications

### 2.1 Candidate 1: Ridge 5-Day Regression (Top-K & Long/Short)
Candidate 1 outputs continuous predicted forward 5-day percentage returns $\hat{y}_{i} \in \mathbb{R}$ for each symbol $s \in \mathcal{S}$ ($|\mathcal{S}| = 10$) in cohort $c$.

Within each cohort $c$, symbols are ranked in descending order of predicted return:
$$\text{Rank}(s_1) < \text{Rank}(s_2) \iff \hat{y}(s_1) > \hat{y}(s_2)$$

The following portfolios are constructed:

1. **Top-1 Long-Only Portfolio (`C1_TOP1_LONG`):**
   * Select $s^* = \arg\max_{s} \hat{y}(s)$.
   * Allocation weight: $w(s^*) = +1.0$ ($100\%$ capital). All other symbols $w(s) = 0$.
   * Holding period: 5 trading sessions.
   * Net return: $R_{\text{net}} = R_{\text{gross}}(s^*) - 0.00390$.

2. **Top-2 Long-Only Portfolio (`C1_TOP2_LONG`):**
   * Select the top 2 ranked symbols $\{s_{(1)}, s_{(2)}\}$.
   * Allocation weights: $w(s_{(1)}) = 0.50$, $w(s_{(2)}) = 0.50$.
   * Holding period: 5 trading sessions.
   * Net return: $R_{\text{net}} = \frac{1}{2}\sum_{k=1}^2 (R_{\text{gross}}(s_{(k)}) - 0.00390)$.

3. **Top-3 Long-Only Portfolio (`C1_TOP3_LONG`):**
   * Select the top 3 ranked symbols $\{s_{(1)}, s_{(2)}, s_{(3)}\}$.
   * Allocation weights: $w(s_{(k)}) = \frac{1}{3}$ for $k \in \{1, 2, 3\}$.
   * Holding period: 5 trading sessions.
   * Net return: $R_{\text{net}} = \frac{1}{3}\sum_{k=1}^3 (R_{\text{gross}}(s_{(k)}) - 0.00390)$.

4. **Top-2 vs Bottom-2 Long/Short Portfolio (`C1_LONG_SHORT_TOP2_BOT2`):**
   * Long Leg: Top 2 ranked symbols $\{s_{(1)}, s_{(2)}\}$ with $w = +0.50$ each (gross long exposure $+1.0$).
   * Short Leg: Bottom 2 ranked symbols $\{s_{(9)}, s_{(10)}\}$ with $w = -0.50$ each (gross short exposure $-1.0$).
   * Net portfolio gross return:
     $$R_{\text{gross}}^{\text{LS}} = \frac{1}{2}\left(R_{\text{gross}}(s_{(1)}) + R_{\text{gross}}(s_{(2)})\right) - \frac{1}{2}\left(R_{\text{gross}}(s_{(9)}) + R_{\text{gross}}(s_{(10)})\right)$$
   * Friction accounting:
     * Long leg delivery friction: $39.0\text{ bps}$.
     * Short leg delivery friction: $39.0\text{ bps}$.
     * Short leg SLBM securities borrow friction: $8.0\text{ bps}$ over 5 sessions.
     * Total round-trip long/short friction: $39.0 + 39.0 + 8.0 = 86.0\text{ bps}$ ($0.00860$).
     $$R_{\text{net}}^{\text{LS}} = R_{\text{gross}}^{\text{LS}} - 0.00860$$

---

### 2.2 Candidate 2: Logistic 5-Day Classification (Directional Long/Avoid)
Candidate 2 outputs a binary classification $\hat{Y} \in \{0, 1\}$ representing directional prediction:
* $\hat{Y} = 1$: Positive forward return ($R_{5d} > 0$).
* $\hat{Y} = 0$: Non-positive forward return ($R_{5d} \le 0$).

**Portfolio Construction Rule (`C2_LOGISTIC_LONG`):**
* Any symbol with $\hat{Y} = 1$ is allocated an equal long position.
* Any symbol with $\hat{Y} = 0$ is allocated zero weight (avoid / hold cash).
* If $K_c$ symbols have $\hat{Y} = 1$ ($K_c > 0$):
  $$w(s) = \frac{1}{K_c} \quad \forall s \in \{s \mid \hat{Y}(s) = 1\}$$
  $$\text{Portfolio Gross Return} = \frac{1}{K_c} \sum_{s: \hat{Y}=1} R_{\text{gross}}(s)$$
  $$\text{Portfolio Net Return} = \text{Gross Return} - 0.00390$$
* If $K_c = 0$, $100\%$ capital is held in cash with return $0.0\%$.

**Empirical Coverage in Prospective Window:**
* In all 6 cohorts, Candidate 2 predicted $\hat{Y}=1$ for 5 to 7 stocks ($K_c \in [5, 7]$, mean coverage $58.3\%$). Total trades: 35.

---

### 2.3 Candidate 3: HistGBM 5-Day Regression (Kept Rejected)
Candidate 3 outputs continuous predictions from a gradient boosted tree ensemble.
* Status: **REJECTED** in Phase 5.2.12/5.2.14 due to severe ranking degradation and sign inversion.
* Specification (`C3_HISTGBM_TOP2_LONG`): Evaluated under Top-2 Long rule to audit whether ranking failure translated into economic loss.

---

### 2.4 Candidate 4: Family E Multi-Factor Linear (Kept Rejected)
Candidate 4 outputs continuous predictions from a multi-factor linear momentum architecture.
* Status: **REJECTED** in Phase 5.2.12/5.2.14 due to extreme inverse momentum whipsaw (Rank IC $-0.3204$).
* Specification (`C4_FAMILY_E_TOP2_LONG`): Evaluated under Top-2 Long rule to quantify portfolio drawdown from inverse signal.

---

### 2.5 Candidate 5: Downside Risk Filter (Defensive Overlay)
Candidate 5 outputs a predicted probability of extreme downside tail event $P_{\text{downside}} \in [0, 1]$ (defined as $R_{5d} < -2.0\%$).
* Status: Registered as a **Defensive Filter Only** (never long-short or long-only standalone).

**Filter Rule Applied to Candidate 1 Top-2 (`C1_TOP2_WITH_C5_FILTER`):**
1. Identify the top 2 symbols selected by Candidate 1: $\{s_{(1)}, s_{(2)}\}$.
2. For each candidate symbol $s \in \{s_{(1)}, s_{(2)}\}$, retrieve its Candidate 5 prediction $P_{\text{downside}}(s)$.
3. Apply defensive threshold $\tau = 0.50$:
   $$\text{Filter}(s) = \begin{cases} \text{APPROVED (Trade)}, & P_{\text{downside}}(s) < 0.50 \\ \text{VETOED (Cash)}, & P_{\text{downside}}(s) \ge 0.50 \end{cases}$$
4. Capital allocation:
   * Approved symbols receive equal share of allocated capital ($50\%$ each).
   * Vetoed symbol capital is retained in Cash ($0.0\%$ return, zero transaction cost).

---

## 3. Benchmark Portfolio Specifications

To evaluate candidate performance objectively, five passive and non-model benchmarks are simulated under identical settlement dates:

1. **Equal-Weight Universe Benchmark (`BENCHMARK_UNIVERSE_EQUAL_WEIGHT`):**
   * Long all 10 universe stocks with equal weight $w(s) = 0.10$.
   * Net return: Arithmetic mean of 10 stock net returns (after $39.0\text{ bps}$ delivery friction).
2. **NIFTY 50 Benchmark (`BENCHMARK_NIFTY50_INDEX`):**
   * Passive benchmark return tracking the broader Indian equity index over the identical 5-day horizon.
   * Net return: Index percentage return minus $39.0\text{ bps}$ friction.
3. **Random Top-2 Selection Benchmark (`BENCHMARK_RANDOM_TOP2_SEED42`):**
   * Two stocks drawn uniformly at random without replacement from the 10-stock universe in each cohort using pseudo-random seed 42.
   * Net return: Equal-weight net return of the two randomly chosen stocks.
4. **Cash Benchmark (`BENCHMARK_CASH_NO_TRADE`):**
   * Complete capital preservation: $0.0\%$ gross, $0.0\%$ net return across all cohorts.

---

## 4. Execution Cost & Friction Parameters

All strategy simulations strictly enforce institutional frictions verified in Phase 5.2.15:
* **Delivery Round-Trip Long Friction:** $39.0\text{ bps}$ ($0.00390$)
  * STT (Securities Transaction Tax): $20.0\text{ bps}$ ($0.10\%$ buy $+ 0.10\%$ sell).
  * Exchange Turnover & SEBI Charges: $6.6\text{ bps}$.
  * Stamp Duty: $1.5\text{ bps}$ on buy turnover.
  * GST on Brokerage/Exchange: $1.2\text{ bps}$.
  * Slippage & Bid-Ask Half-Spread: $9.7\text{ bps}$ aggregate.
* **Short Leg SLBM Borrow Friction:** $8.0\text{ bps}$ ($0.00080$) for 5-day securities lending borrow fee.
* **Total Long/Short Round-Trip Friction:** $86.0\text{ bps}$ ($0.00860$).
