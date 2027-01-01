"""Canonical PyArrow decoded-table schemas and conformance helpers for Phase 1 D2.

Guarantees:
- Defines exact PyArrow schemas for ``ticks``, ``depth``, ``ohlc``, and
  ``rejects`` using ONLY fields verified in the vendored
  ``market_data/recorder/proto/MarketDataFeedV3.proto``.
- Documents and enforces timestamp semantics:
  - ``ltt_ms``: exchange last-trade time (epoch milliseconds)
  - ``current_ts_ms``: Upstox message ``currentTs`` (epoch milliseconds)
  - ``recv_ts_wall_ns``: local machine receive wall time (epoch nanoseconds)
- Provides ``validate_decoded_table`` for strict D2 schema/invariant checks.

Does not guarantee:
- Wire protobuf decoding (belongs to D2 ``market_data/decode/``).
"""

from __future__ import annotations

from typing import Final

import pyarrow as pa

CONTRACT_VERSION: Final[str] = "1.0.0"

ALLOWED_DEPTH_SIDES: Final[frozenset[str]] = frozenset({"BID", "ASK"})
ALLOWED_OHLC_INTERVALS: Final[frozenset[str]] = frozenset({"1m", "30m", "day"})

UPSTOX_OHLC_INTERVAL_MAP: Final[dict[str, str]] = {
    "I1": "1m",
    "1m": "1m",
    "I30": "30m",
    "30m": "30m",
    "1d": "day",
    "day": "day",
}

TICKS_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("instrument_key", pa.string(), nullable=False),
        pa.field("ltp", pa.float64(), nullable=False),
        pa.field("ltq", pa.int64(), nullable=False),
        pa.field("ltt_ms", pa.int64(), nullable=False),
        pa.field("cp", pa.float64(), nullable=True),
        pa.field("vtt", pa.int64(), nullable=True),
        pa.field("atp", pa.float64(), nullable=True),
        pa.field("tbq", pa.float64(), nullable=True),
        pa.field("tsq", pa.float64(), nullable=True),
        pa.field("oi", pa.float64(), nullable=True),
        pa.field("current_ts_ms", pa.int64(), nullable=False),
        pa.field("recv_ts_wall_ns", pa.int64(), nullable=False),
        pa.field("conn_id", pa.int32(), nullable=False),
        pa.field("seq", pa.int64(), nullable=False),
        pa.field("is_snapshot", pa.bool_(), nullable=False),
    ]
)

DEPTH_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("instrument_key", pa.string(), nullable=False),
        pa.field("level", pa.int8(), nullable=False),
        pa.field("side", pa.string(), nullable=False),
        pa.field("price", pa.float64(), nullable=False),
        pa.field("qty", pa.int64(), nullable=False),
        pa.field("orders", pa.int64(), nullable=True),
        pa.field("current_ts_ms", pa.int64(), nullable=False),
        pa.field("ltt_ms", pa.int64(), nullable=False),
        pa.field("recv_ts_wall_ns", pa.int64(), nullable=False),
        pa.field("is_snapshot", pa.bool_(), nullable=False),
    ]
)

OHLC_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("interval", pa.string(), nullable=False),
        pa.field("o", pa.float64(), nullable=False),
        pa.field("h", pa.float64(), nullable=False),
        pa.field("l", pa.float64(), nullable=False),
        pa.field("c", pa.float64(), nullable=False),
        pa.field("vol", pa.int64(), nullable=False),
        pa.field("ts_ms", pa.int64(), nullable=False),
    ]
)

REJECTS_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("ts_ms", pa.int64(), nullable=False),
        pa.field("reason_code", pa.string(), nullable=False),
        pa.field("detail", pa.string(), nullable=False),
    ]
)

DEPTH_WIDE_SCHEMA: Final[pa.Schema] = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("instrument_key", pa.string(), nullable=False),
        pa.field("event_ts", pa.int64(), nullable=False),
        pa.field("ltt_ms", pa.int64(), nullable=False),
        pa.field("current_ts_ms", pa.int64(), nullable=False),
        pa.field("recv_ts", pa.int64(), nullable=False),
        pa.field("recv_ts_wall_ns", pa.int64(), nullable=False),
        pa.field("conn_id", pa.int32(), nullable=False),
        pa.field("seq", pa.int64(), nullable=False),
        pa.field("is_snapshot", pa.bool_(), nullable=False),
        pa.field("depth_count", pa.int32(), nullable=False),
        *[
            field
            for lvl in range(1, 6)
            for field in (
                pa.field(f"bid_p_{lvl}", pa.float64(), nullable=False),
                pa.field(f"bid_q_{lvl}", pa.float64(), nullable=False),
                pa.field(f"bid_o_{lvl}", pa.int64(), nullable=True),
                pa.field(f"ask_p_{lvl}", pa.float64(), nullable=False),
                pa.field(f"ask_q_{lvl}", pa.float64(), nullable=False),
                pa.field(f"ask_o_{lvl}", pa.int64(), nullable=True),
            )
        ],
    ]
)

DECODED_TABLE_SCHEMAS: Final[dict[str, pa.Schema]] = {
    "ticks": TICKS_SCHEMA,
    "depth": DEPTH_SCHEMA,
    "depth_wide": DEPTH_WIDE_SCHEMA,
    "ohlc": OHLC_SCHEMA,
    "rejects": REJECTS_SCHEMA,
}


class SchemaConformanceError(ValueError):
    """Raised when a decoded table violates the Phase 1 B1 data contract."""


def validate_decoded_table(
    table_name: str,
    table: pa.Table,
    *,
    require_cleaning_version: bool = False,
) -> None:
    """Validate schema, nullability, types, and domain invariants of a decoded table."""
    if table_name not in DECODED_TABLE_SCHEMAS:
        raise SchemaConformanceError(
            f"Unknown decoded table {table_name!r}; expected {sorted(DECODED_TABLE_SCHEMAS)}"
        )
    if not isinstance(table, pa.Table):
        raise SchemaConformanceError("table must be a pyarrow.Table")

    expected = DECODED_TABLE_SCHEMAS[table_name]
    actual = table.schema

    if list(actual.names) != list(expected.names):
        raise SchemaConformanceError(
            f"{table_name} column mismatch: expected {expected.names}, got {actual.names}"
        )

    for exp_field in expected:
        act_field = actual.field(exp_field.name)
        if act_field.type != exp_field.type:
            raise SchemaConformanceError(
                f"{table_name}.{exp_field.name} type mismatch: "
                f"expected {exp_field.type}, got {act_field.type}"
            )
        if act_field.nullable != exp_field.nullable:
            raise SchemaConformanceError(
                f"{table_name}.{exp_field.name} nullability mismatch: "
                f"expected nullable={exp_field.nullable}, got {act_field.nullable}"
            )
        if not exp_field.nullable and table.column(exp_field.name).null_count > 0:
            raise SchemaConformanceError(
                f"{table_name}.{exp_field.name} contains null values despite nullable=False"
            )

    if require_cleaning_version:
        meta = actual.metadata or {}
        if b"cleaning_version" not in meta or not meta[b"cleaning_version"]:
            raise SchemaConformanceError(
                f"{table_name} schema metadata missing non-empty 'cleaning_version'"
            )

    if table.num_rows == 0:
        return

    if table_name == "depth":
        levels = table.column("level").to_pylist()
        if any(lvl < 1 or lvl > 5 for lvl in levels):
            raise SchemaConformanceError("depth.level must be in 1..5")
        sides = set(table.column("side").to_pylist())
        if not sides.issubset(ALLOWED_DEPTH_SIDES):
            raise SchemaConformanceError(
                f"depth.side invalid values: {sorted(sides - ALLOWED_DEPTH_SIDES)}"
            )
        if table.column("orders").null_count != table.num_rows:
            raise SchemaConformanceError(
                "depth.orders must always be null (Quote proto has no order count)"
            )

    elif table_name == "depth_wide":
        dcounts = table.column("depth_count").to_pylist()
        if any(dc < 0 or dc > 5 for dc in dcounts):
            raise SchemaConformanceError("depth_wide.depth_count must be in 0..5")
        for lvl in range(1, 6):
            for col in (f"bid_o_{lvl}", f"ask_o_{lvl}"):
                if table.column(col).null_count != table.num_rows:
                    raise SchemaConformanceError(
                        f"depth_wide.{col} must be null (Quote proto has no order count)"
                    )

    elif table_name == "ohlc":
        intervals = set(table.column("interval").to_pylist())
        if not intervals.issubset(ALLOWED_OHLC_INTERVALS):
            raise SchemaConformanceError(
                f"ohlc.interval invalid values: {sorted(intervals - ALLOWED_OHLC_INTERVALS)}"
            )
