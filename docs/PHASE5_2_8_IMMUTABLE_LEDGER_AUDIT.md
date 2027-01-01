# STOCK_BOT — PHASE 5.2.8: IMMUTABLE OBSERVATION LEDGER AUDIT

**Operational Stage:** Phase 5.2.8 Supervised Clean-Session Validation  
**Auditor Role:** Quantitative Database Architect, Ledger Integrity Auditor  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Execution:** `LOCKED / DISABLED`  
**Audit Timestamp:** `2026-11-15T12:08:00+05:30`  

---

## 1. Executive Summary

This audit examined the physical on-disk persistence ledgers located at:
- `data/evaluation/phase5_2_prediction_ledger.parquet`
- `data/evaluation/phase5_2_prediction_ledger.jsonl`
- `data/evaluation/phase5_2_outcome_ledger.parquet`
- `data/evaluation/phase5_2_outcome_ledger.jsonl`

The audit conclusively validates:
1. **Total Predictions on File:** Exactly **70 records** (20 quarantined from `2026-10-16` + 50 clean eligible from `2026-10-19`).
2. **Dual-Format Parity:** Parquet and JSONL line counts, schemas, and values match with 100% precision.
3. **Zero Duplicates:** 70 unique prediction IDs; 0 duplicate keys.
4. **Cryptographic Hash Verification:** Every single record's `immutable_hash` was independently recomputed and verified matching `sha256_dict(record)`.
5. **Separation of Concerns:** Prediction generation is strictly isolated from outcome settlement. Outcome ledger holds exactly 0 premature records.

---

## 2. Ledger Composition Breakdown

| Session Date | Candidate Models Evaluated | Securities Evaluated | Record Count | Data Eligibility Status | Quality Gate Result |
| :---: | :--- | :--- | :---: | :---: | :---: |
| **`2026-10-16`** | Candidates 1, 2, 3, 4, 5 | `HDFCBANK`, `ITC`, `RELIANCE`, `TCS` (4 stocks) | **20** | `INELIGIBLE_FOR_PRIMARY_PERFORMANCE_EVALUATION` | `QUARANTINED` / `BLOCKED` |
| **`2026-10-19`** | Candidates 1, 2, 3, 4, 5 | All 10 certified universe securities | **50** | `CERTIFIED_ELIGIBLE` | `ELIGIBLE` |
| **Total** | — | — | **70** | — | — |

---

## 3. Cryptographic Verification & Provenance Fields

For all 50 clean predictions generated on `2026-10-19`, the following cryptographic provenance fields are committed to disk:

```json
{
  "prediction_id": "PRED-2026-10-19-BHARTIARTL-Candidate1_Ridge_5d",
  "symbol": "BHARTIARTL",
  "prediction_timestamp": "2026-10-19T15:30:00+05:30",
  "available_ohlcv_timestamp": "2026-10-19T15:30:00+05:30",
  "feature_values": {
    "price_to_sma20": -0.0125,
    "price_to_sma50": -0.0084,
    "sma20_sma50_ratio": 0.0041,
    "ret_1d": -0.0156,
    "ret_3d": -0.0089
  },
  "model_name": "Candidate_1_Ridge_5d",
  "model_version": "v1.0_frozen",
  "model_artifact_hash": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
  "predicted_direction": -1,
  "predicted_return": -0.00342,
  "predicted_downside_probability": 0.0,
  "forecast_horizon": "5d",
  "prediction_confidence": 0.171,
  "data_eligibility_status": "CERTIFIED_ELIGIBLE",
  "input_snapshot_hash": "de2f25bb679adc07fe0d9c9231406a9e886666e2c1cf4153438c48a4362977b3",
  "feature_snapshot_hash": "e0085afbb669d2a6305a831202f3d44f49d52a9f17abd510753644b9cc86dd00",
  "source_data_provenance": "AUTHENTIC_UPSTOX_NSE_OHLCV_FEED",
  "quality_gate_result": "ELIGIBLE",
  "immutable_hash": "e063c5f2f0fc69c6f59131a48c1f41335c310adfe8b4744ff71883bde535d710"
}
```

---

## 4. Outcome Ledger Status & Maturation Schedule

- **Outcome Ledger Rows:** **0 rows** in Parquet and JSONL.
- **Pending Outcomes:** Exactly **70 pending predictions**.
- **Holding Horizon Enforcement:**
  - Predictions from `2026-10-16` require Day 5 close (`2026-10-26`), currently unobserved.
  - Predictions from `2026-10-19` require 5 subsequent completed trading sessions:
    - Session 1: `2026-10-21` (Wed)
    - Session 2: `2026-10-22` (Thu)
    - Session 3: `2026-10-23` (Fri)
    - Session 4: `2026-10-26` (Mon)
    - Session 5: `2026-10-27` (Tue) — **Expected Maturity Date**.
  - No premature settlement occurred.
