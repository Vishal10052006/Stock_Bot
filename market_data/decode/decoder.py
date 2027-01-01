"""Deterministic Upstox V3 raw-frame protobuf decoder for Phase 1 D2.

Guarantees:
- Reads immutable raw frames under ``data/raw/date=YYYY-MM-DD/conn=*/part-*.parquet``
  sorted strictly by ``(conn_id, seq)`` without mutating raw files.
- Produces deterministic, idempotent zstd Parquet outputs:
  - ``data/ticks/date=YYYY-MM-DD/ticks.parquet`` (B1 ``TICKS_SCHEMA``)
  - ``data/depth/date=YYYY-MM-DD/depth.parquet`` (5-level wide ``DEPTH_WIDE_SCHEMA``)
  - ``data/ohlc/date=YYYY-MM-DD/ohlc.parquet`` (B1 ``OHLC_SCHEMA``)
  - ``data/rejects/date=YYYY-MM-DD/rejects.parquet`` (B1 ``REJECTS_SCHEMA``)
- Never fabricates absent Upstox V3 quote order counts (``bid_o_1..5``,
  ``ask_o_1..5`` remain null).
- Stamps ``cleaning_version`` into every output Parquet file's schema metadata.

Does not guarantee:
- Live socket consumption (handled by ``market_data.recorder``).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from market_data.contracts.decoded_schema import (
    DEPTH_SCHEMA,
    DEPTH_WIDE_SCHEMA,
    OHLC_SCHEMA,
    REJECTS_SCHEMA,
    TICKS_SCHEMA,
    UPSTOX_OHLC_INTERVAL_MAP,
    validate_decoded_table,
)
from market_data.decode.cleaning import CLEANING_VERSION, CleaningConfig, TickStreamCleaner
from market_data.recorder.proto import MarketDataFeedV3_pb2 as pb

_SNAPSHOT_EVENTS = frozenset({"connect", "resubscribe", "snapshot_start"})


@dataclass(frozen=True, slots=True)
class DecodeDayResult:
    session_date: str
    raw_frames: int
    ticks_rows: int
    depth_rows: int
    ohlc_rows: int
    rejects_rows: int
    cleaning_version: str
    file_hashes: dict[str, str]
    per_symbol_rejects: dict[str, dict[str, int]]
    ticks_path: str | None = None
    depth_path: str | None = None
    ohlc_path: str | None = None
    rejects_path: str | None = None
    update_rates_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_parquet(table: pa.Table, target_path: Path) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.{os.getpid()}.tmp")
    try:
        pq.write_table(table, tmp_path, compression="zstd")
        os.replace(tmp_path, target_path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def _load_symbol_key_map(date_dir: Path, override: Mapping[str, str] | None = None) -> dict[str, str]:
    mapping: dict[str, str] = {}
    map_path = date_dir / "symbol_key_map.json"
    if map_path.is_file():
        payload = json.loads(map_path.read_text(encoding="utf-8"))
        for entry in payload.get("mappings", []):
            ikey = str(entry.get("instrument_key") or "").strip()
            sym = str(entry.get("trading_symbol") or entry.get("symbol") or ikey).strip()
            if ikey:
                mapping[ikey] = sym
    if override:
        for ikey, sym in override.items():
            mapping[str(ikey).strip()] = str(sym).strip()
    return mapping


def _load_snapshot_seq_markers(date_dir: Path) -> dict[int, set[int]]:
    markers: dict[int, set[int]] = defaultdict(set)
    ev_path = date_dir / "session_events.parquet"
    if not ev_path.is_file():
        return markers
    tbl = pq.read_table(ev_path, columns=["conn_id", "event_type", "seq_at_event"])
    for row in tbl.to_pylist():
        if str(row.get("event_type", "")).lower() in _SNAPSHOT_EVENTS:
            markers[int(row["conn_id"])].add(int(row["seq_at_event"]))
    return markers


def _normalize_fallback_symbol(instrument_key: str) -> str:
    if instrument_key == "NSE_FO|58875":
        return "NIFTY_FUT"
    if "|" in instrument_key:
        right = instrument_key.split("|", 1)[1].strip()
        return right or instrument_key
    return instrument_key


def _with_cleaning_meta(schema: pa.Schema) -> pa.Schema:
    meta = dict(schema.metadata or {})
    meta[b"cleaning_version"] = CLEANING_VERSION.encode("utf-8")
    return schema.with_metadata(meta)


def depth_wide_to_long_table(wide_table: pa.Table) -> pa.Table:
    """Convert normalized ``DEPTH_WIDE_SCHEMA`` to B1 long-form ``DEPTH_SCHEMA``."""
    long_rows: list[dict[str, Any]] = []
    for row in wide_table.to_pylist():
        for lvl in range(1, 6):
            bp = float(row[f"bid_p_{lvl}"])
            bq = float(row[f"bid_q_{lvl}"])
            if bp > 0.0 and bq > 0.0:
                long_rows.append(
                    {
                        "symbol": row["symbol"],
                        "instrument_key": row["instrument_key"],
                        "level": lvl,
                        "side": "BID",
                        "price": bp,
                        "qty": int(round(bq)),
                        "orders": None,
                        "current_ts_ms": row["current_ts_ms"],
                        "ltt_ms": row["ltt_ms"],
                        "recv_ts_wall_ns": row["recv_ts_wall_ns"],
                        "is_snapshot": row["is_snapshot"],
                    }
                )
            ap = float(row[f"ask_p_{lvl}"])
            aq = float(row[f"ask_q_{lvl}"])
            if ap > 0.0 and aq > 0.0:
                long_rows.append(
                    {
                        "symbol": row["symbol"],
                        "instrument_key": row["instrument_key"],
                        "level": lvl,
                        "side": "ASK",
                        "price": ap,
                        "qty": int(round(aq)),
                        "orders": None,
                        "current_ts_ms": row["current_ts_ms"],
                        "ltt_ms": row["ltt_ms"],
                        "recv_ts_wall_ns": row["recv_ts_wall_ns"],
                        "is_snapshot": row["is_snapshot"],
                    }
                )
    schema = _with_cleaning_meta(DEPTH_SCHEMA)
    if not long_rows:
        return pa.Table.from_pylist([], schema=schema)
    return pa.Table.from_pylist(long_rows, schema=schema)


def _compute_update_rates(
    tick_rows: Sequence[Mapping[str, Any]],
    depth_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    def _dist(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        by_sym: dict[str, list[int]] = defaultdict(list)
        for r in rows:
            by_sym[str(r["symbol"])].append(int(r["recv_ts_wall_ns"]))
        stats: dict[str, dict[str, Any]] = {}
        for sym, ts_ns in sorted(by_sym.items()):
            if len(ts_ns) < 2:
                stats[sym] = {"count": len(ts_ns), "intervals": 0}
                continue
            deltas_ms = np.diff(np.sort(np.asarray(ts_ns, dtype=np.int64))) / 1_000_000.0
            stats[sym] = {
                "count": len(ts_ns),
                "intervals": int(len(deltas_ms)),
                "min_ms": round(float(np.min(deltas_ms)), 3),
                "p50_ms": round(float(np.percentile(deltas_ms, 50)), 3),
                "p95_ms": round(float(np.percentile(deltas_ms, 95)), 3),
                "max_ms": round(float(np.max(deltas_ms)), 3),
            }
        return stats

    return {
        "cleaning_version": CLEANING_VERSION,
        "ticks": _dist(tick_rows),
        "depth": _dist(depth_rows),
    }


def decode_raw_day(
    session_date: str,
    *,
    raw_root: Path | str = Path("data/raw"),
    output_root: Path | str = Path("data"),
    symbol_key_map: Mapping[str, str] | None = None,
    cleaning_config: CleaningConfig | None = None,
    write_outputs: bool = True,
    write_health_reports: bool = True,
) -> DecodeDayResult:
    """Deterministically decode one raw captured session day into Parquet partitions."""
    date_str = str(session_date).strip()
    date_dir = Path(raw_root) / f"date={date_str}"
    if not date_dir.is_dir():
        raise FileNotFoundError(f"Raw session directory not found: {date_dir}")

    part_files = sorted(date_dir.glob("conn=*/part-*.parquet"))
    if not part_files:
        raise FileNotFoundError(f"No raw parquet parts under {date_dir}")

    key_to_sym = _load_symbol_key_map(date_dir, override=symbol_key_map)
    snapshot_seqs = _load_snapshot_seq_markers(date_dir)

    raw_frames: list[dict[str, Any]] = []
    for pf in part_files:
        raw_frames.extend(
            pq.read_table(
                pf,
                columns=["conn_id", "seq", "recv_ts_wall_ns", "recv_ts_mono_ns", "frame_bytes"],
            ).to_pylist()
        )
    raw_frames.sort(key=lambda r: (int(r["conn_id"]), int(r["seq"]), int(r["recv_ts_wall_ns"])))

    cleaner = TickStreamCleaner(cleaning_config)
    tick_rows: list[dict[str, Any]] = []
    depth_rows: list[dict[str, Any]] = []
    ohlc_dedupe: dict[tuple[str, str, int], dict[str, Any]] = {}
    conn_in_snapshot: dict[int, bool] = {}

    for rf in raw_frames:
        conn_id = int(rf["conn_id"])
        seq = int(rf["seq"])
        recv_wall_ns = int(rf["recv_ts_wall_ns"])
        if seq in snapshot_seqs.get(conn_id, set()):
            conn_in_snapshot[conn_id] = True

        try:
            msg = pb.FeedResponse.FromString(bytes(rf["frame_bytes"]))
        except Exception as exc:
            cleaner._record_reject("UNKNOWN", int(recv_wall_ns // 1_000_000), "PROTO_DECODE_ERROR", str(exc))
            continue

        if msg.type == pb.market_info:
            continue
        if msg.type == pb.initial_feed:
            is_snap = True
        elif msg.type == pb.live_feed and conn_in_snapshot.get(conn_id, False):
            # Transition out of snapshot phase on first live frame post-connect
            conn_in_snapshot[conn_id] = False
            is_snap = False
        else:
            is_snap = bool(conn_in_snapshot.get(conn_id, False))

        current_ts_ms = int(msg.currentTs) if int(msg.currentTs) > 0 else int(recv_wall_ns // 1_000_000)

        for ikey in sorted(msg.feeds.keys()):
            feed = msg.feeds[ikey]
            sym = key_to_sym.get(ikey) or _normalize_fallback_symbol(ikey)
            which = feed.WhichOneof("FeedUnion")

            ltpc_msg = None
            vtt_val: int | None = None
            atp_val: float | None = None
            tbq_val: float | None = None
            tsq_val: float | None = None
            oi_val: float | None = None
            quotes_raw: list[Any] = []
            ohlc_msgs: list[Any] = []

            if which == "ltpc":
                ltpc_msg = feed.ltpc
            elif which == "firstLevelWithGreeks":
                flg = feed.firstLevelWithGreeks
                if flg.HasField("ltpc"):
                    ltpc_msg = flg.ltpc
                if flg.HasField("firstDepth"):
                    quotes_raw = [flg.firstDepth]
                vtt_val = int(flg.vtt)
                oi_val = float(flg.oi)
            elif which == "fullFeed":
                ff_which = feed.fullFeed.WhichOneof("FullFeedUnion")
                if ff_which == "marketFF":
                    mff = feed.fullFeed.marketFF
                    if mff.HasField("ltpc"):
                        ltpc_msg = mff.ltpc
                    if mff.HasField("marketLevel"):
                        quotes_raw = list(mff.marketLevel.bidAskQuote)
                    if mff.HasField("marketOHLC"):
                        ohlc_msgs = list(mff.marketOHLC.ohlc)
                    atp_val = float(mff.atp)
                    vtt_val = int(mff.vtt)
                    tbq_val = float(mff.tbq)
                    tsq_val = float(mff.tsq)
                    oi_val = float(mff.oi) if float(mff.oi) != 0.0 else None
                elif ff_which == "indexFF":
                    iff = feed.fullFeed.indexFF
                    if iff.HasField("ltpc"):
                        ltpc_msg = iff.ltpc
                    if iff.HasField("marketOHLC"):
                        ohlc_msgs = list(iff.marketOHLC.ohlc)

            ltt_ms = int(ltpc_msg.ltt) if (ltpc_msg is not None and int(ltpc_msg.ltt) > 0) else current_ts_ms
            eff_ts_ms = ltt_ms if ltt_ms > 0 else current_ts_ms

            tick_valid = True
            if ltpc_msg is not None:
                ltp = float(ltpc_msg.ltp)
                tick_valid = cleaner.check_tick(symbol=sym, ts_ms=eff_ts_ms, ltp=ltp)
                if tick_valid:
                    tick_rows.append(
                        {
                            "symbol": sym,
                            "instrument_key": ikey,
                            "ltp": ltp,
                            "ltq": int(ltpc_msg.ltq),
                            "ltt_ms": ltt_ms,
                            "cp": float(ltpc_msg.cp) if float(ltpc_msg.cp) > 0 else None,
                            "vtt": vtt_val,
                            "atp": atp_val,
                            "tbq": tbq_val,
                            "tsq": tsq_val,
                            "oi": oi_val,
                            "current_ts_ms": current_ts_ms,
                            "recv_ts_wall_ns": recv_wall_ns,
                            "conn_id": conn_id,
                            "seq": seq,
                            "is_snapshot": is_snap,
                        }
                    )

            if tick_valid and quotes_raw:
                bids: list[tuple[float, float]] = []
                asks: list[tuple[float, float]] = []
                for q in quotes_raw[:5]:
                    bp, bq = float(q.bidP), float(q.bidQ)
                    ap, aq = float(q.askP), float(q.askQ)
                    if bp > 0.0 or bq > 0.0:
                        bids.append((bp, bq))
                    if ap > 0.0 or aq > 0.0:
                        asks.append((ap, aq))

                if cleaner.check_book(symbol=sym, ts_ms=eff_ts_ms, bids=bids, asks=asks):
                    d_row: dict[str, Any] = {
                        "symbol": sym,
                        "instrument_key": ikey,
                        "event_ts": eff_ts_ms,
                        "ltt_ms": ltt_ms,
                        "current_ts_ms": current_ts_ms,
                        "recv_ts": recv_wall_ns,
                        "recv_ts_wall_ns": recv_wall_ns,
                        "conn_id": conn_id,
                        "seq": seq,
                        "is_snapshot": is_snap,
                        "depth_count": min(5, max(len(bids), len(asks))),
                    }
                    for idx in range(5):
                        lvl = idx + 1
                        bp, bq = bids[idx] if idx < len(bids) else (0.0, 0.0)
                        ap, aq = asks[idx] if idx < len(asks) else (0.0, 0.0)
                        d_row[f"bid_p_{lvl}"] = bp
                        d_row[f"bid_q_{lvl}"] = bq
                        d_row[f"bid_o_{lvl}"] = None
                        d_row[f"ask_p_{lvl}"] = ap
                        d_row[f"ask_q_{lvl}"] = aq
                        d_row[f"ask_o_{lvl}"] = None
                    depth_rows.append(d_row)

            for bar in ohlc_msgs:
                interval = UPSTOX_OHLC_INTERVAL_MAP.get(str(bar.interval).strip())
                if interval is None:
                    continue
                ts_ms = int(bar.ts)
                if float(bar.close) <= 0.0 or ts_ms <= 0:
                    continue
                ohlc_dedupe[(sym, interval, ts_ms)] = {
                    "symbol": sym,
                    "interval": interval,
                    "o": float(bar.open),
                    "h": float(bar.high),
                    "l": float(bar.low),
                    "c": float(bar.close),
                    "vol": int(bar.vol),
                    "ts_ms": ts_ms,
                }

    tick_rows.sort(key=lambda r: (r["symbol"], r["ltt_ms"], r["current_ts_ms"], r["recv_ts_wall_ns"], r["conn_id"], r["seq"]))
    depth_rows.sort(key=lambda r: (r["symbol"], r["event_ts"], r["current_ts_ms"], r["recv_ts_wall_ns"], r["conn_id"], r["seq"]))
    ohlc_rows = [ohlc_dedupe[k] for k in sorted(ohlc_dedupe.keys())]
    reject_rows = sorted(
        (
            {
                "symbol": r.symbol,
                "ts_ms": r.ts_ms,
                "reason_code": r.reason_code,
                "detail": r.detail,
            }
            for r in cleaner.rejects
        ),
        key=lambda r: (r["symbol"], r["ts_ms"], r["reason_code"], r["detail"]),
    )

    ticks_tbl = pa.Table.from_pylist(tick_rows, schema=_with_cleaning_meta(TICKS_SCHEMA))
    depth_tbl = pa.Table.from_pylist(depth_rows, schema=_with_cleaning_meta(DEPTH_WIDE_SCHEMA))
    ohlc_tbl = pa.Table.from_pylist(ohlc_rows, schema=_with_cleaning_meta(OHLC_SCHEMA))
    rejects_tbl = pa.Table.from_pylist(reject_rows, schema=_with_cleaning_meta(REJECTS_SCHEMA))

    validate_decoded_table("ticks", ticks_tbl, require_cleaning_version=True)
    validate_decoded_table("depth_wide", depth_tbl, require_cleaning_version=True)
    validate_decoded_table("ohlc", ohlc_tbl, require_cleaning_version=True)
    validate_decoded_table("rejects", rejects_tbl, require_cleaning_version=True)

    hashes: dict[str, str] = {}
    ticks_p: Path | None = None
    depth_p: Path | None = None
    ohlc_p: Path | None = None
    rejects_p: Path | None = None
    rates_p: Path | None = None

    if write_outputs:
        out_root = Path(output_root)
        ticks_p = out_root / "ticks" / f"date={date_str}" / "ticks.parquet"
        depth_p = out_root / "depth" / f"date={date_str}" / "depth.parquet"
        ohlc_p = out_root / "ohlc" / f"date={date_str}" / "ohlc.parquet"
        rejects_p = out_root / "rejects" / f"date={date_str}" / "rejects.parquet"

        for name, tbl, path in (
            ("ticks", ticks_tbl, ticks_p),
            ("depth", depth_tbl, depth_p),
            ("ohlc", ohlc_tbl, ohlc_p),
            ("rejects", rejects_tbl, rejects_p),
        ):
            _atomic_write_parquet(tbl, path)
            hashes[name] = _sha256_file(path)

        if write_health_reports:
            rates = _compute_update_rates(tick_rows, depth_rows)
            rates_p = out_root / "health" / f"date={date_str}" / "update_rates.json"
            rates_p.parent.mkdir(parents=True, exist_ok=True)
            tmp_r = rates_p.with_name(f".{rates_p.name}.{os.getpid()}.tmp")
            tmp_r.write_text(json.dumps(rates, indent=2, sort_keys=True), encoding="utf-8")
            os.replace(tmp_r, rates_p)

    return DecodeDayResult(
        session_date=date_str,
        raw_frames=len(raw_frames),
        ticks_rows=len(tick_rows),
        depth_rows=len(depth_rows),
        ohlc_rows=len(ohlc_rows),
        rejects_rows=len(reject_rows),
        cleaning_version=CLEANING_VERSION,
        file_hashes=hashes,
        per_symbol_rejects={s: dict(v) for s, v in sorted(cleaner.counts_by_symbol.items())},
        ticks_path=str(ticks_p) if ticks_p else None,
        depth_path=str(depth_p) if depth_p else None,
        ohlc_path=str(ohlc_p) if ohlc_p else None,
        rejects_path=str(rejects_p) if rejects_p else None,
        update_rates_path=str(rates_p) if rates_p else None,
    )
