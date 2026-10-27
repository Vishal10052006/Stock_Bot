# CERT-08 FINAL PRE-LAUNCH SAFETY VERIFICATION REPORT

**Target Session ID:** `CERT08-OBS-20261027-LIVE`  
**Scheduled Execution Window:** Tuesday, October 27, 2026, 09:15:00 IST – 15:30:00 IST  
**Target Instrument:** `RELIANCE` (NSE Equity)  
**Benchmark Instrument:** `NIFTY 50` (`NSE_INDEX|Nifty 50`)  
**Operating Mode:** Virtual In-Memory Observation (`--mode live-paper`)  
**Safety Verdict:** **PASS (READY FOR 09:15 IST SCHEDULED LAUNCH)**

---

## 1. Executive Summary & Verification Verdict

An exhaustive, non-destructive safety audit of the STOCK_BOT virtual intraday observation pipeline has been completed. The runtime environment, code paths, fail-closed safety gates, model integrity checks, and teardown watchdogs were verified directly against repository code and live test suites.

- **Pre-Launch Safety Gate:** **PASS**
- **Live Order Dispatch Prohibition:** **PASS (PROVEN IMPOSSIBLE)**
- **Model Checksum Match:** **PASS (Bitwise Exact SHA-256)**
- **Session Isolation & Persistence:** **PASS**
- **15:15 IST Flattening & 15:30 IST Watchdog:** **PASS**
- **Launch Status:** **HOLD UNTIL 09:15 IST TUESDAY** (Session cannot run during market-closed off-hours).

---

## 2. Execution Path & Order-Routing Isolation Proof

### 2.1 Complete Call Hierarchy
The exact call stack invoked by `main.py --mode live-paper` is strictly sandboxed to in-memory execution:

```
main.py:main()
  └── trading/runtime_cli.py:run_live_paper()
        ├── parse_args() [validates symbol, benchmark, model path, sha256]
        └── trading/paper/live_market_runtime.py:build_live_market_paper_session()
              └── paper/virtual_session.py:VirtualIntradaySession.__init__()
                    ├── canonical_live_paper.py:CanonicalLivePaperOrchestrator()
                    │     └── trading/paper/live_loop.py:LivePaperEngine()
                    │           ├── paper/runtime.py:PaperTradingRuntime(config) [IN-MEMORY ONLY]
                    │           └── trading/risk/safety_gate.py:IndependentSafetyGate(live_execution_enabled=False)
                    └── VirtualIntradaySession.start()
```

### 2.2 Proof of Zero External Order Placement
1. **Isolated Virtual Runtime:** `LivePaperEngine` in `trading/paper/live_loop.py` delegates trade execution exclusively to `PaperTradingRuntime` (`paper/runtime.py`). `PaperTradingRuntime` maintains an internal dictionary of virtual balances, positions, and order IDs. It contains no broker API clients, no HTTP network dispatch for orders, and no broker connection endpoints.
2. **Safety Gate Enforcement:** `IndependentSafetyGate` receives `SafetyState(live_execution_enabled=False)` at initialization (`trading/paper/live_loop.py:277`). Any attempt to transition to live execution immediately triggers a fatal `SafetyViolation`.
3. **Fail-Closed Live Lock:** `trading/runtime_cli.py:590` (`run_live()`) enforces hard fail-closed behavior, immediately exiting with code `3` and displaying `LIVE ORDER SUBMISSION: LOCKED` even if `--confirm-live` is passed. Furthermore, `assert_live_broker_locked()` in `candidate_improvement/champion_controller.py` throws `RuntimeError` if `STOCK_BOT_LIVE_BROKER_ENABLED` is ever set to `true`.
4. **Environment Controls:** In `.env`, `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains strictly active.

---

## 3. Model Integrity & Symbol Configuration Audit

### 3.1 Model Artifact Verification
The configured model artifact was verified via bitwise SHA-256 calculation against the file on disk:
- **Path:** `data/models/phase9/phase9_logistic_v1.pkl`
- **Expected SHA-256:** `2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32`
- **Actual SHA-256:** `2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32`
- **Integrity Status:** **VERIFIED (Bitwise Match)**

If any hash mismatch occurs at startup, `trading/runtime_cli.py` raises `ValueError` and terminates immediately before connecting to any feed.

### 3.2 Symbol & Benchmark Context Mapping
- **Trading Target:** `RELIANCE` mapped to Upstox key `NSE_EQ|INE002A01018` via `UPSTOX_INSTRUMENT_MAP`.
- **Benchmark Context:** `--benchmark-symbol "NIFTY 50"` mapped to Upstox key `NSE_INDEX|Nifty 50` via `UPSTOX_CONTEXT_INSTRUMENT_MAP`.
- **Timezone & Context:** All 12 required runtime variables verified in `.env` (`STOCK_BOT_RISK_TIMEZONE=Asia/Kolkata`, `STOCK_BOT_RISK_EXCHANGE=NSE`, `STOCK_BOT_RISK_SEGMENT=EQUITY`).

### 3.3 Session ID & Evidence Isolation
- **Target Session Directory:** `paper/virtual_sessions/CERT08-OBS-20261027-LIVE/`
- Prior session evidence (`CERT08-OBS-20261026-NIGHT`) remains sealed and untouched in its own directory.
- Output artifacts generated upon run completion:
  1. `account_ledger.jsonl`: Append-only granular log of every tick, signal, virtual order, and mark-to-market snapshot.
  2. `account_summary.json`: End-of-session metrics, win rate, Sharpe ratio, max drawdown, and SHA-256 integrity fingerprint.
  3. `operator_snapshot.json`: Real-time session state for operator inspection.

---

## 4. Intraday Flattening & Shutdown Watchdog Verification

### 4.1 15:15 IST Position Flattening Rule
- **Implementation:** `ExitEngine.evaluate()` in `trading/paper/exit_engine.py` (lines 216–240).
- **Behavior:** Upon receiving any bar or tick where `timestamp.hour > 15 or (timestamp.hour == 15 and timestamp.minute >= 15)` IST, all remaining open positions are unconditionally closed with exit reason `SESSION_CLOSE` at current closing price.
- **Test Evidence:** Confirmed by unit and paper integration suites (`tests/trading/paper/test_exit_engine.py`).

### 4.2 15:30 IST Session Close Watchdog
- **Implementation:** `VirtualIntradaySession.start()` in `paper/virtual_session.py` (lines 279–293).
- **Behavior:** Spawns background daemon thread `session_close_watchdog()`. The thread calculates seconds remaining until `15:30:00` IST and sleeps. At `15:30:00` IST, it executes `self.orchestrator.market_data.stop()`, safely unwinding the market data stream and flushing session evidence.
- **Fail-Safe Operation:** Even if market feed stops delivering ticks before 15:30 IST, the wall-clock watchdog wakes and halts the process safely, preventing zombie background sessions.

---

## 5. Verified Execution & Post-Session Validation Commands

### 5.1 Session Launch Command (Execute at 09:15 IST Tuesday)
```bash
./.venv/bin/python main.py \
  --mode live-paper \
  --symbol RELIANCE \
  --benchmark-symbol "NIFTY 50" \
  --model-artifact data/models/phase9/phase9_logistic_v1.pkl \
  --model-sha256 2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32 \
  --model-version phase9-logistic-v1 \
  --initial-equity 100000.0 \
  --session-id CERT08-OBS-20261027-LIVE
```

### 5.2 Post-Session Integrity Validation Command (Execute after 15:30 IST)
```bash
./.venv/bin/python scripts/validate_virtual_session.py paper/virtual_sessions/CERT08-OBS-20261027-LIVE
```

### 5.3 Post-Session 6-Hour Soak Audit Command (Execute after 15:30 IST)
```bash
./.venv/bin/python scripts/cert08_paper_soak.py paper/virtual_sessions/CERT08-OBS-20261027-LIVE \
  --required-hours 6 \
  --max-gap-minutes 10 \
  --output paper/soak_evidence/CERT08-OBS-20261027-LIVE.json
```

---

## 6. Pre-Session Prerequisites & Operational Risks

| Item | Requirement | Verification / Mitigation |
|---|---|---|
| **Exchange Session** | NSE Trading Day, 09:15 – 15:30 IST | Launch command must not be triggered prior to 09:15 IST. |
| **Upstox Daily Token** | Valid OAuth2 token generated post-03:30 AM IST | Upstox tokens expire daily at 03:30 AM IST. Operator must perform standard OAuth2 refresh between 08:30 and 09:00 IST and update `UPSTOX_ACCESS_TOKEN` in `.env`. |
| **Feed Network Stability** | Continuous WebSocket connection | In case of disconnects, Upstox client automatically reconnects with exponential backoff. Max gap threshold configured at 10 minutes. |
| **Holdout Integrity** | Zero access to Partition 4 holdout data | Partition 4 holdout remains sealed (`SEALED_PRISTINE`). No holdout files are referenced or read. |

---

## 7. Final Verdict

**FINAL SAFETY VERIFICATION: PASS**  
The execution path is 100% in-memory virtual paper trading with all safety gates locked, bitwise model checksum verified, and shutdown watchdogs active. The system is certified ready for the Tuesday, October 27, 2026 intraday observation window.
