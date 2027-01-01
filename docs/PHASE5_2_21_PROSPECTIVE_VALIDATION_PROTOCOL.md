# PHASE 5.2.21 — PROSPECTIVE VALIDATION PROTOCOL & INDEPENDENT EVIDENCE FRAMEWORK

## 1. Executive Charter & Governance Mandate
This document establishes the authoritative prospective validation protocol for the **STOCK_BOT** quantitative trading system. The mandate is to operate an immutable, out-of-sample forward evaluation framework to accumulate statistically rigorous, economically validated evidence of predictive alpha on genuinely unseen future market data.

### Strict Governance Constraints (Non-Negotiable)
1. **Operational Authority**: Strictly `OBSERVATION_ONLY`.
2. **Broker Connectivity**: `STOCK_BOT_LIVE_BROKER_ENABLED=false` permanently locked.
3. **Capital Allocation**: ₹0.00 (Zero real capital, zero live order routing).
4. **Model Architecture**: Frozen artifacts; zero retraining, recalibration, hyperparameter tuning, feature selection, or post-hoc threshold adjustment.
5. **Ledger Immutability**: Historical prediction and outcome records are strictly append-only; retrospective alteration is mathematically prohibited.
6. **Promotion Gate**: Minimum **40 non-overlapping temporal blocks** ($T \ge 40$, equivalent to 200 trading sessions) required before any candidate can be considered for capital allocation or production promotion.

---

## 2. Statistical Independence & The 40-Block Architecture

### 2.1 The Flaw of Overlapping Evaluation Windows
In continuous quantitative trading systems, models frequently generate signals on consecutive trading days ($T, T+1, T+2, \dots$) with fixed forward evaluation horizons (e.g., 5 sessions). While overlapping cohorts are useful for continuous rolling portfolio equity curve simulation, they violate the statistical assumption of **independent and identically distributed (i.i.d.) observations**:
- A 5-session return starting on Day $T$ shares 4 trading sessions with Day $T+1$, 3 sessions with Day $T+2$, and so forth.
- The resulting return series exhibits high serial autocorrelation ($\rho \approx 0.80$).
- Counting overlapping cohorts as independent statistical degrees of freedom severely inflates sample size ($N_{\text{eff}} \ll N$), leading to spurious statistical significance ($t$-statistic inflation) and false discoveries.

### 2.2 The Authoritative Non-Overlapping Block Architecture
To eliminate serial dependence, the prospective validation protocol structures all forward evidence into discrete, non-overlapping 5-session blocks:
$$\text{Block}_k = \{ \text{Session}_{(k-1) \times 5 + 1}, \dots, \text{Session}_{k \times 5} \}$$
$$\text{Intersection}(\text{Block}_j, \text{Block}_k) = \emptyset \quad \forall j \neq k$$

- **Block Structure**: Exactly 5 consecutive, eligible NSE trading sessions per block.
- **Independence Guarantee**: No overlapping market hours, holding sessions, or forward return intervals exist between qualifying blocks.
- **Evidence Accumulation Target**:
  $$\text{Minimum Gate Requirement} = 40 \text{ Blocks} \times 5 \text{ Sessions} = 200 \text{ Eligible Trading Sessions}$$
- Reaching the 40-block gate authorizes an independent governance review; it does **not** guarantee automatic deployment. Profitability must be independently established through cost-adjusted economic performance.

---

## 3. Cryptographic Verification & Frozen Candidate Registry

Before every prospective inference cycle, the execution harness verifies the SHA-256 cryptographic digest of all model artifacts against the registered baseline established in Phase 5.2.1 / Phase 5.2.8.

### Frozen Model Baseline Registry

| Candidate ID | Algorithm | Registered Artifact File | Mandatory SHA-256 Checksum | Schema Version |
| :--- | :--- | :--- | :--- | :---: |
| **Candidate 1** | Ridge Regression (5d) | `candidate1_ridge_5d.joblib` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | `v1.0_24feat` |
| **Candidate 2** | Logistic Regression (5d) | `candidate2_logistic_5d.joblib` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | `v1.0_24feat` |
| **Candidate 3** | HistGradientBoosting (5d) | `candidate3_histgbm_5d.joblib` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | `v1.0_24feat` |
| **Candidate 4** | Relative Strength Rule | `candidate4_family_e_rel_strength.json`| `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | `v1.0_1feat` |
| **Candidate 5** | Downside Risk Logistic | `candidate5_downside_risk_logistic.joblib`| `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | `v1.0_24feat` |

### Fail-Closed Quarantine Rule
If any artifact hash, feature ordering, or preprocessing parameter diverges from the registered baseline:
- The inference engine must **fail closed immediately**.
- The affected observation must be flagged as `QUARANTINED_HASH_MISMATCH`.
- Zero automatic fallback or model substitution is permitted under any circumstances.

---

## 4. Prospective Prediction Lifecycle & Anti-Lookahead Controls

1. **Input Data Freeze**: Input OHLCV candles close at **15:30:00 IST**.
2. **Feature Snapshot & Hashing**: All 24 engineered features are generated and hashed into an immutable snapshot digest.
3. **Model Inference**: Inferences are generated between 15:31:00 and 15:35:00 IST.
4. **Pre-Outcome Persistence**: The prediction record—containing symbol, predicted return, predicted direction, model hash, and input checksum—is committed to append-only parquet storage **strictly before** any future price data is observed.
5. **Signal Publication**: Publicly timestamped at **16:00:00 IST**.

---

## 5. Outcome Maturity & Settlement Protocol

1. **Horizon Measurement**: The evaluation horizon is exactly 5 trading sessions from signal entry date ($T+5$).
2. **Exchange Trading Calendar**: Sessions are validated against the official NSE holiday schedule. Non-trading days (weekends, exchange holidays) do not count toward session maturity.
3. **Data Integrity & Gaps**: Realized prices must be sourced directly from verified NSE bhavcopy / OHLCV archives.
   - If market data for any session is missing, the observation is flagged as `DATA_GAP_QUARANTINED`.
   - **Zero Synthetic Imputation**: Under no circumstances may missing outcomes be set to 0.00% return or synthetically interpolated.
4. **Maturity Settlement**: Realized return is computed as:
   $$R_{\text{realized}} = \frac{P_{\text{exit}} - P_{\text{entry}}}{P_{\text{entry}}}$$

---

## 6. Execution Evidence Classification

To maintain scientific integrity between theoretical models and real-world trading, all executions are categorized into one of four verified evidence tiers:

1. **`VERIFIED_EXECUTION`**: Live broker execution backed by an official exchange trade confirmation number, timestamped fill report, and broker demat settlement receipt.
2. **`PRICE_REFERENCE_ONLY`**: Simulated execution matched against authentic exchange ticker prices ($P_{\text{close}}$ or $P_{\text{open}}$) without Level 2/3 order book queue priority or live fill receipts. *(All current STOCK_BOT observations reside in this tier)*.
3. **`MODELLED_EXECUTION`**: Simulated execution with modeled slippage, depth constraints, and latency buffers applied to historical quotes.
4. **`EXECUTION_UNVERIFIED`**: Hypothetical fills assuming zero friction, unvalidated mid-prices, or unverified fills.

---

## 7. Performance & Risk Monitoring Metric Suite

### Predictive Accuracy Metrics
- **Pearson Information Coefficient (IC)**: Correlation between predicted and realized return.
- **Spearman Rank IC**: Rank correlation measuring cross-sectional sorting ability.
- **Directional Accuracy (%)**: Percentage of correct sign forecasts ($\text{sign}(\hat{y}) == \text{sign}(y)$).
- **Mean Absolute Error (MAE)** & **Root Mean Squared Error (RMSE)**.

### Economic Portfolio Metrics
- **Gross Return (%)** & **Cost-Adjusted Net Return (%)** (modeled under verified 32.11 bps delivery friction).
- **Time-Weighted Return (TWR)** and **Maximum Drawdown (Max DD)**.
- **Net Benchmark-Relative Alpha (bps)** against:
  1. Equal-Weight 10-Stock Universe
  2. NIFTY 50 Index
  3. Random Top-2 Strategy
  4. Cash (Risk-Free 0.0%)

---

## 8. Operational Daily Monitor & Reporting

The daily validation orchestrator ([ml/evaluation/prospective_validator.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/ml/evaluation/prospective_validator.py)) executes at the end of each session to:
1. Verify governance locks and disabled broker flags.
2. Confirm cryptographic integrity of all 5 frozen candidate models.
3. Verify ledger row counts (320 predictions, 300 matured outcomes).
4. Update the 40-block progress tracking calendar.
5. Export daily operational status reports.
