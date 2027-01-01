# STOCK_BOT — Phase 4: Walk-Forward Chronological Validation Specification

**Document ID:** `DOC-PHASE4-WF-SPEC-001`  
**Date:** 2026-11-15  
**Role:** Principal Quantitative Researcher, Financial Statistician, and ML Systems Architect  
**Status:** Authoritative Standard for Multi-Day Swing Model Validation  

---

## 1. Principles of Multi-Day Walk-Forward Validation

Standard cross-validation (e.g., $K$-fold random shuffle) is mathematically invalid in financial time series due to lookahead bias, information leakage, and serial autocorrelation. In multi-day swing trading (1 to 5 trading-day holding periods), forward-looking labels overlap across consecutive calendar sessions, creating acute leakage risks.

This specification establishes an expanding-window chronological validation protocol engineered specifically for multi-day holding periods.

---

## 2. Multi-Stage Pipeline Separation

Every validation fold must strictly isolate five sequential operations:

```mermaid
flowchart LR
    A["1. Training<br/>(Feature Extraction & Model Fit)"] --> B["2. Model Validation<br/>(Hyperparameter Selection)"]
    B --> C["3. Calibration<br/>(Temperature Scaling)"]
    C --> D["4. Policy Validation<br/>(Barrier Targets & Sizing)"]
    D --> E["5. Untouched OOS Test<br/>(Final Certification)"]
```

1. **Stage 1: Training (In-Sample):**
   - Fits underlying feature transforms, scaler bounds, and classifier parameters.
   - Strictly restricted to historical dates $t \le T_{\text{train\_end}}$.
2. **Stage 2: Model Validation (Tuning):**
   - Selects model hyperparameters (regularization, tree depth, learning rate).
3. **Stage 3: Calibration (Probability Normalization):**
   - Fits Multiclass Temperature Scaling ($T > 0$) to align confidence scores.
   - Platt Sigmoid and OvR Isotonic regression are strictly prohibited due to demonstrated probability collapse into single-class sinks.
4. **Stage 4: Policy Validation (Execution Tuning):**
   - Calibrates profit-target and stop-loss ATR multiples on holdout validation data.
   - Models gap-through execution penalties.
5. **Stage 5: Untouched Out-of-Sample (OOS) Testing:**
   - Evaluated exactly **once** per fold.
   - Zero parameter tuning, threshold shifting, or re-fitting is permitted on this partition.

---

## 3. Purging and Embargo Protocols for Multi-Day Labels

### 3.1 The Multi-Day Label Overlap Problem
For a holding horizon of $H = 5$ trading days, a feature observation recorded at session $t$ has a forward return label determined by market prices at $t+1, t+2, \dots, t+5$. If a training window ends at session $T$, any observation in the window $[T - 4, T]$ contains prices that occur *after* $T$, leaking future information into the model.

### 3.2 Purging Protocol
- **Definition:** The removal of training observations whose label horizon overlaps with the start of the out-of-sample validation period.
- **Rule:**
  $$\text{Purge Window} = [T_{\text{train\_end}} - H + 1, \quad T_{\text{train\_end}}]$$
- All training samples where $t \in \text{Purge Window}$ must be discarded from training datasets.

### 3.3 Embargo Protocol
- **Definition:** A mandatory chronological quarantine period placed after the end of an evaluation fold before the start of the next evaluation window, eliminating auto-regressive memory and post-trade impact.
- **Rule:**
  $$\text{Embargo Window} = [T_{\text{eval\_end}} + 1, \quad T_{\text{eval\_end}} + H]$$
- Minimum embargo duration: $H = 5$ trading days (or 7 calendar days).

---

## 4. Expanding-Window Fold Architecture

For a 4-year certified daily dataset (2016–2019), the canonical 3-fold expanding-window architecture is defined as:

```
Fold 1:
[Train: 2016-01-01 -> 2016-12-31] -> [Purge 5d] -> [Embargo 5d] -> [OOS: 2017-01-10 -> 2017-12-31]

Fold 2:
[Train: 2016-01-01 -> 2017-12-31] -> [Purge 5d] -> [Embargo 5d] -> [OOS: 2018-01-10 -> 2018-12-31]

Fold 3:
[Train: 2016-01-01 -> 2018-12-31] -> [Purge 5d] -> [Embargo 5d] -> [OOS: 2019-01-10 -> 2019-12-31]
```

### Expanded Universe Architecture (2016–2026):
When the dataset is expanded to 2016–2026, 8 annual expanding folds will be executed, ensuring exposure to the 2020 COVID shock, 2021 bull run, and 2022–2024 cycles.

---

## 5. Statistical Inference & Multiple Testing Controls

Because multi-day returns are inherently autocorrelated and multiple signals are evaluated across symbols, standard i.i.d. $t$-tests produce severely deflated standard errors and spurious $p$-values.

### 5.1 Newey-West Heteroskedasticity & Autocorrelation Consistent (HAC) SE
For holding horizon $H$, standard errors of trade returns must be adjusted using the Bartlett kernel with lag truncation parameter $L = H$:
$$\hat{V}_{\text{HAC}} = \hat{\Gamma}_0 + \sum_{l=1}^H \left(1 - \frac{l}{H + 1}\right) (\hat{\Gamma}_l + \hat{\Gamma}_l^T)$$

### 5.2 Clustered Standard Errors by Calendar Session
Multiple trades executed simultaneously across different stocks on date $t$ share common market-wide macroeconomic shocks. Standard errors must be clustered by trading date:
$$\hat{V}_{\text{cluster}} = \sum_{d=1}^D \left(\sum_{i \in \text{Session } d} e_{i,d}\right)^2$$

### 5.3 Stationary Block Bootstrap
To construct non-parametric confidence intervals without assuming Gaussian return distributions, execute 1,000 resamples using the Politis & Romano (1994) Stationary Bootstrap with expected block length equal to the average trade holding period ($E[L] = 5$ days).

### 5.4 Multiple-Testing Deflation (Family-Wise Error Rate)
When evaluating $M$ candidate feature/barrier parameterizations, apply the Benjamini-Hochberg (FDR) procedure or White's Reality Check to control data snooping bias:
$$p_{(k)} \le \frac{k}{M} \alpha$$

---

## 6. Authoritative Economic Friction Integration

All walk-forward metrics must be reported through the authoritative trade accounting module (`trading.accounting.trade_accounting`), enforcing the full Indian equity delivery schedule:

1. **Securities Transaction Tax (STT):** 20.0 bps (0.1% on Buy + 0.1% on Sell).
2. **Brokerage:** 2.5 bps.
3. **Stamp Duty:** 1.5 bps (Buy side).
4. **Exchange Turnover & SEBI Charges:** 0.45 bps.
5. **GST:** 0.55 bps (18% on brokerage and exchange charges).
6. **Execution Slippage:** 5.0 bps on Entry + 5.0 bps on Exit = 10.0 bps.
7. **Total Roundtrip Friction:** **35.0 bps**.
8. **Overnight Stop-Loss Gap-Through Penalty:** Added dynamically when `Open_{t+1}` gaps beyond the stop barrier ($\approx 120\text{ bps}$ adverse impact).

---

## 7. Model Promotion Gate Criteria

To qualify for consideration beyond research, a swing trading candidate must satisfy **all** of the following quantitative gates across the complete walk-forward test suite:

1. **Net Expectancy:** $\text{Mean Net Expectancy} \ge +20.0\text{ bps}$ after 35 bps friction and gap-through penalties.
2. **Statistical Significance:** Two-sided HAC $p$-value $< 0.01$ and Block Bootstrap 95% CI strictly above zero.
3. **Profit Factor:** Net Realized Profit Factor $\ge 1.30$.
4. **Consistency:** $\ge 75\%$ of expanding walk-forward folds must be independently profitable net of all costs.
5. **Maximum Portfolio Drawdown:** $\le 20.0\%$ compounded equity drawdown at 20% position sizing.
6. **Universe Stability:** Edge must be present across at least 3 distinct sectors (not concentrated in a single high-beta stock).
