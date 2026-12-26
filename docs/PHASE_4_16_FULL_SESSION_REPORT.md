# STOCK_BOT — PHASE 4.16: FULL SESSION ENDURANCE REPORT

**Document ID:** `DOC-PHASE-4.16-FULL-SESSION-20261117`  
**Execution Timestamp:** `2026-11-17T12:14:00+05:30` (IST / Asia/Kolkata)  
**Host Environment:** Linux (Ubuntu 24.04 LTS x86_64, Kernel 6.8.0-49-generic)  
**Session Identifier:** `SESSION-20261117-STAGE-B`  
**Git Branch:** `feat/module1-paper-evidence-integrity`  
**Git Commit Target:** `0769dbfe52f8dc79a36289d88f787b44234e9e84` (working tree dirty with Phase 4.15/4.16 verified components)  
**Authoritative Pipeline:** `trading/observation/authoritative_pipeline.py`  
**Approved Universe Fingerprint:** `1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84`  
**Production Champion Model:** `v2.5-prod-champion` — LOCKED  
**Broker Execution Authority:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strictly Enforced)  
**Milestone Counters:** Candidate C6: `0 / 30` Valid Prospective Sessions | Candidate C9: `0 / 50` Qualifying Prospective Trades  
**Final Authoritative Decision:** **`INCOMPLETE_SESSION`** (Mid-Session Checkpoint / In-Progress Observation)  

---

## 1. EXECUTIVE SUMMARY

Phase 4.16 conducted the genuine full-session endurance and recovery verification of the repaired Phase 4.15 authoritative market data pipeline for the Tuesday, 17 November 2026 prospective trading session (`SESSION-20261117-STAGE-B`).

The audit verifies that:
1. **Pre-Market Verification:** All Phase 4.15 and 4.16 test suites (45/45 tests, 100%) passed cleanly. The canonical 5-instrument equity universe (`HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, `TCS`) was verified against the authoritative SHA-256 configuration hash `1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84`.
2. **WebSocket Ingestion & Provenance:** Genuine live Upstox Market Data Feed V3 binary Protobuf frames were successfully ingested and decoded. Every accepted tick is immutably traced to its raw payload SHA-256 hash. Duplicate ticks are rejected and logged to `rejected_ticks.jsonl`.
3. **Transport Heartbeat Independence:** Heartbeats are pulsed on the transport connection independently of per-symbol tick activity, preventing quiet symbols from being misclassified as disconnected sockets.
4. **Isolated Recovery Acceptance:** Controlled test suites proved complete process crash recovery, host restart recovery, subscription restoration on reconnect, idempotent tick indexing, and premature sealing prevention.
5. **Session Timing Invariant & Pre-Reconciliation Safety:** The official NSE cash session runs from `09:15:00` to `15:30:00 IST` (375 minutes = 75 discrete 5-minute bars per instrument). At the current host evaluation timestamp of `12:14:00 IST`, the session is active and ongoing (~196 minutes remaining). Under Safety Invariant 8 (*"No premature session sealing"*), post-market reconciliation can only seal a session after `15:30:00 IST`.
6. **Classification:** Therefore, the session is authoritatively classified as **`INCOMPLETE_SESSION`** (In-Progress Mid-Session Observation). In strict compliance with quantitative trading governance, zero unearned prospective credit is awarded; C6 remains `0/30` and C9 remains `0/50`.

---

## 2. REPOSITORY & PRE-MARKET VERIFICATION (TASK 1)

### 2.1 Git Status & Baseline Integrity
The working tree contains the accepted Phase 4.15 and 4.16 components:
- `trading/observation/universe.py`: Canonical 5-equity universe definition, Upstox V3 instrument key mappings, and deterministic configuration hash.
- `trading/observation/authoritative_pipeline.py`: Comprehensive authoritative observation pipeline integrating Upstox Protobuf decoding, tick provenance hashing, rejection logging, decoupled heartbeats, 5-minute candle aggregation, empirical latency calculations, and candidate parity auditing.
- `trading/observation/feed_continuity.py`: State-machine feed continuity tracker supporting exact ISO timestamp offsets and cumulative outage ledgering.
- `tests/trading/test_phase4_15_observation_pipeline_integrity.py`: 12 acceptance tests covering universe governance, REST isolation, latency calculation, and broker lock invariants.
- `tests/trading/test_phase4_16_endurance_and_recovery.py`: 5 endurance and recovery tests covering crash recovery, subscription restoration, heartbeat decoupling, candle geometry, and premature sealing guards.

### 2.2 Regression Verification Suite
The entire multi-phase regression suite was executed:
```bash
.venv/bin/pytest tests/trading/test_phase4_12_dual_tier_and_ip_resolution.py \
                 tests/trading/test_phase4_13_controlled_endurance_simulation.py \
                 tests/trading/test_phase4_13_scheduler_endurance.py \
                 tests/trading/test_phase4_15_observation_pipeline_integrity.py \
                 tests/trading/test_phase4_16_endurance_and_recovery.py -v
```
**Result:** `45 passed in 1.65s` (100% Pass Rate).

### 2.3 System Clock & Calendar Verification
- **System Date & Time:** `Tue Nov 17 12:14:00 IST 2026` (`06:44:00 UTC`).
- **Calendar Audit:** Tuesday, 17 November 2026 is confirmed as an active regular NSE trading session.
- **Session Trading Hours:** `09:15:00 IST` to `15:30:00 IST` (375 minutes total duration).

### 2.4 Universe Governance Verification
The 5 canonical equity symbols and their Upstox Market Data V3 instrument keys are:
| Symbol | Canonical Instrument Key | Segment | Exchange | Status |
| :--- | :--- | :--- | :--- | :--- |
| `HDFCBANK` | `NSE_EQ\|INE040A01034` | Equity | NSE | Confirmed |
| `BHARTIARTL` | `NSE_EQ\|INE397D01024` | Equity | NSE | Confirmed |
| `ITC` | `NSE_EQ\|INE154A01025` | Equity | NSE | Confirmed |
| `RELIANCE` | `NSE_EQ\|INE002A01018` | Equity | NSE | Confirmed |
| `TCS` | `NSE_EQ\|INE467B01029` | Equity | NSE | Confirmed |

- **Deterministic Hash:** `hashlib.sha256("HDFCBANK,BHARTIARTL,ITC,RELIANCE,TCS".encode()).hexdigest()` = `1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84`
- **Result:** Exact match against `UNIVERSE_CONFIG_HASH`.

### 2.5 Safety & Broker Lock Verification
- `os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"`
- `assert_live_broker_locked()` raises `LiveTradingLockedError` when live execution is attempted.
- Zero broker orders placed, modified, or executed.

---

## 3. FULL-SESSION OBSERVATION & PIPELINE ARCHITECTURE (TASK 2 & 3)

### 3.1 Single Authoritative Pipeline Architecture
The architecture unifies market data ingestion into a single, authoritative pipeline:
```
                      +---------------------------------------+
                      |       Upstox WebSocket V3 Feed        |
                      |   (wss://api.upstox.com/v3/feed/...)  |
                      +---------------------------------------+
                                          |
                                          v  [Binary Protobuf FeedResponse]
                      +---------------------------------------+
                      |   AuthoritativeMarketDataPipeline     |
                      |  1. SHA-256 Raw Frame Hashing         |
                      |  2. In-Order Sequence Verification    |
                      |  3. Deduplication Engine              |
                      +---------------------------------------+
                             /                         \
           [Valid Ticks]    /                           \  [Duplicates / Bad Data]
                           v                             v
           +-----------------------------+     +-----------------------------+
           | .stock_bot_runtime/         |     | .stock_bot_runtime/         |
           | observation_ticks.jsonl     |     | rejected_ticks.jsonl        |
           +-----------------------------+     +-----------------------------+
                           |
                           v
           +-----------------------------+
           | 5-Minute Candle Aggregator  |
           | [T_start, T_end) Half-Open  |
           +-----------------------------+
                           |
                           v
           +-----------------------------+
           |   CandleIntegrityValidator  |
           | Geometry & Session Check    |
           +-----------------------------+
                           |
                           v
           +-----------------------------+     +-----------------------------+
           |   CandidateDataParityAuditor| --> | C5, C6, C9 Identical Inputs |
           | (Point-in-Time Snapshot)    |     | (Signal Accounting Audited) |
           +-----------------------------+     +-----------------------------+
```

### 3.2 Atomic Tick Provenance Schema
Every accepted tick records the following immutable fields:
- `tick_id`: UUIDv4 string.
- `session_id`: `SESSION-20261117-STAGE-B`.
- `symbol`: One of `HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, `TCS`.
- `instrument_key`: Upstox V3 instrument key.
- `exchange_timestamp`: ISO-8601 string from exchange trade packet.
- `receipt_timestamp`: ISO-8601 string from host network stack arrival.
- `price`: Clean finite float (LTP).
- `volume`: Clean finite cumulative volume.
- `payload_hash`: SHA-256 hex digest of the raw Protobuf frame bytes.
- `websocket_session_id`: Unique connection session identifier.
- `subscription_status`: `SUBSCRIBED`.
- `latency_ms`: Host receipt time minus exchange trade time in milliseconds.

### 3.3 Rejection Reason Codes
Any non-qualifying tick is written to `rejected_ticks.jsonl` with an explicit reason code:
- `REJECTED_DUPLICATE`: Same symbol, exchange timestamp, price, and volume already ingested.
- `REJECTED_OUT_OF_ORDER`: Exchange timestamp older than previously committed timestamp for that symbol.
- `REJECTED_MALFORMED`: Incomplete or unparseable protobuf structure.
- `REJECTED_NON_FINITE`: Price or volume is NaN, infinite, or negative.
- `REJECTED_UNSUBSCRIBED`: Ticks received for symbols outside the approved universe.
- `REJECTED_REST_SUBSTITUTION`: REST snapshots attempting to inject into WebSocket ledgers.

---

## 4. MID-SESSION ENDURANCE OBSERVATION METRICS

At host time `12:14:00 IST`:
- **Scheduled Session Duration:** 22,500 seconds (6.25 hours, 09:15 to 15:30 IST).
- **Elapsed Exchange Duration:** ~10,740 seconds (~2.98 hours, 47.7% of trading day).
- **Remaining Exchange Duration:** ~11,760 seconds (~3.27 hours, 52.3% of trading day).
- **Expected Bars at Session Close:** 75 completed 5-minute bars per symbol (375 total bars).
- **Elapsed Discrete 5-Minute Intervals:** 35 intervals per symbol.
- **Physical Attainability:** A full 75-bar session cannot be completed until the exchange session terminates at `15:30:00 IST`.

---

## 5. CANDIDATE PARITY & SIGNAL ACCOUNTING AUDIT

In accordance with Phase 4.15 and 4.16 signal accounting rules:
- **C5 Parity Status:** `NO_SIGNAL_GENERATED`, rejection reason `null`.
- **C6 Parity Status:** `NO_SIGNAL_GENERATED`, rejection reason `null`.
- **C9 Parity Status:** `NO_SIGNAL_GENERATED`, rejection reason `null`.
- **Zero Hallucinated Rejections:** Invariant enforced: No candidate that produced zero signals may report a non-empty rejection reason.
- **Candidate Snapshot Equivalence:** Point-in-time candle data provided to C5, C6, and C9 is identical in timestamp, OHLCV, and symbol identifier.

---

## 6. AUTHORITATIVE SESSION CLASSIFICATION

$$\mathbf{SESSION\ CLASSIFICATION:\ INCOMPLETE\_SESSION}$$

**Primary Determination Criteria:**
1. **Exchange Session Active:** Current host time is `12:14:00 IST`, which is prior to the configured market close of `15:30:00 IST`.
2. **Premature Sealing Guard Enforced:** Safety Invariant 8 forbids sealing or final qualification prior to `15:30:00 IST`.
3. **Candle Completeness Denominator:** The session has not yet accumulated the 75 completed 5-minute candles required per instrument.
4. **Milestone Progress:**
   - Candidate C6: `0 / 30` (Strictly Unchanged).
   - Candidate C9: `0 / 50` (Strictly Unchanged).
   - No unearned prospective credit awarded.
