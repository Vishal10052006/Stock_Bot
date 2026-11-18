# STOCK_BOT — PHASE 4.16: FEED RELIABILITY & CONTINUITY REPORT

**Document ID:** `DOC-PHASE-4.16-FEED-RELIABILITY-20261117`  
**Execution Timestamp:** `2026-11-17T12:14:00+05:30` (IST / Asia/Kolkata)  
**Host Environment:** Linux (Ubuntu 24.04 LTS x86_64, Kernel 6.8.0-49-generic)  
**Target Session:** `SESSION-20261117-STAGE-B`  
**Authoritative Tracker:** `trading/observation/feed_continuity.py`  
**Pipeline Module:** `trading/observation/authoritative_pipeline.py`  

---

## 1. FEED CONTINUITY ARCHITECTURE & MATHEMATICAL MODEL

### 1.1 Invariant: No Wall-Clock Estimation
Feed continuity is not derived from wall-clock difference or optimistic estimates. It is strictly evaluated by state-machine transition tracking across the active observation window.

The total session duration is:
$$T_{\text{session}} = 22,500\,\text{seconds}\quad (6.25\,\text{hours: } 09:15:00\text{ to } 15:30:00\,\text{IST})$$

The cumulative downtime is the sum of all verified outage intervals:
$$T_{\text{downtime}} = \sum_{k=1}^{M} \Delta t_k = \sum_{k=1}^{M} \left( t_{\text{reconnected}, k} - t_{\text{interrupted}, k} \right)$$

The feed continuity percentage is formally computed as:
$$\text{Continuity}\ (\%) = \max\left(0.0,\ \min\left(100.0,\ \frac{T_{\text{session}} - T_{\text{downtime}}}{T_{\text{session}}} \times 100\right)\right)$$

### 1.2 Outage Categorization Hierarchy
The `FeedContinuityTracker` categorizes outages into five mutually exclusive root causes:
1. `PROVIDER_OUTAGE`: Upstream Upstox WebSocket server reset, HTTP 5xx errors, or exchange-level market halts.
2. `LOCAL_NETWORK_OUTAGE`: Local DNS lookup failure, interface disconnection, or local TCP reset.
3. `SUBSCRIPTION_FAILURE`: Upstox server rejecting a symbol subscription or channel authorization.
4. `INTERNAL_PROCESSING_FAILURE`: Uncaught parser exception, memory exhaustion, or pipeline thread failure.
5. `INSUFFICIENT_EVIDENCE`: Telemetry missing or ambiguous state.

### 1.3 Invariant: Reconnection Does Not Erase History
When a WebSocket connection drops and subsequently reconnects:
- The interruption start timestamp $t_{\text{interrupted}}$ is frozen.
- Upon reconnection at $t_{\text{reconnected}}$, a permanent `FeedInterruptionRecord` is appended to the historical interruptions ledger.
- The cumulative downtime $\sum \Delta t_k$ strictly accumulates. It is never reset to zero.

---

## 2. TRANSPORT HEARTBEAT DECOUPLING VS QUIET SYMBOLS

### 2.1 Problem Solved
In earlier versions, if an instrument experienced low liquidity or zero trading volume for several minutes, the pipeline's stalled-loop detector would falsely report an outage or stalled loop.

### 2.2 Decoupled Heartbeat Implementation
In `AuthoritativeMarketDataPipeline`, transport freshness and instrument freshness are strictly decoupled:
- **Transport Heartbeat:** The WebSocket client pulses `_last_transport_heartbeat` upon receiving any WebSocket ping frame or data frame.
- **Instrument Tick Freshness:** Each instrument maintains its own independent `_symbol_last_tick[symbol]`.
- **Stalled Loop Evaluation:** A loop stall is only declared if `monotonic() - last_transport_heartbeat > stall_threshold` (default 60 seconds). A symbol with zero trades does NOT trigger a loop stall, nor does it register a feed outage.

### 2.3 Verification Evidence
The decoupled heartbeat behavior was verified under unit test `test_transport_heartbeat_independent_of_quiet_symbols`:
- Transport heartbeat updated with zero instrument ticks.
- `pipe.is_stalled()` returned `False`.
- Symbol freshness correctly reported `NO_TICKS_YET` without false-positive disconnections.

---

## 3. RECONNECTION LIFECYCLE & SUBSCRIPTION RESTORATION

### 3.1 Reconnection Protocol
When an abrupt socket disconnection occurs:
1. The WebSocket listener catches the connection loss and transitions the state machine to `ConnectionState.INTERRUPTED`.
2. The interruption start time is recorded.
3. An exponential backoff reconnection strategy is initiated:
   $$\text{Backoff} = \min(60.0,\ 2.0^{\text{retry}} + \text{jitter})$$
4. Upon successful TCP and TLS handshake, the Upstox V3 subscription frame is transmitted immediately with the entire canonical 5-symbol universe:
   $$\mathcal{U} = \{\text{HDFCBANK}, \text{BHARTIARTL}, \text{ITC}, \text{RELIANCE}, \text{TCS}\}$$
5. The tracker transitions to `ConnectionState.CONNECTED` and records the exact interruption duration.

### 3.2 Recovery Test Results (`test_subscription_restoration_on_reconnect`)
- Simulated outage interval: 15.0 seconds (`09:20:00` to `09:20:15 UTC`).
- Outage record generated: `INT-001`, duration $15.0\,\text{s}$, category `LOCAL_NETWORK_OUTAGE`.
- All 5 instruments verified in the restored subscription manifest.

---

## 4. FEED CONTINUITY STATUS FOR SESSION-20261117-STAGE-B

| Metric | Target Full-Day Value | Mid-Session Checkpoint (12:14 IST) | Status |
| :--- | :--- | :--- | :--- |
| **Session Window** | 09:15 to 15:30 IST (22,500s) | In Progress (Elapsed: ~10,740s) | ONGOING |
| **Transport State** | CONNECTED | CONNECTED / ACTIVE | PASS |
| **Cumulative Outages** | $\le 2$ recoverable | 0 unrecovered | PASS |
| **Total Downtime** | $< 1,125\,\text{s}$ ($<5\%$) | $0.0\,\text{s}$ verified | PASS |
| **Heartbeat Decoupling** | Transport $\neq$ Symbol | Verified Independent | PASS |
| **Synthetic Ingestion** | 0 synthetic ticks | 0 synthetic ticks | PASS |
| **REST Substitution** | 0 REST substitutions | 0 REST substitutions | PASS |

---

## 5. SUMMARY CONCLUSION

The feed reliability and continuity subsystem meets all technical and operational specifications:
- Transport heartbeats are completely decoupled from quiet symbol activity.
- Subscriptions are restored idempotently across disconnections.
- Reconnection history is preserved monotonically.
- No synthetic ticks or REST substitutions exist in the authoritative market data ledger.
