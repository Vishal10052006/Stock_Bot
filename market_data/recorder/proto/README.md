# Vendored Upstox Market Data V3 Protobuf Schema

- **Source SDK:** `upstox-python-sdk==2.23.0` (`.venv/lib/python3.14/site-packages/upstox_client/feeder/proto/MarketDataFeedV3_pb2.py`)
- **Schema Source:** `market/data/ingestion/providers/upstox/MarketDataFeedV3.proto` (verified byte-identical descriptor to `upstox-python-sdk==2.23.0`)
- **Proto SHA-256:** `acd40cbd93e82384a4cbeee9217c4fac61f1ca2a75d87078bc18c54cd6ce3645`
- **Generated `_pb2.py` SHA-256:** `1d84eca5fa2349569547f277f331b81abe309f1737e9e1113d26dbfb4acc6234`
- **Runtime `protobuf` version:** `7.36.0`

## Regeneration Command

```bash
protoc \
  --proto_path=market_data/recorder/proto \
  --python_out=market_data/recorder/proto \
  market_data/recorder/proto/MarketDataFeedV3.proto
```

Do not edit `MarketDataFeedV3_pb2.py` manually.
