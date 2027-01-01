"""Primitive 4 (Tools): Unified Stock_Bot Read & Confirmation-Gated Control Tool Registry."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import threading
import time
from typing import Any, Callable, Mapping
import urllib.request
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from backtesting.costs import CostConfig
from engine.paper_certification import get_paper_certification_status
from maahi.ceo_brief import build_ceo_brief
from maahi.hud.reports import ReportsAggregator
from maahi.openjarvis.spec import MaahiSpec
from paper.arena import PaperArena
from prediction_engine.config import ScalpingConfig
from prediction_engine.features import is_blocked_ist_window
from prediction_engine.models import ScalpingPredictor
from research.hypothesis.store import HypothesisStore
from research.hypothesis.variant_queue import BoundedVariantQueue

IST = ZoneInfo("Asia/Kolkata")
SYSTEMD_UNITS: tuple[tuple[str, str, str], ...] = (
    ("stock-bot-observation.service", "Observation Feed (L2 LOB)", "service"),
    ("stock-bot-monitor-ui.service", "Quant Monitor (:8767)", "service"),
    ("stock-bot-phase2-backtest.timer", "Phase 2 Backtest (16:05)", "timer"),
    ("stock-bot-alpha-rd.timer", "Alpha R&D Agent (16:30)", "timer"),
)


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or isinstance(val, bool):
        return default
    try:
        f = float(val)
        return f if np.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _tcp_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _http_get_json(url: str, timeout: float = 0.8) -> dict[str, Any] | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            obj = json.loads(resp.read().decode("utf-8"))
            return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _read_meminfo() -> dict[str, Any]:
    mem_path = Path("/proc/meminfo")
    if not mem_path.exists():
        return {"available": False}
    raw: dict[str, int] = {}
    try:
        for line in mem_path.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                raw[parts[0].rstrip(":")] = int(parts[1])  # kB
    except OSError:
        return {"available": False}
    total_kb = raw.get("MemTotal", 0)
    avail_kb = raw.get("MemAvailable", raw.get("MemFree", 0))
    used_kb = max(0, total_kb - avail_kb)
    swap_total_kb = raw.get("SwapTotal", 0)
    swap_free_kb = raw.get("SwapFree", 0)
    swap_used_kb = max(0, swap_total_kb - swap_free_kb)
    return {
        "available": True,
        "ram_total_mb": round(total_kb / 1024.0, 1),
        "ram_used_mb": round(used_kb / 1024.0, 1),
        "ram_available_mb": round(avail_kb / 1024.0, 1),
        "ram_used_pct": round((used_kb / total_kb) * 100.0, 1) if total_kb > 0 else 0.0,
        "swap_total_mb": round(swap_total_kb / 1024.0, 1),
        "swap_used_mb": round(swap_used_kb / 1024.0, 1),
        "swap_used_pct": round((swap_used_kb / swap_total_kb) * 100.0, 1) if swap_total_kb > 0 else 0.0,
    }


def _query_systemd_unit(unit: str) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "show", unit, "--property=LoadState,ActiveState,SubState,Description"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode != 0:
            return {"unit": unit, "active_state": "unknown", "sub_state": "unavailable", "load_state": "unknown"}
        kv: dict[str, str] = {}
        for line in proc.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                kv[k.strip()] = v.strip()
        return {
            "unit": unit,
            "load_state": kv.get("LoadState", "unknown"),
            "active_state": kv.get("ActiveState", "unknown"),
            "sub_state": kv.get("SubState", "unknown"),
        }
    except Exception:
        return {"unit": unit, "active_state": "unknown", "sub_state": "unavailable", "load_state": "unknown"}


ADVISORY_V2_WARNING = (
    "ADVISORY_ONLY: No strategy has passed edge_gate_rules_v2 yet — do not trade real capital."
)
MAX_TICK_AGE_SEC = 15.0
MAX_SPREAD_BPS = 25.0
PARQUET_FALLBACK_BUDGET_SEC = 2.0
EXPECTED_TARGET_BPS = 45.0
EXPECTED_SL_BPS = 30.0
DEFAULT_META_PROB_THRESHOLD = 0.62
_CERTIFIED_DECISIONS = frozenset({"PASS", "APPROVED", "CERTIFIED", "CANDIDATE_PASS"})

_NAVIA_RT_COST_BPS_CACHE: float | None = None
_SCALP_PRED_CACHE_LOCK = threading.Lock()
_SCALP_PRED_LOADED = False
_SCALP_PRED_CACHE: ScalpingPredictor | None = None


def _get_navia_statutory_rt_cost_bps() -> float:
    """Verified 2026 Navia intraday equity statutory round-trip cost in bps (excludes spread)."""
    global _NAVIA_RT_COST_BPS_CACHE
    if _NAVIA_RT_COST_BPS_CACHE is not None:
        return _NAVIA_RT_COST_BPS_CACHE
    try:
        c = CostConfig.for_profile("navia_intraday_equity")
        _NAVIA_RT_COST_BPS_CACHE = float(
            (
                c.stt_rate_sell
                + c.stamp_duty_rate_buy
                + 2.0 * (c.exchange_txn_rate + c.sebi_rate + c.ipft_rate + c.brokerage_rate) * (1.0 + c.gst_rate)
            )
            * 10_000.0
        )
    except Exception:
        _NAVIA_RT_COST_BPS_CACHE = float(ScalpingConfig().statutory_cost_pct * 10_000.0)
    return _NAVIA_RT_COST_BPS_CACHE


def _load_default_scalping_predictor_cached() -> ScalpingPredictor | None:
    """Lazily load ScalpingPredictor.load_default() once per process (zero per-tick disk I/O)."""
    global _SCALP_PRED_LOADED, _SCALP_PRED_CACHE
    if _SCALP_PRED_LOADED:
        return _SCALP_PRED_CACHE
    with _SCALP_PRED_CACHE_LOCK:
        if _SCALP_PRED_LOADED:
            return _SCALP_PRED_CACHE
        try:
            pred = ScalpingPredictor.load_default(ScalpingConfig())
            if pred is not None and not hasattr(pred.config, "meta_prob_threshold"):
                # Guard against pickled slots dataclass drift from older model artifacts.
                pred.config = ScalpingConfig()
            _SCALP_PRED_CACHE = pred
        except Exception:
            _SCALP_PRED_CACHE = None
        _SCALP_PRED_LOADED = True
        return _SCALP_PRED_CACHE


def _build_scalping_feature_vector(
    *,
    ltp: float,
    vwap: float | None = None,
    poc: float | None = None,
    vah: float | None = None,
    val: float | None = None,
    day_high: float | None = None,
    day_low: float | None = None,
    ofi_l1_l5: float | None = None,
    ofi_l1: float | None = None,
    bid_ask_imbalance_ratio: float | None = None,
    top5_bid_qty: float | None = None,
    top5_ask_qty: float | None = None,
    spread_bps: float | None = None,
    session_cvd: float | None = None,
    cvd_slope: float | None = None,
    atr_pct: float | None = None,
    ret_1_tick: float = 0.0,
    ret_5_tick: float = 0.0,
    ret_20_tick: float = 0.0,
    bids: list[dict[str, Any]] | None = None,
    asks: list[dict[str, Any]] | None = None,
) -> dict[str, float]:
    """Map live microstructure state into ScalpingPredictor's exact fractional feature dict."""
    px = max(float(ltp or 0.0), 1e-8)
    vw = float(vwap) if (vwap is not None and float(vwap) > 0) else px
    poc_v = float(poc) if (poc is not None and float(poc) > 0) else px
    vah_v = float(vah) if (vah is not None and float(vah) > 0) else px
    val_v = float(val) if (val is not None and float(val) > 0) else px
    dh = float(day_high) if (day_high is not None and float(day_high) > 0) else px
    dl = float(day_low) if (day_low is not None and float(day_low) > 0) else px
    ofi_sum = float(ofi_l1_l5 or 0.0)
    ofi_1 = float(ofi_l1) if ofi_l1 is not None else ofi_sum * 0.45
    if top5_bid_qty is not None and top5_ask_qty is not None and (top5_bid_qty + top5_ask_qty) > 0:
        bai = float((top5_bid_qty - top5_ask_qty) / (top5_bid_qty + top5_ask_qty))
    elif bid_ask_imbalance_ratio is not None and bid_ask_imbalance_ratio >= 0:
        r = float(bid_ask_imbalance_ratio)
        bai = float((r - 1.0) / (r + 1.0)) if (r + 1.0) > 0 else 0.0
    else:
        bai = 0.0
    spread_frac = max(0.0, float(spread_bps or 0.0)) / 10_000.0
    atr_frac = max(0.0, float(atr_pct)) if atr_pct is not None else 0.0020
    cvd_v = float(session_cvd or 0.0)
    b1_p = float(_safe_float((bids or [{}])[0].get("price"), px) or px) if bids else px
    b1_q = float(_safe_float((bids or [{}])[0].get("qty"), 0.0) or 0.0) if bids else 0.0
    b1_o = max(int(_safe_float((bids or [{}])[0].get("orders"), 1) or 1), 1) if bids else 1
    a1_p = float(_safe_float((asks or [{}])[0].get("price"), px) or px) if asks else px
    a1_q = float(_safe_float((asks or [{}])[0].get("qty"), 0.0) or 0.0) if asks else 0.0
    a1_o = max(int(_safe_float((asks or [{}])[0].get("orders"), 1) or 1), 1) if asks else 1
    mid = 0.5 * (b1_p + a1_p) if (b1_p > 0 and a1_p > 0) else px
    imb_l1 = (b1_q / (b1_q + a1_q)) if (b1_q + a1_q) > 0 else 0.5
    microprice = (imb_l1 * a1_p + (1.0 - imb_l1) * b1_p) if (b1_p > 0 and a1_p > 0) else mid
    return {
        "ofi_l1": ofi_1,
        "ofi_l2": 0.0,
        "ofi_l3": 0.0,
        "ofi_l4": 0.0,
        "ofi_l5": 0.0,
        "ofi_l1_l5_sum": ofi_sum,
        "ofi_l1_l5_weighted": ofi_sum * 0.65,
        "ofi_rolling_20": ofi_sum,
        "inferred_delta": ofi_sum * 0.25,
        "session_cvd": cvd_v,
        "cvd_slope": float(cvd_slope) if cvd_slope is not None else (cvd_v / 20.0),
        "bid_ask_imbalance": bai,
        "spread_pct": spread_frac,
        "vwap_dist_pct": (px - vw) / vw,
        "poc_dist_pct": (px - poc_v) / px,
        "vah_dist_pct": (px - vah_v) / px,
        "val_dist_pct": (px - val_v) / px,
        "day_high_dist_pct": (dh - px) / px,
        "day_low_dist_pct": (px - dl) / px,
        "atr_pct": atr_frac,
        "ret_1_tick": float(ret_1_tick),
        "ret_5_tick": float(ret_5_tick),
        "ret_20_tick": float(ret_20_tick),
        "avg_bid_order_size_l1": b1_q / b1_o,
        "avg_ask_order_size_l1": a1_q / a1_o,
        "order_size_asymmetry_l1": float(np.log(((b1_q / b1_o) + 1e-8) / ((a1_q / a1_o) + 1e-8))),
        "order_count_imbalance_l5": 0.0,
        "cancel_to_trade_proxy": 0.0,
        "imbalance_l1": imb_l1,
        "microprice": microprice,
        "microprice_vs_mid_bps": ((microprice - mid) / max(mid, 1e-8)) * 10_000.0,
        "microprice_ret_5_tick": float(ret_5_tick),
        "microprice_ret_20_tick": float(ret_20_tick),
        "norm_ofi_5s": 0.0,
        "norm_ofi_15s": 0.0,
        "norm_ofi_60s": 0.0,
        "integrated_ofi_pc1": 0.0,
        "leader_ofi_5s": 0.0,
        "leader_ofi_15s": 0.0,
        "leader_ofi_60s": 0.0,
        "vpin_toxicity": 0.0,
        "kyle_lambda_bps": 0.0,
    }


def _score_scalping_candidate(
    predictor: Any | None,
    *,
    symbol: str,
    timestamp_ms: int,
    ltp: float,
    bid1: float,
    ask1: float,
    spread_bps: float | None,
    atr_pct: float | None,
    vwap: float | None,
    features: Mapping[str, float],
    regime_blocked: bool = False,
    block_reason: str | None = None,
) -> tuple[str | None, float | None, float | None, float]:
    """Run live ScalpingPredictor scoring. Returns (signal, meta_prob, net_exp_bps, rt_cost_bps)."""
    rt_cost_bps = _get_navia_statutory_rt_cost_bps() + max(0.0, float(spread_bps or 0.0))
    if predictor is None:
        return None, None, None, round(rt_cost_bps, 2)

    try:
        # Prefer direct stage1+stage2 inference to avoid legacy pickled ScalpingConfig slot drift.
        if (
            hasattr(predictor, "normalizer")
            and hasattr(predictor, "stage1")
            and hasattr(predictor, "stage2")
        ):
            sel_feats = tuple(getattr(predictor, "selected_features", ()) or features.keys())
            vec = np.array([[float(features.get(name, 0.0)) for name in sel_feats]], dtype=np.float64)
            x_norm = predictor.normalizer.transform(vec)
            s1_probs = predictor.stage1.predict_proba_aligned(x_norm)
            p_short, _, p_buy = float(s1_probs[0, 0]), float(s1_probs[0, 1]), float(s1_probs[0, 2])
            if p_buy >= p_short and p_buy > 0.35:
                cand_side = "BUY"
            elif p_short > p_buy and p_short > 0.35:
                cand_side = "SHORT"
            else:
                cand_side = "NO_TRADE"
            x_meta = ScalpingPredictor.build_meta_features(x_norm, s1_probs)
            meta_prob = float(np.clip(float(predictor.stage2.predict_proba(x_meta)[0]), 0.0, 1.0))
            meta_thresh = float(getattr(getattr(predictor, "config", None), "meta_prob_threshold", DEFAULT_META_PROB_THRESHOLD) or DEFAULT_META_PROB_THRESHOLD)
            dir_sig = cand_side if (cand_side in {"BUY", "SHORT"} and meta_prob >= meta_thresh) else "NO_TRADE"
        else:
            sig_obj = predictor.predict_from_features(
                symbol=symbol,
                timestamp_ms=timestamp_ms,
                ltp=ltp,
                bid1=bid1,
                ask1=ask1,
                atr_pct=float(atr_pct or 0.0020),
                regime_blocked=regime_blocked,
                block_reason=block_reason,
                features=features,
                vwap=float(vwap or ltp),
            )
            dir_sig = str(getattr(sig_obj, "side", "NO_TRADE") or "NO_TRADE").strip().upper()
            meta_prob = float(np.clip(float(getattr(sig_obj, "meta_prob", 0.0) or 0.0), 0.0, 1.0))

        net_exp_bps = (
            meta_prob * EXPECTED_TARGET_BPS
            - (1.0 - meta_prob) * EXPECTED_SL_BPS
            - rt_cost_bps
        )
        return (
            dir_sig if dir_sig in {"BUY", "SHORT"} else None,
            round(meta_prob, 4),
            round(net_exp_bps, 2),
            round(rt_cost_bps, 2),
        )
    except Exception:
        return None, None, None, round(rt_cost_bps, 2)


def _compute_trade_levels(
    ltp: float,
    side: str,
    *,
    atr_pct: float | None = None,
) -> dict[str, float]:
    """Suggested scalping levels: ±30 bps (or 1.0 ATR if larger) SL, ±45 bps (1.5R) Target."""
    atr_bps = (float(atr_pct) * 10_000.0) if (atr_pct is not None and float(atr_pct) > 0) else 0.0
    sl_bps = min(80.0, max(EXPECTED_SL_BPS, atr_bps))
    tp_bps = round(sl_bps * 1.5, 2)
    entry = round(float(ltp), 2)
    if str(side).upper() == "SHORT":
        hard_sl = round(entry * (1.0 + sl_bps / 10_000.0), 2)
        target_price = round(entry * (1.0 - tp_bps / 10_000.0), 2)
    else:
        hard_sl = round(entry * (1.0 - sl_bps / 10_000.0), 2)
        target_price = round(entry * (1.0 + tp_bps / 10_000.0), 2)
    return {
        "entry_price": entry,
        "hard_sl": hard_sl,
        "target_price": target_price,
        "sl_bps": round(sl_bps, 2),
        "tp_bps": round(tp_bps, 2),
        "rr_ratio": 1.5,
    }


def _is_nse_market_open_ist(now_ist: datetime) -> bool:
    if now_ist.weekday() >= 5:
        return False
    hhmm = now_ist.hour * 60 + now_ist.minute
    return (9 * 60 + 15) <= hhmm <= (15 * 60 + 30)


def _strategy_v2_certification(p4_v2_path: Path) -> tuple[bool, str | None]:
    data = _read_json_safe(p4_v2_path)
    if not data:
        return False, ADVISORY_V2_WARNING
    if bool(data.get("edge_gate_v2_passed")):
        return True, None
    playbooks = data.get("phase4_playbooks") or []
    if any(
        isinstance(pb, dict) and str(pb.get("decision") or "").strip().upper() in _CERTIFIED_DECISIONS
        for pb in playbooks
    ):
        return True, None
    return False, ADVISORY_V2_WARNING


def _evaluate_scalp_gates(
    *,
    market_open: bool,
    window_blocked: bool,
    window_reason: str | None,
    tick_age_sec: float | None,
    depth_count: int | None,
    ltp: float | None,
    spread_bps: float | None,
    kill_switch_active: bool,
    daily_loss_ok: bool,
    vix_block: bool,
    signal: str | None,
    meta_prob: float | None,
    net_expectancy_bps: float | None,
) -> tuple[str, list[str], str]:
    """Deterministic fail-closed pre-trade filter. Returns (verdict, block_reasons, verdict_detail)."""
    hard_blocks: list[str] = []
    if not market_open:
        hard_blocks.append("MARKET_CLOSED")
    if tick_age_sec is None or not np.isfinite(tick_age_sec) or tick_age_sec > MAX_TICK_AGE_SEC:
        hard_blocks.append("STALE_FEED")
    if depth_count is None or depth_count < 5:
        hard_blocks.append("MISSING_L5_DEPTH")
    if ltp is None or ltp <= 0:
        hard_blocks.append("INVALID_LTP")
    if window_blocked:
        reason = str(window_reason or "OUTSIDE_SESSION_WINDOW")
        if reason not in hard_blocks:
            hard_blocks.append(reason)
    if kill_switch_active:
        hard_blocks.append("KILL_SWITCH_ACTIVE")
    if not daily_loss_ok:
        hard_blocks.append("RMS_DAILY_LOSS_OR_HALT")
    if vix_block:
        hard_blocks.append("VIX_BLOCK")
    if spread_bps is None or not np.isfinite(spread_bps):
        hard_blocks.append("MISSING_SPREAD")
    elif spread_bps > MAX_SPREAD_BPS:
        hard_blocks.append(f"SPREAD_{spread_bps:.1f}BPS_GT_25")

    wait_reasons: list[str] = []
    sig_u = str(signal or "").strip().upper()
    if sig_u not in {"BUY", "SHORT"}:
        wait_reasons.append("NO_DIRECTIONAL_SIGNAL")
    if net_expectancy_bps is None or not np.isfinite(net_expectancy_bps) or net_expectancy_bps <= 0.0:
        wait_reasons.append("NO_POSITIVE_NET_EXPECTANCY")
    if meta_prob is None or not np.isfinite(meta_prob) or meta_prob <= 0.0:
        wait_reasons.append("MISSING_META_PROB")

    all_reasons = hard_blocks + wait_reasons
    if hard_blocks:
        return "BLOCKED", all_reasons, f"BLOCKED ({', '.join(hard_blocks)})"
    if wait_reasons:
        return "WAIT", all_reasons, f"WAIT ({', '.join(wait_reasons)})"
    return "ACTIONABLE", [], f"ACTIONABLE ({sig_u})"


def _read_parquet_tail_df(fp: Path, *, tail_rows: int = 120, columns: list[str] | None = None) -> tuple[pd.DataFrame, int]:
    """Read ONLY the last row group tail slice of a Parquet file (never full-file scan)."""
    pf = pq.ParquetFile(fp)
    total_rows = int(pf.metadata.num_rows) if pf.metadata is not None else 0
    if pf.num_row_groups <= 0 or total_rows <= 0:
        return pd.DataFrame(), 0
    rg = pf.read_row_group(pf.num_row_groups - 1, columns=columns)
    n = int(rg.num_rows)
    if n > tail_rows:
        rg = rg.slice(n - tail_rows, tail_rows)
    return rg.to_pandas(), total_rows


def _latest_lob_session(lob_logs_dir: Path, today_ist: str, *, deadline_mono: float | None = None) -> dict[str, Any]:
    if not lob_logs_dir.exists():
        return {
            "today_date": today_ist,
            "latest_date": None,
            "is_today": False,
            "today_file_count": 0,
            "latest_file_count": 0,
            "depth5_pct": None,
            "latest_dir": None,
            "files": [],
            "today_files": [],
        }
    date_dirs = sorted(
        d for d in lob_logs_dir.iterdir() if d.is_dir() and len(d.name) == 10 and d.name[4] == "-" and d.name[7] == "-"
    )
    today_dir = lob_logs_dir / today_ist
    today_files = sorted(today_dir.glob("*.parquet")) if today_dir.exists() else []
    target_dir = today_dir if today_files else (date_dirs[-1] if date_dirs else None)
    files = sorted(target_dir.glob("*.parquet")) if (target_dir and target_dir.exists()) else []

    depth5_hits = 0
    depth5_total = 0
    # Sample up to 6 files, tail-only last row group, obeying deadline budget.
    for fp in files[:6]:
        if deadline_mono is not None and time.monotonic() >= deadline_mono:
            break
        try:
            df_d, _ = _read_parquet_tail_df(fp, tail_rows=200, columns=["depth_count"])
            if len(df_d) > 0:
                depth5_hits += int((df_d["depth_count"] >= 5).sum())
                depth5_total += int(len(df_d))
        except Exception:
            continue
    depth5_pct = round((depth5_hits / depth5_total) * 100.0, 1) if depth5_total > 0 else None
    return {
        "today_date": today_ist,
        "latest_date": target_dir.name if target_dir else None,
        "is_today": bool(target_dir and target_dir.name == today_ist and len(today_files) > 0),
        "today_file_count": len(today_files),
        "latest_file_count": len(files),
        "depth5_pct": depth5_pct,
        "latest_dir": str(target_dir) if target_dir else None,
        "files": files,
        "today_files": today_files,
    }


def _compute_lob_metrics_from_parquet(fp: Path, *, tail_rows: int = 120) -> dict[str, Any] | None:
    try:
        df, total_rows = _read_parquet_tail_df(fp, tail_rows=tail_rows)
    except Exception:
        return None
    if df.empty:
        return None
    tail = df.reset_index(drop=True)
    last = tail.iloc[-1]
    ltp = _safe_float(last.get("ltp"), 0.0) or 0.0
    if ltp <= 0:
        return None
    vwap = _safe_float(last.get("vwap_hint"), 0.0) or 0.0
    ts_ms = int(_safe_float(last.get("timestamp_ms"), 0.0) or 0)
    dt_ist = datetime.fromtimestamp(ts_ms / 1000.0, tz=IST).isoformat() if ts_ms > 0 else None

    bids: list[dict[str, Any]] = []
    asks: list[dict[str, Any]] = []
    top5_bid = 0.0
    top5_ask = 0.0
    for lvl in range(1, 6):
        bp = _safe_float(last.get(f"bid_p_{lvl}"), 0.0) or 0.0
        bq = _safe_float(last.get(f"bid_q_{lvl}"), 0.0) or 0.0
        bo = int(_safe_float(last.get(f"bid_o_{lvl}"), 0.0) or 0)
        ap = _safe_float(last.get(f"ask_p_{lvl}"), 0.0) or 0.0
        aq = _safe_float(last.get(f"ask_q_{lvl}"), 0.0) or 0.0
        ao = int(_safe_float(last.get(f"ask_o_{lvl}"), 0.0) or 0)
        if bp > 0:
            bids.append({"level": lvl, "price": round(bp, 2), "qty": round(bq, 1), "orders": bo})
            top5_bid += bq
        if ap > 0:
            asks.append({"level": lvl, "price": round(ap, 2), "qty": round(aq, 1), "orders": ao})
            top5_ask += aq

    b1 = bids[0]["price"] if bids else 0.0
    a1 = asks[0]["price"] if asks else 0.0
    mid = 0.5 * (b1 + a1) if (b1 > 0 and a1 > 0) else ltp
    spread_pct = ((a1 - b1) / mid) * 100.0 if (b1 > 0 and a1 > 0 and mid > 0) else None
    imbalance = (top5_bid / top5_ask) if top5_ask > 0 else (99.0 if top5_bid > 0 else 1.0)
    vwap_dist_pct = ((ltp - vwap) / vwap) * 100.0 if vwap > 0 else None

    # Cont-Kukanov-Stoikov L1..L5 OFI across tail window
    ofi_total = 0.0
    ofi_l1_last = 0.0
    cvd_proxy = 0.0
    cvd_series: list[float] = []
    for i in range(1, len(tail)):
        prev_r = tail.iloc[i - 1]
        cur_r = tail.iloc[i]
        for lvl in range(1, 6):
            bp0 = _safe_float(prev_r.get(f"bid_p_{lvl}"), 0.0) or 0.0
            bq0 = _safe_float(prev_r.get(f"bid_q_{lvl}"), 0.0) or 0.0
            bp1 = _safe_float(cur_r.get(f"bid_p_{lvl}"), 0.0) or 0.0
            bq1 = _safe_float(cur_r.get(f"bid_q_{lvl}"), 0.0) or 0.0
            ap0 = _safe_float(prev_r.get(f"ask_p_{lvl}"), 0.0) or 0.0
            aq0 = _safe_float(prev_r.get(f"ask_q_{lvl}"), 0.0) or 0.0
            ap1 = _safe_float(cur_r.get(f"ask_p_{lvl}"), 0.0) or 0.0
            aq1 = _safe_float(cur_r.get(f"ask_q_{lvl}"), 0.0) or 0.0
            if bp1 > bp0:
                eb = bq1
            elif bp1 == bp0:
                eb = bq1 - bq0
            else:
                eb = -bq0
            if ap1 > ap0:
                ea = -aq0
            elif ap1 == ap0:
                ea = aq1 - aq0
            else:
                ea = aq1
            ofi_lvl = eb - ea
            ofi_total += ofi_lvl
            if lvl == 1 and i == len(tail) - 1:
                ofi_l1_last = ofi_lvl
        cur_ltq = _safe_float(cur_r.get("ltq"), 0.0) or 0.0
        cur_ltp = _safe_float(cur_r.get("ltp"), 0.0) or 0.0
        cur_a1 = _safe_float(cur_r.get("ask_p_1"), 0.0) or 0.0
        cur_b1 = _safe_float(cur_r.get("bid_p_1"), 0.0) or 0.0
        if cur_a1 > 0 and cur_ltp >= cur_a1:
            cvd_proxy += cur_ltq
        elif cur_b1 > 0 and cur_ltp <= cur_b1:
            cvd_proxy -= cur_ltq
        cvd_series.append(cvd_proxy)

    ltp_arr = pd.to_numeric(tail["ltp"], errors="coerce").dropna().to_numpy(dtype=np.float64)
    day_high = float(np.max(ltp_arr)) if len(ltp_arr) > 0 else ltp
    day_low = float(np.min(ltp_arr)) if len(ltp_arr) > 0 else ltp
    ret_1 = float((ltp_arr[-1] - ltp_arr[-2]) / ltp_arr[-2]) if len(ltp_arr) >= 2 and ltp_arr[-2] > 0 else 0.0
    ret_5 = float((ltp_arr[-1] - ltp_arr[-6]) / ltp_arr[-6]) if len(ltp_arr) >= 6 and ltp_arr[-6] > 0 else 0.0
    ret_20 = float((ltp_arr[-1] - ltp_arr[-21]) / ltp_arr[-21]) if len(ltp_arr) >= 21 and ltp_arr[-21] > 0 else 0.0
    if len(ltp_arr) >= 2:
        tr_vals = np.abs(np.diff(ltp_arr[-15:])) / np.maximum(ltp_arr[-15:-1], 1e-8)
        atr_pct = float(np.mean(tr_vals)) if len(tr_vals) > 0 else 0.0020
    else:
        atr_pct = 0.0020
    cvd_slope = float((cvd_series[-1] - cvd_series[0]) / max(len(cvd_series) - 1, 1)) if len(cvd_series) >= 2 else 0.0

    # Approximate POC/VAH/VAL from recent tail trades
    bins: dict[float, float] = {}
    tick_bin = max(0.05, round(ltp * 0.0005, 2))
    for _, row in tail.iterrows():
        px = _safe_float(row.get("ltp"), 0.0) or 0.0
        qty = _safe_float(row.get("ltq"), 0.0) or 0.0
        if px > 0 and qty > 0:
            b = round(round(px / tick_bin) * tick_bin, 2)
            bins[b] = bins.get(b, 0.0) + qty
    poc = max(bins.items(), key=lambda kv: kv[1])[0] if bins else ltp
    vah = max(bins.keys()) if bins else ltp
    val = min(bins.keys()) if bins else ltp
    if bins:
        total_v = sum(bins.values())
        acc = 0.0
        va_prices: list[float] = []
        for p_k, v_k in sorted(bins.items(), key=lambda kv: kv[1], reverse=True):
            va_prices.append(p_k)
            acc += v_k
            if acc >= 0.70 * total_v:
                break
        vah = max(va_prices)
        val = min(va_prices)

    depth_5_pct = round(float((df["depth_count"] >= 5).mean() * 100.0), 1) if "depth_count" in df.columns else None
    return {
        "symbol": str(last.get("symbol") or fp.stem).upper(),
        "ltp": round(ltp, 2),
        "vwap": round(vwap, 2) if vwap > 0 else None,
        "vwap_dist_pct": round(vwap_dist_pct, 4) if vwap_dist_pct is not None else None,
        "ofi_l1": round(ofi_l1_last, 1),
        "ofi_l1_l5": round(ofi_total, 1),
        "bid_ask_imbalance": round(imbalance, 2),
        "spread_pct": round(spread_pct, 4) if spread_pct is not None else None,
        "top5_bid_qty": round(top5_bid, 1),
        "top5_ask_qty": round(top5_ask, 1),
        "depth_levels": int(_safe_float(last.get("depth_count"), len(bids)) or 0),
        "depth5_pct": depth_5_pct,
        "poc": round(poc, 2),
        "vah": round(vah, 2),
        "val": round(val, 2),
        "day_high": round(day_high, 2),
        "day_low": round(day_low, 2),
        "atr_pct": round(atr_pct, 6),
        "ret_1_tick": round(ret_1, 6),
        "ret_5_tick": round(ret_5, 6),
        "ret_20_tick": round(ret_20, 6),
        "cvd": round(cvd_proxy, 1),
        "cvd_slope": round(cvd_slope, 2),
        "timestamp_ms": ts_ms,
        "data_as_of_ist": dt_ist,
        "bids": bids,
        "asks": asks,
        "rows_in_file": int(total_rows),
    }


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    description: str
    category: str  # "read" | "control"
    requires_confirmation: bool
    parameters_schema: dict[str, Any]
    slash_command: str | None
    example: str
    handler: Callable[..., dict[str, Any]]

    def public_schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "requires_confirmation": self.requires_confirmation,
            "parameters_schema": self.parameters_schema,
            "slash_command": self.slash_command,
            "example": self.example,
        }


class MaahiToolRegistry:
    """Unified registry of 7 read-only Stock_Bot tools + 3 confirmation-gated control tools."""

    def __init__(
        self,
        spec: MaahiSpec,
        *,
        live_snapshot_provider: Callable[[], dict[str, Any]] | None = None,
        scalping_manager_provider: Callable[[], Any] | None = None,
        microstructure_registry_provider: Callable[[], Any] | None = None,
        arena_provider: Callable[[], PaperArena] | None = None,
        variant_queue_provider: Callable[[], BoundedVariantQueue] | None = None,
        scalping_predictor_provider: Callable[[], Any] | None = None,
        now_ist_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self.spec = spec
        self._live_snapshot_provider = live_snapshot_provider
        self._scalping_manager_provider = scalping_manager_provider
        self._microstructure_registry_provider = microstructure_registry_provider
        self._arena_provider = arena_provider
        self._variant_queue_provider = variant_queue_provider
        self._scalping_predictor_provider = scalping_predictor_provider
        self._now_ist_provider = now_ist_provider or (lambda: datetime.now(IST))
        self._tools: dict[str, ToolDefinition] = {}
        self._register_all()

    def _get_scalping_predictor(self) -> Any | None:
        if self._scalping_predictor_provider is not None:
            try:
                return self._scalping_predictor_provider()
            except Exception:
                return None
        return _load_default_scalping_predictor_cached()

    def _get_snapshot(self) -> dict[str, Any]:
        if self._live_snapshot_provider is not None:
            try:
                snap = self._live_snapshot_provider()
                if isinstance(snap, dict):
                    return snap
            except Exception:
                pass
        return _read_json_safe(self.spec.tools_memory.snapshot_path) or {}

    def _get_scalping_manager(self) -> Any:
        if self._scalping_manager_provider is not None:
            return self._scalping_manager_provider()
        from trading.scalping_manager import get_global_scalping_manager

        return get_global_scalping_manager()

    def _get_micro_registry(self) -> Any:
        if self._microstructure_registry_provider is not None:
            return self._microstructure_registry_provider()
        from trading.market_structure.microstructure_engine import get_global_microstructure_registry

        return get_global_microstructure_registry()

    def _get_arena(self) -> PaperArena:
        if self._arena_provider is not None:
            return self._arena_provider()
        return PaperArena(self.spec.tools_memory.arena_db_path)

    def _get_variant_queue(self) -> BoundedVariantQueue:
        if self._variant_queue_provider is not None:
            return self._variant_queue_provider()
        hs = HypothesisStore(self.spec.tools_memory.hypothesis_store_path)
        return BoundedVariantQueue(self.spec.tools_memory.variant_queue_path, hypothesis_store=hs)

    def _safety_flags(self) -> dict[str, Any]:
        live_enabled = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower() == "true"
        paper_trading = os.environ.get("PAPER_TRADING", "True").strip().lower() != "false"
        # NEVER open/read experiments/holdout_split.json — check only absence of holdout_consumed.json.
        holdout_locked = not self.spec.tools_memory.holdout_consumed_path.exists()
        return {
            "paper_trading": paper_trading,
            "live_broker_enabled": live_enabled,
            "holdout_locked": holdout_locked,
            "holdout_status": "SEALED" if holdout_locked else "CONSUMED",
            "mode_label": "PAPER MODE" if paper_trading else "LIVE",
        }

    def _register(self, tool: ToolDefinition) -> None:
        self._tools[tool.name] = tool

    def list_tools(self) -> list[dict[str, Any]]:
        return [t.public_schema() for t in self._tools.values()]

    def get(self, name: str) -> ToolDefinition | None:
        return self._tools.get(str(name))

    def execute(self, name: str, args: Mapping[str, Any] | None = None) -> dict[str, Any]:
        tool = self._tools.get(str(name))
        if tool is None:
            raise KeyError(f"Unknown Maahi tool: {name!r}")
        kwargs = dict(args or {})
        t0 = time.perf_counter()
        try:
            out = tool.handler(**kwargs)
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            out.setdefault("tool", tool.name)
            out.setdefault("latency_ms", latency_ms)
            out.setdefault("status", "OK" if out.get("ok", True) else ("CONFIRM_REQUIRED" if out.get("requires_confirmation") else "ERROR"))
            return out
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {
                "ok": False,
                "tool": tool.name,
                "status": "ERROR",
                "latency_ms": latency_ms,
                "error": f"{type(exc).__name__}: {exc}",
                "summary": f"{tool.name} failed: {exc}",
            }

    # --- Tool 1: scan_scalping_opportunities (FAIL-CLOSED) ---
    def _tool_scan_scalping_opportunities(self, top_k: int = 5, fast_in_memory_only: bool = False) -> dict[str, Any]:
        k = max(1, min(15, int(top_k or 5)))
        now_ist = self._now_ist_provider().astimezone(IST)
        now_ms = int(now_ist.timestamp() * 1000)
        market_open = _is_nse_market_open_ist(now_ist)
        window_blocked, window_reason = is_blocked_ist_window(now_ms)
        if not market_open and not window_reason:
            window_reason = "MARKET_CLOSED"

        strategy_v2_certified, advisory_warning = _strategy_v2_certification(
            self.spec.tools_memory.phase4_v2_summary_path
        )

        snap = self._get_snapshot()
        scanner_rows = ((snap.get("views") or {}).get("scanner") or {}).get("rows") or []
        snap_by_sym: dict[str, dict[str, Any]] = {}
        for r in scanner_rows:
            if isinstance(r, dict) and r.get("symbol"):
                snap_by_sym[str(r["symbol"]).upper()] = r

        scalp_state: dict[str, Any] = {}
        try:
            scalp_state = self._get_scalping_manager().get_dashboard_state(now_ms=now_ms)
        except Exception:
            scalp_state = {}
        guardrails = scalp_state.get("guardrails") or {}
        rms_util = scalp_state.get("rms_utilization") or {}
        kill_active = bool(guardrails.get("kill_switch_active"))
        daily_loss_pct = float(_safe_float(rms_util.get("daily_loss_pct"), 0.0) or 0.0)
        daily_loss_limit_pct = float(_safe_float(rms_util.get("daily_loss_limit_pct"), 3.0) or 3.0)
        daily_loss_ok = (
            daily_loss_pct < daily_loss_limit_pct
            and not bool(rms_util.get("session_loss_halt"))
            and not bool(rms_util.get("drawdown_latched"))
            and not bool(rms_util.get("cooldown_active"))
        )
        vix_state = str(rms_util.get("vix_state") or "UNKNOWN").upper()
        vix_block = vix_state in {"FLATTEN_CRISIS", "BLOCK_NEW_ENTRIES"}

        # 1) Live in-memory MicrostructureRegistry first (zero disk I/O)
        reg = None
        live_syms: list[str] = []
        try:
            reg = self._get_micro_registry()
            live_syms = list(reg.list_symbols())
        except Exception:
            reg = None

        rows_out: list[dict[str, Any]] = []
        global_freshness = "MARKET_CLOSED" if not market_open else "STALE"
        data_source = "NONE"

        def _extract_signal_fields(sr: Mapping[str, Any]) -> tuple[str | None, float | None, float | None]:
            raw_sig = str(sr.get("display_signal") or sr.get("signal") or sr.get("strategy") or "").strip().upper()
            if raw_sig in {"BUY", "SHORT"}:
                sig: str | None = raw_sig
            else:
                sig = None
            mp = _safe_float(sr.get("meta_prob"), None)
            if mp is None:
                mp = _safe_float(sr.get("confidence"), None)
            net_exp = _safe_float(sr.get("net_expectancy_bps"), None)
            if net_exp is None:
                net_exp = _safe_float(sr.get("expected_net_edge_bps"), None)
            return sig, mp, net_exp

        if reg is not None and live_syms:
            predictor = self._get_scalping_predictor()
            has_live_tick = False
            for sym in live_syms[:25]:
                msnap = reg.get_snapshot(sym)
                ts_ms = int(msnap.get("timestamp_ms") or 0)
                metrics = msnap.get("metrics") or {}
                ltp = _safe_float(metrics.get("ltp"), 0.0) or 0.0
                if ts_ms <= 0 or ltp <= 0:
                    continue
                tick_age_sec = max(0.0, (now_ms - ts_ms) / 1000.0)
                depth_count = int(_safe_float(metrics.get("depth_levels"), 0) or 0)
                vwap = _safe_float(metrics.get("vwap"), 0.0) or 0.0
                vwap_dist = ((ltp - vwap) / vwap) * 100.0 if vwap > 0 else None
                dom = msnap.get("dom") or {}
                bids = dom.get("bids") or []
                asks = dom.get("asks") or []
                b1 = _safe_float(bids[0].get("price"), 0.0) if bids else 0.0
                a1 = _safe_float(asks[0].get("price"), 0.0) if asks else 0.0
                mid = 0.5 * (b1 + a1) if (b1 > 0 and a1 > 0) else ltp
                spread_pct = ((a1 - b1) / mid) * 100.0 if (b1 > 0 and a1 > 0 and mid > 0) else None
                spread_bps = (spread_pct * 100.0) if spread_pct is not None else None
                imb = _safe_float(metrics.get("imbalance_ratio"), 1.0) or 1.0
                ofi_val = _safe_float(metrics.get("ofi_l1_l5"), None)
                if ofi_val is None:
                    ofi_val = _safe_float(metrics.get("candle_delta"), 0.0) or 0.0
                atr_pct = _safe_float(metrics.get("atr_pct"), None)
                sr = snap_by_sym.get(sym.upper()) or {}
                sig, meta_prob, net_exp_bps = _extract_signal_fields(sr)
                # Also allow signal directly on microstructure snapshot if explicitly emitted
                if sig is None and str(msnap.get("signal") or "").upper() in {"BUY", "SHORT"}:
                    sig = str(msnap.get("signal")).upper()
                if net_exp_bps is None:
                    net_exp_bps = _safe_float(msnap.get("net_expectancy_bps"), None)
                if meta_prob is None:
                    meta_prob = _safe_float(msnap.get("meta_prob"), None)

                rt_cost_bps = round(_get_navia_statutory_rt_cost_bps() + max(0.0, float(spread_bps or 0.0)), 2)
                # Run live ScalpingPredictor whenever explicit signal/prob/EV are absent or zero.
                if (
                    sig is None
                    or meta_prob is None
                    or meta_prob <= 0.0
                    or net_exp_bps is None
                    or net_exp_bps == 0.0
                ):
                    feat_vec = _build_scalping_feature_vector(
                        ltp=ltp,
                        vwap=vwap if vwap > 0 else None,
                        poc=_safe_float(metrics.get("poc"), None),
                        vah=_safe_float(metrics.get("vah"), None),
                        val=_safe_float(metrics.get("val"), None),
                        day_high=_safe_float(metrics.get("day_high"), None),
                        day_low=_safe_float(metrics.get("day_low"), None),
                        ofi_l1_l5=ofi_val,
                        bid_ask_imbalance_ratio=imb,
                        top5_bid_qty=_safe_float(metrics.get("top5_bid_qty"), None),
                        top5_ask_qty=_safe_float(metrics.get("top5_ask_qty"), None),
                        spread_bps=spread_bps,
                        session_cvd=_safe_float(metrics.get("cvd"), 0.0),
                        atr_pct=atr_pct,
                        bids=bids,
                        asks=asks,
                    )
                    p_sig, p_mp, p_ev, rt_cost_bps = _score_scalping_candidate(
                        predictor,
                        symbol=sym.upper(),
                        timestamp_ms=ts_ms,
                        ltp=ltp,
                        bid1=b1 or ltp,
                        ask1=a1 or ltp,
                        spread_bps=spread_bps,
                        atr_pct=atr_pct,
                        vwap=vwap if vwap > 0 else ltp,
                        features=feat_vec,
                        regime_blocked=(not market_open or window_blocked),
                        block_reason=window_reason,
                    )
                    if p_mp is not None:
                        meta_prob = p_mp
                    if p_ev is not None:
                        net_exp_bps = p_ev
                    if p_sig is not None:
                        sig = p_sig

                verdict, block_reasons, verdict_detail = _evaluate_scalp_gates(
                    market_open=market_open,
                    window_blocked=window_blocked,
                    window_reason=window_reason,
                    tick_age_sec=tick_age_sec,
                    depth_count=depth_count,
                    ltp=ltp,
                    spread_bps=spread_bps,
                    kill_switch_active=kill_active,
                    daily_loss_ok=daily_loss_ok,
                    vix_block=vix_block,
                    signal=sig,
                    meta_prob=meta_prob,
                    net_expectancy_bps=net_exp_bps,
                )
                row_fresh = "MARKET_CLOSED" if not market_open else ("LIVE" if tick_age_sec <= MAX_TICK_AGE_SEC else "STALE")
                if row_fresh == "LIVE":
                    has_live_tick = True
                levels = _compute_trade_levels(ltp, sig or "BUY", atr_pct=atr_pct) if verdict == "ACTIONABLE" else {}
                rows_out.append({
                    "symbol": sym.upper(),
                    "ltp": round(ltp, 2),
                    "vwap": round(vwap, 2) if vwap > 0 else None,
                    "vwap_dist_pct": round(vwap_dist, 4) if vwap_dist is not None else None,
                    "ofi_l1_l5": round(ofi_val, 1),
                    "bid_ask_imbalance": round(imb, 2),
                    "spread_pct": round(spread_pct, 4) if spread_pct is not None else None,
                    "spread_bps": round(spread_bps, 2) if spread_bps is not None else None,
                    "round_trip_cost_bps": rt_cost_bps,
                    "depth_count": depth_count,
                    "tick_age_sec": round(tick_age_sec, 2),
                    "rvol_20": _safe_float(sr.get("rvol_20"), None),
                    "regime_window_ok": market_open and not window_blocked,
                    "meta_prob": round(meta_prob, 3) if meta_prob is not None else None,
                    "signal": sig or "NO_TRADE",
                    "net_expectancy_bps": round(net_exp_bps, 2) if net_exp_bps is not None else None,
                    "entry_price": levels.get("entry_price"),
                    "hard_sl": levels.get("hard_sl"),
                    "target_price": levels.get("target_price"),
                    "rr_ratio": levels.get("rr_ratio"),
                    "verdict": verdict,
                    "verdict_detail": verdict_detail,
                    "block_reasons": block_reasons,
                    "freshness": row_fresh,
                    "data_as_of_ist": datetime.fromtimestamp(ts_ms / 1000.0, tz=IST).isoformat(),
                    "data_source": "live_microstructure",
                })
            if rows_out:
                data_source = "live_microstructure"
                global_freshness = "LIVE" if has_live_tick else ("MARKET_CLOSED" if not market_open else "STALE")

        # 2) Today's LOB Parquet tail/last row group ONLY (hard 2.0s budget) if in-memory is empty
        if not rows_out and not fast_in_memory_only:
            predictor = self._get_scalping_predictor()
            deadline = time.monotonic() + PARQUET_FALLBACK_BUDGET_SEC
            today_dir = self.spec.tools_memory.lob_logs_dir / now_ist.date().isoformat()
            today_files = sorted(today_dir.glob("*.parquet")) if today_dir.exists() else []
            if today_files:
                data_source = f"lob_parquet:{now_ist.date().isoformat()}"
                any_live = False
                for fp in today_files[:25]:
                    if time.monotonic() >= deadline:
                        break
                    lm = _compute_lob_metrics_from_parquet(fp, tail_rows=80)
                    if not lm:
                        continue
                    sym = lm["symbol"]
                    sr = snap_by_sym.get(sym) or {}
                    tick_age_sec = max(0.0, (now_ms - lm["timestamp_ms"]) / 1000.0) if lm["timestamp_ms"] > 0 else None
                    spread_bps = (lm["spread_pct"] * 100.0) if lm["spread_pct"] is not None else None
                    sig, meta_prob, net_exp_bps = _extract_signal_fields(sr)
                    rt_cost_bps = round(_get_navia_statutory_rt_cost_bps() + max(0.0, float(spread_bps or 0.0)), 2)
                    if (
                        sig is None
                        or meta_prob is None
                        or meta_prob <= 0.0
                        or net_exp_bps is None
                        or net_exp_bps == 0.0
                    ):
                        feat_vec = _build_scalping_feature_vector(
                            ltp=lm["ltp"],
                            vwap=lm["vwap"],
                            poc=lm["poc"],
                            vah=lm["vah"],
                            val=lm["val"],
                            day_high=lm.get("day_high"),
                            day_low=lm.get("day_low"),
                            ofi_l1_l5=lm["ofi_l1_l5"],
                            ofi_l1=lm.get("ofi_l1"),
                            bid_ask_imbalance_ratio=lm["bid_ask_imbalance"],
                            top5_bid_qty=lm.get("top5_bid_qty"),
                            top5_ask_qty=lm.get("top5_ask_qty"),
                            spread_bps=spread_bps,
                            session_cvd=lm.get("cvd"),
                            cvd_slope=lm.get("cvd_slope"),
                            atr_pct=lm.get("atr_pct"),
                            ret_1_tick=float(lm.get("ret_1_tick") or 0.0),
                            ret_5_tick=float(lm.get("ret_5_tick") or 0.0),
                            ret_20_tick=float(lm.get("ret_20_tick") or 0.0),
                            bids=lm.get("bids"),
                            asks=lm.get("asks"),
                        )
                        b1_p = float(lm["bids"][0]["price"]) if lm.get("bids") else lm["ltp"]
                        a1_p = float(lm["asks"][0]["price"]) if lm.get("asks") else lm["ltp"]
                        p_sig, p_mp, p_ev, rt_cost_bps = _score_scalping_candidate(
                            predictor,
                            symbol=sym,
                            timestamp_ms=int(lm["timestamp_ms"] or now_ms),
                            ltp=lm["ltp"],
                            bid1=b1_p,
                            ask1=a1_p,
                            spread_bps=spread_bps,
                            atr_pct=lm.get("atr_pct"),
                            vwap=lm["vwap"],
                            features=feat_vec,
                            regime_blocked=(not market_open or window_blocked),
                            block_reason=window_reason,
                        )
                        if p_mp is not None:
                            meta_prob = p_mp
                        if p_ev is not None:
                            net_exp_bps = p_ev
                        if p_sig is not None:
                            sig = p_sig

                    verdict, block_reasons, verdict_detail = _evaluate_scalp_gates(
                        market_open=market_open,
                        window_blocked=window_blocked,
                        window_reason=window_reason,
                        tick_age_sec=tick_age_sec,
                        depth_count=lm["depth_levels"],
                        ltp=lm["ltp"],
                        spread_bps=spread_bps,
                        kill_switch_active=kill_active,
                        daily_loss_ok=daily_loss_ok,
                        vix_block=vix_block,
                        signal=sig,
                        meta_prob=meta_prob,
                        net_expectancy_bps=net_exp_bps,
                    )
                    row_fresh = (
                        "MARKET_CLOSED"
                        if not market_open
                        else ("LIVE" if (tick_age_sec is not None and tick_age_sec <= MAX_TICK_AGE_SEC) else "STALE")
                    )
                    if row_fresh == "LIVE":
                        any_live = True
                    levels = _compute_trade_levels(lm["ltp"], sig or "BUY", atr_pct=lm.get("atr_pct")) if verdict == "ACTIONABLE" else {}
                    rows_out.append({
                        "symbol": sym,
                        "ltp": lm["ltp"],
                        "vwap": lm["vwap"],
                        "vwap_dist_pct": lm["vwap_dist_pct"],
                        "ofi_l1_l5": lm["ofi_l1_l5"],
                        "bid_ask_imbalance": lm["bid_ask_imbalance"],
                        "spread_pct": lm["spread_pct"],
                        "spread_bps": round(spread_bps, 2) if spread_bps is not None else None,
                        "round_trip_cost_bps": rt_cost_bps,
                        "depth_count": lm["depth_levels"],
                        "tick_age_sec": round(tick_age_sec, 2) if tick_age_sec is not None else None,
                        "rvol_20": _safe_float(sr.get("rvol_20"), None),
                        "regime_window_ok": market_open and not window_blocked,
                        "meta_prob": round(meta_prob, 3) if meta_prob is not None else None,
                        "signal": sig or "NO_TRADE",
                        "net_expectancy_bps": round(net_exp_bps, 2) if net_exp_bps is not None else None,
                        "entry_price": levels.get("entry_price"),
                        "hard_sl": levels.get("hard_sl"),
                        "target_price": levels.get("target_price"),
                        "rr_ratio": levels.get("rr_ratio"),
                        "verdict": verdict,
                        "verdict_detail": verdict_detail,
                        "block_reasons": block_reasons,
                        "freshness": row_fresh,
                        "data_as_of_ist": lm["data_as_of_ist"],
                        "data_source": data_source,
                    })
                if rows_out:
                    global_freshness = "LIVE" if any_live else ("MARKET_CLOSED" if not market_open else "STALE")

        # 3) Fast fallback to operator_snapshot.json scanner rows (explicitly fail-closed)
        if not rows_out and scanner_rows:
            global_freshness = "MARKET_CLOSED" if not market_open else "STALE"
            data_source = "operator_snapshot"
            for sr in scanner_rows[:25]:
                px = _safe_float(sr.get("price"), 0.0) or 0.0
                if px <= 0:
                    continue
                ts_str = str((sr.get("provenance") or {}).get("candle_time") or sr.get("timestamp") or "")
                tick_age_sec = None
                if ts_str:
                    try:
                        parsed_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                        tick_age_sec = max(0.0, (now_ist - parsed_dt.astimezone(IST)).total_seconds())
                    except ValueError:
                        tick_age_sec = None
                sig, meta_prob, net_exp_bps = _extract_signal_fields(sr)
                verdict, block_reasons, verdict_detail = _evaluate_scalp_gates(
                    market_open=market_open,
                    window_blocked=window_blocked,
                    window_reason=window_reason,
                    tick_age_sec=tick_age_sec,
                    depth_count=0,  # Scanner JSON lacks verified L5 order book
                    ltp=px,
                    spread_bps=None,
                    kill_switch_active=kill_active,
                    daily_loss_ok=daily_loss_ok,
                    vix_block=vix_block,
                    signal=sig,
                    meta_prob=meta_prob,
                    net_expectancy_bps=net_exp_bps,
                )
                rows_out.append({
                    "symbol": str(sr.get("symbol")).upper(),
                    "ltp": round(px, 2),
                    "vwap": None,
                    "vwap_dist_pct": None,
                    "ofi_l1_l5": None,
                    "bid_ask_imbalance": None,
                    "spread_pct": None,
                    "spread_bps": None,
                    "depth_count": 0,
                    "tick_age_sec": round(tick_age_sec, 2) if tick_age_sec is not None else None,
                    "rvol_20": _safe_float(sr.get("rvol_20"), None),
                    "regime_window_ok": market_open and not window_blocked,
                    "meta_prob": round(meta_prob, 3) if meta_prob is not None else None,
                    "signal": sig or "NO_TRADE",
                    "net_expectancy_bps": round(net_exp_bps, 2) if net_exp_bps is not None else None,
                    "verdict": verdict,
                    "verdict_detail": verdict_detail,
                    "block_reasons": block_reasons,
                    "freshness": str(sr.get("freshness_state") or global_freshness).upper(),
                    "data_as_of_ist": ts_str or None,
                    "data_source": data_source,
                })

        # Rank ACTIONABLE first, then WAIT, then BLOCKED; tie-break by |imbalance - 1| & |OFI|
        _rank_tier = {"ACTIONABLE": 2, "WAIT": 1, "BLOCKED": 0}

        def _rank_key(r: dict[str, Any]) -> tuple[int, float, float, float]:
            tier = _rank_tier.get(str(r.get("verdict") or "BLOCKED"), 0)
            ev_val = _safe_float(r.get("net_expectancy_bps"), -9999.0) or -9999.0
            mp_val = _safe_float(r.get("meta_prob"), 0.0) or 0.0
            imb_dev = abs((_safe_float(r.get("bid_ask_imbalance"), 1.0) or 1.0) - 1.0)
            return (tier, ev_val, mp_val, imb_dev)

        rows_out.sort(key=_rank_key, reverse=True)
        top_rows = rows_out[:k]
        actionable_cnt = sum(1 for r in rows_out if r.get("verdict") == "ACTIONABLE")
        # Aggregate unique block reasons across scanned rows for deterministic summary
        agg_reasons: list[str] = []
        for r in top_rows:
            for br in (r.get("block_reasons") or []):
                if br not in agg_reasons:
                    agg_reasons.append(br)
        if not rows_out:
            if not market_open:
                agg_reasons.append("MARKET_CLOSED")
            agg_reasons.append("NO_LIVE_DATA")

        as_of_ist = top_rows[0]["data_as_of_ist"] if top_rows else now_ist.isoformat()
        fresh_badge = global_freshness if rows_out else ("MARKET_CLOSED" if not market_open else "NO_DATA")

        card = {
            "type": "scalping_table",
            "title": f"Scalping Opportunities (Top {len(top_rows)})",
            "freshness": fresh_badge,
            "market_open": market_open,
            "window_ok": market_open and not window_blocked,
            "window_reason": window_reason,
            "actionable_count": actionable_cnt,
            "block_reasons": agg_reasons,
            "strategy_v2_certified": strategy_v2_certified,
            "advisory_warning": advisory_warning,
            "data_source": data_source,
            "as_of_ist": as_of_ist,
            "rows": top_rows,
        }
        return {
            "ok": True,
            "freshness": fresh_badge,
            "market_open": market_open,
            "window_ok": market_open and not window_blocked,
            "window_reason": window_reason,
            "rms_gates": {
                "kill_switch_active": kill_active,
                "daily_loss_ok": daily_loss_ok,
                "vix_block": vix_block,
                "vix_state": vix_state,
            },
            "strategy_v2_certified": strategy_v2_certified,
            "advisory_warning": advisory_warning,
            "data_source": data_source,
            "total_scanned": len(rows_out),
            "actionable_count": actionable_cnt,
            "block_reasons": agg_reasons,
            "opportunities": top_rows,
            "as_of_ist": as_of_ist,
            "card": card,
            "summary": (
                f"Scanned {len(rows_out)} symbols ({fresh_badge}); {actionable_cnt} ACTIONABLE"
                + (f", reasons={','.join(agg_reasons[:4])}" if agg_reasons else "")
                + f" from {data_source}."
            ),
        }

    # --- Tool 2: get_microstructure_symbol (FAIL-CLOSED) ---
    def _tool_get_microstructure_symbol(self, symbol: str = "RELIANCE") -> dict[str, Any]:
        sym = str(symbol or "RELIANCE").strip().upper()
        now_ist = self._now_ist_provider().astimezone(IST)
        now_ms = int(now_ist.timestamp() * 1000)
        market_open = _is_nse_market_open_ist(now_ist)
        window_blocked, window_reason = is_blocked_ist_window(now_ms)
        strategy_v2_certified, advisory_warning = _strategy_v2_certification(
            self.spec.tools_memory.phase4_v2_summary_path
        )

        def _sym_block_reasons(tick_age: float | None, depth_cnt: int) -> list[str]:
            reasons: list[str] = []
            if not market_open:
                reasons.append("MARKET_CLOSED")
            if tick_age is None or tick_age > MAX_TICK_AGE_SEC:
                reasons.append("STALE_FEED")
            if depth_cnt < 5:
                reasons.append("MISSING_L5_DEPTH")
            if window_blocked and window_reason and window_reason not in reasons:
                reasons.append(str(window_reason))
            return reasons

        try:
            reg = self._get_micro_registry()
            msnap = reg.get_snapshot(sym)
            ts_ms = int(msnap.get("timestamp_ms") or 0)
            m = msnap.get("metrics") or {}
            if ts_ms > 0 and (_safe_float(m.get("ltp"), 0.0) or 0.0) > 0:
                tick_age_sec = max(0.0, (now_ms - ts_ms) / 1000.0)
                depth_cnt = int(_safe_float(m.get("depth_levels"), 0) or 0)
                reasons = _sym_block_reasons(tick_age_sec, depth_cnt)
                fresh = "MARKET_CLOSED" if not market_open else ("LIVE" if tick_age_sec <= MAX_TICK_AGE_SEC else "STALE")
                dom = msnap.get("dom") or {}
                payload = {
                    "symbol": sym,
                    "freshness": fresh,
                    "verdict": "BLOCKED" if reasons else "WAIT",
                    "block_reasons": reasons,
                    "tick_age_sec": round(tick_age_sec, 2),
                    "strategy_v2_certified": strategy_v2_certified,
                    "advisory_warning": advisory_warning,
                    "data_source": "live_microstructure",
                    "data_as_of_ist": datetime.fromtimestamp(ts_ms / 1000.0, tz=IST).isoformat(),
                    "ltp": m.get("ltp"),
                    "vwap": m.get("vwap"),
                    "poc": m.get("poc"),
                    "vah": m.get("vah"),
                    "val": m.get("val"),
                    "cvd": m.get("cvd"),
                    "imbalance_ratio": m.get("imbalance_ratio"),
                    "depth_levels": depth_cnt,
                    "bids": (dom.get("bids") or [])[:5],
                    "asks": (dom.get("asks") or [])[:5],
                    "events": (msnap.get("events") or [])[:10],
                }
                return {
                    "ok": True,
                    **payload,
                    "card": {"type": "microstructure_card", "title": f"{sym} Microstructure (L1–L5)", **payload},
                    "summary": f"{sym} LTP ₹{m.get('ltp')} | VWAP ₹{m.get('vwap')} | CVD {m.get('cvd')} ({fresh}, age={tick_age_sec:.1f}s)",
                }
        except Exception:
            pass

        lob_info = _latest_lob_session(
            self.spec.tools_memory.lob_logs_dir,
            now_ist.date().isoformat(),
            deadline_mono=time.monotonic() + PARQUET_FALLBACK_BUDGET_SEC,
        )
        fp = next((f for f in lob_info["files"] if f.stem.upper() == sym), None)
        if fp is not None:
            lm = _compute_lob_metrics_from_parquet(fp, tail_rows=150)
            if lm:
                tick_age_sec = max(0.0, (now_ms - lm["timestamp_ms"]) / 1000.0) if lm["timestamp_ms"] > 0 else None
                reasons = _sym_block_reasons(tick_age_sec, int(lm["depth_levels"]))
                fresh = "MARKET_CLOSED" if not market_open else ("LIVE" if (tick_age_sec is not None and tick_age_sec <= MAX_TICK_AGE_SEC) else "STALE")
                payload = {
                    "symbol": sym,
                    "freshness": fresh,
                    "verdict": "BLOCKED" if reasons else "WAIT",
                    "block_reasons": reasons,
                    "tick_age_sec": round(tick_age_sec, 2) if tick_age_sec is not None else None,
                    "window_reason": window_reason,
                    "strategy_v2_certified": strategy_v2_certified,
                    "advisory_warning": advisory_warning,
                    "data_source": f"lob_parquet:{lob_info['latest_date']}",
                    "data_as_of_ist": lm["data_as_of_ist"],
                    "ltp": lm["ltp"],
                    "vwap": lm["vwap"],
                    "vwap_dist_pct": lm["vwap_dist_pct"],
                    "poc": lm["poc"],
                    "vah": lm["vah"],
                    "val": lm["val"],
                    "cvd": lm["cvd"],
                    "ofi_l1_l5": lm["ofi_l1_l5"],
                    "imbalance_ratio": lm["bid_ask_imbalance"],
                    "spread_pct": lm["spread_pct"],
                    "depth_levels": lm["depth_levels"],
                    "depth5_pct": lm["depth5_pct"],
                    "bids": lm["bids"],
                    "asks": lm["asks"],
                    "events": [],
                }
                return {
                    "ok": True,
                    **payload,
                    "card": {"type": "microstructure_card", "title": f"{sym} Microstructure (Last Session L1–L5)", **payload},
                    "summary": f"{sym} LTP ₹{lm['ltp']} | VWAP ₹{lm['vwap']} | POC ₹{lm['poc']} | Imb {lm['bid_ask_imbalance']}x ({fresh})",
                }

        return {
            "ok": False,
            "symbol": sym,
            "freshness": "NO_DATA",
            "verdict": "BLOCKED",
            "block_reasons": ["NO_DATA"] + (["MARKET_CLOSED"] if not market_open else []),
            "strategy_v2_certified": strategy_v2_certified,
            "advisory_warning": advisory_warning,
            "error": f"No live or LOB Parquet microstructure record found for {sym}.",
            "summary": f"No microstructure data available for {sym} (never hallucinated).",
        }

    # --- Tool 3: get_paper_arena_status ---
    def _tool_get_paper_arena_status(self) -> dict[str, Any]:
        arena = self._get_arena()
        snap = arena.get_arena_snapshot()
        champ = snap.get("champion") or {}
        challs = snap.get("challengers") or []
        ready = [c for c in challs if c.get("status_badge") == "READY_TO_REPLACE"]
        card = {
            "type": "paper_arena_card",
            "title": "Paper Arena Status",
            "arena_paused": bool(snap.get("arena_paused")),
            "market_status": snap.get("market_status"),
            "data_status": snap.get("data_status"),
            "champion": champ,
            "challengers": challs,
            "coin_toss": snap.get("coin_toss"),
            "shadow_retained": snap.get("shadow_retained"),
            "ready_to_replace": [c.get("display_name") for c in ready],
        }
        return {
            "ok": True,
            **snap,
            "card": card,
            "summary": (
                f"Champion={champ.get('display_name', 'Old Guard')} ({float(champ.get('expectancy_r') or 0.0):+.2f}R, "
                f"{champ.get('trades_completed', 0)} trades) | Challengers={len(challs)}/3 | Ready={len(ready)}."
            ),
        }

    # --- Tool 4: get_ceo_brief ---
    def _tool_get_ceo_brief(self, refresh: bool = False) -> dict[str, Any]:
        # Respect offline context safely; caller can pass refresh=True
        brief = build_ceo_brief(
            force_refresh=bool(refresh),
            arena_db_path=self.spec.tools_memory.arena_db_path,
            variant_queue_path=self.spec.tools_memory.variant_queue_path,
            hypothesis_store_path=self.spec.tools_memory.hypothesis_store_path,
            phase2_health_path=self.spec.tools_memory.phase2_health_path,
            phase4_v2_summary_path=self.spec.tools_memory.phase4_v2_summary_path,
            rd_memo_path=self.spec.tools_memory.rd_memo_path,
            holdout_consumed_path=self.spec.tools_memory.holdout_consumed_path,
        )
        card = {
            "type": "ceo_brief_card",
            "title": "CEO Executive Desk Brief",
            "generated_at_ist": brief.get("generated_at_ist"),
            "bullets": brief.get("bullets") or [],
            "cached": bool(brief.get("cached")),
            "fallback_used": bool(brief.get("fallback_used")),
        }
        return {
            "ok": True,
            **brief,
            "card": card,
            "summary": f"5-bullet CEO brief ({'cached' if brief.get('cached') else 'fresh'}, fallback={brief.get('fallback_used')}).",
        }

    # --- Tool 5: get_research_and_queue_status ---
    def _tool_get_research_and_queue_status(self) -> dict[str, Any]:
        memo = _read_json_safe(self.spec.tools_memory.rd_memo_path) or {}
        p4_v2 = _read_json_safe(self.spec.tools_memory.phase4_v2_summary_path) or {}
        p2 = _read_json_safe(self.spec.tools_memory.phase2_health_path) or {}
        q_snap = self._get_variant_queue().status_snapshot()
        legacy_bt = ReportsAggregator(snapshot_path=self.spec.tools_memory.snapshot_path).build_backtest_report()

        playbooks = p4_v2.get("phase4_playbooks") or []
        best_pb = max(playbooks, key=lambda x: float(x.get("net_exp_bps") or -9999.0)) if playbooks else None
        card = {
            "type": "research_queue_card",
            "title": "Alpha R&D, Variant Queue & Artifacts",
            "weekly_used": int(q_snap.get("weekly_used", 0)),
            "weekly_cap": int(q_snap.get("weekly_cap", 10)),
            "queue_paused": bool(q_snap.get("queue_paused", False)),
            "pending_count": int(q_snap.get("pending_count", 0)),
            "completed_count": int(q_snap.get("completed_count", 0)),
            "running_count": int(q_snap.get("running_count", 0)),
            "memo_date": memo.get("date_ist"),
            "memo_diagnosis": memo.get("diagnosis"),
            "memo_next_step": memo.get("next_step"),
            "best_playbook": best_pb,
            "phase2_status": p2.get("status"),
            "phase2_reason": p2.get("reason"),
            "phase2_generated_at_ist": p2.get("generated_at_ist"),
            "phase12_status": legacy_bt.get("status"),
        }
        return {
            "ok": True,
            "variant_queue": q_snap,
            "latest_rd_memo": memo,
            "phase4_v2_summary": {
                "generated_at": p4_v2.get("generated_at"),
                "rules_version": p4_v2.get("rules_version"),
                "dev_end_date_cap": p4_v2.get("dev_end_date_cap"),
                "best_playbook": best_pb,
                "playbook_count": len(playbooks),
                "surviving_features": ((p4_v2.get("phase3_ic_gate") or {}).get("surviving_features") or []),
            },
            "phase2_health": p2,
            "phase12_backtest_status": legacy_bt.get("status"),
            "card": card,
            "summary": (
                f"Queue {q_snap.get('weekly_used', 0)}/{q_snap.get('weekly_cap', 10)} "
                f"({'PAUSED' if q_snap.get('queue_paused') else 'ACTIVE'}), pending={q_snap.get('pending_count', 0)}; "
                f"Phase 2={p2.get('status', 'UNKNOWN')}; R&D memo={memo.get('date_ist', 'none')}; "
                f"Phase 12={legacy_bt.get('status', 'NO BACKTEST RUN')}."
            ),
        }

    # --- Tool 6: get_risk_and_rms_status ---
    def _tool_get_risk_and_rms_status(self) -> dict[str, Any]:
        safety = self._safety_flags()
        snap = self._get_snapshot()
        snap_risk = snap.get("risk") or {}
        scalp_state: dict[str, Any] = {}
        try:
            scalp_state = self._get_scalping_manager().get_dashboard_state()
        except Exception:
            scalp_state = {}
        rms_util = dict(scalp_state.get("rms_utilization") or {})
        guardrails = dict(scalp_state.get("guardrails") or {})
        loss_streak = dict(scalp_state.get("loss_streak") or {})
        active_trades = list(scalp_state.get("active_trades") or [])
        cert = get_paper_certification_status().to_dict()

        vix = _safe_float((snap.get("market") or {}).get("india_vix"), None)
        if vix is None:
            vix = _safe_float(snap_risk.get("india_vix"), None)

        payload = {
            "safety": safety,
            "rms_utilization": rms_util,
            "guardrails": guardrails,
            "loss_streak": loss_streak,
            "open_positions": len(active_trades),
            "active_trades": active_trades,
            "india_vix": vix,
            "snapshot_risk_status": snap_risk.get("status", "UNKNOWN"),
            "snapshot_risk_reason": snap_risk.get("reason"),
            "l2_cert_progress": cert.get("progress_label", "0 / 20"),
        }
        return {
            "ok": True,
            **payload,
            "card": {"type": "risk_rms_card", "title": "Risk & PreTradeRMS Utilization", **payload},
            "summary": (
                f"PAPER={safety['paper_trading']} | LiveBroker={safety['live_broker_enabled']} | "
                f"Holdout={safety['holdout_status']} | OpenPos={len(active_trades)} | "
                f"KillSwitch={'ACTIVE' if guardrails.get('kill_switch_active') else 'INACTIVE'}."
            ),
        }

    # --- Tool 7: get_system_health_and_services ---
    def _tool_get_system_health_and_services(self) -> dict[str, Any]:
        now_ist = datetime.now(IST)
        units = []
        for unit, label, kind in SYSTEMD_UNITS:
            st = _query_systemd_unit(unit)
            st["label"] = label
            st["kind"] = kind
            st["ok"] = st["active_state"] in {"active", "activating"}
            units.append(st)

        port_8766 = _tcp_open("127.0.0.1", 8766, timeout=0.4)
        port_8767 = _tcp_open("127.0.0.1", 8767, timeout=0.4)
        mon_state = _http_get_json("http://127.0.0.1:8767/api/v2/state", timeout=0.8) if port_8767 else None
        lob_info = _latest_lob_session(self.spec.tools_memory.lob_logs_dir, now_ist.date().isoformat())
        mem = _read_meminfo()
        p2 = _read_json_safe(self.spec.tools_memory.phase2_health_path) or {}
        memo = _read_json_safe(self.spec.tools_memory.rd_memo_path) or {}

        obs_unit = next((u for u in units if u["unit"] == "stock-bot-observation.service"), None)
        payload = {
            "timestamp_ist": now_ist.isoformat(),
            "services": units,
            "ports": {"desktop_8766": port_8766, "monitor_ui_8767": port_8767},
            "monitor_ui_reachable": mon_state is not None,
            "lob": {
                "today_date": lob_info["today_date"],
                "latest_date": lob_info["latest_date"],
                "is_today": lob_info.get("is_today", False),
                "today_file_count": lob_info["today_file_count"],
                "latest_file_count": lob_info["latest_file_count"],
                "depth5_pct": lob_info["depth5_pct"],
            },
            "memory": mem,
            "phase2_last_status": p2.get("status"),
            "phase2_last_at_ist": p2.get("generated_at_ist"),
            "alpha_rd_last_date": memo.get("date_ist"),
            "observation_active": bool(obs_unit and obs_unit["ok"]),
            "safety": self._safety_flags(),
        }
        return {
            "ok": True,
            **payload,
            "card": {"type": "system_health_card", "title": "Live Services & System Health", **payload},
            "summary": (
                f"Obs={'ACTIVE' if payload['observation_active'] else 'DOWN'} | "
                f"8766={'UP' if port_8766 else 'DOWN'} 8767={'UP' if port_8767 else 'DOWN'} | "
                f"LOB={lob_info['latest_file_count']} files ({lob_info['latest_date']}, D5={lob_info['depth5_pct']}%) | "
                f"RAM={mem.get('ram_used_pct', 'n/a')}%."
            ),
        }

    # --- Tool 8: control_scalping_position (CONFIRMATION-GATED) ---
    def _tool_control_scalping_position(
        self,
        action: str,
        symbol: str | None = None,
        trade_id: str | None = None,
        reason: str | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        act = str(action or "").strip().lower()
        if act not in {"hold", "exit_now", "kill_switch"}:
            return {"ok": False, "error": f"Invalid action {action!r}; expected hold|exit_now|kill_switch."}

        sym_u = str(symbol).strip().upper() if symbol else None
        tid = str(trade_id).strip() if trade_id else None
        eff_reason = str(reason or "MAAHI_COMMAND_CENTER").strip()

        if not confirmed:
            title = (
                "Confirm KILL SWITCH Activation"
                if act == "kill_switch"
                else f"Confirm Scalping {act.upper()} ({sym_u or tid or 'selected trade'})"
            )
            desc = (
                "Immediately flatten ALL open scalping paper positions and latch the kill switch."
                if act == "kill_switch"
                else f"Execute {act.upper()} on {sym_u or tid or 'active position'} (paper mode only)."
            )
            return {
                "ok": False,
                "requires_confirmation": True,
                "action_spec": {
                    "tool_name": "control_scalping_position",
                    "action": act,
                    "payload": {"action": act, "symbol": sym_u, "trade_id": tid, "reason": eff_reason},
                    "title": title,
                    "summary": desc,
                    "severity": "CRITICAL" if act == "kill_switch" else "WARNING",
                },
                "summary": f"Awaiting owner confirmation for {act.upper()}.",
            }

        mgr = self._get_scalping_manager()
        if act == "kill_switch":
            closed = mgr.trigger_kill_switch(eff_reason)
            return {
                "ok": True,
                "action": act,
                "flattened_count": len(closed),
                "closed_trades": [c.to_dict() for c in closed],
                "summary": f"KILL SWITCH executed ({eff_reason}); flattened {len(closed)} position(s).",
            }

        if not tid and sym_u:
            for t_id, t_obj in list(mgr.active_trades.items()):
                if str(getattr(t_obj, "symbol", "")).upper() == sym_u:
                    tid = t_id
                    break
        if not tid:
            return {"ok": False, "action": act, "error": f"No active scalping trade found for {sym_u or 'unspecified symbol'}."}

        res = mgr.override_hold(tid) if act == "hold" else mgr.override_exit_now(tid)
        return {
            "ok": bool(res.get("ok")),
            "action": act,
            **res,
            "summary": f"{act.upper()} executed on trade {tid}." if res.get("ok") else str(res.get("error")),
        }

    # --- Tool 9: control_variant_queue (CONFIRMATION-GATED) ---
    def _tool_control_variant_queue(
        self,
        action: str,
        payload: Mapping[str, Any] | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        act = str(action or "").strip().lower()
        if act not in {"pause", "resume", "enqueue_owner_idea"}:
            return {"ok": False, "error": f"Invalid action {action!r}; expected pause|resume|enqueue_owner_idea."}

        pl = dict(payload or {})
        if not confirmed:
            return {
                "ok": False,
                "requires_confirmation": True,
                "action_spec": {
                    "tool_name": "control_variant_queue",
                    "action": act,
                    "payload": {"action": act, "payload": pl},
                    "title": f"Confirm Variant Queue: {act.upper()}",
                    "summary": f"Update BoundedVariantQueue state via '{act}'" + (f" ({pl.get('template_id')})" if pl.get("template_id") else "."),
                    "severity": "WARNING",
                },
                "summary": f"Awaiting owner confirmation to {act} variant queue.",
            }

        vq = self._get_variant_queue()
        if act == "pause":
            snap = vq.pause()
            return {"ok": True, "action": act, "queue": snap, "summary": "Variant queue PAUSED."}
        if act == "resume":
            snap = vq.resume()
            return {"ok": True, "action": act, "queue": snap, "summary": "Variant queue RESUMED."}
        template_id = str(pl.get("template_id") or "").strip()
        if not template_id:
            return {"ok": False, "action": act, "error": "payload.template_id is required for enqueue_owner_idea."}
        job = vq.enqueue_variant(
            template_id,
            params=pl.get("params") if isinstance(pl.get("params"), Mapping) else None,
            source="owner_idea",
            use_ml=False,
            holdout_allowed=False,
        )
        return {"ok": True, "action": act, "job": job, "summary": f"Enqueued owner idea {job.get('display_name')} ({job.get('job_id')})."}

    # --- Tool 10: control_arena_champion (CONFIRMATION-GATED) ---
    def _tool_control_arena_champion(
        self,
        action: str,
        challenger_id: str | None = None,
        reason: str | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        act = str(action or "").strip().lower()
        if act not in {"approve", "rollback"}:
            return {"ok": False, "error": f"Invalid action {action!r}; expected approve|rollback."}
        eff_reason = str(reason or "OWNER_MAAHI_COMMAND").strip()

        if not confirmed:
            return {
                "ok": False,
                "requires_confirmation": True,
                "action_spec": {
                    "tool_name": "control_arena_champion",
                    "action": act,
                    "payload": {"action": act, "challenger_id": challenger_id, "reason": eff_reason},
                    "title": f"Confirm Arena Champion {act.upper()}",
                    "summary": (
                        f"Promote challenger {challenger_id} to Champion (old Champion kept 28 days in SHADOW_RETAINED)."
                        if act == "approve"
                        else "Roll back current Champion to the 28-day retained previous Champion."
                    ),
                    "severity": "CRITICAL",
                },
                "summary": f"Awaiting explicit owner confirmation for Arena Champion {act.upper()}.",
            }

        arena = self._get_arena()
        if act == "approve":
            if not challenger_id:
                return {"ok": False, "action": act, "error": "challenger_id is required to approve replacement."}
            res = arena.approve_replacement(str(challenger_id), approved_by="owner")
            return {"ok": True, "action": act, **res, "summary": f"Approved replacement: {challenger_id} is now Champion."}
        res = arena.rollback_champion(approved_by="owner", reason=eff_reason)
        return {"ok": True, "action": act, **res, "summary": f"Rolled back Champion to {res.get('restored_champion_slot_id')}."}

    def _register_all(self) -> None:
        self._register(ToolDefinition(
            name="scan_scalping_opportunities",
            description="Rank live/last-session NSE scalping setups by OFI, VWAP distance, imbalance, spread, IST window, and verdict.",
            category="read",
            requires_confirmation=False,
            parameters_schema={"top_k": "int (1..15, default 5)"},
            slash_command="/scalp",
            example="Check scalping opportunities in the market right now",
            handler=self._tool_scan_scalping_opportunities,
        ))
        self._register(ToolDefinition(
            name="get_microstructure_symbol",
            description="Fetch L1-L5 DOM depth, VWAP, POC/VAH/VAL, Session CVD, and imbalance events for an NSE symbol.",
            category="read",
            requires_confirmation=False,
            parameters_schema={"symbol": "str (e.g. RELIANCE, TCS, ITC)"},
            slash_command="/symbol",
            example="/symbol RELIANCE",
            handler=self._tool_get_microstructure_symbol,
        ))
        self._register(ToolDefinition(
            name="get_paper_arena_status",
            description="Read live PaperArena snapshot (Champion, Challengers, Coin Toss, Shadow Retained, R-metrics, readiness).",
            category="read",
            requires_confirmation=False,
            parameters_schema={},
            slash_command="/arena",
            example="Give me Paper Arena status",
            handler=self._tool_get_paper_arena_status,
        ))
        self._register(ToolDefinition(
            name="get_ceo_brief",
            description="Generate the 5-bullet grounded CEO executive desk brief (5-min TTL cache).",
            category="read",
            requires_confirmation=False,
            parameters_schema={"refresh": "bool (default false)"},
            slash_command="/brief",
            example="Give me today's CEO brief",
            handler=self._tool_get_ceo_brief,
        ))
        self._register(ToolDefinition(
            name="get_research_and_queue_status",
            description="Read Alpha R&D memo, BoundedVariantQueue (weekly quota X/10), Phase 4 v2 dev summary, and Phase 2 health.",
            category="read",
            requires_confirmation=False,
            parameters_schema={},
            slash_command="/queue",
            example="Show Alpha R&D and variant queue status",
            handler=self._tool_get_research_and_queue_status,
        ))
        self._register(ToolDefinition(
            name="get_risk_and_rms_status",
            description="Read PreTradeRMS utilization, kill-switch latches, open positions, VIX gate, and safety locks.",
            category="read",
            requires_confirmation=False,
            parameters_schema={},
            slash_command="/risk",
            example="Check risk and RMS status",
            handler=self._tool_get_risk_and_rms_status,
        ))
        self._register(ToolDefinition(
            name="get_system_health_and_services",
            description="Check systemd user services, ports :8766/:8767, LOB Parquet depth>=5%, and RAM/swap usage.",
            category="read",
            requires_confirmation=False,
            parameters_schema={},
            slash_command="/health",
            example="Why is market_feed stalled?",
            handler=self._tool_get_system_health_and_services,
        ))
        self._register(ToolDefinition(
            name="control_scalping_position",
            description="Confirmation-gated scalping override: HOLD, EXIT_NOW, or KILL_SWITCH.",
            category="control",
            requires_confirmation=True,
            parameters_schema={"action": "hold|exit_now|kill_switch", "symbol": "str|null", "trade_id": "str|null", "confirmed": "bool"},
            slash_command="/kill",
            example="/kill",
            handler=self._tool_control_scalping_position,
        ))
        self._register(ToolDefinition(
            name="control_variant_queue",
            description="Confirmation-gated variant queue control: pause, resume, or enqueue_owner_idea.",
            category="control",
            requires_confirmation=True,
            parameters_schema={"action": "pause|resume|enqueue_owner_idea", "payload": "object|null", "confirmed": "bool"},
            slash_command="/pause",
            example="/pause",
            handler=self._tool_control_variant_queue,
        ))
        self._register(ToolDefinition(
            name="control_arena_champion",
            description="Confirmation-gated PaperArena Champion approve/rollback.",
            category="control",
            requires_confirmation=True,
            parameters_schema={"action": "approve|rollback", "challenger_id": "str|null", "reason": "str|null", "confirmed": "bool"},
            slash_command="/approve",
            example="/approve SLOT-ID",
            handler=self._tool_control_arena_champion,
        ))
