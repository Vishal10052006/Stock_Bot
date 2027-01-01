# STOCK_BOT — PHASE 5.2.12 PREDICTION LEDGER AUDIT

## 1. Executive Summary

This report performs a comprehensive audit of STOCK_BOT's append-only prediction ledger (`data/evaluation/phase5_2_prediction_ledger.parquet` and `.jsonl`).

As of the conclusion of Session 2026-10-27, the prediction ledger contains **320 prospective prediction records** spanning seven distinct post-cutoff dates. All records satisfy cryptographic integrity, unique ID constraints, model hash traceability, and feature snapshot requirements.

---

## 2. Temporal & Cohort Distribution

| Session Date | Trading Day Status | Active Universe | Candidate Models | Predictions Generated | Quarantine State | Maturity Status |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| **2026-10-16** | Regular | 4 Equities | 5 Models | 20 | `QUARANTINED_CORRUPT_VOLUME` | Quarantined (0 settled) |
| **2026-10-19** | Regular | 10 Equities | 5 Models | 50 | `CERTIFIED_ELIGIBLE` | **SETTLED** ($H=5$ at Oct 27) |
| **2026-10-21** | Regular | 10 Equities | 5 Models | 50 | `CERTIFIED_ELIGIBLE` | **PENDING** (4/5 sessions observed) |
| **2026-10-22** | Regular | 10 Equities | 5 Models | 50 | `CERTIFIED_ELIGIBLE` | **PENDING** (3/5 sessions observed) |
| **2026-10-23** | Regular | 10 Equities | 5 Models | 50 | `CERTIFIED_ELIGIBLE` | **PENDING** (2/5 sessions observed) |
| **2026-10-26** | Regular | 10 Equities | 5 Models | 50 | `CERTIFIED_ELIGIBLE` | **PENDING** (1/5 sessions observed) |
| **2026-10-27** | Regular | 10 Equities | 5 Models | 50 | `CERTIFIED_ELIGIBLE` | **PENDING** (0/5 sessions observed) |
| **Total** | — | — | — | **320** | — | **50 Settled, 250 Pending, 20 Quarantined** |

---

## 3. Candidate Breakdown Across Ledgers

| Candidate Model | Quarantined Records (Oct 16) | Clean Prospective Records (Oct 19–27) | Total Records on File | Settled Records | Pending Records |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1: Ridge 5d** | 4 | 60 | 64 | 10 | 50 |
| **Candidate 2: Logistic 5d** | 4 | 60 | 64 | 10 | 50 |
| **Candidate 3: HistGBM 5d** | 4 | 60 | 64 | 10 | 50 |
| **Candidate 4: Family E Rel Strength** | 4 | 60 | 64 | 10 | 50 |
| **Candidate 5: Downside Risk Logistic** | 4 | 60 | 64 | 10 | 50 |
| **Total** | **20** | **300** | **320** | **50** | **250** |

---

## 4. Ledger Immutability & Forensic Integrity

1. **Primary Key Uniqueness**:
   - Total rows: 320.
   - Unique prediction IDs: 320 ($100\%$ uniqueness; 0 duplicates).
   - Format: `PRED-{YYYY-MM-DD}-{SYMBOL}-{CANDIDATE_NAME}`.
2. **Cryptographic Model Hash Consistency**:
   - $100\%$ of the 320 prediction records embed a `"model_artifact_hash"` that matches the registered Phase 5.2.1/5.2.8 baselines bit-for-bit.
3. **Snapshot Auditing**:
   - `input_snapshot_hash`: Computed via SHA-256 over raw OHLCV inputs; present in all clean records.
   - `feature_snapshot_hash`: Computed via SHA-256 over the 24 point-in-time engineered feature dictionary; present in all clean records.
   - `immutable_hash`: Cryptographic record signature ensuring tamper evidence.
4. **Append-Only Enforcement**:
   - Historical records (rows 0–69) remain identical to their state at Phase 5.2.10/5.2.11, verifying append-only ledger growth.
