# V1 Multi-Stock Watchlist

## Purpose

V1 can review multiple NSE equity symbols through one shared Upstox realtime
connection while keeping the existing causal Market -> Analysis -> Prediction
-> Strategy -> Risk -> Human Review boundary.

The feature is observation/review only. It does not submit broker orders.

## Runtime

```bash
python main.py \
  --mode live-review-multi \
  --symbols RELIANCE,ITC,TCS,INFY,HDFCBANK \
  --benchmark-symbol NIFTY50 \
  --model-artifact data/models/phase9/phase9_logistic_v1.pkl \
  --model-sha256 2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32 \
  --model-version phase9-logistic-v1 \
  --data-version upstox-live-v1 \
  --feature-version v1.0 \
  --operator-snapshot .stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json
```

The same watchlist can be supplied through:

```env
STOCK_BOT_WATCHLIST=RELIANCE,ITC,TCS,INFY,HDFCBANK
```

A command-line --symbols value takes precedence over the environment watchlist.

## Upstox mapping

Every watchlist symbol must exist in UPSTOX_INSTRUMENT_MAP.

Example:

```env
UPSTOX_INSTRUMENT_MAP={"RELIANCE":"NSE_EQ|INE002A01018","ITC":"NSE_EQ|INE154A01025"}
```

Do not guess instrument keys. Obtain the current provider instrument identity
from Upstox instrument data/search and keep the mapping in local runtime
configuration, not source control.

## Runtime semantics

- One Upstox WebSocket connection subscribes to the whole watchlist.
- The existing candle aggregator maintains independent five-minute state per symbol.
- Each completed candle is sent to an independent canonical V1 orchestrator.
- Causal history, research context, prediction, strategy and risk evaluation remain symbol-specific.
- The dashboard scanner contains one latest row per observed symbol.
- Selecting a row switches the V1 signal used by the human-review action.
- Broker execution remains disabled and manual BUY/SELL remains the only execution path.

## Safety boundary

This feature does not turn the scanner into an execution engine. It only
projects already-authoritative outputs for human review.