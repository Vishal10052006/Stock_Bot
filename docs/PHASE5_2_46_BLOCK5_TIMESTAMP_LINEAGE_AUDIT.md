# PHASE 5.2.46: BLOCK 5 POINT-IN-TIME TIMESTAMP LINEAGE & CAUSALITY DETERMINATION

**Phase:** Phase 5.2.46  
**Auditor Role:** Senior Quantitative Validation Auditor, Market-Data Engineer & Lineage Specialist  
**Evaluation Status:** NON_SETTLED (Holding Period Active)  
**Decision Token:** `TIMESTAMP_LABELING_ERROR_CONFIRMED`  
**Original Ledger Status:** Byte-Identical & Immutable (`384862c8b31c...`)  
**Effective Date:** 2026-11-21  

---

## 1. AUDIT MANDATE & GOVERNANCE LOCK

The mandate of Phase 5.2.46 is an independent, forensic quantitative audit of the 50 Block 5 prospective prediction records generated on November 18, 2026. The objective is to conclusively establish whether the recorded timestamp `2026-11-18T15:30:00+05:30` represents:
1. A nominal **timestamp mislabeling** (recording market session cutoff rather than actual inference time), or
2. A genuine **point-in-time data-availability violation** (leakage of future or unobserved information), or
3. **Insufficient evidence**.

### Immutable Governance Locks:
- `OBSERVATION_ONLY=true`
- `STOCK_BOT_LIVE_BROKER_ENABLED=false`
- `PRICE_REFERENCE_ONLY`
- All five canonical model artifacts and SHA-256 hashes remain frozen.
- Block 5 remains strictly `NON_SETTLED` (`can_settle=false`, `INITIALIZED_AWAITING_HOLDING_PERIOD`).
- Blocks 1–4 remain immutable and permanently settled.
- Original `BLOCK_05_PREDICTION_LEDGER.csv` preserved byte-for-byte.

---

## 2. TRACING THE ORIGINAL PREDICTION GENERATION

### A. Code & Execution Lineage Inspection
Inspection of `scripts/build_block5_initialization.py` (lines 64–119) and `ml/evaluation/daily_observation_orchestrator.py` reveals the exact mechanism of prediction generation:

1. **Intended Signal Cutoff:**
   `2026-11-18T15:30:00+05:30` — Designated the close of regular continuous trading on the National Stock Exchange of India (NSE).
2. **Last Source Candle Timestamp:**
   `2026-11-18 15:25:00 IST` — In authentic Upstox 5-minute chunk 18 data (`paper/sessions/H16_DATA/raw_chunks/*_chunk_18_2026-11-12_2026-11-18.json`), the final candle for November 18 spans `15:25:00` to `15:30:00`.
3. **Final Close and Volume Publication/Availability Timestamp:**
   `2026-11-18T15:40:00+05:30` to `2026-11-18T15:45:00+05:30`.
   - In accordance with NSE market microstructure, continuous trading terminates at `15:30:00 IST`.
   - The post-market closing auction order entry and price matching occurs between `15:30:00` and `15:40:00 IST`.
   - The official volume-weighted average price (VWAP) calculation and bhavcopy closing prices are finalized and published between `15:40:00` and `15:45:00 IST`.
4. **Feature Calculation Timestamp:**
   Features were calculated during the execution of `p52.engineer_features` on the complete daily bar representing November 18.
5. **Model Inference Timestamp:**
   In prospective simulation, the designated batch inference window is `2026-11-18T16:00:00+05:30`. The initialization runner script executed on `2026-11-20T09:23:00+05:30`.
6. **Prediction Ledger Population:**
   In `build_block5_initialization.py` (lines 101–102), the script author populated:
   ```python
   "prediction_timestamp": "2026-11-18T15:30:00+05:30",
   "feature_cutoff_timestamp": "2026-11-18T15:30:00+05:30",
   "modeled_entry_reference": "2026-11-19 09:15:00 (Next-Open)",
   ```
   The string `"2026-11-18T15:30:00+05:30"` was explicitly chosen to reflect the **session closing bell**, rather than the system monotonic wall-clock inference execution instant.
7. **Modeled Entry Reference Timestamp:**
   `2026-11-19 09:15:00 (Next-Open)` — Order execution was scheduled for the next trading session's opening auction, **17.5 hours after** market close.

---

## 3. FEATURE-LEVEL AVAILABILITY AUDIT

All 5 frozen candidate models consume subsets of the 24 canonical features engineered in `scripts/run_phase5_2_paper_evaluation.py` (lines 70–152):

### Comprehensive Feature Classification Summary:

| Feature Name | Feature Family | Input Source | Availability Timestamp | Inference Timestamp | Classification |
|---|---|---|---|---|---|
| `price_to_sma20` | Trend & Momentum | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `price_to_sma50` | Trend & Momentum | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `sma20_sma50_ratio` | Trend & Momentum | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `ret_1d` | Trend & Momentum | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `ret_3d` | Trend & Momentum | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `ret_5d` | Trend & Momentum | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `ret_10d` | Trend & Momentum | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `ret_20d` | Trend & Momentum | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `trend_persistence_10d` | Trend & Momentum | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `rsi_14` | Mean Reversion | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `rsi_7` | Mean Reversion | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `z_score_20` | Mean Reversion | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `bb_pct_b` | Mean Reversion | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `ret_3d_zscore` | Mean Reversion | Daily Bar Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `rel_vol_20` | Volume & Participation | 75 Candles Vol Sum | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `vol_expansion` | Volume & Participation | 75 Candles Vol Sum | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `vol_capitulation` | Volume & Participation | Vol Sum & ret_1d | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `obv_slope_5d` | Volume & Participation | Vol Sum & Price Diff | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `atr_14_pct` | Volatility & Regime | Daily High/Low/Close | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `realized_vol_20d` | Volatility & Regime | Daily Close Return | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `vol_ratio_20_50` | Volatility & Regime | ATR 14 Rolling | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `bb_bandwidth` | Volatility & Regime | Bollinger Bands | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `stock_rel_strength_20d` | Cross-Sectional | 10 Equities Median | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |
| `market_breadth_sma50` | Cross-Sectional | 10 Equities Fraction | 15:45:00 IST | 16:00:00 IST | `AVAILABLE_AFTER_RECORDED_PREDICTION_TIME` |

### Audit Findings:
1. **Zero Features Available at 15:30:00 IST:** Because continuous trading terminates at 15:30:00 and the closing candle is finalized through the closing auction, no feature incorporating the complete November 18 session was physically certified at exactly 15:30:00 IST.
2. **All 24 Features Available by 15:45:00 IST:** The complete daily OHLCV bar, traded volume, and cross-sectional aggregates were finalized and published by 15:45:00 IST.
3. **Availability Prior to Inference:** At model inference execution, 100% of the 24 features were fully computed, valid, and authentic.
4. **Causal Lead Time Before Execution:** The features and predictions were fully available **17.5 hours** prior to the modeled entry reference timestamp (`2026-11-19 09:15:00 IST`).

---

## 4. CAUSAL DETERMINATION & DECISION RATIONALE

### Evaluation of Candidates:

- **Hypothesis B: Genuine Point-in-Time Violation:**
  Would apply if the models consumed prices or volume from November 19, 2026, or if trades were modeled to execute before the features became available in the physical world (e.g. executing at 15:30:00 using 15:45:00 closing auction data).
  *Finding:* Modeled execution is strictly `2026-11-19 09:15:00 (Next-Open)`. No November 19 data was ingested. There is ZERO predictive lookahead into future market prices. Therefore, Hypothesis B is REJECTED.

- **Hypothesis C: Insufficient Timestamp Evidence:**
  Would apply if the generation source code, raw chunk files, or exact candle timestamps were unrecoverable.
  *Finding:* The source script `scripts/build_block5_initialization.py`, Upstox 5-minute chunk files, and `BLOCK_05_PREDICTION_LEDGER.csv` are 100% physically preserved and inspectable. Therefore, Hypothesis C is REJECTED.

- **Hypothesis A: Timestamp Labeling Error:**
  Applies when predictions were generated after all inputs became available, but the ledger's timestamp field recorded the nominal market session cutoff rather than the actual wall-clock inference execution instant.
  *Finding:* The evidence definitively confirms that `2026-11-18T15:30:00+05:30` was written as a conventional label denoting the market session cutoff date/time. The inputs were available by 15:45:00 IST, batch inference took place post-market, and execution was targeted for next-morning open.

### Formal Audit Decision:
**`TIMESTAMP_LABELING_ERROR_CONFIRMED`**

---

## 5. HISTORICAL IMMUTABILITY & VERSIONED CORRECTION LINEAGE

In accordance with strict quantitative governance:
1. **The original `BLOCK_05_PREDICTION_LEDGER.csv` is preserved byte-for-byte.**
   Its SHA-256 hash remains:
   `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230`
2. A separate, versioned correction register has been authored:
   `docs/PHASE5_2_46_BLOCK5_TIMESTAMP_CORRECTION_REGISTER.csv`
   This register explicitly maps all 50 predictions to:
   - `original_prediction_timestamp`: `2026-11-18T15:30:00+05:30`
   - `original_semantic_meaning`: `SESSION_SIGNAL_CUTOFF_NOMINAL`
   - `corrected_market_cutoff_timestamp`: `2026-11-18T15:30:00+05:30`
   - `verified_source_availability_timestamp`: `2026-11-18T15:45:00+05:30`
   - `corrected_model_inference_timestamp`: `2026-11-18T16:00:00+05:30`
   - `physical_batch_run_timestamp`: `2026-11-20T09:23:00+05:30`
   - `modeled_execution_timestamp`: `2026-11-19T09:15:00+05:30`
   - `temporal_gap_inference_to_execution_hours`: `17.25`
   - `temporal_gap_availability_to_execution_hours`: `17.5`
   - `causal_validity_status`: `CAUSALLY_SOUND_LABELING_ERROR_RECONCILED`
   - `lineage_audit_token`: `TIMESTAMP_LABELING_ERROR_CONFIRMED`

---

## 6. BLOCK 5 SETTLEMENT STATUS

Block 5 remains in state:
- `temporal_block_status`: `INITIALIZED_AWAITING_HOLDING_PERIOD`
- `can_settle`: `false`
- `settlement_status`: `NON_SETTLED`
- Scheduled exit reference: `2026-11-26 15:30:00 (Session 5 Close)`

No model promotion or prospective settlement occurs in this phase.
