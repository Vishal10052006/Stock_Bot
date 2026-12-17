"""Research-backed quantitative trading strategies implementing BaseStrategy."""

from __future__ import annotations

from abc import ABC, abstractmethod
import math

import numpy as np
import pandas as pd

from stockbot.models import MarketSnapshot, SignalType, StrategyResponse, format_generated_by


def _compute_atr(bars: pd.DataFrame, period: int = 14) -> float:
    """Compute causal Wilder/rolling ATR from OHLCV bars."""
    if len(bars) < 2:
        return max(float(bars["high"].iloc[-1] - bars["low"].iloc[-1]), float(bars["close"].iloc[-1]) * 0.005)
    high = bars["high"].astype(float)
    low = bars["low"].astype(float)
    prev_close = bars["close"].astype(float).shift(1)
    tr = pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    atr = tr.rolling(min(period, len(tr)), min_periods=1).mean().iloc[-1]
    if pd.isna(atr) or atr <= 0:
        return float(bars["close"].iloc[-1]) * 0.005
    return float(atr)


class BaseStrategy(ABC):
    """Common interface for all quantitative strategies in StockBot."""

    strategy_name: str
    source_paper: str

    @abstractmethod
    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResponse:
        """Evaluate the market snapshot and return an attributed StrategyResponse."""

    def _build_response(
        self,
        snapshot: MarketSnapshot,
        *,
        signal: SignalType,
        confidence: float,
        entry_price: float | None,
        stop_loss: float | None,
        take_profit: float | None,
        reason: str,
    ) -> StrategyResponse:
        return StrategyResponse(
            symbol=snapshot.symbol,
            timestamp=snapshot.resolved_timestamp(),
            strategy_name=self.strategy_name,
            source_paper=self.source_paper,
            signal=signal,
            confidence=confidence,
            entry_price=round(entry_price, 4) if entry_price is not None else None,
            stop_loss=round(stop_loss, 4) if stop_loss is not None else None,
            take_profit=round(take_profit, 4) if take_profit is not None else None,
            reason=reason,
            generated_by=format_generated_by(self.strategy_name, self.source_paper),
        )

    def _hold(self, snapshot: MarketSnapshot, reason: str, *, confidence: float = 0.0) -> StrategyResponse:
        last_close = (
            float(snapshot.bars["close"].iloc[-1])
            if isinstance(snapshot.bars, pd.DataFrame) and not snapshot.bars.empty
            else None
        )
        return self._build_response(
            snapshot,
            signal="HOLD",
            confidence=confidence,
            entry_price=last_close,
            stop_loss=None,
            take_profit=None,
            reason=reason,
        )


class OpeningRangeBreakoutStrategy(BaseStrategy):
    """Opening Range Breakout (ORB) with volume confirmation and ATR 2R risk/reward."""

    strategy_name = "Opening Range Breakout (ORB)"
    source_paper = "Zarattini & Aziz (2023)"

    def __init__(
        self,
        *,
        opening_bars: int = 15,
        volume_multiplier: float = 1.2,
        atr_period: int = 14,
        sl_atr_mult: float = 1.5,
        rr_ratio: float = 2.0,
    ) -> None:
        self.opening_bars = opening_bars
        self.volume_multiplier = volume_multiplier
        self.atr_period = atr_period
        self.sl_atr_mult = sl_atr_mult
        self.rr_ratio = rr_ratio

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResponse:
        bars = snapshot.bars
        if bars is None or len(bars) <= self.opening_bars:
            return self._hold(snapshot, f"Insufficient bars for {self.opening_bars}-bar opening range.")

        or_slice = bars.iloc[: self.opening_bars]
        or_high = float(or_slice["high"].max())
        or_low = float(or_slice["low"].min())
        avg_or_vol = float(or_slice["volume"].mean())

        last_close = float(bars["close"].iloc[-1])
        last_vol = float(bars["volume"].iloc[-1])
        vol_ok = avg_or_vol <= 0 or last_vol >= self.volume_multiplier * avg_or_vol
        atr = _compute_atr(bars, self.atr_period)
        risk = max(self.sl_atr_mult * atr, last_close * 0.002)

        if last_close > or_high and vol_ok:
            stretch = (last_close - or_high) / max(atr, 1e-6)
            conf = min(0.95, 0.60 + 0.15 * min(stretch, 2.0))
            return self._build_response(
                snapshot,
                signal="BUY",
                confidence=conf,
                entry_price=last_close,
                stop_loss=last_close - risk,
                take_profit=last_close + self.rr_ratio * risk,
                reason=f"Breakout above OR high ({or_high:.2f}) with volume {last_vol:.0f} >= {self.volume_multiplier:.1f}x avg.",
            )

        if last_close < or_low and vol_ok:
            stretch = (or_low - last_close) / max(atr, 1e-6)
            conf = min(0.95, 0.60 + 0.15 * min(stretch, 2.0))
            return self._build_response(
                snapshot,
                signal="SELL",
                confidence=conf,
                entry_price=last_close,
                stop_loss=last_close + risk,
                take_profit=last_close - self.rr_ratio * risk,
                reason=f"Breakdown below OR low ({or_low:.2f}) with volume {last_vol:.0f} >= {self.volume_multiplier:.1f}x avg.",
            )

        return self._hold(
            snapshot,
            f"Price ({last_close:.2f}) inside OR [{or_low:.2f}, {or_high:.2f}] or volume unconfirmed.",
            confidence=0.20,
        )


class VWAPTrendFollowingStrategy(BaseStrategy):
    """Cumulative intraday VWAP trend-following with slope and buffer band."""

    strategy_name = "VWAP Trend-Following"
    source_paper = "Zarattini & Aziz (2023)"

    def __init__(
        self,
        *,
        band_pct: float = 0.0015,
        max_band_pct: float | None = None,
        slope_lookback: int = 5,
        atr_period: int = 14,
        sl_atr_mult: float = 1.5,
        rr_ratio: float = 2.0,
    ) -> None:
        self.band_pct = band_pct
        self.max_band_pct = max_band_pct
        self.slope_lookback = slope_lookback
        self.atr_period = atr_period
        self.sl_atr_mult = sl_atr_mult
        self.rr_ratio = rr_ratio

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResponse:
        bars = snapshot.bars
        if bars is None or len(bars) < self.slope_lookback + 2:
            return self._hold(snapshot, "Insufficient bars to compute VWAP slope.")

        tp = (bars["high"].astype(float) + bars["low"].astype(float) + bars["close"].astype(float)) / 3.0
        vol = bars["volume"].astype(float).clip(lower=0.0)
        cum_vol = vol.cumsum().replace(0.0, np.nan)
        vwap = (tp * vol).cumsum() / cum_vol
        if vwap.isna().iloc[-1] or vwap.isna().iloc[-1 - self.slope_lookback]:
            return self._hold(snapshot, "Zero cumulative volume for VWAP calculation.")

        cur_vwap = float(vwap.iloc[-1])
        prev_vwap = float(vwap.iloc[-1 - self.slope_lookback])
        slope = cur_vwap - prev_vwap
        last_close = float(bars["close"].iloc[-1])
        atr = _compute_atr(bars, self.atr_period)
        risk = max(self.sl_atr_mult * atr, last_close * 0.002)

        upper_band = cur_vwap * (1.0 + self.band_pct)
        lower_band = cur_vwap * (1.0 - self.band_pct)
        max_upper = cur_vwap * (1.0 + self.max_band_pct) if self.max_band_pct is not None else float("inf")
        max_lower = cur_vwap * (1.0 - self.max_band_pct) if self.max_band_pct is not None else 0.0

        if upper_band < last_close <= max_upper and slope > 0:
            dist_pct = (last_close - cur_vwap) / cur_vwap
            conf = min(0.92, 0.58 + min(dist_pct * 30.0, 0.34))
            return self._build_response(
                snapshot,
                signal="BUY",
                confidence=conf,
                entry_price=last_close,
                stop_loss=last_close - risk,
                take_profit=last_close + self.rr_ratio * risk,
                reason=f"Price ({last_close:.2f}) holding above rising VWAP ({cur_vwap:.2f}, slope +{slope:.2f}).",
            )

        if max_lower <= last_close < lower_band and slope < 0:
            dist_pct = (cur_vwap - last_close) / cur_vwap
            conf = min(0.92, 0.58 + min(dist_pct * 30.0, 0.34))
            return self._build_response(
                snapshot,
                signal="SELL",
                confidence=conf,
                entry_price=last_close,
                stop_loss=last_close + risk,
                take_profit=last_close - self.rr_ratio * risk,
                reason=f"Price ({last_close:.2f}) holding below falling VWAP ({cur_vwap:.2f}, slope {slope:.2f}).",
            )

        return self._hold(
            snapshot,
            f"Price ({last_close:.2f}) near VWAP ({cur_vwap:.2f}) or slope ({slope:+.2f}) not aligned.",
            confidence=0.15,
        )


class IntradayMomentumNoiseBandStrategy(BaseStrategy):
    """Volatility-adjusted noise-band breakout aligned with first-30-minute return direction."""

    strategy_name = "Intraday Momentum (Noise-Band Breakout)"
    source_paper = "Gao et al. (2018); Zarattini, Aziz, & Barbon (2024)"

    def __init__(
        self,
        *,
        first_30m_bars: int = 6,
        band_sigma_mult: float = 1.0,
        trail_atr_mult: float = 1.5,
        rr_ratio: float = 2.0,
        atr_period: int = 14,
    ) -> None:
        self.first_30m_bars = first_30m_bars
        self.band_sigma_mult = band_sigma_mult
        self.trail_atr_mult = trail_atr_mult
        self.rr_ratio = rr_ratio
        self.atr_period = atr_period

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResponse:
        bars = snapshot.bars
        if bars is None or len(bars) <= self.first_30m_bars + 2:
            return self._hold(snapshot, "Insufficient bars for 30-minute momentum & noise bands.")

        closes = bars["close"].astype(float)
        session_open = float(bars["open"].iloc[0])
        if session_open <= 0:
            return self._hold(snapshot, "Invalid session open price.")

        first_30m_close = float(closes.iloc[self.first_30m_bars - 1])
        ret_30m = (first_30m_close - session_open) / session_open

        bar_rets = closes.pct_change().dropna()
        sigma = float(bar_rets.std(ddof=0)) if len(bar_rets) >= 2 else 0.002
        sigma = max(sigma, 0.001)
        band_offset = self.band_sigma_mult * sigma * math.sqrt(self.first_30m_bars)
        upper_band = session_open * (1.0 + band_offset)
        lower_band = session_open * (1.0 - band_offset)

        last_close = float(closes.iloc[-1])
        atr = _compute_atr(bars, self.atr_period)
        trail_dist = max(self.trail_atr_mult * atr, last_close * 0.002)

        if last_close > upper_band and ret_30m > 0:
            conf = min(0.93, 0.60 + min(abs(ret_30m) * 25.0, 0.33))
            return self._build_response(
                snapshot,
                signal="BUY",
                confidence=conf,
                entry_price=last_close,
                stop_loss=last_close - trail_dist,
                take_profit=last_close + self.rr_ratio * trail_dist,
                reason=(
                    f"Upper noise-band breakout ({last_close:.2f} > {upper_band:.2f}) "
                    f"aligned with +30m return ({ret_30m * 100:+.2f}%)."
                ),
            )

        if last_close < lower_band and ret_30m < 0:
            conf = min(0.93, 0.60 + min(abs(ret_30m) * 25.0, 0.33))
            return self._build_response(
                snapshot,
                signal="SELL",
                confidence=conf,
                entry_price=last_close,
                stop_loss=last_close + trail_dist,
                take_profit=last_close - self.rr_ratio * trail_dist,
                reason=(
                    f"Lower noise-band breakdown ({last_close:.2f} < {lower_band:.2f}) "
                    f"aligned with -30m return ({ret_30m * 100:+.2f}%)."
                ),
            )

        return self._hold(
            snapshot,
            f"Price ({last_close:.2f}) within noise bands [{lower_band:.2f}, {upper_band:.2f}] or 30m return unaligned.",
            confidence=0.15,
        )


class StatisticalArbitrageStrategy(BaseStrategy):
    """Rolling OLS residual mean-reversion against a benchmark/peer close series."""

    strategy_name = "Statistical Arbitrage (Residual Mean Reversion)"
    source_paper = "Avellaneda & Lee (2010)"

    def __init__(
        self,
        *,
        lookback: int = 60,
        entry_z: float = 2.0,
        atr_period: int = 14,
        sl_atr_mult: float = 1.5,
        rr_ratio: float = 2.0,
    ) -> None:
        self.lookback = lookback
        self.entry_z = entry_z
        self.atr_period = atr_period
        self.sl_atr_mult = sl_atr_mult
        self.rr_ratio = rr_ratio

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResponse:
        if snapshot.peer_close is None or snapshot.bars is None:
            return self._hold(snapshot, "Peer close series unavailable; StatArb returning HOLD.")

        target_c = snapshot.bars["close"].astype(float).reset_index(drop=True)
        peer_c = snapshot.peer_close.astype(float).reset_index(drop=True)
        n = min(len(target_c), len(peer_c))
        if n < self.lookback:
            return self._hold(snapshot, f"Insufficient aligned bars ({n} < {self.lookback}) for StatArb regression.")

        y = target_c.iloc[-self.lookback :].to_numpy()
        x = peer_c.iloc[-self.lookback :].to_numpy()
        x_var = float(np.var(x))
        if x_var <= 1e-12:
            return self._hold(snapshot, "Zero variance in peer close series.")

        beta = float(np.cov(y, x, ddof=0)[0, 1] / x_var)
        alpha = float(np.mean(y) - beta * np.mean(x))
        residuals = y - (alpha + beta * x)
        res_std = float(np.std(residuals, ddof=0))
        if res_std <= 1e-12:
            return self._hold(snapshot, "Zero residual dispersion in StatArb spread.")

        z_score = float((residuals[-1] - np.mean(residuals)) / res_std)
        last_close = float(y[-1])
        atr = _compute_atr(snapshot.bars, self.atr_period)
        risk = max(self.sl_atr_mult * atr, last_close * 0.002)

        if z_score <= -self.entry_z:
            conf = min(0.95, 0.55 + 0.12 * min(abs(z_score) - self.entry_z + 1.0, 3.0))
            return self._build_response(
                snapshot,
                signal="BUY",
                confidence=conf,
                entry_price=last_close,
                stop_loss=last_close - risk,
                take_profit=last_close + self.rr_ratio * risk,
                reason=f"Idiosyncratic residual oversold (Z={z_score:.2f} <= -{self.entry_z:.1f}, beta={beta:.2f}).",
            )

        if z_score >= self.entry_z:
            conf = min(0.95, 0.55 + 0.12 * min(abs(z_score) - self.entry_z + 1.0, 3.0))
            return self._build_response(
                snapshot,
                signal="SELL",
                confidence=conf,
                entry_price=last_close,
                stop_loss=last_close + risk,
                take_profit=last_close - self.rr_ratio * risk,
                reason=f"Idiosyncratic residual overbought (Z={z_score:+.2f} >= +{self.entry_z:.1f}, beta={beta:.2f}).",
            )

        return self._hold(
            snapshot,
            f"StatArb residual Z-score ({z_score:+.2f}) within [-{self.entry_z:.1f}, +{self.entry_z:.1f}].",
            confidence=0.15,
        )


class OrderFlowImbalanceStrategy(BaseStrategy):
    """Level-1 Order Flow Imbalance (OFI) and Micro-Price scalping strategy."""

    strategy_name = "Order Flow Imbalance (OFI) & Micro-Price Scalping"
    source_paper = "Cont, Kukanov, & Stoikov (2014); Stoikov (2018)"

    def __init__(
        self,
        *,
        z_threshold: float = 1.5,
        atr_period: int = 14,
        sl_atr_mult: float = 1.0,
        rr_ratio: float = 1.5,
    ) -> None:
        self.z_threshold = z_threshold
        self.atr_period = atr_period
        self.sl_atr_mult = sl_atr_mult
        self.rr_ratio = rr_ratio

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResponse:
        quotes = snapshot.quotes
        required = {"bid", "ask", "bid_size", "ask_size"}
        if quotes is None or quotes.empty or not required.issubset(quotes.columns) or len(quotes) < 3:
            return self._hold(snapshot, "Level-1 quotes unavailable or insufficient; OFI returning HOLD.")

        q = quotes.dropna(subset=list(required)).reset_index(drop=True)
        if len(q) < 3:
            return self._hold(snapshot, "Insufficient valid Level-1 quote rows.")

        bid = q["bid"].astype(float).to_numpy()
        ask = q["ask"].astype(float).to_numpy()
        bsz = q["bid_size"].astype(float).to_numpy()
        asz = q["ask_size"].astype(float).to_numpy()

        # Cont, Kukanov, & Stoikov (2014) Level-1 Order Flow Imbalance
        ofi_vals = np.zeros(len(q) - 1, dtype=float)
        for i in range(1, len(q)):
            b_flow = (bsz[i] if bid[i] >= bid[i - 1] else 0.0) - (bsz[i - 1] if bid[i] <= bid[i - 1] else 0.0)
            a_flow = (asz[i] if ask[i] <= ask[i - 1] else 0.0) - (asz[i - 1] if ask[i] >= ask[i - 1] else 0.0)
            ofi_vals[i - 1] = b_flow - a_flow

        ofi_std = float(np.std(ofi_vals, ddof=0))
        ofi_z = float((ofi_vals[-1] - np.mean(ofi_vals)) / ofi_std) if ofi_std > 1e-12 else 0.0

        # Stoikov (2018) Micro-Price
        denom = bsz[-1] + asz[-1]
        if denom <= 0:
            return self._hold(snapshot, "Zero Level-1 depth size.")
        mid_price = 0.5 * (bid[-1] + ask[-1])
        micro_price = (bid[-1] * asz[-1] + ask[-1] * bsz[-1]) / denom

        atr = (
            _compute_atr(snapshot.bars, self.atr_period)
            if isinstance(snapshot.bars, pd.DataFrame) and not snapshot.bars.empty
            else mid_price * 0.004
        )
        risk = max(self.sl_atr_mult * atr, mid_price * 0.0015)

        if ofi_z >= self.z_threshold and micro_price > mid_price:
            conf = min(0.94, 0.58 + 0.12 * min(ofi_z - self.z_threshold + 1.0, 3.0))
            return self._build_response(
                snapshot,
                signal="BUY",
                confidence=conf,
                entry_price=ask[-1],
                stop_loss=ask[-1] - risk,
                take_profit=ask[-1] + self.rr_ratio * risk,
                reason=f"Positive OFI Z={ofi_z:+.2f} and micro-price ({micro_price:.4f}) > mid ({mid_price:.4f}).",
            )

        if ofi_z <= -self.z_threshold and micro_price < mid_price:
            conf = min(0.94, 0.58 + 0.12 * min(abs(ofi_z) - self.z_threshold + 1.0, 3.0))
            return self._build_response(
                snapshot,
                signal="SELL",
                confidence=conf,
                entry_price=bid[-1],
                stop_loss=bid[-1] + risk,
                take_profit=bid[-1] - self.rr_ratio * risk,
                reason=f"Negative OFI Z={ofi_z:+.2f} and micro-price ({micro_price:.4f}) < mid ({mid_price:.4f}).",
            )

        return self._hold(
            snapshot,
            f"OFI Z={ofi_z:+.2f} and micro-price ({micro_price:.4f} vs mid {mid_price:.4f}) neutral.",
            confidence=0.15,
        )
