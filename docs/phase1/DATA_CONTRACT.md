# Phase 1 Decoded-Data Contract (`B1`)

**Contract Version:** `1.0.0`  
**Canonical Schema Module:** [decoded_schema.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/market_data/contracts/decoded_schema.py)  
**Verified Proto Source:** [MarketDataFeedV3.proto](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/market_data/recorder/proto/MarketDataFeedV3.proto) (`upstox-python-sdk==2.23.0`)

---

## 1. Timestamp Semantics

All decoded tables distinguish the three independent clocks cleanly:
- **`ltt_ms`** (`int64`, epoch milliseconds): Exchange last-trade time (`LTPC.ltt`). Represents when the trade actually occurred on NSE.
- **`current_ts_ms`** (`int64`, epoch milliseconds): Upstox server message time (`FeedResponse.currentTs`). Represents when Upstox emitted the WebSocket protobuf frame.
- **`recv_ts_wall_ns`** (`int64`, epoch nanoseconds): Local machine receive wall-clock time stamped in the recorder's hot WebSocket callback (`time.time_ns()`).

---

## 2. Decoded Table Schemas

### 2.1 `ticks` (`data/decoded/ticks/date=YYYY-MM-DD/`)
Derived from `FeedResponse.feeds[instrument_key]` (`LTPC`, `MarketFullFeed`, and `IndexFullFeed`). Note that `IndexFullFeed` carries `LTPC` without `vtt`, `atp`, `tbq`, `tsq`, or `oi`, so those fields are nullable (`None` for indices).

| Column | Arrow Type | Nullable | Proto Field / Origin |
| :--- | :--- | :--- | :--- |
| `symbol` | `string` | No | Daily `symbol_key_map.json` |
| `instrument_key` | `string` | No | Map key in `FeedResponse.feeds` |
| `ltp` | `float64` | No | `LTPC.ltp` |
| `ltq` | `int64` | No | `LTPC.ltq` |
| `ltt_ms` | `int64` | No | `LTPC.ltt` |
| `cp` | `float64` | Yes | `LTPC.cp` |
| `vtt` | `int64` | Yes | `MarketFullFeed.vtt` |
| `atp` | `float64` | Yes | `MarketFullFeed.atp` |
| `tbq` | `float64` | Yes | `MarketFullFeed.tbq` |
| `tsq` | `float64` | Yes | `MarketFullFeed.tsq` |
| `oi` | `float64` | Yes | `MarketFullFeed.oi` |
| `current_ts_ms` | `int64` | No | `FeedResponse.currentTs` |
| `recv_ts_wall_ns` | `int64` | No | Raw frame envelope |
| `conn_id` | `int32` | No | Raw frame envelope |
| `seq` | `int64` | No | Raw frame envelope |
| `is_snapshot` | `bool` | No | `FeedResponse.type == initial_feed` or `session_events` snapshot phase |

### 2.2 `depth` (`data/decoded/depth/date=YYYY-MM-DD/`)
Derived from `MarketFullFeed.marketLevel.bidAskQuote` (`Quote`: `bidP`, `bidQ`, `askP`, `askQ`).
* **Explicit Schema Limitation:** `MarketDataFeedV3.proto` `Quote` has **no** order-count field; therefore `orders` is explicitly `int64` nullable and **always null**.

| Column | Arrow Type | Nullable | Constraints / Origin |
| :--- | :--- | :--- | :--- |
| `symbol` | `string` | No | Daily `symbol_key_map.json` |
| `instrument_key` | `string` | No | Map key in `FeedResponse.feeds` |
| `level` | `int8` | No | `1..5` (1-indexed depth level) |
| `side` | `string` | No | `"BID"` or `"ASK"` |
| `price` | `float64` | No | `Quote.bidP` / `Quote.askP` |
| `qty` | `int64` | No | `Quote.bidQ` / `Quote.askQ` |
| `orders` | `int64` | Yes | **Always `null`** (not in V3 `Quote` proto) |
| `current_ts_ms` | `int64` | No | `FeedResponse.currentTs` |
| `ltt_ms` | `int64` | No | `LTPC.ltt` |
| `recv_ts_wall_ns` | `int64` | No | Raw frame envelope |
| `is_snapshot` | `bool` | No | Snapshot phase indicator |

### 2.3 `ohlc` (`data/decoded/ohlc/date=YYYY-MM-DD/`)
Derived from `MarketFullFeed.marketOHLC.ohlc` and `IndexFullFeed.marketOHLC.ohlc` (`OHLC`: `interval`, `open`, `high`, `low`, `close`, `vol`, `ts`). Upstox interval strings (`I1`, `I30`, `1d`) normalize to `"1m" | "30m" | "day"`.

| Column | Arrow Type | Nullable | Proto Field / Origin |
| :--- | :--- | :--- | :--- |
| `symbol` | `string` | No | Daily `symbol_key_map.json` |
| `interval` | `string` | No | `"1m"`, `"30m"`, or `"day"` |
| `o` | `float64` | No | `OHLC.open` |
| `h` | `float64` | No | `OHLC.high` |
| `l` | `float64` | No | `OHLC.low` |
| `c` | `float64` | No | `OHLC.close` |
| `vol` | `int64` | No | `OHLC.vol` |
| `ts_ms` | `int64` | No | `OHLC.ts` |

### 2.4 `rejects` (`data/decoded/rejects/date=YYYY-MM-DD/`)
Immutable audit log of flagged or rejected records emitted by `cleaning.py` (never silently dropped).

| Column | Arrow Type | Nullable | Description |
| :--- | :--- | :--- | :--- |
| `symbol` | `string` | No | Normalized symbol or instrument key |
| `ts_ms` | `int64` | No | Exchange or message timestamp |
| `reason_code` | `string` | No | Deterministic cleaning code (e.g. `NON_POSITIVE_PRICE`, `CROSSED_BOOK`, `OUT_OF_SEQUENCE_TS`, `MAD_PRICE_JUMP`) |
| `detail` | `string` | No | Human/machine readable diagnostic |

---

## 3. Metadata & Conformance Gate
Every decoded Parquet table must embed `b"cleaning_version"` in Arrow schema metadata when persisted by D2 and pass `validate_decoded_table(name, table)` from [decoded_schema.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/market_data/contracts/decoded_schema.py).
