# STOCK_BOT — PHASE 5.2.7: PRE-PREDICTION INPUT QUALITY GATE REPORT

**Operational Phase:** Phase 5.2.7 Prospective Data Integrity Recovery & Feed Coverage Correction  
**Evaluation Role:** Quantitative ML Infrastructure Architect, Data Reliability Engineer  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Dispatch:** `LOCKED / DISABLED`  
**Audit Timestamp:** `2026-11-15T11:59:15+05:30`  

---

## 1. Executive Summary

To permanently prevent corrupted or incomplete market observations from reaching frozen predictive models, Phase 5.2.7 implemented a dedicated pre-prediction validation engine: `InputQualityGate` in `ml/evaluation/input_quality_gate.py`.

The gate operates as a deterministic, fail-closed barrier upstream of feature engineering and model inference. It evaluates market sessions against 9 explicit verification stages, producing a granular `InputQualityEvaluation` report with independent per-candidate gating.

---

## 2. Nine-Stage Pre-Prediction Validation Architecture

```
                               INPUT QUALITY GATE
                               
 [Raw / Aggregated Session Data] ──► [Stage 1: Calendar Validation]
                                           │ (Is active trading day? Not weekend?)
                                           ▼
                                     [Stage 2: Session Type Guard]
                                           │ (Is regular full session? Skip Muhurat?)
                                           ▼
                                     [Stage 3: Boundary Guard]
                                           │ (Strictly post-cutoff > 2026-10-15?)
                                           ▼
                                     [Stage 4: Data Presence Guard]
                                           │ (Non-empty records?)
                                           ▼
                                     [Stage 5: Mandatory Schema Guard]
                                           │ (date, symbol, open, high, low, close, volume)
                                           ▼
                                     [Stage 6: OHLC Geometry Guard]
                                           │ (low <= open/close <= high; low <= high; price > 0)
                                           ▼
                                     [Stage 7: Volume Authenticity & Anomaly Guard]
                                           │ (No uniform proxy; no scalar multiplier; volume > 0)
                                           ▼
                                     [Stage 8: Cross-Sectional Panel Completeness]
                                           │ (All 10 certified universe symbols present?)
                                           ▼
                                     [Stage 9: SHA-256 Model Cryptographic Audit]
                                           │ (All frozen model artifact hashes valid?)
                                           ▼
                             [InputQualityEvaluation Summary]
                     (ELIGIBLE | QUARANTINED | BLOCKED | DEGRADED)
```

---

## 3. Evaluation Status Hierarchy & Model Isolation

The gate assigns each candidate model one of three operational states:

1. **`ELIGIBLE`:**
   - All quality checks passed.
   - Traded volume verified authentic (for models 1, 2, 3, 5).
   - Universe panel verified complete (for model 4).
   - Model is permitted to generate forward predictions with `data_eligibility_status="CERTIFIED_ELIGIBLE"`.
2. **`QUARANTINED`:**
   - Input data contains synthetic proxies or non-authentic volumes.
   - Volume-dependent models (1, 2, 3, 5) are quarantined; predictions are suppressed.
   - Operational incident logged in incident management ledger.
3. **`BLOCKED`:**
   - Non-negotiable boundary violation (pre-cutoff date, exchange holiday, extraordinary Muhurat session, or incomplete universe for Candidate 4).
   - Candidate 4 receives `BLOCKED_INSUFFICIENT_UNIVERSE` when fewer than 10 stocks are observed.
   - Candidate inference is strictly bypassed.

---

## 4. Multi-Candidate Gating Matrix

| Evaluation Scenario | Candidate 1 (Ridge) | Candidate 2 (Logistic) | Candidate 3 (HistGBM) | Candidate 4 (Family E RS) | Candidate 5 (Downside) | Overall Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Clean 10-Stock Authentic Feed** | `ELIGIBLE` | `ELIGIBLE` | `ELIGIBLE` | `ELIGIBLE` | `ELIGIBLE` | **`ELIGIBLE`** |
| **Uniform Volume Proxy (10 Stocks)** | `QUARANTINED` | `QUARANTINED` | `QUARANTINED` | `ELIGIBLE` | `QUARANTINED` | **`DEGRADED`** |
| **Authentic Volume (4 Stocks Only)** | `ELIGIBLE` | `ELIGIBLE` | `ELIGIBLE` | `BLOCKED` | `ELIGIBLE` | **`DEGRADED`** |
| **Legacy 2026-10-16 (Proxy + 4 Stocks)** | `QUARANTINED` | `QUARANTINED` | `QUARANTINED` | `BLOCKED` | `QUARANTINED` | **`QUARANTINED`** |
| **Exchange Holiday / Weekend** | `BLOCKED` | `BLOCKED` | `BLOCKED` | `BLOCKED` | `BLOCKED` | **`BLOCKED`** |
| **Pre-Cutoff Session ($\le$ 2026-10-15)** | `BLOCKED` | `BLOCKED` | `BLOCKED` | `BLOCKED` | `BLOCKED` | **`BLOCKED`** |

---

## 5. Daily Observation Orchestrator Integration

In `ml/evaluation/daily_observation_orchestrator.py`:
- `self.input_quality_gate` is instantiated in `__init__`.
- `input_eval = self.input_quality_gate.evaluate_inputs(...)` is evaluated immediately following raw data validation.
- In `_generate_predictions_for_session`, predictions are generated strictly for candidates with `candidate_status == "ELIGIBLE"`.
- If a candidate is quarantined or blocked, its prediction generation is bypassed cleanly without failing the orchestrator or writing corrupt records to ledgers.
- Results and statuses are persisted in daily JSON and Markdown reports.
