"""Microstructure + Structure Feature Engineering with zero-leakage RobustZScoreNorm.

Computes:
- Multi-level Order Flow Imbalance (OFI L1..L5, Cont-Kukanov-Stoikov formulation)
- Inferred Candle Delta, Session CVD, CVD Slope, Bid/Ask Imbalance Ratio, Spread %
- Intraday VWAP distance, Volume Profile (POC, VAH, VAL) distances, Day High/Low distances
- Rolling ATR % and Volatility/Chop Regime filter (blocks 09:15-09:20 & 15:10-15:30 IST)
- Zero-leakage RobustZScoreNorm clipped to [-3, 3]
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
import math
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from trading.market_structure.microstructure_engine import NormalizedTick

IST = ZoneInfo("Asia/Kolkata")

FEATURE_NAMES_V1: tuple[str, ...] = (
    "ofi_l1",
    "ofi_l2",
    "ofi_l3",
    "ofi_l4",
    "ofi_l5",
    "ofi_l1_l5_sum",
    "ofi_l1_l5_weighted",
    "ofi_rolling_20",
    "inferred_delta",
    "session_cvd",
    "cvd_slope",
    "bid_ask_imbalance",
    "spread_pct",
    "vwap_dist_pct",
    "poc_dist_pct",
    "vah_dist_pct",
    "val_dist_pct",
    "day_high_dist_pct",
    "day_low_dist_pct",
    "atr_pct",
    "ret_1_tick",
    "ret_5_tick",
    "ret_20_tick",
)

FEATURE_NAMES_V2_MICRO: tuple[str, ...] = (
    # Fabre & Challet (2025) Order-Count & Spoofability
    "avg_bid_order_size_l1",
    "avg_ask_order_size_l1",
    "order_size_asymmetry_l1",
    "order_count_imbalance_l5",
    "cancel_to_trade_proxy",
    # Stoikov (2018) Micro-Price
    "imbalance_l1",
    "microprice",
    "microprice_vs_mid_bps",
    "microprice_ret_5_tick",
    "microprice_ret_20_tick",
    # Cont, Cucuringu & Zhang (2023) Depth-Normalized & Integrated OFI + Cross-Asset
    "norm_ofi_5s",
    "norm_ofi_15s",
    "norm_ofi_60s",
    "integrated_ofi_pc1",
    "leader_ofi_5s",
    "leader_ofi_15s",
    "leader_ofi_60s",
    # Easley, Lopez de Prado & O'Hara (2012) Volume-Clock Toxicity
    "vpin_toxicity",
    "kyle_lambda_bps",
)

FEATURE_NAMES: tuple[str, ...] = FEATURE_NAMES_V1 + FEATURE_NAMES_V2_MICRO


def is_blocked_ist_window(timestamp_ms: int) -> tuple[bool, str | None]:
    """Allow entries ONLY during 09:20-11:30 IST and 13:30-15:00 IST.

    Blocks opening noise (09:15-09:20), midday chop (11:30-13:30),
    and closing square-off (15:00-15:30).
    """
    dt = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=IST)
    hhmm = dt.hour * 60 + dt.minute
    if 9 * 60 + 20 <= hhmm < 11 * 60 + 30:
        return False, None
    if 13 * 60 + 30 <= hhmm < 15 * 60:
        return False, None
    if 9 * 60 + 15 <= hhmm < 9 * 60 + 20:
        return True, "OPEN_CHOP_0915_0920"
    if 11 * 60 + 30 <= hhmm < 13 * 60 + 30:
        return True, "MIDDAY_CHOP_1130_1330"
    if 15 * 60 <= hhmm <= 15 * 60 + 30:
        return True, "CLOSE_CHOP_1500_1530"
    return True, "OUTSIDE_SESSION_WINDOW"


class RobustZScoreNorm:
    """Zero-leakage Robust Z-Score Normalizer (median / 1.4826*MAD) clipped to [-3, 3].

    Fit strictly on training data; transform validation/test/live rows without refitting.
    """

    def __init__(self, clip: float = 3.0, eps: float = 1e-8) -> None:
        self.clip = float(clip)
        self.eps = float(eps)
        self.median_: np.ndarray | None = None
        self.scale_: np.ndarray | None = None
        self.feature_names_: list[str] | None = None

    def fit(self, X: pd.DataFrame | np.ndarray) -> "RobustZScoreNorm":
        if isinstance(X, pd.DataFrame):
            self.feature_names_ = list(X.columns)
            arr = X.to_numpy(dtype=np.float64)
        else:
            arr = np.asarray(X, dtype=np.float64)
        med = np.nanmedian(arr, axis=0)
        mad = np.nanmedian(np.abs(arr - med), axis=0)
        scale = 1.4826 * mad
        # Fallback to std if MAD is zero (e.g. sparse binary/zero-inflated features)
        zero_mask = (~np.isfinite(scale)) | (scale < self.eps)
        if np.any(zero_mask):
            std = np.nanstd(arr, axis=0)
            scale = np.where(zero_mask, np.where(std > self.eps, std, 1.0), scale)
        self.median_ = np.where(np.isfinite(med), med, 0.0)
        self.scale_ = np.where(np.isfinite(scale) & (scale > self.eps), scale, 1.0)
        return self

    def transform(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        if self.median_ is None or self.scale_ is None:
            raise RuntimeError("RobustZScoreNorm must be fitted before transform()")
        arr = X.to_numpy(dtype=np.float64) if isinstance(X, pd.DataFrame) else np.asarray(X, dtype=np.float64)
        arr = np.where(np.isfinite(arr), arr, self.median_)
        z = (arr - self.median_) / self.scale_
        return np.clip(z, -self.clip, self.clip)

    def fit_transform(self, X: pd.DataFrame | np.ndarray) -> np.ndarray:
        return self.fit(X).transform(X)

    def to_dict(self) -> dict[str, Any]:
        return {
            "clip": self.clip,
            "eps": self.eps,
            "median": self.median_.tolist() if self.median_ is not None else None,
            "scale": self.scale_.tolist() if self.scale_ is not None else None,
            "feature_names": self.feature_names_,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "RobustZScoreNorm":
        obj = cls(clip=float(payload.get("clip", 3.0)), eps=float(payload.get("eps", 1e-8)))
        if payload.get("median") is not None:
            obj.median_ = np.asarray(payload["median"], dtype=np.float64)
        if payload.get("scale") is not None:
            obj.scale_ = np.asarray(payload["scale"], dtype=np.float64)
        obj.feature_names_ = list(payload["feature_names"]) if payload.get("feature_names") else None
        return obj


@dataclass
class _SymbolMicroState:
    """Per-symbol incremental O(1) microstructure state for <50ms live inference."""

    prev_bids: list[tuple[float, float]] = field(default_factory=lambda: [(0.0, 0.0)] * 5)
    prev_asks: list[tuple[float, float]] = field(default_factory=lambda: [(0.0, 0.0)] * 5)
    has_prev_book: bool = False
    prev_ltp: float = 0.0
    prev_vtt: float | None = None
    prev_total_depth_q: float | None = None
    last_trade_sign: int = 1

    cum_pv: float = 0.0
    cum_vol: float = 0.0
    session_cvd: float = 0.0
    day_high: float = 0.0
    day_low: float = 0.0

    ofi_hist: deque[float] = field(default_factory=lambda: deque(maxlen=20))
    cvd_hist: deque[float] = field(default_factory=lambda: deque(maxlen=20))
    ltp_hist: deque[float] = field(default_factory=lambda: deque(maxlen=25))
    microprice_hist: deque[float] = field(default_factory=lambda: deque(maxlen=25))
    tr_hist: deque[float] = field(default_factory=lambda: deque(maxlen=14))
    depth_q_hist: deque[float] = field(default_factory=lambda: deque(maxlen=20))
    cancel_proxy_hist: deque[float] = field(default_factory=lambda: deque(maxlen=20))
    norm_ofi_ts_hist: deque[tuple[int, float]] = field(default_factory=lambda: deque(maxlen=2000))
    kyle_dp_hist: deque[float] = field(default_factory=lambda: deque(maxlen=20))
    kyle_sv_hist: deque[float] = field(default_factory=lambda: deque(maxlen=20))
    vpin_cur_buy: float = 0.0
    vpin_cur_sell: float = 0.0
    vpin_buckets: deque[float] = field(default_factory=lambda: deque(maxlen=10))
    vol_profile: dict[float, float] = field(default_factory=lambda: defaultdict(float))
    current_session_date: str | None = None


class PCAIntegratedOFIFitter:
    """Zero-leakage L1-normalized 1st Principal Component fitter for multi-level OFI.

    Fit strictly on training normalized OFI matrix ``(N, 5)``; transforms live or
    out-of-sample normalized OFI vectors without refitting.
    """

    def __init__(self, weights: Sequence[float] | None = None) -> None:
        if weights is not None:
            w = np.asarray(weights, dtype=np.float64)
            s = float(np.sum(np.abs(w)))
            self.weights_: np.ndarray = (w / s) if s > 0 else np.full(5, 0.2, dtype=np.float64)
        else:
            self.weights_ = np.full(5, 0.2, dtype=np.float64)

    def fit(self, norm_ofi_matrix: np.ndarray) -> "PCAIntegratedOFIFitter":
        arr = np.asarray(norm_ofi_matrix, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] != 5 or arr.shape[0] < 2:
            self.weights_ = np.full(5, 0.2, dtype=np.float64)
            return self
        arr = np.where(np.isfinite(arr), arr, 0.0)
        centered = arr - np.mean(arr, axis=0, keepdims=True)
        cov = np.cov(centered, rowvar=False)
        if not np.all(np.isfinite(cov)):
            self.weights_ = np.full(5, 0.2, dtype=np.float64)
            return self
        eigvals, eigvecs = np.linalg.eigh(cov)
        pc1 = eigvecs[:, int(np.argmax(eigvals))]
        if np.sum(pc1) < 0:
            pc1 = -pc1
        l1 = float(np.sum(np.abs(pc1)))
        self.weights_ = (pc1 / l1) if l1 > 1e-12 else np.full(5, 0.2, dtype=np.float64)
        return self

    def transform_one(self, norm_ofi_levels: Sequence[float]) -> float:
        vec = np.asarray(norm_ofi_levels, dtype=np.float64)
        vec = np.where(np.isfinite(vec), vec, 0.0)
        return float(np.dot(vec, self.weights_))

    def to_list(self) -> list[float]:
        return self.weights_.tolist()


class CrossAssetOFIBroadcaster:
    """Thread-safe backward-aligned leader OFI broadcaster (Nifty Futures / Index proxy)."""

    def __init__(self, maxlen: int = 5000) -> None:
        self._history: deque[tuple[int, float]] = deque(maxlen=maxlen)

    def record_leader(self, timestamp_ms: int, integrated_ofi_pc1: float) -> None:
        ts = int(timestamp_ms)
        val = float(integrated_ofi_pc1)
        if not math.isfinite(val):
            return
        if self._history and ts < self._history[-1][0]:
            return
        self._history.append((ts, val))

    def query_lagged_windows(self, as_of_ms: int) -> tuple[float, float, float]:
        """Return backward-aligned (leader_ofi_5s, leader_ofi_15s, leader_ofi_60s) for ts <= as_of_ms."""
        if not self._history:
            return 0.0, 0.0, 0.0
        ts = int(as_of_ms)
        c5 = c15 = c60 = 0.0
        for h_ts, h_val in reversed(self._history):
            if h_ts > ts:
                continue
            age_ms = ts - h_ts
            if age_ms > 60_000:
                break
            c60 += h_val
            if age_ms <= 15_000:
                c15 += h_val
            if age_ms <= 5_000:
                c5 += h_val
        return float(c5), float(c15), float(c60)


class MicrostructureFeatureExtractor:
    """Stateful O(1)-per-tick feature extractor for live inference & offline batching."""

    def __init__(
        self,
        tick_bin_size: float = 0.5,
        *,
        vpin_bucket_volume: float = 5000.0,
        pca_fitter: PCAIntegratedOFIFitter | None = None,
        leader_broadcaster: CrossAssetOFIBroadcaster | None = None,
        leader_symbols: Sequence[str] = ("NIFTY 50", "NSE_INDEX|NIFTY 50", "NIFTY_FUT"),
    ) -> None:
        self.tick_bin_size = max(0.05, float(tick_bin_size))
        self.vpin_bucket_volume = max(1.0, float(vpin_bucket_volume))
        self.pca_fitter = pca_fitter or PCAIntegratedOFIFitter()
        self.leader_broadcaster = leader_broadcaster or CrossAssetOFIBroadcaster()
        self.leader_symbols = {s.strip().upper() for s in leader_symbols}
        self._states: dict[str, _SymbolMicroState] = {}

    def _get_state(self, symbol: str, timestamp_ms: int) -> _SymbolMicroState:
        sym = symbol.strip().upper()
        date_str = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=IST).strftime("%Y-%m-%d")
        st = self._states.get(sym)
        if st is None or st.current_session_date != date_str:
            st = _SymbolMicroState(current_session_date=date_str)
            self._states[sym] = st
        return st

    def _classify_sign(self, st: _SymbolMicroState, ltp: float, bid1: float, ask1: float) -> int:
        if bid1 > 0 and ask1 > 0 and ask1 >= bid1:
            mid = 0.5 * (bid1 + ask1)
            if ltp >= ask1:
                st.last_trade_sign = 1
                return 1
            if ltp <= bid1:
                st.last_trade_sign = -1
                return -1
            if ltp > mid:
                st.last_trade_sign = 1
                return 1
            if ltp < mid:
                st.last_trade_sign = -1
                return -1
        if st.prev_ltp > 0:
            if ltp > st.prev_ltp:
                st.last_trade_sign = 1
            elif ltp < st.prev_ltp:
                st.last_trade_sign = -1
        return st.last_trade_sign

    def _compute_vp_levels(self, st: _SymbolMicroState, fallback_price: float) -> tuple[float, float, float]:
        if not st.vol_profile:
            return fallback_price, fallback_price, fallback_price
        poc = max(st.vol_profile.items(), key=lambda kv: kv[1])[0]
        total_v = sum(st.vol_profile.values())
        if total_v <= 0:
            return poc, poc, poc
        target_v = 0.70 * total_v
        sorted_bins = sorted(st.vol_profile.keys())
        poc_idx = sorted_bins.index(poc)
        lo = hi = poc_idx
        acc = st.vol_profile[poc]
        while acc < target_v and (lo > 0 or hi < len(sorted_bins) - 1):
            v_left = st.vol_profile[sorted_bins[lo - 1]] if lo > 0 else -1.0
            v_right = st.vol_profile[sorted_bins[hi + 1]] if hi < len(sorted_bins) - 1 else -1.0
            if v_right >= v_left:
                hi += 1
                acc += max(0.0, v_right)
            else:
                lo -= 1
                acc += max(0.0, v_left)
        return poc, sorted_bins[hi], sorted_bins[lo]

    def process_tick(self, tick: NormalizedTick) -> dict[str, Any]:
        """Extract microstructure feature dict + regime gate for a single NormalizedTick."""
        st = self._get_state(tick.symbol, tick.timestamp_ms)
        ltp = float(tick.ltp)

        # Effective trade volume from delta(VTT) when available, else LTQ
        if tick.vtt is not None and st.prev_vtt is not None and tick.vtt >= st.prev_vtt:
            trade_qty = max(float(tick.ltq), float(tick.vtt - st.prev_vtt))
        else:
            trade_qty = max(0.0, float(tick.ltq))
        if tick.vtt is not None:
            st.prev_vtt = float(tick.vtt)

        bids_5 = [(float(tick.bids[i].price), float(tick.bids[i].qty)) if i < len(tick.bids) else (0.0, 0.0) for i in range(5)]
        asks_5 = [(float(tick.asks[i].price), float(tick.asks[i].qty)) if i < len(tick.asks) else (0.0, 0.0) for i in range(5)]
        bids_o5 = [int(tick.bids[i].orders) if i < len(tick.bids) else 0 for i in range(5)]
        asks_o5 = [int(tick.asks[i].orders) if i < len(tick.asks) else 0 for i in range(5)]

        bid1_p, bid1_q = bids_5[0]
        ask1_p, ask1_q = asks_5[0]
        bid1_o = bids_o5[0]
        ask1_o = asks_o5[0]
        mid = 0.5 * (bid1_p + ask1_p) if (bid1_p > 0 and ask1_p > 0) else ltp
        spread_pct = ((ask1_p - bid1_p) / mid) if (bid1_p > 0 and ask1_p > 0 and mid > 0) else 0.0

        # Fabre & Challet (2025) Order-Count & Spoofability Features
        eps = 1e-8
        avg_bid_order_size_l1 = float(bid1_q / max(bid1_o, 1))
        avg_ask_order_size_l1 = float(ask1_q / max(ask1_o, 1))
        order_size_asymmetry_l1 = float(
            math.log((avg_bid_order_size_l1 + eps) / (avg_ask_order_size_l1 + eps))
        )
        sum_bid_o5 = sum(bids_o5)
        sum_ask_o5 = sum(asks_o5)
        order_count_imbalance_l5 = float(
            (sum_bid_o5 - sum_ask_o5) / max(sum_bid_o5 + sum_ask_o5, 1)
        )

        # Stoikov (2018) Micro-Price
        imbalance_l1 = float(bid1_q / max(bid1_q + ask1_q, eps)) if (bid1_q + ask1_q) > 0 else 0.5
        if bid1_p > 0 and ask1_p > 0:
            microprice = float(imbalance_l1 * ask1_p + (1.0 - imbalance_l1) * bid1_p)
        else:
            microprice = float(mid)
        microprice_vs_mid_bps = float(((microprice - mid) / max(mid, eps)) * 10000.0)
        st.microprice_hist.append(microprice)
        microprice_ret_5 = (
            ((microprice - st.microprice_hist[-6]) / st.microprice_hist[-6])
            if len(st.microprice_hist) >= 6 and st.microprice_hist[-6] > 0
            else 0.0
        )
        microprice_ret_20 = (
            ((microprice - st.microprice_hist[-21]) / st.microprice_hist[-21])
            if len(st.microprice_hist) >= 21 and st.microprice_hist[-21] > 0
            else 0.0
        )

        # Multi-Level Order Flow Imbalance (L1..L5)
        ofi_levels = [0.0] * 5
        if st.has_prev_book:
            for i in range(5):
                bp, bq = bids_5[i]
                pbp, pbq = st.prev_bids[i]
                ap, aq = asks_5[i]
                pap, paq = st.prev_asks[i]

                e_bid = (bq if bp >= pbp else 0.0) - (pbq if bp <= pbp else 0.0)
                e_ask = (aq if ap <= pap else 0.0) - (paq if ap >= pap else 0.0)
                ofi_levels[i] = e_bid - e_ask

        st.prev_bids = bids_5
        st.prev_asks = asks_5
        st.has_prev_book = True

        ofi_sum = float(sum(ofi_levels))
        weights = (1.0, 0.5, 0.33, 0.25, 0.20)
        ofi_weighted = float(sum(w * v for w, v in zip(weights, ofi_levels)))
        st.ofi_hist.append(ofi_weighted)
        ofi_rolling_20 = float(sum(st.ofi_hist))

        # Inferred trade sign, delta, and session CVD
        sign = self._classify_sign(st, ltp, bid1_p, ask1_p)
        inferred_delta = float(sign) * trade_qty
        st.session_cvd += inferred_delta
        st.cvd_hist.append(st.session_cvd)
        if len(st.cvd_hist) >= 2:
            cvd_slope = (st.cvd_hist[-1] - st.cvd_hist[0]) / float(len(st.cvd_hist) - 1)
        else:
            cvd_slope = 0.0

        # Bid/Ask Imbalance Ratio across L1..L5
        total_bid_q = sum(q for _, q in bids_5)
        total_ask_q = sum(q for _, q in asks_5)
        denom_q = total_bid_q + total_ask_q
        bid_ask_imbalance = ((total_bid_q - total_ask_q) / denom_q) if denom_q > 0 else 0.0

        # Cancel-to-trade proxy: rolling ratio of L1-L5 depth decreases not explained by trade_qty
        if st.prev_total_depth_q is not None:
            depth_drop = max(0.0, st.prev_total_depth_q - denom_q - trade_qty)
            st.cancel_proxy_hist.append(depth_drop / max(trade_qty + 1.0, 1.0))
        st.prev_total_depth_q = denom_q
        cancel_to_trade_proxy = (
            float(sum(st.cancel_proxy_hist) / len(st.cancel_proxy_hist))
            if st.cancel_proxy_hist
            else 0.0
        )

        # Depth-Normalized Multi-Horizon & PCA Integrated OFI (Cont, Cucuringu & Zhang 2023)
        st.depth_q_hist.append(max(denom_q / 10.0, 1.0))
        q_m_h = max(float(sum(st.depth_q_hist) / len(st.depth_q_hist)), 1.0)
        norm_ofi_levels = [v / q_m_h for v in ofi_levels]
        norm_ofi_sum = float(sum(norm_ofi_levels))
        ts_ms = int(tick.timestamp_ms)
        st.norm_ofi_ts_hist.append((ts_ms, norm_ofi_sum))
        norm_ofi_5s = norm_ofi_15s = norm_ofi_60s = 0.0
        for h_ts, h_val in reversed(st.norm_ofi_ts_hist):
            age_ms = ts_ms - h_ts
            if age_ms > 60_000:
                break
            if age_ms >= 0:
                norm_ofi_60s += h_val
                if age_ms <= 15_000:
                    norm_ofi_15s += h_val
                if age_ms <= 5_000:
                    norm_ofi_5s += h_val
        integrated_ofi_pc1 = self.pca_fitter.transform_one(norm_ofi_levels)
        sym_upper = tick.symbol.strip().upper()
        if sym_upper in self.leader_symbols:
            self.leader_broadcaster.record_leader(ts_ms, integrated_ofi_pc1)
            leader_ofi_5s, leader_ofi_15s, leader_ofi_60s = norm_ofi_5s, norm_ofi_15s, norm_ofi_60s
        else:
            leader_ofi_5s, leader_ofi_15s, leader_ofi_60s = self.leader_broadcaster.query_lagged_windows(ts_ms)

        # Volume-Clock Flow Toxicity: VPIN & Kyle's Lambda (Easley, Lopez de Prado & O'Hara 2012)
        if trade_qty > 0:
            if sign > 0:
                st.vpin_cur_buy += trade_qty
            else:
                st.vpin_cur_sell += trade_qty
            while (st.vpin_cur_buy + st.vpin_cur_sell) >= self.vpin_bucket_volume:
                tot = st.vpin_cur_buy + st.vpin_cur_sell
                scale = self.vpin_bucket_volume / tot
                b_vol = st.vpin_cur_buy * scale
                s_vol = st.vpin_cur_sell * scale
                st.vpin_buckets.append(abs(b_vol - s_vol) / self.vpin_bucket_volume)
                st.vpin_cur_buy -= b_vol
                st.vpin_cur_sell -= s_vol
        vpin_toxicity = float(sum(st.vpin_buckets) / len(st.vpin_buckets)) if st.vpin_buckets else 0.0

        if st.prev_ltp > 0 and trade_qty > 0:
            dp_bps = ((ltp - st.prev_ltp) / st.prev_ltp) * 10000.0
            st.kyle_dp_hist.append(dp_bps)
            st.kyle_sv_hist.append(inferred_delta)
        if len(st.kyle_sv_hist) >= 3:
            sv_arr = np.asarray(st.kyle_sv_hist, dtype=np.float64)
            dp_arr = np.asarray(st.kyle_dp_hist, dtype=np.float64)
            sv_var = float(np.var(sv_arr))
            if sv_var > 1e-8:
                sv_cov = float(np.mean((dp_arr - np.mean(dp_arr)) * (sv_arr - np.mean(sv_arr))))
                kyle_lambda_bps = float(sv_cov / sv_var)
            else:
                kyle_lambda_bps = 0.0
        else:
            kyle_lambda_bps = 0.0

        # Intraday VWAP & Volume Profile
        if trade_qty > 0:
            st.cum_pv += ltp * trade_qty
            st.cum_vol += trade_qty
            bin_p = round(ltp / self.tick_bin_size) * self.tick_bin_size
            st.vol_profile[bin_p] += trade_qty

        vwap = float(tick.vwap_hint) if (tick.vwap_hint and tick.vwap_hint > 0) else (
            (st.cum_pv / st.cum_vol) if st.cum_vol > 0 else ltp
        )
        poc, vah, val = self._compute_vp_levels(st, ltp)

        if st.day_high <= 0 or ltp > st.day_high:
            st.day_high = ltp
        if st.day_low <= 0 or ltp < st.day_low:
            st.day_low = ltp

        # True range / ATR %
        if st.prev_ltp > 0:
            tr = abs(ltp - st.prev_ltp) / st.prev_ltp
            st.tr_hist.append(tr)
        atr_pct = float(sum(st.tr_hist) / len(st.tr_hist)) if st.tr_hist else 0.0015

        st.ltp_hist.append(ltp)
        ret_1 = ((ltp - st.ltp_hist[-2]) / st.ltp_hist[-2]) if len(st.ltp_hist) >= 2 and st.ltp_hist[-2] > 0 else 0.0
        ret_5 = ((ltp - st.ltp_hist[-6]) / st.ltp_hist[-6]) if len(st.ltp_hist) >= 6 and st.ltp_hist[-6] > 0 else 0.0
        ret_20 = ((ltp - st.ltp_hist[-21]) / st.ltp_hist[-21]) if len(st.ltp_hist) >= 21 and st.ltp_hist[-21] > 0 else 0.0
        st.prev_ltp = ltp

        blocked_time, block_reason = is_blocked_ist_window(tick.timestamp_ms)
        chop_blocked = blocked_time or (spread_pct > 0.0035)
        if not blocked_time and spread_pct > 0.0035:
            block_reason = "WIDE_SPREAD_CHOP"

        features = {
            "ofi_l1": ofi_levels[0],
            "ofi_l2": ofi_levels[1],
            "ofi_l3": ofi_levels[2],
            "ofi_l4": ofi_levels[3],
            "ofi_l5": ofi_levels[4],
            "ofi_l1_l5_sum": ofi_sum,
            "ofi_l1_l5_weighted": ofi_weighted,
            "ofi_rolling_20": ofi_rolling_20,
            "inferred_delta": inferred_delta,
            "session_cvd": st.session_cvd,
            "cvd_slope": cvd_slope,
            "bid_ask_imbalance": bid_ask_imbalance,
            "spread_pct": spread_pct,
            "vwap_dist_pct": (ltp - vwap) / vwap if vwap > 0 else 0.0,
            "poc_dist_pct": (ltp - poc) / ltp if ltp > 0 else 0.0,
            "vah_dist_pct": (ltp - vah) / ltp if ltp > 0 else 0.0,
            "val_dist_pct": (ltp - val) / ltp if ltp > 0 else 0.0,
            "day_high_dist_pct": (st.day_high - ltp) / ltp if ltp > 0 else 0.0,
            "day_low_dist_pct": (ltp - st.day_low) / ltp if ltp > 0 else 0.0,
            "atr_pct": atr_pct,
            "ret_1_tick": ret_1,
            "ret_5_tick": ret_5,
            "ret_20_tick": ret_20,
            "avg_bid_order_size_l1": avg_bid_order_size_l1,
            "avg_ask_order_size_l1": avg_ask_order_size_l1,
            "order_size_asymmetry_l1": order_size_asymmetry_l1,
            "order_count_imbalance_l5": order_count_imbalance_l5,
            "cancel_to_trade_proxy": cancel_to_trade_proxy,
            "imbalance_l1": imbalance_l1,
            "microprice": microprice,
            "microprice_vs_mid_bps": microprice_vs_mid_bps,
            "microprice_ret_5_tick": microprice_ret_5,
            "microprice_ret_20_tick": microprice_ret_20,
            "norm_ofi_5s": norm_ofi_5s,
            "norm_ofi_15s": norm_ofi_15s,
            "norm_ofi_60s": norm_ofi_60s,
            "integrated_ofi_pc1": integrated_ofi_pc1,
            "leader_ofi_5s": leader_ofi_5s,
            "leader_ofi_15s": leader_ofi_15s,
            "leader_ofi_60s": leader_ofi_60s,
            "vpin_toxicity": vpin_toxicity,
            "kyle_lambda_bps": kyle_lambda_bps,
        }

        return {
            "timestamp_ms": tick.timestamp_ms,
            "symbol": tick.symbol.strip().upper(),
            "ltp": ltp,
            "bid1": bid1_p if bid1_p > 0 else ltp,
            "ask1": ask1_p if ask1_p > 0 else ltp,
            "vwap": vwap,
            "poc": poc,
            "vah": vah,
            "val": val,
            "atr_pct": atr_pct,
            "regime_blocked": chop_blocked,
            "block_reason": block_reason,
            "features": features,
        }


def build_feature_dataframe(ticks: Sequence[NormalizedTick]) -> pd.DataFrame:
    """Convert a chronological sequence of NormalizedTick into a feature DataFrame."""
    extractor = MicrostructureFeatureExtractor()
    rows: list[dict[str, Any]] = []
    for tick in ticks:
        out = extractor.process_tick(tick)
        row = {
            "timestamp_ms": out["timestamp_ms"],
            "symbol": out["symbol"],
            "ltp": out["ltp"],
            "bid1": out["bid1"],
            "ask1": out["ask1"],
            "atr_pct": out["atr_pct"],
            "regime_blocked": out["regime_blocked"],
            "block_reason": out["block_reason"],
        }
        row.update(out["features"])
        rows.append(row)
    return pd.DataFrame(rows)


def explain_top_reasons(features: Mapping[str, float], side: str, top_k: int = 3) -> list[str]:
    """Generate human-readable top 2-3 microstructure reasons for an entry."""
    candidates: list[tuple[float, str]] = []
    ofi_w = float(features.get("ofi_l1_l5_weighted", 0.0))
    imb = float(features.get("bid_ask_imbalance", 0.0))
    cvd_s = float(features.get("cvd_slope", 0.0))
    vwap_d = float(features.get("vwap_dist_pct", 0.0))
    poc_d = float(features.get("poc_dist_pct", 0.0))

    if (side == "BUY" and ofi_w > 0) or (side == "SHORT" and ofi_w < 0):
        candidates.append((abs(ofi_w), f"L1-L5 OFI {'buy' if ofi_w > 0 else 'sell'} pressure ({ofi_w:+.1f})"))
    if (side == "BUY" and imb > 0.05) or (side == "SHORT" and imb < -0.05):
        candidates.append((abs(imb) * 100.0, f"Book imbalance {imb * 100:+.1f}%"))
    if (side == "BUY" and cvd_s > 0) or (side == "SHORT" and cvd_s < 0):
        candidates.append((abs(cvd_s), f"CVD slope {'rising' if cvd_s > 0 else 'falling'} ({cvd_s:+.1f})"))
    if abs(vwap_d) > 0.0002:
        candidates.append((abs(vwap_d) * 1000.0, f"VWAP dist {vwap_d * 100:+.2f}%"))
    if abs(poc_d) > 0.0002:
        candidates.append((abs(poc_d) * 800.0, f"VP POC dist {poc_d * 100:+.2f}%"))

    candidates.sort(key=lambda x: x[0], reverse=True)
    reasons = [text for _, text in candidates[:top_k]]
    if not reasons:
        reasons = [f"Microstructure momentum alignment ({side})"]
    return reasons
