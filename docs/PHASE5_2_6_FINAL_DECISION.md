# STOCK_BOT — PHASE 5.2.6: FINAL OPERATIONAL DECISION

**Stage:** Phase 5.2.6 First Session Outcome Settlement & Market Data Provenance Audit  
**Authoritative Verdict:** **`PARTIALLY_SETTLED_DATA_LIMITATIONS`**  
**Execution Authority:** `OBSERVATION_ONLY`  
**Live Broker Status:** `LOCKED / DISABLED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Real Capital Allocation:** `INR 0.00`  
**Certification Timestamp:** `2026-11-15T11:42:19+05:30`  

---

## 1. Authoritative Determination

The Independent Quantitative Audit, ML Infrastructure, and Evaluation teams hereby issue the unanimous authoritative determination for Phase 5.2.6:

$$\mathbf{PARTIALLY\_SETTLED\_DATA\_LIMITATIONS}$$

*(Chosen from the three mandated options: `FIRST_SESSION_FULLY_SETTLED_AND_VERIFIED`, `PARTIALLY_SETTLED_DATA_LIMITATIONS`, `SETTLEMENT_BLOCKED_INTEGRITY_FAILURE`)*

---

## 2. Comprehensive Justification for Verdict

This determination is governed by four factual findings established during the audit:

1. **Incomplete Holding Horizon on Disk (Missing Day 5):**
   - The required holding horizon is strictly 5 completed NSE trading sessions, terminating on Monday, October 26, 2026 (`2026-10-26`).
   - Genuine high-frequency market data exists in the repository for Sessions 1, 2, 3, and 4 (`2026-10-19` through `2026-10-23`), enabling diagnostic tracking.
   - However, closing market data for Session 5 (`2026-10-26`) was never captured or ingested.
   - Governance strictly forbids fabricating synthetic prices or settling trades on incomplete horizons. Therefore, the 5-day outcomes cannot reach full settlement and are preserved as `UNSETTLED (BLOCKED_MISSING_DATA)`.

2. **Partial Universe Coverage (4 of 10 Securities):**
   - Only 4 of the 10 certified universe securities (`HDFCBANK`, `ITC`, `RELIANCE`, `TCS`) produced forward predictions due to an outdated 5-symbol subscription list in the shadow runner session.
   - The remaining 6 securities (`AXISBANK`, `BHARTIARTL`, `ICICIBANK`, `INFY`, `LT`, `SBIN`) were actively traded on the exchange but unobserved by the runner.

3. **Volume Feature Provenance Limitation:**
   - The reported volume of `2,535,000` was an aggregated tick-count proxy multiplier ($2,535 \times 1,000$), not actual exchange traded volume.
   - This compressed volume-derived features (`rel_vol_20`, `vol_expansion`, `vol_capitulation`, `obv_slope_5d`) for Candidates 1, 2, 3, and 5. Candidate 4 was unaffected.

4. **Cryptographic Ledger Integrity Preserved:**
   - The verdict is **not** `SETTLEMENT_BLOCKED_INTEGRITY_FAILURE` because the on-disk ledgers, SHA-256 hash chains, dual-format schemas, and frozen models remain completely healthy, uncorrupted, and synchronized.

---

## 3. Governance Invariants Compliance Signoff

| Governance Dimension | Requirement | Operational Status | Signoff |
| :--- | :--- | :--- | :--- |
| **Execution Authority** | Strictly `OBSERVATION_ONLY` | Verified `OBSERVATION_ONLY` | **VERIFIED** |
| **Live Broker Connection** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Inviolably locked | **VERIFIED** |
| **Capital Deployment** | Real capital strictly INR 0.00 | INR 0.00 allocated | **VERIFIED** |
| **Model Freeze** | Zero retraining or parameter adjustment | All 5 model SHA-256 hashes identical | **VERIFIED** |
| **Historical Cutoff** | Post-cutoff observations ($> 2026-10-15$) | Preserved strictly post-cutoff | **VERIFIED** |
| **Synthetic Settlement Ban** | Zero fabricated or synthetic prices | 0 synthetic records written | **VERIFIED** |
| **Ledger Immutability** | Prediction records never rewritten | 20 of 20 original IDs unchanged | **VERIFIED** |

---

## 4. Operational Directives for Forthcoming Sessions

1. **Upgrade Feed Universe Configuration:**
   Enforce the full 10-stock universe subscription in all active runner sessions to eliminate cross-sectional quantization distortion.
2. **Switch to Authoritative Exchange Volumes:**
   Replace the tick-count proxy with official Upstox daily candle volumes or official NSE bhavcopy traded quantities.
3. **Capture Complete 5-Day Forward Windows:**
   Ensure prospective daily observation cycles continuously archive consecutive trading days without dropping sessions.
4. **Preserve Statistical Separation:**
   A partial settlement under data limitations confers zero statistical profitability certification. All models remain strictly under observation.
