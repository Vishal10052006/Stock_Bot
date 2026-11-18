# STOCK_BOT — PHASE 4.15: INSTRUMENT UNIVERSE GOVERNANCE REPORT
## CANONICAL DEFINITION, DISCREPANCY RESOLUTION & CONFIGURATION FINGERPRINTING

**Document ID:** `DOC-P415-UNIVERSE-GOVERNANCE-2026-V1`  
**Classification:** Quantitative Governance, Algorithmic Risk Management & Asset Mapping  
**Author:** Quantitative Trading-System Auditor & Market Data Infrastructure Engineer  
**Date:** `2026-11-17`  
**Single Source of Truth Module:** `trading/observation/universe.py`  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### 1. CONTEXT & DISCREPANCY INVESTIGATION

During the Phase 4.14 forensic audit, three conflicting instrument lists were discovered across the repository:
1. **Scheduler Default Universe (`daily_scheduler.py`):**  
   `("ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT")`
2. **Desktop Review Publisher Universe (`publish_live_review_snapshot.py`):**  
   `["RELIANCE", "ITC", "HDFCBANK", "TCS", "EICHERMOT", "INFY"]`
3. **Formal Prospective Charter & Candidate Specifications (`candidate_spec.json`):**  
   `("HDFCBANK", "BHARTIARTL", "ITC", "RELIANCE", "TCS")`

#### Forensic Root Cause
- `BHARTIARTL` is one of the two foundational leaders of Candidate C6 (*"Point-in-Time Regime-Gated Dual Leaders"*), paired directly with `HDFCBANK`.
- The parent benchmark `STRAT-C5-COMPOSITE-CHAMPION-V3` trades across 5 liquid core equities: `HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, and `TCS`.
- When `daily_scheduler.py` was authored in Phase 2C, an older universe tuple from an October stage-B simulation script (`scripts/run_phase08_5_stage_b_observation.py`) was copied into `daily_scheduler.py`. This tuple substituted `EICHERMOT` for `BHARTIARTL`.
- As a consequence, `BHARTIARTL` was never subscribed by the scheduler daemon, leaving a primary candidate asset unmonitored.

---

### 2. AUTHORITATIVE UNIVERSE RESOLUTION

To guarantee complete consistency across all trading system components, `trading/observation/universe.py` has been established as the single, authoritative source of truth.

The approved observation universe is strictly defined as follows:

| Symbol | Exchange | ISIN Code | Canonical Upstox V3 Instrument Key | Pipeline Role |
| :--- | :--- | :--- | :--- | :--- |
| **HDFCBANK** | NSE | `INE040A01034` | `NSE_EQ\|INE040A01034` | Primary Liquid Leader / C6 Dual Leader |
| **BHARTIARTL**| NSE | `INE397D01024` | `NSE_EQ\|INE397D01024` | Primary Liquid Leader / C6 Dual Leader |
| **ITC** | NSE | `INE154A01025` | `NSE_EQ\|INE154A01025` | Benchmark Core Asset |
| **RELIANCE** | NSE | `INE002A01018` | `NSE_EQ\|INE002A01018` | Benchmark Core Asset |
| **TCS** | NSE | `INE467B01029` | `NSE_EQ\|INE467B01029` | Benchmark Core Asset |

#### Status of Excluded Symbols
- **`EICHERMOT` (`NSE_EQ|INE066A01021`):** Formally removed from the prospective observation universe. Preserved in desktop review desk settings only where manual operator viewing requires it.
- **`INFY` (`NSE_EQ|INE009A01021`):** Formally excluded from the 5-symbol prospective evaluation universe.

---

### 3. DETERMINISTIC CONFIGURATION FINGERPRINT

The approved universe configuration is cryptographically fingerprinted using SHA-256 over its canonical sorted JSON serialization:

$$\text{UNIVERSE\_CONFIG\_HASH} = \text{SHA-256}\Big(\text{JSON}\big(\{\text{"symbols"}: [\dots], \text{"instrument\_map"}: \{\dots\}\}\big)\Big)$$

- **Canonical Configuration SHA-256 Hash:**  
  `1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84`

Every observation session record, telemetry broadcast, and reconciliation audit must verify this exact configuration hash.

---

### 4. CROSS-COMPONENT CONSISTENCY VERIFICATION

The following components were audited and verified to import and enforce `AUTHORITATIVE_UNIVERSE`:

1. `trading/observation/universe.py`: Canonical definitions and `verify_pipeline_universe_consistency()`.
2. `trading/observation/daily_scheduler.py`: `DEFAULT_UNIVERSE = AUTHORITATIVE_UNIVERSE`.
3. `trading/observation/authoritative_pipeline.py`: Uses `AUTHORITATIVE_UNIVERSE` and `AUTHORITATIVE_INSTRUMENT_MAP`.
4. `scripts/verify_authoritative_live_websocket.py`: Subscribes exclusively to `AUTHORITATIVE_UNIVERSE`.
5. `tests/trading/test_phase4_15_observation_pipeline_integrity.py`: Verifies universe equality and raises `ValueError` on any divergence.

---

**Certified by:**  
*Quantitative Trading-System Auditor & Market Data Infrastructure Engineer*  
*Timestamp: 2026-11-17T12:08:00+05:30*
