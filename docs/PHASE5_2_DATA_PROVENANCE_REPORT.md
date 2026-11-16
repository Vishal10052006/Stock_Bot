# Phase 5.2: Data Provenance & Prospective Ingestion Audit Report

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Auditor:** Principal Financial Data Architect & Model Auditor  
**Audit Execution Date:** 2026-11-15T10:17:40+05:30  
**Historical Dataset Cutoff:** 2026-10-15  

---

## 1. Data Provenance & Master Repository Topology

All market data utilized in Phase 5.2 originates from authoritative, verifiable sources:

```
[National Stock Exchange of India (NSE)]
                  │
                  ▼
[Official NSE Daily Bhavcopy Zips]
  └── Path: data/lake/raw/official_nse/
  └── Volume: 2,669 archive files spanning 2016-01-01 to 2026-10-15
                  │
                  ▼
[Phase 4.4.1 Certified Eligible Dataset]
  └── Path: data/certified/phase4_4_1_eligible_bars.parquet
  └── Volume: 10,254 certified bars across 7 equities
  └── Checksum SHA-256: Verified bit-for-bit
                  │
                  ▼
[Frozen Historical Reserve (5-Stock Pilot)]
  └── Path: data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet
  └── Volume: 4,920 bars, 433,735 bytes (Untouched Invariant)
```

---

## 2. Prospective Intake Audit (Period: Post-2026-10-15)

In accordance with Section 3 of the Phase 5.2 mandate, an audit of available prospective market data arriving after the historical dataset cutoff date (2026-10-15) was conducted:

| Audit Dimension | Measured Status | Verification Detail |
| :--- | :---: | :--- |
| **Historical Dataset Cutoff** | `2026-10-15` | Pre-registered development boundary. |
| **Latest Raw BhavCopy in Lake** | `2026-10-15` | `BhavCopy_NSE_CM_0_0_0_20261015_F_0000.csv.zip` |
| **Post-Cutoff Raw Bhavcopy Files** | **0 files** | No daily bhavcopies ingested past 2026-10-15. |
| **Latest Certified Daily Bar** | `2026-10-15` | `phase4_4_1_eligible_bars.parquet` |
| **Post-Cutoff Certified Bars** | **0 bars** | Zero certified daily bars available. |
| **Completed Forward Horizons ($h=5\text{d}$)**| **0 horizons** | Requires $T+5$ verified subsequent bars. |
| **Completed Prospective Trades** | **0 trades** | Zero forward trades executed. |
| **Minimum Required Trades Gate** | **$\ge 100$ trades** | Phase 5.1 Prospective Gate Requirement. |
| **Observation Gate Status** | **FAILED (0 / 100)** | Incomplete observation accumulation. |

### Finding on Prospective Market Data:
As of Sunday, 15 November 2026, no daily Bhavcopy files post-2026-10-15 have been ingested into the daily lake. The first prospective live observation session is scheduled for Monday, 16 November 2026 (`SESSION-20261116-STAGE-B`). 

**Non-Fabrication Invariant Enforced:** In strict accordance with quantitative governance, missing forward data has **NOT** been fabricated or synthetically interpolated. The system correctly identifies that observation accumulation is incomplete.

---

## 3. Immutable Ledgers & Cryptographic Audit Trail

To ensure absolute point-in-time integrity when prospective market data arrives, the following immutable persistence ledgers have been instantiated:

| Ledger Name | Disk Location | Schema / Format | Immutability Safeguard |
| :--- | :--- | :---: | :--- |
| **Prediction Ledger (Parquet)** | [phase5_2_prediction_ledger.parquet](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/evaluation/phase5_2_prediction_ledger.parquet) | Binary Parquet | Duplicate `prediction_id` check on write. |
| **Prediction Ledger (JSONL)** | [phase5_2_prediction_ledger.jsonl](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/evaluation/phase5_2_prediction_ledger.jsonl) | JSON Lines | Append-only file mode (`"a"`). |
| **Outcome Ledger (Parquet)** | [phase5_2_outcome_ledger.parquet](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/evaluation/phase5_2_outcome_ledger.parquet) | Binary Parquet | Cryptographic reconciliation hash. |
| **Outcome Ledger (JSONL)** | [phase5_2_outcome_ledger.jsonl](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/evaluation/phase5_2_outcome_ledger.jsonl) | JSON Lines | Append-only file mode (`"a"`). |

### Record Immutability Verification:
Every record in both ledgers includes an `immutable_hash` calculated as:
$$\text{Hash} = \text{SHA256}(\text{JSON\_SORTED\_FIELDS}(\text{Record}))$$
Any alteration of feature values, prediction timestamps, or outcome prices corrupts the hash chain and triggers an audit failure.

---

## 4. Rejection Register & Quarantine Rules

When prospective daily data is processed by `PointInTimePredictionEngine`, candidate bars must satisfy four mandatory quality gates:
1. **Corporate Action Certification:** Bars during unverified split, bonus, or dividend ex-dates are rejected (`QUARANTINED_CORPORATE_ACTION`).
2. **Geometric Consistency:** Low $\le$ Open, Close $\le$ High; Volume $\ge 0$.
3. **Temporal Monotonicity:** Observation timestamp strictly non-decreasing; no out-of-order delivery.
4. **Feature Availability Gate:** All 24 features must be strictly calculable using data $\le T$. Any missing feature causes immediate rejection (`INCOMPLETE_FEATURE_SET`).
