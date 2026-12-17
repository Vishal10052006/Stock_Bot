# STOCK_BOT — PHASE 5.2.7: PROSPECTIVE DATA PIPELINE AUDIT

**Operational Phase:** Phase 5.2.7 Prospective Data Integrity Recovery & Feed Coverage Correction  
**Evaluation Role:** Senior Market Data Engineer, Quantitative ML Infrastructure Architect, Independent Data Integrity Auditor  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Dispatch:** `LOCKED / DISABLED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Audit Timestamp:** `2026-11-15T11:58:00+05:30`  

---

## 1. Executive Summary & Remediation Mandate

Following the findings of the Phase 5.2.6 Market Data Provenance & Outcome Settlement Audit, Phase 5.2.7 was initiated to execute systematic data pipeline recovery. The Phase 5.2.6 audit revealed two critical architectural limitations affecting the first prospective prediction session (`2026-10-16`):
1. **Synthetic Volume Proxy Contamination:** Traded volume was assigned using a scalar tick-count proxy ($2,535 \times 1,000 = 2,535,000$), severely distorting four volume-derived features across Candidates 1, 2, 3, and 5.
2. **Partial Universe Coverage:** Legacy runner telemetry subscribed to only 4 symbols (`HDFCBANK`, `ITC`, `RELIANCE`, `TCS`) instead of the certified 10-stock universe, invalidating the cross-sectional median calculation for Candidate 4 (Family E Relative Strength).

This audit documents the complete engineering remediation, prospective pipeline hardening, pre-prediction quality gating, and formal quarantine of the initial observation batch.

---

## 2. End-to-End Pipeline Architecture & Recovery Lineage

```
                       PROSPECTIVE MARKET DATA PIPELINE (PHASE 5.2.7)
                       
   [Upstox 5-Min OHLCV API / Bhavcopy]      [High-Frequency Shadow Telemetry]
                  │                                         │
                  ▼                                         ▼
   Authentic Security-Specific Volume        Strict Price Only (Zero Fake Volume)
                  │                                         │
                  └───────────────────┬─────────────────────┘
                                      │
                                      ▼
                        [Daily Bar Aggregation Adapter]
                                      │
                                      ▼
                      [Pre-Prediction InputQualityGate]
                        ├── 1. Calendar & Holiday Validation
                        ├── 2. Historical Cutoff (> 2026-10-15)
                        ├── 3. OHLC Geometric Consistency
                        ├── 4. Volume Authenticity & Anomaly Check
                        ├── 5. Cross-Sectional Panel Completeness
                        └── 6. SHA-256 Model Checksum Audit
                                      │
              ┌───────────────────────┴───────────────────────┐
              ▼                                               ▼
       [PASS: ELIGIBLE]                              [FAIL: QUARANTINED / BLOCKED]
              │                                               │
              ▼                                               ▼
   Point-in-Time Prediction Generation               Fail-Closed Model Isolation
   (data_eligibility_status=CERTIFIED_ELIGIBLE)      (BLOCKED_INSUFFICIENT_UNIVERSE /
              │                                       QUARANTINED_INPUT_QUALITY)
              ▼                                               │
   [Immutable Dual-Ledger Append]                             ▼
   (Parquet + JSONL with SHA-256 Hashes)             [Operational Incident Registered]
```

---

## 3. Data Integrity Recovery Matrix

| Defect Identified (Phase 5.2.6) | Root Cause in Codebase | Phase 5.2.7 Engineering Fix | Verification Method | Status |
| :--- | :--- | :--- | :--- | :---: |
| **Uniform Volume `2,535,000`** | `volume = int(len(p_list) * 1000)` in runner adapter | Complete eradication of proxy multiplier; authentic Upstox traded volume extraction; fail-closed `0` with anomaly gate | `test_gate_rejects_uniform_volume_proxy` | **RESOLVED** |
| **4-Symbol Legacy Feed** | Shadow runner subscribed to 4 symbols | Enforced certified 10-symbol universe requirement (`AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`) | `test_candidate4_blocked_on_incomplete_universe` | **RESOLVED** |
| **Skewed Cross-Sectional RS** | 4-stock median used for 10-stock ranking | Mandatory 10-stock quorum gate for Candidate 4; emits `BLOCKED_INSUFFICIENT_UNIVERSE` on incomplete panels | `test_candidate4_eligible_when_full_universe_observed` | **RESOLVED** |
| **NSE Calendar Ambiguity** | Missing holiday names & unhandled Sunday Muhurat session | Added `NSE_2026_HOLIDAY_NAMES`, `NSE_2026_SPECIAL_SESSIONS`, and `count_completed_trading_sessions(..., include_muhurat=False)` | `test_nse_calendar_holiday_metadata` | **RESOLVED** |
| **Silent Corruption Risk** | Orchestrator proceeded with unvalidated feeds | Integrated `InputQualityGate` into `DailyObservationOrchestrator` before inference | `test_orchestrator_integrates_input_quality_gate` | **RESOLVED** |

---

## 4. First Prospective Session Formal Quarantine

In accordance with strict governance invariants, historical prediction ledgers are immutable and cannot be rewritten or expunged. The 20 predictions recorded on `2026-10-16` are formally cataloged in `docs/PHASE5_2_7_FIRST_SESSION_QUARANTINE.json`:
- **Candidates 1, 2, 3, 5 (16 predictions):** Quarantined as `QUARANTINED_INPUT_QUALITY` due to volume proxy contamination.
- **Candidate 4 (4 predictions):** Quarantined as `BLOCKED_INSUFFICIENT_UNIVERSE` due to incomplete panel coverage.
- **Overall Classification:** `INELIGIBLE_FOR_PRIMARY_PERFORMANCE_EVALUATION`.
- **Ledger Invariants:** All SHA-256 cryptographic hashes verified match `data/evaluation/phase5_2_prediction_ledger.parquet`.

---

## 5. Governance and Operational Safeguards

1. **OBSERVATION_ONLY Authority:** Strictly locked; zero real money, zero broker dispatch.
2. **Deterministic Reproducibility:** All data transformations, calendar logic, and quality checks are unit-tested and deterministic.
3. **Fail-Closed Default:** Any missing or anomalous data field immediately halts inference for dependent candidate models without silent fallback.
