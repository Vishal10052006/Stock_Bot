# Historical Dataset Readiness Gate

## Goal

Independently re-check a locally ingested Upstox 5-minute OHLCV dataset before it is consumed by feature engineering or historical backtesting. This command is read-only with respect to source partitions: it never downloads, repairs, fills, or rewrites market data.

## Command

Run from the repository root after the historical ingestion has completed:

```bash
.venv/bin/python scripts/data/certify_historical_dataset.py \
  --dataset-dir /tmp/stock_bot_historical_5m_full \
  --expected-symbols 62 \
  --expected-partitions 806 \
  --oos-start 2026-09-16 \
  --oos-end 2026-10-14 \
  --report /tmp/stock_bot_historical_5m_full_readiness.json
```

The command exits with status 0 only when every listed partition is readable, matches its manifest SHA-256 digest, and passes the structural candle checks. Any failed check produces a non-zero exit code and an error list in the JSON report.

## Checks

- Manifest structure, symbol list, partition count and summary row count.
- Exact file paths constrained to the dataset root (path traversal is rejected).
- SHA-256 of every Parquet file.
- Required timestamp/symbol/OHLCV columns and manifest row counts.
- Timestamp parseability, ordering, uniqueness, timeframe alignment and requested-date bounds.
- Finite numeric OHLCV values, positive prices, valid high/low relationships and non-negative volume.
- Exclusion of TATAMOTORS, TMPV and TMCV while corporate-action continuity remains unresolved.
- Explicit recording of the research-ready / out-of-sample quarantine boundary.

## Research boundary and limitations

The default quarantine is 2026-09-16 through 2026-10-14 inclusive. The intended historical research boundary ends on 2026-09-15. Downstream training, tuning, calibration and backtesting code must independently enforce this boundary; this certification CLI records it but does not itself control downstream consumers or create a physically separated dataset.

A structural pass is not evidence of zero look-ahead bias, zero survivorship bias, or a profitable trading edge. It does not replace causal feature audits, chronological walk-forward evaluation, costs/slippage analysis, or strategy/risk review.

The data directory is local and temporary under `/tmp`; do not commit raw Parquet partitions, access tokens, or private credentials to Git.
