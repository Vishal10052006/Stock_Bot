# STOCK_BOT — CERT-08 LAUNCH READINESS REPORT
## Production Entry Point, Safety Constraints & Tuesday Launch Command

**Document Version:** 1.0.0  
**Verification Date:** 2026-10-26T22:50:00+05:30  
**Role:** Production Reliability Lead  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Git HEAD:** `0769dbfe52f8dc79a36289d88f787b44234e9e84`  
**Target Session:** Tuesday, October 27, 2026 (09:15:00 to 15:30:00 IST)  
**Launch Readiness Verdict:** **QUALIFIED FOR TUESDAY LAUNCH (TIME-GATED UNTIL 09:15 IST)**

---

## 1. Executive Summary & Verified Production Entry Point

An architectural inspection was conducted across `main.py`, `trading/runtime_cli.py`, `trading/paper/live_market_runtime.py`, and `paper/virtual_session.py` to identify and verify the canonical production entry point for live virtual intraday observation under the CERT-08 protocol.

### 1.1 Architecture & Component Call Graph
The genuine, production-tested entry point flows through the existing architecture without custom scripts or synthetic wrappers:

```
                          main.py --mode live-paper
                                     ↓
                     trading/runtime_cli.py:run_live_paper
                                     ↓
            trading/paper/live_market_runtime.py:build_live_market_paper_session
                                     ↓
              ├── RealtimeMarketDataPipeline (Upstox WebSocket V3 Feed)
              ├── MarketBot (NIFTY 50 Benchmark Engine)
              ├── LogisticOutcomeModel (Phase 9 Verified Model Bundle)
              ├── LivePaperEngine (In-Memory Paper Ledger & Exit Engine)
              ├── UpstoxManualRiskContextProvider (Read-Only Live Account Observer)
              └── CanonicalLivePaperOrchestrator
                                     ↓
               paper/virtual_session.py:VirtualIntradaySession
                                     ↓
                     VirtualIntradaySession.run()
```

### 1.2 Execution Guarantees
- **Zero Live Broker Orders:** Order placement routes strictly to `LivePaperEngine` in memory; external broker dispatch is blocked (`live_broker_orders == 0`).
- **Causal Account Marking:** `VirtualAccountSnapshot` computes mark-to-market valuations and realized P&L on each completed 5-minute candle.
- **Intraday Position Flattening:** Automatic session close watchdog flattens open positions by the 15:15 IST cutoff.
- **Atomic Evidence Persistence:** Emits `account_ledger.jsonl` and `account_summary.json` with SHA-256 fingerprint upon session close.

---

## 2. Exact Verified Tuesday Launch Command

On Tuesday morning at **09:15:00 IST** (after the market opens and credentials have been refreshed post-03:30 AM), the operator should execute the following command from the repository root:

```bash
cd /home/vishal-rajbans/STOCK_MODEL/Stock_Bot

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

### Argument Verification
- `--mode live-paper`: Invokes `run_live_paper()` connecting the real Upstox market feed to the virtual paper account.
- `--symbol RELIANCE`: Primary traded equity under CERT-08 protocol.
- `--benchmark-symbol "NIFTY 50"`: Canonical benchmark for market regime and relative strength.
- `--model-artifact data/models/phase9/phase9_logistic_v1.pkl`: Frozen, verified Phase-9 Logistic model.
- `--model-sha256 2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32`: Bitwise verified digest matching model artifact on disk.
- `--initial-equity 100000.0`: ₹100,000.00 standard virtual starting capital.
- `--session-id CERT08-OBS-20261027-LIVE`: Unique identifier preventing collisions with historical records.

---

## 3. Configuration & Environment Audit

All 12 required runtime settings were audited in `.env` via `core/environment.py` without logging or printing secrets:

| Setting / Variable | Purpose | Verified Status |
| :--- | :--- | :---: |
| `UPSTOX_ACCESS_TOKEN` | OAuth2 Bearer token for Upstox V3 Market Data | Present (337 bytes) |
| `UPSTOX_INSTRUMENT_MAP` | Primary instrument key mapping (`RELIANCE`) | Configured |
| `UPSTOX_CONTEXT_INSTRUMENT_MAP` | Benchmark instrument key mapping (`NIFTY 50`) | Configured |
| `STOCK_BOT_LIVE_BROKER_ENABLED` | Hard kill switch for real-money execution | **`false` (LOCKED)** |
| `STOCK_BOT_RISK_DAY_STATE_PATH` | Local day-state tracking path | Configured |
| `STOCK_BOT_RISK_API_BASE_URL` | Upstox API endpoint base | Configured |
| `STOCK_BOT_RISK_EXCHANGE` | Exchange identifier (`NSE_EQ`) | Configured |
| `STOCK_BOT_RISK_SEGMENT` | Market segment (`EQ`) | Configured |
| `STOCK_BOT_RISK_TIMEZONE` | Session timezone (`Asia/Kolkata`) | Configured |
| `STOCK_BOT_RISK_CONTEXT_MAX_AGE_SECONDS` | Max allowable risk age | Configured (120.0s) |
| `STOCK_BOT_RISK_CONTEXT_TIMEOUT_SECONDS` | Risk observation HTTP timeout | Configured (5.0s) |
| `STOCK_BOT_RISK_CONTEXT_SOURCE` | Risk data source mode | Configured (`upstox-user-profile-v2`) |

---

## 4. Expected Evidence Output Directory & Artifacts

Upon launching with `--session-id CERT08-OBS-20261027-LIVE`, the session outputs are created under an isolated, dedicated directory:

```
paper/virtual_sessions/CERT08-OBS-20261027-LIVE/
├── account_ledger.jsonl          # Per-candle chronological account equity mark
├── account_summary.json         # Final reconciled account state + SHA-256 fingerprint
└── operator_snapshot.json       # Live observation snapshot for Desktop/Dashboard UI
```

Historical records [`docs/CERT08_OBSERVATION_RUN_REPORT.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/CERT08_OBSERVATION_RUN_REPORT.md) and [`docs/CERT08_OBSERVATION_RUN_REPORT_20261027.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/CERT08_OBSERVATION_RUN_REPORT_20261027.md) are strictly preserved and will not be overwritten.

---

## 5. Real-Time Operational Safeguards & Emergency Stops

During session execution, the following safeguards operate autonomously:

1. **Max Drawdown Stop:** Realized + unrealized loss exceeds ₹2,000 (2.0% of virtual equity).
2. **Feed Freshness Stop:** Market feed data gap exceeds 300 seconds without reconnecting.
3. **Clock-Skew Stop:** Exchange vs local timestamp discrepancy exceeds 5.0 seconds.
4. **Provider Circuit Breaker:** Consecutive feed failures trip the circuit breaker to `OPEN`, pausing downstream decisions.
5. **Session Cutoff Watchdog:** At **15:15 IST**, all open virtual positions are flattened. At **15:30 IST**, the background thread triggers graceful finalization.
6. **Zero External Order Invariant:** If `live_broker_orders > 0`, the session aborts fail-closed immediately.

---

## 6. Post-Session Validation Commands

Immediately following session completion at 15:30 IST, the operator must execute the two deterministic validation harnesses:

### Step 1: Validate Account Ledger & Summary Parity
```bash
./.venv/bin/python scripts/validate_virtual_session.py \
  paper/virtual_sessions/CERT08-OBS-20261027-LIVE
```
*Validation Checks:* Ledger non-empty, chronological timestamps, finite numbers, 0 open positions, 0 unrealized P&L, $\text{equity} = \text{initial} + \text{realized}$, `live_broker_orders == 0`, and SHA-256 fingerprint validity.

### Step 2: Validate CERT-08 Soak Duration & Cadence
```bash
./.venv/bin/python scripts/cert08_paper_soak.py \
  paper/virtual_sessions/CERT08-OBS-20261027-LIVE \
  --required-hours 6 \
  --max-gap-minutes 10 \
  --output paper/soak_evidence/CERT08-OBS-20261027-LIVE.json
```
*Validation Checks:* Total observed market hours $\ge 6.0$, maximum observation gap $\le 10$ minutes, 0 live orders, and deterministic evidence hash generation.

---

## 7. Current Blockers & Next Action

- **Current Blocker:** The NSE exchange is currently **`CLOSED`** (Current local time: 22:50 IST, Monday). Real market ticks and 5-minute candles are not available off-hours.
- **Mandatory Morning Pre-Session Action:** Upstox access tokens expire daily at **03:30 AM IST**. The operator must refresh the access token via the authorized Upstox OAuth2 login flow between 03:30 AM and 09:00 AM IST on Tuesday, update `.env`, and launch the verified command at **09:15:00 IST**.
