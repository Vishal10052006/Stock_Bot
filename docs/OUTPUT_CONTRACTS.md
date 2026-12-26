# Authoritative Output Contracts

Stock_Bot enforces two authoritative, non-breaking output contracts:

1. **Tick / LOB Path — `ScalpingSignal`** (`prediction_engine/models.py`)
   - Consumed by `ScalpingLifecycleManager` (`trading/scalping_manager.py`), `desktop/server.py` (`/api/scalping/state`), and Telegram alerts (`_send_telegram_async`).
   - Serialized via `ScalpingSignal.to_dict()`.
   - Fields: `contract`, `symbol`, `timestamp_ms`, `side` (`BUY`/`SHORT`/`NO_TRADE`), `meta_prob`, `stage1_conf`, `ltp`, `bid1`, `ask1`, `atr_pct`, `regime_blocked`, `block_reason` (e.g. `MISSING_LOB_DEPTH`, `INSUFFICIENT_NET_EDGE`), `reasons`, `latency_ms`, `vwap`.

2. **5-Minute Bar Path — `CanonicalTradeDecision`** (`trading/decision/canonical_pipeline.py`)
   - Consumed by `dashboard/server.py` (`/api/snapshot`, `/api/reviews`) and `desktop/server.py` (`/api/live_review`, `/api/maahi/audit`).
   - Serialized via `CanonicalTradeDecision.to_dict()`.
   - Enforces `live_broker_locked=True` and deterministic audit trace.
