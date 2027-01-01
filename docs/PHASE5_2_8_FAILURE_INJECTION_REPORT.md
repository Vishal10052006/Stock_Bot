# STOCK_BOT — PHASE 5.2.8: FAILURE INJECTION & RESILIENCE REPORT

**Operational Stage:** Phase 5.2.8 Supervised Clean-Session Validation  
**Auditor Role:** Production Reliability Engineer, Adversarial ML QA Specialist  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Execution:** `LOCKED / DISABLED`  
**Audit Timestamp:** `2026-11-15T12:07:45+05:30`  

---

## 1. Executive Summary

Fourteen explicit failure and corruption scenarios were injected into the prospective observation engine to verify fail-closed resilience. Every single scenario was intercepted, isolated, and blocked with explicit operational reason codes and incidents. Zero fail-open paths were observed.

---

## 2. Fourteen Failure Injection Scenarios Summary

| # | Injected Condition | Injection Mechanism | Enforced Behavior | Result | Test Reference |
| :---: | :--- | :--- | :--- | :---: | :--- |
| **1** | **One Missing Symbol** | Omitted `TCS` from 10-symbol feed | Candidate 4 blocked with `BLOCKED_INSUFFICIENT_UNIVERSE`; incident logged | **PASS** | `test_failure_one_missing_symbol` |
| **2** | **One Stale Symbol** | Injected 5 identical closes for `TCS` | `MarketDataQualityMonitor` flags stale feed; symbol rejected | **PASS** | `test_failure_one_stale_symbol` |
| **3** | **Missing Traded Volume** | Injected `volume = 0` across all symbols | `volume_integrity_passed=False`; Models 1, 2, 3, 5 `QUARANTINED` | **PASS** | `test_failure_missing_traded_volume` |
| **4** | **Synthetic/Proxy Volume** | Injected uniform `volume = 2535000` | Uniform anomaly detected; Models 1, 2, 3, 5 `QUARANTINED` | **PASS** | `test_failure_synthetic_proxy_volume` |
| **5** | **Duplicate Candles** | Injected duplicate row for `INFY` | Flagged `REJECTED_DUPLICATE_RECORDS`; duplicate rejected | **PASS** | `test_failure_duplicate_candles` |
| **6** | **Out-of-Order Candles** | Injected reverse-chronological candles | Ingestion adapter strictly sorts by ISO timestamp | **PASS** | `test_failure_out_of_order_candles_handling` |
| **7** | **Invalid OHLC Geometry** | Inverted `low > high` for `RELIANCE` | Flagged `REJECTED_OHLC_GEOMETRY`; symbol rejected | **PASS** | `test_failure_invalid_ohlc_relationships` |
| **8** | **Missing Required Feature** | Omitted historical context $\implies$ NaNs | Orchestrator halts inference on NaNs; 0 records emitted | **PASS** | `test_failure_missing_required_feature` |
| **9** | **Model Hash Mismatch** | Mutated expected hash of Candidate 1 | Model audit fails; Candidate 1 `BLOCKED_CHECKSUM_MISMATCH` | **PASS** | `test_failure_model_hash_mismatch` |
| **10** | **Incomplete Family E Universe** | Provided only 5 of 10 symbols | Candidate 4 blocked with `BLOCKED_INSUFFICIENT_UNIVERSE` | **PASS** | `test_failure_incomplete_family_e_universe` |
| **11** | **Exchange Holiday** | Submitted Dussehra date (`2026-10-20`) | Preflight blocks execution; `calendar_valid=False` | **PASS** | `test_failure_exchange_holiday` |
| **12** | **Weekend / Special Muhurat** | Submitted Sunday Muhurat (`2026-11-08`) | Blocked from regular 5-day horizon holding protocol | **PASS** | `test_failure_weekend_and_muhurat_session` |
| **13** | **Restart During Ingestion** | Replayed partially written batch | Skipped existing IDs; appended only unwritten records | **PASS** | `test_failure_restart_during_ingestion` |
| **14** | **Duplicate Session Replay** | Re-executed entire completed session | Skipped all 50 predictions; 0 duplicate ledger rows | **PASS** | `test_failure_duplicate_session_replay` |

---

## 3. Resilience Conclusions

- **Deterministic Failure Attribution:** Every failure mode produces an explicit, structured reason string stored in the daily execution report and incident management database.
- **Selective Isolation:** Time-series models (1, 2, 3, 5) and cross-sectional models (4) are gated independently, preventing cross-model contamination while maximizing operational availability when data is genuinely valid.
