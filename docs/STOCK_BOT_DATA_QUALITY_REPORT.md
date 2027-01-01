# STOCK_BOT — DATA QUALITY & FEED INTEGRITY REPORT
**Document Identifier:** `DATA-QUALITY-AUDIT-2026-V1`  
**Dataset Coverage:** Historical Benchmark (31 Sessions) + Prospective Sessions (Nov 17 - Nov 20, 2026)  
**Feed Specification:** Upstox Market Data Feed V3 (Full Protobuf Mode)

---

## 1. Data Quality Governance Standards

To prevent spurious signals, data contamination, and overfitting, STOCK_BOT enforces seven mandatory data quality gates:

1. **Gate 1 (Provenance & Protocol):** Every market event must originate from Upstox Market Data Feed V3 over authenticated WebSocket; synthetic data and REST substitution are strictly prohibited in production ledgers.
2. **Gate 2 (Causal Timestamp Invariance):** Ticks must be ordered by monotonic exchange timestamps; out-of-order ticks are rejected (`REJECTED_OUT_OF_ORDER`).
3. **Gate 3 (Deduplication):** Redundant frames with identical sequence and quote payload are logged and discarded (`REJECTED_DUPLICATE`).
4. **Gate 4 (Boundary Alignment):** 5-minute candles are aggregated strictly on clock boundaries (`:00`, `:05`, `:10`, ..., `:55`) matching official NSE trading hours (09:15 to 15:30 IST).
5. **Gate 5 (Forming Candle Persistence):** In-flight candles must be reconstructed in `recovery_state.json` on every tick, guaranteeing zero state loss upon supervisor restart.
6. **Gate 6 (Feed Freshness & Latency):** Symbol age must remain $< 15.0\text{ seconds}$; stale feeds trigger immediate fail-closed `NO_TRADE`.
7. **Gate 7 (Session Completeness):** A prospective session qualifies only if $\ge 95.0\%$ of expected candles (at least 357 of 375 bars across all 5 instruments) are persisted and verified.

---

## 2. Historical & Prospective Session Data Quality Audit

| Session ID | Date | Universe Symbols | Received Bars | Target Bars | Completeness | Quality Status | Incidents / Outages |
|---|---|---|---|---|---|---|---|
| `SESSION-20261027-STAGE-B` | 2026-10-27 | 2 (RELIANCE, TCS) | 375 | 375 | 100.0% | `QUALIFIED (Legacy)` | None (Pre-standardization) |
| `STAGE_B_OBS_20261028` | 2026-10-28 | 2 (RELIANCE, TCS) | 10 | 375 | 2.67% | `INCOMPLETE` | Manual test interruption |
| `SESSION-20261029-STAGE-B` | 2026-10-29 | 2 (RELIANCE, TCS) | 0 | 375 | 0.0% | `BLOCKED` | Upstox Static IP allowlist restriction (`UDAPI1221`) |
| `SESSION-20261102-STAGE-B` | 2026-11-02 | 2 (RELIANCE, TCS) | 0 | 375 | 0.0% | `BLOCKED` | Upstox Static IP allowlist restriction (`UDAPI1221`) |
| `SESSION-20261117-STAGE-B` | 2026-11-17 | 5 (Canonical) | 0 | 375 | 0.0% | `INCOMPLETE` | Production scheduler startup defect |
| `SESSION-20261118-STAGE-B` | 2026-11-18 | 5 (Canonical) | 5 | 375 | 1.33% | `INCOMPLETE` | Host reboot; lack of user lingering |
| `SESSION-20261119-STAGE-B` | 2026-11-19 | 5 (Canonical) | 75 | 375 | 20.0% | `INCOMPLETE` | DNS failure at 12:28 IST aborted reconnect |
| `SESSION-20261120-STAGE-B` | 2026-11-20 | 5 (Canonical) | **145** | 375 | **38.67%** | `INCOMPLETE` | Host power-off at 11:54 IST; auto-recovered at 17:21 IST |

---

## 3. Forensic Analysis of Operational Incidents

### Incident 1: November 19 DNS Resolution Glitch (`SESSION-20261119-STAGE-B`)
- **Event:** At 12:27:10 IST, the Upstox WebSocket dropped with `[Errno 104] Connection reset by peer`.
- **Failure:** The reconnect loop attempted a single reconnect at 12:28:07 IST, which encountered `[Errno -3] Temporary failure in name resolution`.
- **Root Cause:** A single-attempt reconnect without backoff caused the scheduler to execute `break`, ending the observation loop prematurely at 75 bars (15 bars/symbol).
- **Remediation Implemented:**
  - Added exponential backoff retry loop `(1.0, 2.0, 4.0, 8.0, 16.0, 30.0)` in `trading/observation/daily_scheduler.py`.
  - The supervisor now retries across transient DNS/ISP drops rather than aborting.

### Incident 2: November 20 Silent Socket Stalling & Reconnection (`SESSION-20261120-STAGE-B`)
- **Event:** From 10:13:49 to 10:29:35 IST, the Upstox feed received no ticks without explicit TCP FIN (half-open socket state).
- **Behavior:** At 10:29:35 IST, network layer raised `[Errno 101] Network is unreachable`.
- **Recovery:** Reconnect backoff initiated immediately; feed reconnected at 10:29:48 IST (13s downtime).
- **Data Integrity Impact:** 10:15 and 10:20 intervals had 0 ticks; 10:25 interval completed with 52 ticks. 145/145 candidate parity records preserved `parity_verified: True`.

### Incident 3: November 20 Mid-Day Host Power-Off & Auto-Recovery
- **Event:** Host suspended / powered off at 11:54:39 IST.
- **Forming Candle Checkpoint:** Ticks for 11:50 interval (1,430 ticks) were persisted to `observation_ticks.jsonl` and checkpointed in `recovery_state.json`. Because no 11:55:00 ticks arrived before shutdown, the 11:50 candle remained incomplete.
- **Host Boot Recovery:** Host booted at 17:21:27 IST; systemd user manager immediately launched `stock-bot-scheduler.service` PID 2123 via `Linger=yes`.
- **Post-Market Sealing:** Session reconciled after market close and sealed as `INCOMPLETE` with 145 bars.

---

## 4. Final Post-Market Data Quality Metrics (`SESSION-20261120-STAGE-B`)

Audited directly from persisted JSONL records:
- **Accepted Ticks:** **44,119 ticks** (`observation_ticks.jsonl`, 23.5 MB)
- **Duplicate Ticks Filtered:** **12,511 ticks** (`rejected_ticks.jsonl`, 5.4 MB; 100% `REJECTED_DUPLICATE`)
- **Completed 5-Minute Candles:** **145 bars** (29 per symbol for all 5 canonical instruments)
- **Candidate Parity Records:** **145 records** (100% verified; 0 violations)
- **Malformed / Non-Finite Ticks:** 0
- **Out-of-Order Ticks:** 0
- **Negative Latencies:** 0
- **Latency Distribution (n = 44,119):**
  - Min Latency: 56.81 ms
  - Median Latency: **948.87 ms**
  - P90 Latency: 1,809.32 ms
  - P95 Latency: 2,080.49 ms
  - P99 Latency: **3,351.04 ms** (SLA Gate: $\le 10,000\text{ ms}$ — **PASSED**)
  - Max Latency: 21,276.49 ms (Isolated to 57 ticks during transport batching at 11:28:54–11:29:15 IST)
- **Broker Safety:** 0 live broker orders; `STOCK_BOT_LIVE_BROKER_ENABLED=false` enforced.

---

## 5. Forensic Discrepancy Closure & Invariant Verification (Nov 20 Audit)

### 5.1 Candle Continuity & Interval Gap Reconciliation
- **Expected Intervals (09:15 to 11:45 IST):** 31 five-minute buckets.
- **Observed Candles per Symbol:** Exactly 29 bars for every canonical instrument (`BHARTIARTL`, `HDFCBANK`, `ITC`, `RELIANCE`, `TCS`).
- **Exact Missing Intervals:**
  - `2026-11-20T10:15:00+05:30` (10:15 to 10:20 IST)
  - `2026-11-20T10:20:00+05:30` (10:20 to 10:25 IST)
- **Root Cause:** A silent TCP hang occurred between 10:13:49 and 10:29:35 IST where 0 market ticks arrived from Upstox. In accordance with zero-fabrication invariants, no synthetic candles were created.
- **Audit Clarification (Monotonicity vs. Continuity):**
  - **Gate 3 (Monotonicity):** PASSED. Timestamp sequence was strictly non-decreasing ($t_i > t_{i-1}$) with zero time-travel.
  - **Gate 1 (Continuity):** FAILED. The session contained a 10-minute gap (2 missing bars). Earlier summary descriptions claiming "100% contiguous in-flight bar sequence" were erroneous; the session was monotonic but discontinuous.

### 5.2 WebSocket Disconnect Timing Reconciliation
A timing discrepancy between reported downtime and tick silence was reconciled across all three events:
- **WS-1 (09:34:29 IST error):**
  - Last pre-disconnect tick: `09:34:25.875 IST` (`BHARTIARTL`)
  - Error logged: `09:34:29.000 IST` (`[Errno 101] Network is unreachable`)
  - First post-reconnect tick: `09:34:30.843 IST` (`ITC`)
  - **Transport Recovery Downtime:** **1.84 seconds**
  - **Market Inter-Tick Gap:** **4.97 seconds**
- **WS-2 (10:05:39 IST error):**
  - Last pre-disconnect tick: `10:05:07.007 IST` (`HDFCBANK`)
  - Error logged: `10:05:39.000 IST` (`[Errno 104] Connection reset by peer`)
  - First post-reconnect tick: `10:05:52.627 IST` (`ITC`)
  - **Transport Recovery Downtime:** **13.63 seconds** ($10:05:52.627 - 10:05:39.000$)
  - **Market Inter-Tick Gap:** **45.62 seconds** ($10:05:52.627 - 10:05:07.007$)
  - *Resolution:* The previously cited 45.6s was the total market inter-tick gap (including 32s of pre-disconnect market quiet), whereas actual socket reconnect latency was 13.6s.
- **WS-3 (10:29:35 IST error):**
  - Last pre-disconnect tick: `10:13:49.632 IST` (`HDFCBANK`)
  - Error logged: `10:29:35.000 IST` (`[Errno 101] Network is unreachable`)
  - First post-reconnect tick: `10:29:48.127 IST` (`ITC`)
  - **Transport Recovery Downtime:** **13.13 seconds** ($10:29:48.127 - 10:29:35.000$)
  - **Market Inter-Tick Gap:** **958.50 seconds** (15m 58.5s silent TCP hang)

### 5.3 Latency Governance Architecture
- **Stream/Session Health Gate:** Verified in `trading/shadow/feed_reliability.py:316`. Evaluates whether empirical $P_{99} \le 10,000\text{ ms}$. Nov 20 achieved $P_{99} = 3,351.04\text{ ms}$, passing the health gate.
- **Per-Tick Decision Gate:** Verified in `trading/shadow/feed_reliability.py:351`. Individual ticks with latency $> 10,000\text{ ms}$ are flagged ineligible for immediate execution (`evaluate_decision_staleness`).
- **Maximum Latency Outliers:** Maximum latency ($21,276.49\text{ ms}$) is not an independent session disqualifier. All 57 outlier ticks ($0.129\%$) are preserved on disk without filtering.

### 5.4 Ledger Hash Integrity
- **Investigation:** In `DailyObservationScheduler.reconcile_and_seal_session()`, legacy code wrote `fname.replace(".jsonl", "")` to `evidence_artifacts` when sealing Nov 18, 19, and 20.
- **Preservation Policy:** Historical sealed ledger entries remain strictly immutable.
- **Remediation for Future Sessions:** Updated `reconcile_and_seal_session()` with explicit SHA-256 calculation (`hashlib.sha256(fpath.read_bytes()).hexdigest()`), verified by regression tests in `test_phase4_21_reconnect_and_failure_recovery.py`.
