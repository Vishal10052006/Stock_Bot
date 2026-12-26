"""Stable extraction boundary for generated Upstox protobuf messages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class DecodedLTP:
    """Provider-normalized LTPC values needed to construct a MarketEvent."""

    instrument_key: str
    price: float
    quantity: float
    timestamp_ms: int
    sequence_number: int | None = None


def extract_ltpc(feed_response: Any) -> list[DecodedLTP]:
    """Extract LTPC records from a generated ``FeedResponse`` message.

    The adapter tolerates protobuf map containers and normal Python mappings,
    which keeps unit tests independent of the protobuf runtime implementation.
    """
    feeds = getattr(feed_response, "feeds", None)
    if not feeds:
        return []

    records: list[DecodedLTP] = []
    for instrument_key, feed in feeds.items():
        ltpc = getattr(feed, "ltpc", None)
        if ltpc is None:
            continue

        try:
            price = float(getattr(ltpc, "ltp"))
            quantity = float(getattr(ltpc, "ltq", 0))
            timestamp_ms = int(getattr(ltpc, "ltt"))
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError(
                f"invalid LTPC values for instrument {instrument_key}"
            ) from exc

        sequence = getattr(ltpc, "sequence_number", None)
        records.append(
            DecodedLTP(
                instrument_key=str(instrument_key),
                price=price,
                quantity=quantity,
                timestamp_ms=timestamp_ms,
                sequence_number=(int(sequence) if sequence is not None else None),
            )
        )

    return records


@dataclass(frozen=True, slots=True)
class DecodedPreOpen:
    """Upstox V3 pre-open auction fields (09:00–09:08 IST)."""

    instrument_key: str
    iep: float
    ieq: float
    iiq_total: float
    pre_open_session_status: str
    prev_close: float | None = None
    timestamp_ms: int = 0


def _get_field(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            val = getattr(obj, name)
            if val is not None:
                return val
    return default


def extract_pre_open_auction(feed_response: Any) -> list[DecodedPreOpen]:
    """Extract Upstox V3 pre-open auction fields (iep, ieq, iiqTotal, preOpenSessionStatus)."""
    feeds = _get_field(feed_response, "feeds")
    if not feeds:
        return []

    records: list[DecodedPreOpen] = []
    for instrument_key, feed in feeds.items():
        ff_wrap = _get_field(feed, "fullFeed", "ff", "full_feed")
        mff = _get_field(ff_wrap, "marketFF", "market_ff", "indexFF", "index_ff") or feed
        ltpc = _get_field(mff, "ltpc") or _get_field(feed, "ltpc")
        market_info = _get_field(mff, "marketInfo", "market_info") or _get_field(feed, "marketInfo", "market_info")

        iep_raw = _get_field(ltpc, "iep") or _get_field(mff, "iep")
        ieq_raw = _get_field(ltpc, "ieq") or _get_field(mff, "ieq")
        iiq_raw = _get_field(ltpc, "iiqTotal", "iiq_total") or _get_field(mff, "iiqTotal", "iiq_total")
        status_raw = _get_field(market_info, "preOpenSessionStatus", "pre_open_session_status")

        if iep_raw is None and ieq_raw is None and iiq_raw is None and status_raw is None:
            continue

        try:
            iep = float(iep_raw) if iep_raw is not None else 0.0
            ieq = float(ieq_raw) if ieq_raw is not None else 0.0
            iiq_total = float(iiq_raw) if iiq_raw is not None else 0.0
            prev_close_raw = _get_field(ltpc, "cp", "prev_close")
            prev_close = float(prev_close_raw) if prev_close_raw is not None else None
            ts_ms = int(_get_field(ltpc, "ltt", default=0) or 0)
        except (TypeError, ValueError):
            continue

        records.append(
            DecodedPreOpen(
                instrument_key=str(instrument_key),
                iep=iep,
                ieq=ieq,
                iiq_total=iiq_total,
                pre_open_session_status=str(status_raw or ""),
                prev_close=prev_close,
                timestamp_ms=ts_ms,
            )
        )

    return records
