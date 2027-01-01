# STOCK_BOT — PHASE 5.2.6: LEDGER INTEGRITY REPORT

**Operational Stage:** Phase 5.2.6 Prospective Ledger Audit & Parity Verification  
**Evaluation Scope:** `data/evaluation/phase5_2_prediction_ledger.*` & `data/evaluation/phase5_2_outcome_ledger.*`  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Execution:** `LOCKED / DISABLED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Audit Timestamp:** `2026-11-15T11:42:19+05:30`  

---

## 1. Executive Summary

This audit independently verifies the immutability, cryptographic consistency, and dual-format parity of the STOCK_BOT prospective prediction and outcome ledgers following the completion of the Phase 5.2.6 settlement audit.

### Audit Invariants Confirmed:
1. **Prediction Ledger Preservation:** Exactly 20 prediction records exist on disk. Zero records have been added, modified, or deleted.
2. **Cryptographic Integrity:** All 20 stored `immutable_hash` values match 100% of their recomputed SHA-256 digest calculations.
3. **Dual-Format Parity:** Line count in `phase5_2_prediction_ledger.jsonl` (20) matches row count in `phase5_2_prediction_ledger.parquet` (20) with identical column schemas and zero row discrepancies.
4. **Historical Boundary Compliance:** All 20 prediction timestamps strictly exceed the historical cutoff boundary (`2026-10-15`). Zero retrospective records contaminate the prospective ledgers.
5. **Zero Premature or Duplicate Settlements:** Exactly 0 outcome records have been written to disk. The outcome ledger remains completely empty (0 rows), enforcing the rule that missing Day 5 data must not produce synthetic settlements.

---

## 2. Prediction Ledger Cryptographic Audit

Every record in `data/evaluation/phase5_2_prediction_ledger.jsonl` was parsed and its cryptographic SHA-256 hash recalculated over all canonical attributes (excluding `immutable_hash`):

| # | Prediction ID | Symbol | Model Name | Target Horizon | Computed SHA-256 (Prefix) | Match Status |
| :-: | :--- | :--- | :--- | :---: | :--- | :---: |
| 1 | `PRED-2026-10-16-HDFCBANK-Candidate1_Ridge_5d` | HDFCBANK | Candidate_1_Ridge_5d | 5d | `f401f80ec3e9114d...` | **VALID** |
| 2 | `PRED-2026-10-16-HDFCBANK-Candidate2_Logistic_5d` | HDFCBANK | Candidate_2_Logistic_5d | 5d | `4b7115867a505b22...` | **VALID** |
| 3 | `PRED-2026-10-16-HDFCBANK-Candidate3_HistGBM_5d` | HDFCBANK | Candidate_3_HistGBM_5d | 5d | `484a0d9237db8754...` | **VALID** |
| 4 | `PRED-2026-10-16-HDFCBANK-Candidate4_Family_E_Rel_Strength` | HDFCBANK | Candidate_4_Family_E_Rel_Strength | 5d | `86cae4b1049b49e8...` | **VALID** |
| 5 | `PRED-2026-10-16-HDFCBANK-Candidate5_Downside_Risk_Logistic` | HDFCBANK | Candidate_5_Downside_Risk_Logistic | 5d | `2467d16298516b2a...` | **VALID** |
| 6 | `PRED-2026-10-16-ITC-Candidate1_Ridge_5d` | ITC | Candidate_1_Ridge_5d | 5d | `fcae9581f1d17d05...` | **VALID** |
| 7 | `PRED-2026-10-16-ITC-Candidate2_Logistic_5d` | ITC | Candidate_2_Logistic_5d | 5d | `df33f3893f6345ec...` | **VALID** |
| 8 | `PRED-2026-10-16-ITC-Candidate3_HistGBM_5d` | ITC | Candidate_3_HistGBM_5d | 5d | `21b96a9ce02ec9aa...` | **VALID** |
| 9 | `PRED-2026-10-16-ITC-Candidate4_Family_E_Rel_Strength` | ITC | Candidate_4_Family_E_Rel_Strength | 5d | `b18d2038756bf0ef...` | **VALID** |
| 10 | `PRED-2026-10-16-ITC-Candidate5_Downside_Risk_Logistic` | ITC | Candidate_5_Downside_Risk_Logistic | 5d | `9aeb24e10170a41d...` | **VALID** |
| 11 | `PRED-2026-10-16-RELIANCE-Candidate1_Ridge_5d` | RELIANCE | Candidate_1_Ridge_5d | 5d | `aa87f2ff8317d7b2...` | **VALID** |
| 12 | `PRED-2026-10-16-RELIANCE-Candidate2_Logistic_5d` | RELIANCE | Candidate_2_Logistic_5d | 5d | `fe33ec366dc7e366...` | **VALID** |
| 13 | `PRED-2026-10-16-RELIANCE-Candidate3_HistGBM_5d` | RELIANCE | Candidate_3_HistGBM_5d | 5d | `c512ca87771764eb...` | **VALID** |
| 14 | `PRED-2026-10-16-RELIANCE-Candidate4_Family_E_Rel_Strength` | RELIANCE | Candidate_4_Family_E_Rel_Strength | 5d | `fb87be0fa6fca92f...` | **VALID** |
| 15 | `PRED-2026-10-16-RELIANCE-Candidate5_Downside_Risk_Logistic` | RELIANCE | Candidate_5_Downside_Risk_Logistic | 5d | `3c8d377b313ef017...` | **VALID** |
| 16 | `PRED-2026-10-16-TCS-Candidate1_Ridge_5d` | TCS | Candidate_1_Ridge_5d | 5d | `d061c0d5a396781b...` | **VALID** |
| 17 | `PRED-2026-10-16-TCS-Candidate2_Logistic_5d` | TCS | Candidate_2_Logistic_5d | 5d | `170e7e39c4f06859...` | **VALID** |
| 18 | `PRED-2026-10-16-TCS-Candidate3_HistGBM_5d` | TCS | Candidate_3_HistGBM_5d | 5d | `068ba0156d953907...` | **VALID** |
| 19 | `PRED-2026-10-16-TCS-Candidate4_Family_E_Rel_Strength` | TCS | Candidate_4_Family_E_Rel_Strength | 5d | `f40954b038202573...` | **VALID** |
| 20 | `PRED-2026-10-16-TCS-Candidate5_Downside_Risk_Logistic` | TCS | Candidate_5_Downside_Risk_Logistic | 5d | `4e2e2bf65d836ea4...` | **VALID** |

---

## 3. Outcome Ledger & Zero Premature Settlement Audit

- **Outcome Ledger Files:**
  - `data/evaluation/phase5_2_outcome_ledger.jsonl`: **0 bytes** (0 rows).
  - `data/evaluation/phase5_2_outcome_ledger.parquet`: **0 rows** (valid empty DataFrame schema).
- **Audit Verifications:**
  1. **Zero Premature Settlements:** No prediction has been settled using partial 1d, 2d, 3d, or 4d data.
  2. **Zero Orphaned Outcomes:** Because total outcomes = 0, no unlinked outcomes exist.
  3. **Zero Duplicate Settlements:** Duplicate outcome count is strictly 0.
  4. **Unsettled Predictions Count:** Exactly 20 predictions remain pending resolution.

---

## 4. Ledger Cross-Validation Metrics

| Verification Dimension | Expected Standard | Observed Value | Status |
| :--- | :--- | :--- | :--- |
| **Total Prediction Records (JSONL)** | Exactly 20 | 20 | **PASS** |
| **Total Prediction Records (Parquet)** | Exactly 20 | 20 | **PASS** |
| **Unique Prediction IDs** | Exactly 20 | 20 | **PASS** |
| **Duplicate Prediction IDs** | Exactly 0 | 0 | **PASS** |
| **Corrupted Prediction Records** | Exactly 0 | 0 | **PASS** |
| **Total Outcome Records (JSONL)** | Exactly 0 | 0 | **PASS** |
| **Total Outcome Records (Parquet)** | Exactly 0 | 0 | **PASS** |
| **Pending Outcomes Count** | Exactly 20 | 20 | **PASS** |
| **Eligible for Settlement (5d)** | Exactly 0 (Day 5 missing) | 0 | **PASS** |
| **Ledger Integrity Overall Status** | `HEALTHY` | `HEALTHY` | **PASS** |

---

## 5. Audit Conclusion

The prospective evaluation ledgers maintain flawless cryptographic and structural integrity. All governance guarantees regarding data immutability, zero duplicate records, and protection against synthetic settlement have been rigorously upheld.
