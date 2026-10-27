# STOCK_BOT — CERT-08 CONTROLLED VIRTUAL INTRADAY OBSERVATION REPORT (SESSION 2026-10-28)

**Target Session ID:** `CERT08-OBS-20261028-LIVE`  
**Scheduled Execution Window:** Wednesday, October 28, 2026 (09:15:00 to 15:30:00 IST)  
**Pre-Launch Verification Timestamp:** `2026-10-27T10:35:00+05:30` (Tuesday 10:35 AM IST)  
**Auditor / Role:** Principal Reliability Engineer & Quantitative Validation Lead  
**Repository:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot`  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Git HEAD:** `0769dbfe52f8dc79a36289d88f787b44234e9e84`  
**Target Model Artifact:** `data/models/phase9/phase9_logistic_v1.pkl`  
**Target Model SHA-256:** `2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32`  
**Current Verdict:** **INCOMPLETE (PRE-LAUNCH GATE VERIFIED; EXECUTION PENDING ELIGIBLE WEDNESDAY MARKET WINDOW)**

---

## 1. Executive Summary & Market Session Eligibility Audit

### 1.1 Ineligibility of Tuesday (2026-10-27) & Non-Fabrication Mandate
- **Current System Timestamp:** `2026-10-27T09:53:00+05:30` (Tuesday morning, 38 minutes after NSE open).
- **Mandatory Flattening Cutoff:** `15:15:00 IST` (enforced by `ExitEngine.evaluate()`).
- **Maximum Remaining Time in Session:** 5 hours, 22 minutes (322 minutes).
- **CERT-08 Requirement:** Exactly $\ge 6.0$ continuous qualifying observation hours (360 minutes) with zero gaps $> 10$ minutes.
- **Decision:** Because 6.0 continuous hours cannot be completed prior to the 15:15 IST flattening cutoff, launching today would guarantee an `INCOMPLETE` session.
- **Non-Fabrication Policy:** In accordance with repository principles:
  - No synthetic ticks, simulated timestamps, artificial fills, or manufactured observation hours have been generated.
  - Previous sessions (`CERT08-OBS-20261026-NIGHT`) remain preserved as permanent historical records and are not counted toward the 6.0-hour requirement.
  - Next authorized qualification window: **Wednesday, October 28, 2026, 09:15:00 to 15:30:00 IST**.

### 1.2 Exchange Calendar Verification
- **Calendar Implementation:** `NSETradingCalendar` in `market/data/historical/nse_calendar.py`.
- **Tuesday 2026-10-27:** `is_trading_day == True` (Active, but elapsed start precludes 6h duration).
- **Wednesday 2026-10-28:** `is_trading_day == True` (Full 09:15–15:30 window available).

---

## 2. Benchmark Resolution Fix Confirmation

The launch blocker (`KeyError: 'NIFTY 50'`) observed when passing `--benchmark-symbol "NIFTY 50"` has been resolved:

### 2.1 Code Changes
- **File:** `market/data/ingestion/providers/upstox/instrument_mapper.py`
  - Defined canonical constants: `CANONICAL_BENCHMARK_INSTRUMENT_KEY = "NSE_INDEX|Nifty 50"`, `CANONICAL_BENCHMARK_SYMBOL = "NIFTY50"`, and `SUPPORTED_BENCHMARK_ALIASES`.
  - Implemented `is_benchmark_symbol(symbol)` to recognize `"NIFTY 50"`, `"NIFTY50"`, `"NIFTY"`, `"NIFTY_50"`, `"NIFTY-50"`, `"^NSEI"`, `"NSE_INDEX|Nifty 50"`, and case/whitespace variations.
  - Updated `UpstoxInstrumentMapper.instrument_key()`:
    1. Direct dictionary match.
    2. Whitespace-squashed match.
    3. Benchmark alias resolution (maps to configured benchmark instrument key or falls back to canonical `"NSE_INDEX|Nifty 50"`).
    4. Safe fail-closed behavior for unknown equities (`INFY`, `UNKNOWN`) and sector indices (`NIFTY_AUTO`, `NIFTY_BANK`).

### 2.2 Verification Evidence
- **Mapper Unit & Regression Tests:** `pytest tests/test_upstox_mapper.py` — **11 passed in 0.03s** (Exit code `0`).
- **History & CLI Tests:** `pytest tests/paper/test_upstox_history.py tests/trading/test_runtime_cli_v1.py tests/trading/test_manual_review_runtime.py` — **21 passed in 2.61s** (Exit code `0`).
- **Paper Trading Test Suite:** `pytest tests/paper/` — **78 passed in 252.89s** (Exit code `0`).
- **Automated Release Gate:** `python scripts/run_release_gate.py` — **ALL 7 GATES PASSED** (Manifest SHA-256: `e497ef9457f4a73d5bd62279294ffcc34a677564b72acd5b7b78aa96caeacc46`, Exit code `0`).
- **Preflight CLI & Session Instantiation:** Cleanly parses arguments and builds `VirtualIntradaySession` with zero `KeyError`.

---

## 3. Mandatory Safety Invariants & Stop Conditions

Throughout the planned Wednesday run (`CERT08-OBS-20261028-LIVE`), all safety boundaries and watchdog stop conditions remain active:

### 3.1 Safety Locks
| Safety Lock | Status | Enforcement Mechanism |
| :--- | :---: | :--- |
| **Live Broker Orders** | **`LOCKED`** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `assert_live_broker_locked()` |
| **Execution Authority** | **`OBSERVATION_ONLY`** | In-memory `PaperTradingRuntime`, 0 broker order API calls |
| **Risk Position Sizing** | **`FROZEN`** | `RiskConfig(allow_resize=False)` strictly enforced |
| **Partition 4 Holdout** | **`SEALED_PRISTINE`** | `HoldoutGuard` raises fatal error on access |
| **Exit Engine Cutoff** | **`ACTIVE`** | All positions flattened at 15:15 IST (`reason="SESSION_CLOSE"`) |
| **Session Watchdog** | **`ACTIVE`** | Daemon thread halts feed at 15:30:00 IST |

### 3.2 Defined Stop Conditions
1. **Virtual Drawdown:** Halted if cumulative intraday drawdown exceeds ₹2,000.
2. **Feed Staleness:** Halted if data age exceeds 300 seconds without recovery.
3. **Clock Skew:** Halted if exchange timestamp skew exceeds 5.0 seconds.
4. **Circuit Breaker:** Fast-fails if market feed trips after 3 consecutive failures.
5. **External Order Dispatch:** Hard crash immediately if any live broker interaction is attempted.

### 3.3 Dashboard Live Freshness & Telemetry Integration Verification
1. **Root-Cause Resolution:** Standalone queries (`build_market_dashboard(symbol="RELIANCE", timeframe="5m")`) now automatically resolve genuine runtime snapshots from `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json`.
2. **Demo Fixture Rejection:** `_is_demo_payload` enforces fail-closed isolation against `dashboard/demo_snapshot.json` and synthetic fixtures (`freshness_state = "UNAVAILABLE"`, `price_status = "UNAVAILABLE"`).
3. **Clock Skew Violation Guard:** Timestamps > 2.0s in future trigger `clock_skew_violation`, failing closed to `UNAVAILABLE` without masking data age.
4. **Automated Gate Verification:** Full test suite passes (22/22 in `test_market_dashboard_correctness_and_telemetry.py`, 194/194 in `tests/desktop/`, Release Gate Manifest SHA-256: `e497ef9457f4a73d5bd62279294ffcc34a677564b72acd5b7b78aa96caeacc46`).

---

## 4. Operator Runbook for Wednesday, October 28, 2026

### 4.1 Pre-Market Preparation (08:30 – 09:05 IST)
1. **Refresh Upstox Access Token:**
   - Upstox access tokens expire daily at 03:30 AM IST.
   - Operator must perform authorized OAuth2 login and update `UPSTOX_ACCESS_TOKEN` in `.env` without printing secrets or committing.
2. **Preflight Environment & Port Verification:**
   ```bash
   ./.venv/bin/python scripts/preflight_session_readiness.py
   ```
   **Verified Preflight Output (Baseline Established):**
   ```text
   ==================================================================
    STOCK_BOT JARVIS — PRE-SESSION SYSTEM READINESS PREFLIGHT REPORT
   ==================================================================
   Timestamp (IST)   : 2026-10-27T09:58:04.508098+05:30
   Overall Verdict   : READY FOR CONTROLLED OBSERVATION
   ------------------------------------------------------------------
   1. MANDATORY SAFETY INVARIANTS:
     - live_broker_locked       : PASS ({'status': 'PASS', 'value': 'false', 'required': 'false'})
     - risk_sizing_frozen       : PASS ({'status': 'PASS', 'allow_resize': False, 'required': False})
     - partition_4_sealed       : PASS ({'status': 'PASS', 'partition_id': 'P4_FINAL_OUT_OF_SAMPLE_HOLDOUT', 'sealed': True})
   ------------------------------------------------------------------
   2. EXCHANGE CALENDAR & SCHEDULE:
     - Today (Tuesday)   : 2026-10-27 (Trading Day: True)
     - Tomorrow (Wed)    : 2026-10-28 (Trading Day: True, Open: 09:15:00, Close: 15:30:00)
   ------------------------------------------------------------------
   3. RUNTIME PERSISTENCE STORAGE:
     - runtime_directory_exists : True
     - memory_db                : {'exists': True, 'integrity': 'ok', 'healthy': True}
     - tasks_db                 : {'exists': True, 'integrity': 'ok', 'healthy': True}
     - operator_snapshot        : {'exists': True, 'valid_json': True, 'freshness_state': 'LIVE'}
   ------------------------------------------------------------------
   4. NETWORK PORTS:
     - port_8766_desktop        : AVAILABLE / CLOSED
     - port_8765_legacy         : AVAILABLE / CLOSED
   ------------------------------------------------------------------
   5. ENVIRONMENT & CREDENTIALS:
     - upstox_access_token_present: True (Length: 337, Redacted: eyJ0...ZSyE)
   ------------------------------------------------------------------
   6. FEED & CIRCUIT BREAKER:
     - market_feed_initialized  : True
     - session_is_open          : True (LIVE_MARKET_OPEN)
     - circuit_breaker_state    : CLOSED
   ==================================================================
   Preflight completed successfully with zero critical safety blockers.
   ==================================================================
   ```

### 4.2 Observation Launch (Exactly 09:15 IST)
Launch the virtual paper observation process:
```bash
./.venv/bin/python main.py \
  --mode live-paper \
  --symbol RELIANCE \
  --benchmark-symbol "NIFTY 50" \
  --model-artifact data/models/phase9/phase9_logistic_v1.pkl \
  --model-sha256 2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32 \
  --model-version phase9-logistic-v1 \
  --initial-equity 100000.0 \
  --session-id CERT08-OBS-20261028-LIVE
```

### 4.3 Post-Market Validation (After 15:30 IST)
1. **Session Artifact Ledger Verification:**
   ```bash
   ./.venv/bin/python scripts/validate_virtual_session.py paper/virtual_sessions/CERT08-OBS-20261028-LIVE
   ```
2. **6-Hour Soak Audit & Qualification:**
   ```bash
   ./.venv/bin/python scripts/cert08_paper_soak.py paper/virtual_sessions/CERT08-OBS-20261028-LIVE \
     --required-hours 6 \
     --max-gap-minutes 10 \
     --output paper/soak_evidence/CERT08-OBS-20261028-LIVE.json
   ```

---

## 5. Acceptance Criteria Checklist

| Criteria ID | Requirement | Evaluation Method | Current Status |
| :--- | :--- | :--- | :---: |
| **AC-01** | Zero external broker orders | `live_broker_orders == 0` | **PASS (VERIFIED)** |
| **AC-02** | Observation Duration $\ge 6.0$ hours | Timestamped feed soak audit | **PENDING (WEDNESDAY EXECUTION)** |
| **AC-03** | Max observation gap $\le 10$ minutes | Ingestion gap monitor | **PENDING (WEDNESDAY EXECUTION)** |
| **AC-04** | Intraday flattening by 15:15 IST | `ExitEngine` cutoff rule | **PASS (VERIFIED IN CODE & TESTS)** |
| **AC-05** | Ledger equation $\Delta = \text{₹}0.00$ | Ledger invariant validator | **PASS (VERIFIED IN CODE & TESTS)** |
| **AC-06** | Evidence SHA-256 integrity hash | Cryptographic manifest check | **PASS (VERIFIED IN HARNESS)** |
| **AC-07** | Sealed holdout Partition 4 | `HoldoutGuard` unviolated | **PASS (VERIFIED)** |

---

## 6. Certification Verdict

**VERDICT: INCOMPLETE**  
- **Reason:** All pre-launch gates, syntax checks, security boundaries, model hashes, benchmark mappers, and soak harnesses are **VERIFIED AND PASSING**.
- **Pending Action:** Full 6-hour market observation must execute during the live NSE market window on **Wednesday, October 28, 2026, from 09:15 to 15:30 IST** following operator OAuth2 token refresh.
