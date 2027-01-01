# STOCK_BOT — MASTER AUDIT REMEDIATION REGISTER

**Register ID:** `PHASE5_2_47_REMEDIATION_REGISTER`  
**Date:** 2026-11-21  
**Status:** ALL IDENTIFIED ITEMS REMEDIATED & VERIFIED  

---

## REMEDIATION ITEMS AUDIT & RESOLUTION

### Rem-01: Market Data Ingestion Universe Coverage (11 Instruments)
- **Defect Discovered:** `AuthoritativeMarketDataPipeline` and `DailyObservationScheduler` defaulted to `AUTHORITATIVE_INSTRUMENT_MAP` (the 5 pilot symbols). When configured with the prospective 10-equity or 11-instrument universe, ticks for non-pilot instruments (`AXISBANK`, `ICICIBANK`, `INFY`, `LT`, `SBIN`, `NIFTY 50`) were unmapped and rejected as `REJECTED_UNSUBSCRIBED`.
- **Root Cause:** Ingestion classes did not dynamically populate missing symbols from `FULL_INSTRUMENT_MAP`.
- **Correction Applied:**
  1. Updated `trading/observation/authoritative_pipeline.py` to inspect `FULL_INSTRUMENT_MAP` for any symbol present in `self.universe` and populate `self.instrument_map` and `self._reverse_map`.
  2. Updated `trading/observation/daily_scheduler.py` to build `active_instrument_map` from `FULL_INSTRUMENT_MAP` and pass it to the active pipeline.
- **Verification:** Created and passed `tests/trading/test_full_11_instruments_coverage.py` (5/5 passed).

### Rem-02: Scheduler Dynamic Universe Configuration Hash
- **Defect Discovered:** `DailyObservationScheduler.persist_telemetry()` hardcoded `"universe_config_hash": UNIVERSE_CONFIG_HASH`, which always computed the hash for the 5 pilot equities, causing a telemetry discrepancy when observing 10 or 11 instruments.
- **Correction Applied:** Updated `trading/observation/daily_scheduler.py` line 766 to dynamically compute the configuration hash via `compute_universe_config_hash(self.universe, ...)` when observing extended universes.
- **Verification:** Verified in `tests/trading/test_full_11_instruments_coverage.py::test_04_daily_scheduler_initializes_extended_universe`.

### Rem-03: Test Count Reconciliation & Disambiguation
- **Defect Discovered:** The previous report cited 1,074 tests as the total test suite, creating confusion regarding test collection numbers.
- **Root Cause:** 1,074 was a selective subtotal across 6 specific test suites run during that phase, whereas the repository contains 5,501 collected tests across all modules.
- **Correction Applied:** Documented the exact breakdown in `MASTER_COMPLETION_INDEPENDENT_AUDIT.md`.

### Rem-04: Block 5 Prediction Ledger SHA-256 Hash Documentation Typo
- **Defect Discovered:** In Deliverable 6 of the previous turn, the table printed `384862c8b31c5b8b9d62d2b5133d59e358c9f7a9359a35e406f85418b76a0d42`, while the actual filesystem hash of `docs/BLOCK_05_PREDICTION_LEDGER.csv` was `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230`.
- **Correction Applied:** Rectified documentation in all deliverables to reference the authentic filesystem SHA-256 hash `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230`.

### Rem-05: Desktop Voice Endpoint Tuple Unpacking
- **Defect Discovered:** `AudioDeviceManager.discover_devices()` returns a tuple `(inputs, outputs)`, but `desktop/server.py` attempted `devs.get("input_devices", [])`, raising `AttributeError: 'tuple' object has no attribute 'get'`.
- **Correction Applied:** Added tuple unpacking in `desktop/server.py` line 1187.
- **Verification:** Passed `tests/integration/test_runtime_desktop_verification.py` (5/5 passed).

### Rem-06: Desktop Chat History Endpoint Routing
- **Defect Discovered:** `/api/chat/history` returned HTTP 404 because `do_GET` in `desktop/server.py` lacked a route handler.
- **Correction Applied:** Added route handler extracting and serializing message history from `self.orchestrator` or `self.memory_service`.
- **Verification:** Passed `tests/integration/test_runtime_desktop_verification.py` and `tests/integration/test_full_pipeline_acceptance.py`.
