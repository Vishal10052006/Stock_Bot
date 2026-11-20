# STOCK_BOT — PREDICTION QUALITY & QUANTITATIVE AUDIT REPORT
**Document Identifier:** `EVAL-PREDICTION-QUALITY-2026-V1`  
**Evaluation Standard:** Causal Point-in-Time Out-of-Sample Metrics & Post-Friction Expectancy

---

## 1. Executive Summary

STOCK_BOT evaluates directional market predictions through a multi-tiered validation hierarchy:
1. **Directional Accuracy Alone is Insufficient:** In financial time series, directional accuracy without transaction costs, asymmetric payoffs, and market regime conditioning does not guarantee positive expectancy.
2. **Economic Expectancy in R ($E[R]$):** The primary optimization target is risk-adjusted net return after statutory friction ($14\text{ bps}$ roundtrip) and adverse execution slippage ($4\text{ bps}$ total).
3. **Fail-Closed NO_TRADE Policy:** The system enforces an abstention rate exceeding $70\%$ during sideways, high-noise, or news-impacted market regimes, ensuring trades are recommended only when statistical edge and favorable geometry ($\ge 1.5:1$ R:R) exist.

---

## 2. Statistical Baseline Comparison: C5 vs C6 vs C9

Evaluated across the 31-session historical benchmark dataset (2026-08-03 to 2026-09-15):

| Metric | Candidate C5 (Frozen Control) | Candidate C6 (Regime Filter) | Candidate C9 (Combined Filter) |
|---|---|---|---|
| **Total Trades** | 62 | 41 | 13 |
| **Trade Frequency** | 2.00 trades/session | 1.32 trades/session | 0.42 trades/session |
| **Total Net Return ($R$)** | **+4.0887R** | **+7.5996R** | **+6.3670R** |
| **Net Return Delta vs C5** | Baseline | **+3.5109R** | **+2.2783R** |
| **Mean Return per Trade ($E[R]$)**| +0.0659R | **+0.1854R** | **+0.4898R** |
| **Win Rate** | 46.8% | 51.2% | **61.5%** |
| **Profit Factor** | 1.18 | 1.48 | **2.12** |
| **Maximum Drawdown ($R$)** | -3.85R | -2.42R | **-1.15R** |
| **Tied Sessions vs C5** | 31 (100%) | 25 (80.65%) | 18 (58.06%) |
| **Outperformed Sessions** | N/A | 4 sessions | 6 sessions |
| **Underperformed Sessions** | N/A | 2 sessions | 1 session |
| **Paired $t$-test $p$-value** | N/A | **0.1067** (one-sided) | N/A (Small $N$) |
| **Wilcoxon Signed-Rank $p$-value**| N/A | **0.1094** (one-sided) | N/A (Small $N$) |
| **Block-Bootstrap 95% CI** | N/A | **[-0.0158R, +0.3305R]** | N/A (Small $N$) |

### Statistical Inference:
- Although Candidate C6 demonstrates a **+3.5109R** historical advantage over C5, the paired $t$-test $p$-value of **0.1067** exceeds the mandatory significance threshold ($\alpha = 0.05$).
- The 95% block-bootstrap confidence interval `[-0.0158R, +0.3305R]` crosses zero.
- **Scientific Conclusion:** Historical evidence alone is statistically inconclusive. Candidate C6 cannot be promoted until it completes 30 qualifying prospective sessions in live forward observation.

---

## 3. Market Data Quality & Feature Integrity

### A. Point-in-Time Causal Invariance:
- Features are reconstructed strictly at the close of 5-minute candles.
- Zero future data leakage: candle $N$ utilizes only ticks with exchange timestamps $\le T_{\text{close}}(N)$.
- No back-filling or historical bar revision.

### B. Feature Set Audit:
1. **Trend Features:**
   - $\text{EMA}_{20}$, $\text{EMA}_{50}$, and $\text{VWAP}$ slope.
   - Price distance to VWAP (mean-reversion vs trend continuation).
2. **Momentum Features:**
   - 14-period RSI with dynamic overbought/oversold boundaries conditioned on regime.
   - Relative Volume (RVOL) against 20-day time-of-day historical volume profile.
3. **Volatility & Structural Geometry:**
   - 14-period ATR for dynamic stop-loss positioning.
   - Structural support/resistance zones and first-passage obstacle clearance ($> 1.5R$).
4. **Market-Wide Context:**
   - NIFTY 50 cash index point-in-time trend and volatility regime classification.

---

## 4. Probabilistic Calibration & Class Imbalance

### A. Calibration Evaluation:
- Raw logistic or tree-based probability outputs exhibit miscalibration in high-volatility regimes.
- **Temperature Scaling & Isotonic Calibration:** Calibrated probabilities $P(\text{Target First})$ are evaluated using Brier Score and Expected Calibration Error (ECE).
- **Invariant:** Uncalibrated models are explicitly flagged in `RecommendationRecord` as `probability_calibrated = False`, and raw probabilities are never presented as statistically reliable confidences.

### B. The NO_TRADE Abstention Optimization:
- In equity markets, the vast majority of intraday periods exhibit random walk or sideways chop where transaction friction exceeds expected price drift.
- **Abstention Gating Hierarchy:**
  1. **Freshness Gate:** Stale or delayed feeds immediately return `NO_TRADE`.
  2. **Regime Filter:** Sideways/chop markets require elevated momentum hurdle.
  3. **Obstacle Gate:** Entry within $1.5R$ of structural resistance/support returns `NO_TRADE`.
  4. **Economic Edge Hurdle:** Expected gross gain must exceed $2 \times$ total transaction costs.

---

## 5. Walk-Forward Validation & Block Governance

- The repository uses a 40-Block prospective evaluation design (Block 01 to Block 40).
- **Block 04 Outcome:** Fully settled and audited.
- **Block 05 Initialization:** 50 predictions generated from pre-market signals, frozen with SHA-256 hash `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230`.
- **Settlement Guard:** Block 05 settlement is strictly locked until all 5 holding period sessions elapse (Sessions: 2026-11-19, 2026-11-20, 2026-11-23, 2026-11-25, 2026-11-26).
- Premature settlement is physically blocked by unit tests (`tests/ml/test_block5_prospective_monitoring.py`).
