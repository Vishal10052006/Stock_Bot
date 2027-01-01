# STOCK_BOT — PHASE 5.2.12 PROSPECTIVE VALIDATION PROTOCOL

## 1. Governance & Operational Authority

- **Operational Authority**: `OBSERVATION_ONLY`.
- **Live Broker Enforcement**: `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Hardcoded and locked).
- **Zero Real Capital**: No live order routing, paper execution only, no capital at risk.
- **Model Freeze**: All 5 candidate models are frozen. Zero retraining, hyperparameter tuning, feature re-engineering, or threshold adjustments are permitted.
- **Historical Cutoff**: Strictly post-cutoff ($> 2026\text{-}10\text{-}15$). Zero historical training observations may be modified.

---

## 2. Certified Point-in-Time Universe

The observation universe consists of exactly ten certified National Stock Exchange (NSE) large-cap equities:

$$\mathcal{U} = \{\text{AXISBANK}, \text{BHARTIARTL}, \text{HDFCBANK}, \text{ICICIBANK}, \text{INFY}, \text{ITC}, \text{LT}, \text{RELIANCE}, \text{SBIN}, \text{TCS}\}$$

### Universe Integrity Rules
1. **No Silent Universe Reduction**: If any symbol is missing from market feeds on session $t$, Family E (cross-sectional ranking) must immediately fail-closed and block prediction generation.
2. **Synchronized Time Stamps**: All candle observations across the 10 assets must align to identical 5-minute bucket intervals ending at 15:25 IST.
3. **Volume Provenance**: Volume must represent authentic exchange-traded share turnover. Zero-volume flatline bars or tick-count proxies trigger instant quarantine.

---

## 3. Nine-Stage Input Quality Gate

Before any prediction record is emitted, incoming session market data must successfully clear all nine verification stages:

1. **Exchange Trading Calendar Verification**: Session date confirmed open on official NSE holiday schedule.
2. **Post-Cutoff Temporal Lineage**: Session date confirmed strictly $> 2026\text{-}10\text{-}15$.
3. **Point-in-Time Universe Completeness**: Exactly 10 certified symbols present.
4. **Candle Geometry Invariant**: Valid OHLC bounds ($H \ge \max(O,C)$ and $L \le \min(O,C)$) for all 75 intraday candles.
5. **Volume Turnout Verification**: Daily share volume $> 1,000,000$ shares per equity; zero synthetic proxies.
6. **Feature Freshness & Causality**: Rolling indicators computed using only $t \le T_0$ data; zero look-ahead contamination.
7. **Feature Schema & Ordering**: Exact 24-feature vector schema matching frozen model training manifests.
8. **Cryptographic Model Hash Verification**: Re-compute SHA-256 for all 5 frozen candidate artifacts against registered baselines.
9. **Ledger Referential & Idempotency Audit**: Verification that cohort has not been previously scored; duplicate prediction generation blocked.

---

## 4. Multi-Cohort Observation & Settlement Protocol

### 4.1 Cohort Generation
- For every regular NSE trading session $T_0$, 50 prospective predictions are recorded (10 equities $\times$ 5 candidate models).
- Predictions are stamped with deterministic prediction IDs, input snapshot hashes, and feature snapshot hashes.

### 4.2 Outcome Settlement Horizons
- Holding Horizon: Strictly 5 completed trading sessions ($H=5$).
- Entry Reference: Closing auction price of Session $T_0$ (at 15:30 IST).
- Exit Reference: Closing auction price of Session $T_0 + 5$ (at 15:30 IST).
- Premature Settlement Invariant: A cohort may **only** be settled once the exchange calendar registers 5 completed post-entry trading sessions. Any intermediate evaluation is strictly labeled `PENDING_MATURITY`.

### 4.3 Transaction Friction Accounting
- **Base Round-Trip Friction**: $39.0\text{ bps}$ ($0.00390$) representing STT ($0.10\%$ deliverable buy/sell), exchange turnover charges, SEBI turnover fees, stamp duty, and execution slippage ($20\text{ bps}$).
- **Stress-Test Friction**: $60.0\text{ bps}$ ($0.00600$) to evaluate model resilience under wide bid-ask spread and liquidity stress.

---

## 5. Minimum Evidence Gates for Statistical Qualification

To prevent premature alpha claims or sample-size illusions, the following minimum evidence thresholds must be met before candidate viability can be formally adjudicated:

1. **Independent Trading Dates**: At least **40 distinct market dates** ($T \ge 40$).
2. **Matured Prediction Count**: At least **100 matured predictions per candidate** ($N \ge 100$).
3. **Dependence-Aware Inference**: Standard errors and confidence intervals must account for cross-sectional market correlation ($\bar{\rho} \approx 0.50$) using clustered standard errors, block bootstrapping, and effective sample size ($N_{\text{eff}}$) corrections.
4. **Economic Expectancy**: Positive net expectancy after friction under both base ($39.0\text{ bps}$) and stress ($60.0\text{ bps}$) cost regimes.
