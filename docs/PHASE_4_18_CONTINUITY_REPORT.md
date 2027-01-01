# PHASE 4.18 CONTINUITY REPORT: FEED RELIABILITY & DEDUPLICATION AUDIT

## 1. Executive Summary
This report audits the feed continuity, WebSocket connection lifecycle, transport heartbeat integrity, and deduplication mechanics during the Phase 4.18 prospective observation session `SESSION-20261118-STAGE-B`.

---

## 2. Feed Continuity Calculation
- **Official NSE Market Session Duration:** 375 minutes (09:15:00 to 15:30:00 IST).
- **Active WebSocket Observation Interval:** `13:56:22.125+05:30` to `14:01:23.878+05:30` (301.8 seconds = 5.03 minutes).
- **Unobserved Interval:** `09:15:00` to `13:56:22` (281.37 minutes) due to host server restart prior to scheduler launch.
- **Empirical Continuity Percentage:**
  $$\text{Continuity} = \frac{5.03}{375.0} \times 100\% = 1.34\%$$
- **Minimum Qualification Threshold:** $95.0\%$.
- **Finding:** Feed continuity strictly fails Gate 1. In accordance with safety invariants, missing intervals were NOT filled with REST snapshots or synthetic data.

---

## 3. WebSocket Connection & Heartbeat Lifecycle
- **Connection Handshake:** Upstox Market Data Feed V3 endpoint authenticated at `13:56:23.798+05:30`.
- **Subscription Manifest:** All 5 symbols registered simultaneously:
  - `HDFCBANK` (`NSE_EQ|INE040A01034`)
  - `BHARTIARTL` (`NSE_EQ|INE397D01024`)
  - `ITC` (`NSE_EQ|INE154A01025`)
  - `RELIANCE` (`NSE_EQ|INE002A01018`)
  - `TCS` (`NSE_EQ|INE467B01029`)
- **Transport Heartbeat Pulse:** Pulsed independently on every Protobuf frame and socket timeout.
- **Last Transport Heartbeat:** `2026-11-18T14:01:23.374528+05:30`.
- **Stalled Loop Watchdog:**
  - Stall threshold: 60.0 seconds.
  - Maximum observed delta: 0.5 seconds.
  - Stalled loop status: `false`.

---

## 4. Per-Symbol Market Freshness Snapshot (at Shutdown)

| Symbol | Last Tick Timestamp (UTC) | Age (Seconds) | Status | Transport Stall |
| :--- | :--- | :--- | :--- | :--- |
| **HDFCBANK** | `2026-11-18T08:31:23.877030Z` | 0.0s | **LIVE** | None |
| **BHARTIARTL**| `2026-11-18T08:31:21.988925Z` | 1.9s | **LIVE** | None |
| **ITC** | `2026-11-18T08:31:20.988951Z` | 2.9s | **LIVE** | None |
| **RELIANCE** | `2026-11-18T08:31:23.188396Z` | 0.7s | **LIVE** | None |
| **TCS** | `2026-11-18T08:31:22.372425Z` | 1.5s | **LIVE** | None |

*Observation:* All 5 instruments had fresh market updates within 3.0 seconds, confirming active multi-instrument feed streaming.

---

## 5. Deduplication & Tick Rejection Accounting
A total of 2,286 market events were processed:
- **Accepted Genuine Ticks:** 1,587 (flushed to `observation_ticks.jsonl`).
- **Rejected Duplicate Ticks:** 699 (flushed to `rejected_ticks.jsonl` with reason `REJECTED_DUPLICATE`).
- **Out of Order Ticks:** 0 (`REJECTED_OUT_OF_ORDER`).
- **Malformed Frames:** 0 (`REJECTED_MALFORMED`).
- **Non-Finite Values:** 0 (`REJECTED_NON_FINITE`).
- **Unsubscribed Symbols:** 0 (`REJECTED_UNSUBSCRIBED`).
- **REST Substitutions:** 0 (`REJECTED_REST_SUBSTITUTION`).

*Deduplication Accuracy:* 100%. Duplicate tick signatures `(symbol, timestamp_ms, price, volume)` were rejected before entering candle aggregators or parity evaluation.
