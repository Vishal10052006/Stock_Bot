# Local Upstox Session Validation Procedure (MAAHI / STOCK_BOT)

## 1. Overview
This runbook details how to validate and authenticate a real live Upstox V3 session for MAAHI in STOCK_BOT without compromising security or triggering unapproved live trades.

---

## 2. Environment Configuration
API credentials and tokens must reside strictly in environment variables (or local non-committed `.env`).

```bash
# Required environment variables in .env
UPSTOX_ACCESS_TOKEN=<your_valid_v3_access_token>
UPSTOX_API_KEY=<your_api_key>
UPSTOX_API_SECRET=<your_api_secret>
UPSTOX_REDIRECT_URI=https://127.0.0.1:8765/
```

> **Security Invariant:** Never log, print, commit, or serialize `UPSTOX_ACCESS_TOKEN` or secrets.

---

## 3. Session Authentication & Token Verification

Run the preflight health inspection:

```bash
.venv/bin/python -c "
from maahi.market_feed import MaahiMarketFeed
feed = MaahiMarketFeed()
print('Feed Configured:', feed.is_configured())
print('Session State:', feed.get_session_state())
print('Health Report:', feed.health_report())
"
```

### Expected Behavior
- When `UPSTOX_ACCESS_TOKEN` is present:
  - `feed.is_configured()` returns `True`.
  - On open market hours (09:15 - 15:30 IST on trading days), `feed.fetch_quotes()` returns live LTP values.
- When `UPSTOX_ACCESS_TOKEN` is absent or expired:
  - `feed.is_configured()` returns `False`.
  - All signal gates fail closed (`LIVE_LOCKED` / `UNAVAILABLE`).

---

## 4. Validating 1-Minute and 5-Minute Candle Pipelines

Test live quote and candle retrieval locally:

```bash
.venv/bin/python -c "
from maahi.market_feed import MaahiMarketFeed
feed = MaahiMarketFeed()
candles_5m = feed.fetch_candles('ITC', timeframe_minutes=5)
print('Retrieved 5m bars:', len(candles_5m))
if candles_5m:
    print('Latest 5m Bar:', candles_5m[-1])
"
```

---

## 5. Validating Whole-NSE Universe Scanning & Coverage

Run the whole-NSE candidate pipeline in observation mode:

```bash
.venv/bin/python main.py --mode nse-scan --scan-top 10
```

This verifies:
1. Canonical `EQUITY_L.csv` master download and SHA-256 fingerprinting.
2. Batched quote fetching (up to 500 symbols per request).
3. Coverage telemetry: expected symbols vs successful updates.
4. Top 10 candidate ranking without order authority.

---

## 6. Live Desk Observation & Dashboard Validation

To launch the live operator desk with real-time snapshot generation:

```bash
# Terminal 1: Launch the loopback dashboard server
.venv/bin/python -m dashboard.server --snapshot-path .stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json --journal-path .stock_bot_runtime/sessions/LOCAL-REVIEW/manual_review.jsonl --host 127.0.0.1 --port 8765

# Terminal 2: Run continuous snapshot publishing (every 1s)
.venv/bin/python scripts/publish_live_review_snapshot.py --continuous --interval 1.0
```

Open `http://127.0.0.1:8765/` in your browser:
- If market is **OPEN** and quotes are **FRESH**: Status displays **LIVE (GREEN)**, forming candles are outlined, and `ACCEPT` is enabled.
- If data is **STALE** (> 300s): Status displays **STALE (ORANGE/RED)**, a prominent watermark warning is visible, and `ACCEPT` is **HARD-DISABLED**.
- If market is **CLOSED / WEEKEND / HOLIDAY**: Status displays **MARKET CLOSED (PURPLE)**, showing the last valid session date and historical candles with human review disabled.

---

## 7. Execution Hard Lock Verification

Confirm that broker orders cannot be executed:

```bash
.venv/bin/python main.py --mode live
```

### Expected Output
```
LIVE ORDER SUBMISSION: LOCKED (Exit Code: 3)
Live execution authority remains MANUAL_REAL_MONEY_REVIEW.
```

No broker orders are ever submitted automatically by MAAHI or STOCK_BOT.

