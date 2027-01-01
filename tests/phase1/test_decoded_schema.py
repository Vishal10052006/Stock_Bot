"""Schema-conformance tests for Phase 1 B1 decoded-data contracts."""

from __future__ import annotations

import pyarrow as pa
import pytest

from market_data.contracts.decoded_schema import (
    DEPTH_SCHEMA,
    OHLC_SCHEMA,
    REJECTS_SCHEMA,
    TICKS_SCHEMA,
    SchemaConformanceError,
    validate_decoded_table,
)


def test_ticks_schema_conformance_passes_with_nullable_oi_and_stats() -> None:
    tbl = pa.Table.from_pylist(
        [
            {
                "symbol": "RELIANCE",
                "instrument_key": "NSE_EQ|INE002A01018",
                "ltp": 2500.0,
                "ltq": 25,
                "ltt_ms": 1766375100000,
                "cp": 2490.0,
                "vtt": 150000,
                "atp": 2498.5,
                "tbq": 5000.0,
                "tsq": 4800.0,
                "oi": None,
                "current_ts_ms": 1766375100050,
                "recv_ts_wall_ns": 1766375100060000000,
                "conn_id": 0,
                "seq": 1,
                "is_snapshot": False,
            }
        ],
        schema=TICKS_SCHEMA.with_metadata({b"cleaning_version": b"1.0.0"}),
    )
    validate_decoded_table("ticks", tbl, require_cleaning_version=True)


def test_depth_schema_enforces_levels_sides_and_null_orders() -> None:
    valid = pa.Table.from_pylist(
        [
            {
                "symbol": "RELIANCE",
                "instrument_key": "NSE_EQ|INE002A01018",
                "level": 1,
                "side": "BID",
                "price": 2499.5,
                "qty": 100,
                "orders": None,
                "current_ts_ms": 1766375100050,
                "ltt_ms": 1766375100000,
                "recv_ts_wall_ns": 1766375100060000000,
                "is_snapshot": False,
            }
        ],
        schema=DEPTH_SCHEMA,
    )
    validate_decoded_table("depth", valid)

    bad_orders = pa.Table.from_pylist(
        [
            {
                "symbol": "RELIANCE",
                "instrument_key": "NSE_EQ|INE002A01018",
                "level": 1,
                "side": "BID",
                "price": 2499.5,
                "qty": 100,
                "orders": 3,
                "current_ts_ms": 1766375100050,
                "ltt_ms": 1766375100000,
                "recv_ts_wall_ns": 1766375100060000000,
                "is_snapshot": False,
            }
        ],
        schema=DEPTH_SCHEMA,
    )
    with pytest.raises(SchemaConformanceError, match="orders must always be null"):
        validate_decoded_table("depth", bad_orders)

    bad_level = pa.Table.from_pylist(
        [
            {
                "symbol": "RELIANCE",
                "instrument_key": "NSE_EQ|INE002A01018",
                "level": 6,
                "side": "ASK",
                "price": 2500.5,
                "qty": 100,
                "orders": None,
                "current_ts_ms": 1766375100050,
                "ltt_ms": 1766375100000,
                "recv_ts_wall_ns": 1766375100060000000,
                "is_snapshot": False,
            }
        ],
        schema=DEPTH_SCHEMA,
    )
    with pytest.raises(SchemaConformanceError, match="level"):
        validate_decoded_table("depth", bad_level)


def test_ohlc_and_rejects_schema_conformance() -> None:
    ohlc = pa.Table.from_pylist(
        [
            {
                "symbol": "RELIANCE",
                "interval": "1m",
                "o": 2498.0,
                "h": 2502.0,
                "l": 2497.0,
                "c": 2500.0,
                "vol": 1200,
                "ts_ms": 1766375100000,
            }
        ],
        schema=OHLC_SCHEMA,
    )
    validate_decoded_table("ohlc", ohlc)

    bad_ohlc = pa.Table.from_pylist(
        [
            {
                "symbol": "RELIANCE",
                "interval": "5m",
                "o": 2498.0,
                "h": 2502.0,
                "l": 2497.0,
                "c": 2500.0,
                "vol": 1200,
                "ts_ms": 1766375100000,
            }
        ],
        schema=OHLC_SCHEMA,
    )
    with pytest.raises(SchemaConformanceError, match="ohlc.interval"):
        validate_decoded_table("ohlc", bad_ohlc)

    rej = pa.Table.from_pylist(
        [
            {
                "symbol": "RELIANCE",
                "ts_ms": 1766375100000,
                "reason_code": "CROSSED_BOOK",
                "detail": "bid 2501.0 >= ask 2500.5",
            }
        ],
        schema=REJECTS_SCHEMA,
    )
    validate_decoded_table("rejects", rej)
