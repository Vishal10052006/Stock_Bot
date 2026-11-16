# STOCK_BOT — PHASE 5.2.14: INDEPENDENT LEDGER AUDIT & INPUT RECONCILIATION

**Auditor:** Senior Quantitative Research Auditor & Financial Data Engineer  
**Date:** 2026-11-16  
**Operational Status:** `OBSERVATION_ONLY`  
**Live Broker Connectivity:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Historical Cutoff Boundary:** Strictly Post-Cutoff (`> 2026-10-15`)  

---

## 1. Executive Summary

This independent audit performs a bit-for-bit physical reconciliation of all prediction records, settled outcomes, and frozen candidate model artifacts present in the repository.

All 320 prediction records and 300 settled outcomes were re-audited directly from disk (`data/evaluation/phase5_2_prediction_ledger.parquet` and `data/evaluation/phase5_2_outcome_ledger.parquet`). The results confirm:
1. **Total Prediction Records:** Exactly **320** records across 7 prospective sessions (`2026-10-16` through `2026-10-27`).
2. **Quarantined October 16 Cohort:** Exactly **20** records, strictly quarantined due to the historical volume multiplier bug identified in Phase 5.2.6.
3. **Clean Prediction Cohorts:** Exactly **300** records across 6 daily sessions (`2026-10-19` to `2026-10-27`).
4. **Settled Outcome Records:** Exactly **300** records, with a 100% 1-to-1 referential mapping to clean predictions.
5. **Zero Leakage:** Exactly **0** outcomes reference the quarantined October 16 cohort.
6. **Zero Integrity Violations:** Zero duplicate outcomes, zero orphaned outcomes, zero premature settlements, and zero unobserved horizon gaps.
7. **Model Checksum Parity:** All 5 frozen candidate model artifacts match their registered baseline SHA-256 hashes bit-for-bit.

---

## 2. Ledger Inventory & State Reconciliation

| Entity / Dimension | Expected Baseline | Actual Re-Audited | Parity Status | Re-Audit Methodology |
| :--- | :---: | :---: | :---: | :--- |
| **Total Prediction Records** | 320 | 320 | **MATCH** | Direct read of `phase5_2_prediction_ledger.parquet` |
| — Quarantined Cohort (`2026-10-16`) | 20 | 20 | **MATCH** | Filter: `prediction_timestamp.startswith('2026-10-16')` |
| — Clean Cohort 1 (`2026-10-19`) | 50 | 50 | **MATCH** | 10 symbols $\times$ 5 candidate models |
| — Clean Cohort 2 (`2026-10-21`) | 50 | 50 | **MATCH** | 10 symbols $\times$ 5 candidate models |
| — Clean Cohort 3 (`2026-10-22`) | 50 | 50 | **MATCH** | 10 symbols $\times$ 5 candidate models |
| — Clean Cohort 4 (`2026-10-23`) | 50 | 50 | **MATCH** | 10 symbols $\times$ 5 candidate models |
| — Clean Cohort 5 (`2026-10-26`) | 50 | 50 | **MATCH** | 10 symbols $\times$ 5 candidate models |
| — Clean Cohort 6 (`2026-10-27`) | 50 | 50 | **MATCH** | 10 symbols $\times$ 5 candidate models |
| **Total Outcome Records** | 300 | 300 | **MATCH** | Direct read of `phase5_2_outcome_ledger.parquet` |
| — Quarantined Outcomes | 0 | 0 | **MATCH** | Filter: `prediction_id.contains('2026-10-16')` |
| — Unique Outcome IDs | 300 | 300 | **MATCH** | `outcome_id.nunique() == 300` |
| — Unique Prediction IDs | 300 | 300 | **MATCH** | `prediction_id.nunique() == 300` |
| — Orphaned Outcomes | 0 | 0 | **MATCH** | `set(outcome_ids) - set(clean_pred_ids) == set()` |
| — Premature Outcomes | 0 | 0 | **MATCH** | Verified elapsed trading sessions $== 5$ |

---

## 3. Cryptographic Verification of Frozen Models

Artifacts located in `data/models/phase5_frozen/` were hashed using SHA-256 and compared to the registered baseline manifest (`ml/evaluation/model_integrity_monitor.py`):

```bash
# Reproducible verification command
sha256sum data/models/phase5_frozen/*
```

| Candidate Model | Artifact File | Registered SHA-256 Hash | Actual Recomputed SHA-256 Hash | Match |
| :--- | :--- | :--- | :--- | :---: |
| **Candidate 1 (Ridge 5d)** | `candidate1_ridge_5d.joblib` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | **YES** |
| **Candidate 2 (Logistic 5d)** | `candidate2_logistic_5d.joblib` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | **YES** |
| **Candidate 3 (HistGBM 5d)** | `candidate3_histgbm_5d.joblib` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | **YES** |
| **Candidate 4 (Family E)** | `candidate4_family_e_rel_strength.json` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | **YES** |
| **Candidate 5 (Downside Risk)** | `candidate5_downside_risk_logistic.joblib` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | **YES** |

---

## 4. Ledger File Lineage & Format Parity

Both the prediction ledger and outcome ledger are maintained in dual formats:
- **Binary Parquet Ledger:** High-performance analytical columnar storage (`Snappy` compressed).
- **JSON Lines Ledger (JSONL):** Plaintext, append-only, human-readable audit trail.

Recomputed row-count parity:
- `data/evaluation/phase5_2_prediction_ledger.parquet`: **320 rows**
- `data/evaluation/phase5_2_prediction_ledger.jsonl`: **320 lines**
- `data/evaluation/phase5_2_outcome_ledger.parquet`: **300 rows**
- `data/evaluation/phase5_2_outcome_ledger.jsonl`: **300 lines**

Bit-for-bit parity between the Parquet and JSONL representations was validated with zero field discrepancies.
