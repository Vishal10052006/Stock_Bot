# STOCK_BOT — PHASE 5.2.8: SOURCE-TO-FEATURE DATA LINEAGE REPORT

**Operational Stage:** Phase 5.2.8 Supervised Clean-Session Validation  
**Auditor Role:** Market Data Architect, Quantitative Feature Engineer  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Execution:** `LOCKED / DISABLED`  
**Audit Timestamp:** `2026-11-15T12:07:00+05:30`  

---

## 1. Executive Summary

This report establishes the complete mathematical, computational, and file-level lineage tracing market data from authentic exchange tick chunks to final normalized feature vectors evaluated by frozen candidate models.

---

## 2. File-Level Ingestion Lineage

```
Upstox Raw API Chunks (5-minute OHLCV candles)
  │
  ├── File Path: paper/sessions/H16_DATA/raw_chunks/{SYM}_chunk_{NN}_{START}_{END}.json
  ├── Structure: JSON payload with format:
  │   ["2026-10-19T09:15:00+05:30", open, high, low, close, volume, oi]
  │
  ▼
Daily Bar Aggregation Adapter (scripts/run_phase5_2_4_daily_observation.py)
  │
  ├── Chronological Sorting: candles.sort(key=lambda x: x[0])
  ├── Daily Open: candles[0][1]
  ├── Daily High: max(c[2] for c in candles)
  ├── Daily Low: min(c[3] for c in candles)
  ├── Daily Close: candles[-1][4]
  └── Daily Traded Volume: sum(c[5] for c in candles)
  │
  ▼
Input Quality Gate (ml/evaluation/input_quality_gate.py)
  │
  ├── Input Snapshot Hash: SHA-256 of {"date", "symbol", "open", "high", "low", "close", "volume"}
  └── Gating Validation: Volume authenticity & 10-symbol universe completeness
  │
  ▼
Point-in-Time Feature Engineering (scripts/run_phase5_2_paper_evaluation.py)
  │
  ├── 24-Feature Vector (Time-Series Models 1, 2, 3, 5)
  └── 1-Feature Relative Strength (Cross-Sectional Model 4)
  │
  ▼
Feature Snapshot Hash
  └── SHA-256 of calculated feature dictionary
```

---

## 3. Mathematical Feature Lineage (24-Feature Schema)

For each security $i$ at date $t$, features are computed using closing price $P_t$, low $L_t$, high $H_t$, and authentic traded share volume $V_t$:

### 3.1 Trend & Momentum (9 Features)
1. **`ret_1d`**: $\frac{P_t}{P_{t-1}} - 1.0$
2. **`ret_3d`**: $\frac{P_t}{P_{t-3}} - 1.0$
3. **`ret_5d`**: $\frac{P_t}{P_{t-5}} - 1.0$
4. **`ret_10d`**: $\frac{P_t}{P_{t-10}} - 1.0$
5. **`ret_20d`**: $\frac{P_t}{P_{t-20}} - 1.0$
6. **`price_to_sma20`**: $\frac{P_t}{\text{SMA}_{20}(P)} - 1.0$
7. **`price_to_sma50`**: $\frac{P_t}{\text{SMA}_{50}(P)} - 1.0$
8. **`sma20_sma50_ratio`**: $\frac{\text{SMA}_{20}(P)}{\text{SMA}_{50}(P)} - 1.0$
9. **`trend_persistence_10d`**: $\frac{1}{10} \sum_{k=0}^9 \mathbb{I}(P_{t-k} > P_{t-k-1})$

### 3.2 Mean Reversion (5 Features)
10. **`rsi_14`**: Standard 14-period Wilder Relative Strength Index.
11. **`rsi_7`**: Fast 7-period Wilder Relative Strength Index.
12. **`z_score_20`**: $\frac{P_t - \text{SMA}_{20}(P)}{\sigma_{20}(P) + 10^{-10}}$
13. **`bb_pct_b`**: $\frac{P_t - \text{BB}_{\text{lower}}}{\text{BB}_{\text{upper}} - \text{BB}_{\text{lower}} + 10^{-10}}$
14. **`ret_3d_zscore`**: $\frac{\text{ret}_{3d}}{\sigma_{20}(\text{ret}_{1d}) \cdot \sqrt{3} + 10^{-10}}$

### 3.3 Volume & Participation (4 Features — Highly Sensitive)
15. **`rel_vol_20`**: $\frac{V_t}{\text{SMA}_{20}(V) + 10^{-10}}$
16. **`vol_expansion`**: $\mathbb{I}(V_t > 1.5 \times \text{SMA}_{20}(V))$
17. **`vol_capitulation`**: $\mathbb{I}(V_t > 2.0 \times \text{SMA}_{20}(V) \land \text{ret}_{1d} < -0.015)$
18. **`obv_slope_5d`**: $\frac{\text{OBV}_t - \text{OBV}_{t-5}}{5 \times \text{SMA}_{20}(V) + 10^{-10}}$, where $\text{OBV}_t = \text{OBV}_{t-1} + \text{sign}(\Delta P_t) \cdot V_t$

### 3.4 Volatility & Regime (5 Features)
19. **`atr_14_pct`**: $\frac{\text{ATR}_{14}(H, L, P)}{P_t}$
20. **`realized_vol_20d`**: $\sigma_{20}(\text{ret}_{1d}) \cdot \sqrt{252}$
21. **`vol_ratio_20_50`**: $\frac{\text{atr\_14\_pct}_t}{\text{SMA}_{50}(\text{atr\_14\_pct}) + 10^{-10}}$
22. **`bb_bandwidth`**: $\frac{\text{BB}_{\text{upper}} - \text{BB}_{\text{lower}}}{\text{SMA}_{20}(P) + 10^{-10}}$
23. **Reserved slot** (Internal calibration scale).

### 3.5 Cross-Sectional Feature (Candidate 4 Only)
24. **`stock_rel_strength_20d`**: $\text{ret}_{20d, i} - \text{median}_{j \in \mathcal{U}}(\text{ret}_{20d, j})$

---

## 4. Concrete Lineage Sample (2026-10-19: SBIN)

| Transformation Step | Concrete Value / Hash | Verification Method |
| :--- | :--- | :--- |
| **Raw Candle Count** | 75 five-minute bars | Verified in `SBIN_chunk_13_2026-09-27_2026-10-22.json` |
| **Aggregated Daily OHLC** | O=962.60, H=983.80, L=960.70, C=973.70 | Matched candle extremes |
| **Aggregated Volume** | **15,079,976 shares** | Sum of 75 Upstox candle volumes |
| **Input Snapshot Hash** | `91e4a31776ceb7405e3a89e023c68dfaa490e5f22e2b92f9b8cceae3a69a0445` | Deterministic SHA-256 of input dict |
| **Engineered `rel_vol_20`** | **1.8687** (Volume expansion active) | Computed from genuine historical volume series |
| **Engineered `ret_20d`** | +0.0768 (+7.68% 20-day return) | Verified against 20-day prior close |
| **Universe 20d Median** | +0.0245 (+2.45% 10-stock median) | Verified across all 10 stocks |
| **`stock_rel_strength_20d`** | **+0.0523** (+5.23% outperformance) | Candidate 4 feature |
| **Feature Snapshot Hash** | `5539fa0d35a50787ca13e7dbb13b784ae510d0f666f8be52eefec1172827170a` | Deterministic SHA-256 of feature dict |
| **Prediction Generated** | Direction=+1, Return=+0.0052, Confidence=0.26 | Candidate 1 (Ridge 5d) |
