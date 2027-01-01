# STOCK_BOT — BLOCK 6+ EXECUTION COST DATA AVAILABILITY ASSESSMENT
## INVESTIGATION OF UPSTOX API V3 CAPABILITIES, LEVEL 2 MARKET DEPTH & EXECUTION MEASUREMENTS

**Authority:** Independent Head of Quantitative Validation & Financial Data Auditor  
**Date of Audit:** Friday, November 20, 2026 (System Local Time: `2026-11-20T19:15:00+05:30`)  
**Scope:** Feasibility of Empirical Bid/Ask Spread & Slippage Measurement for Block 6 Onward  
**Audit Finding:** **HISTORICAL LEVEL 2 DEPTH UNAVAILABLE; LIVE DEPTH CAPTURE FEASIBLE VIA PROTOBUF FEED**

---

### 1. Executive Summary

An architectural and protocol inspection was conducted across the Upstox API v3 integration to determine whether authentic bid-ask spreads and market depth are available to replace fixed spread/slippage assumptions:

1. **Historical 5-Minute OHLCV Candles (REST API):**
   - **Endpoint:** `https://api.upstox.com/v3/historical-candle/{instrument}/minutes/5/...`
   - **Payload Content:** `[timestamp, open, high, low, close, volume, open_interest]`.
   - **Audit Verdict:** **ZERO BID/ASK INFORMATION**. 5-minute OHLCV candles record completed trade prices and aggregate traded volume. They provide no information regarding the bid-ask spread at auction crossing (09:15:00) or subsequent order book queue depth.
2. **Historical Market Depth REST API:**
   - **Audit Verdict:** **UNAVAILABLE**. Upstox does not offer an archival Level 2 or Level 3 order book historical endpoint for past dates.
3. **Live WebSocket Stream (`market/data/ingestion/providers/upstox/`):**
   - **Current Implementation:** Subscribes in `ltpc` (Last Traded Price and Close) mode via `proto_adapter.py`. Only receives LTP, LTQ, LTT.
   - **Upstox V3 Feed Capability:** The underlying protobuf schema (`MarketDataFeedV3_pb2`) supports a `full` feed mode that includes `market_level` (5 levels of bid and ask prices and quantities).
   - **Audit Verdict:** **FEASIBLE FOR LIVE FORWARD SESSIONS ONLY**. The client can be enhanced for Block 6+ to capture top-5 order book snapshots at 09:15:00 IST on signal entry dates.

---

### 2. Upstox API Endpoint & Field Capabilities

| Integration Channel | Upstox Interface | Data Available | Bid-Ask Spread Available? | Market Depth Available? | Empirical Cost Viability |
| :--- | :--- | :--- | :---: | :---: | :--- |
| **Historical REST** | `/v3/historical-candle` | 5-min OHLCV bars | **NO** | **NO** | **INSUFFICIENT (Cannot measure spread)** |
| **Intraday REST** | `/v3/historical-candle/intraday` | 1-min / 5-min bars | **NO** | **NO** | **INSUFFICIENT (Cannot measure spread)** |
| **Live WS (Current)** | Protobuf `LTPC` mode | Last Price, Last Qty | **NO** | **NO** | **INSUFFICIENT (No quote queues)** |
| **Live WS (Enhanced)** | Protobuf `FULL` mode | 5-Level Bids & Asks | **YES (Live only)** | **YES (Top 5 levels)** | **FEASIBLE (Capture at 09:15 auction)** |

---

### 3. Block 6+ Execution Cost Framework Recommendation

Because historical Level 2 depth cannot be backfilled for past periods, STOCK_BOT must enforce the following governance standard:

1. **Zero Fabrication Policy:** Never claim that spread or slippage was empirically measured from historical OHLCV candle data.
2. **Explicit Labeling:** All non-empirical execution models must be explicitly designated as **`ASSUMED_SCENARIO_MODEL`**.
3. **Tri-Scenario Bounds:** Where empirical depth snapshots are not recorded at the 09:15 auction, evaluations must present results across three clearly demarcated cost scenarios:
   - **Base Scenario (16.25 bps):** Statutory Floor (8.25 bps) + 4.0 bps Spread + 4.0 bps Slippage.
   - **Swing Delivery Scenario (32.11 bps):** Statutory Floor (8.25 bps) + 11.93 bps Spread + 11.93 bps Slippage.
   - **Stress Scenario (32.25 bps):** Statutory Floor (8.25 bps) + 10.0 bps Spread + 14.0 bps Slippage.
4. **Live Feed Enhancement for Block 6:** Enable protobuf `FULL` mode streaming during the 09:14:00 to 09:16:00 market opening window to record true bid-ask spreads for active candidates.
