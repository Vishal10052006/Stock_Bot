# STOCK_BOT — PHASE 5.2.11 LEDGER INTEGRITY & ACCOUNTING REPORT

## 1. Executive Summary

This report performs a comprehensive accounting and ledger integrity audit of STOCK_BOT's immutable prediction and outcome ledgers following the completion of Phase 5.2.10.

All 70 prediction records and 50 settled outcome records have been verified against cryptographic invariants, referential foreign key relationships, quarantine isolation policies, and append-only constraints.

---

## 2. Cryptographic Ledger Signatures

The four authoritative ledger artifacts on disk exhibit the following exact file sizes and SHA-256 signatures:

| Ledger Path | Format | Record Count | File Size (Bytes) | SHA-256 Checksum | Immutability Status |
| :--- | :---: | :---: | :---: | :--- | :--- |
| `data/evaluation/phase5_2_prediction_ledger.parquet` | Parquet | 70 | 26,108 | `ef3ae64ce250f7988133047a7da852c0027ea3d68c3c8926700cd8114fa77d41` | **INTACT & FROZEN** |
| `data/evaluation/phase5_2_prediction_ledger.jsonl` | JSONL | 70 | 73,897 | `d08896aa94f771c4199f595d575d61a13bbfaa6a8f16e970b4ba6da070f3e6de` | **INTACT & FROZEN** |
| `data/evaluation/phase5_2_outcome_ledger.parquet` | Parquet | 50 | 25,030 | `311d33e30f18d89d746a7b610b07ff2014fe7709d03c0270d269b6721d8bdc60` | **VERIFIED SETTLED** |
| `data/evaluation/phase5_2_outcome_ledger.jsonl` | JSONL | 50 | 50,181 | `776807815341f4734650d19faf84d551c17fe538cbced02e19bfc8f9831e73d6` | **VERIFIED SETTLED** |

---

## 3. Cohort Accounting & Quarantine Isolation

### 3.1 2026-10-16 Quarantined Cohort
- **Predictions Recorded**: 20 (4 stocks $\times$ 5 candidates).
- **Integrity Status**: Quarantined due to non-zero synthetic tick-count proxy volume identified in Phase 5.2.6/5.2.7.
- **Outcomes Settled**: **0**.
- **Quarantine Invariant**: Exactly zero outcomes for the 2026-10-16 cohort exist in either the Parquet or JSONL outcome ledgers.
- **Semantic Classification**: Quarantined records are **NOT** "pending maturity." They are permanently barred from outcome settlement to prevent contaminated statistical evaluation.

### 3.2 2026-10-19 Clean Prospective Cohort
- **Predictions Recorded**: 50 (10 certified equities $\times$ 5 candidate models).
- **Data Eligibility**: Certified eligible under the hardened Phase 5.2.7 multi-stage InputQualityGate.
- **Outcomes Settled**: **50** (100% complete settlement).
- **Outcomes Pending**: **0**.
- **Outcomes Blocked**: **0**.
- **Semantic Classification**: Fully evaluated and settled (`SETTLED`).

---

## 4. Referential Integrity & Relational Verification

1. **Foreign Key Integrity**:
   - Every single `prediction_id` in the outcome ledger exists as a primary key in the prediction ledger:
     $$\text{set}(\text{outcome\_ledger.prediction\_id}) \subseteq \text{set}(\text{prediction\_ledger.prediction\_id})$$
   - 0 orphan outcomes detected.
2. **Cardinality & Duplication**:
   - Zero duplicate prediction IDs in prediction ledger ($70/70$ unique).
   - Zero duplicate prediction IDs in outcome ledger ($50/50$ unique).
   - Exact 1-to-1 mapping for the 50 clean predictions.
3. **Execution Idempotency**:
   - Replay verification of the settlement engine (`scripts/run_phase5_2_4_daily_observation.py --settle-only --date 2026-10-27`) processed all 50 existing outcomes, added 0 new records, and produced identical ledger SHA-256 hashes.

---

## 5. Non-Retroactive Semantics Compliance

In strict compliance with governance rules:
- No historical records in `phase5_2_prediction_ledger.parquet` or `phase5_2_outcome_ledger.parquet` have been modified, updated, or rewritten to retroactively adjust schema fields or status labels.
- In all prospective monitoring and reporting outputs, status definitions are formalized as:
  - **`QUARANTINED`**: Corrupted market feed; permanently excluded from evaluation.
  - **`BLOCKED_MISSING_DATA`**: Matured temporal horizon where required market feed observations are absent.
  - **`SETTLED`**: Matured temporal horizon where authentic market data was ingested, verified, and reconciled.
