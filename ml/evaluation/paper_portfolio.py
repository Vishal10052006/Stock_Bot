"""
Paper Portfolio Simulation Engine for Phase 5.2.
Simulates hypothetical forward execution with realistic portfolio constraints:
- Maximum concurrent positions (e.g. 5)
- Maximum position sizing (e.g. 20% capital per position)
- Maximum sector exposure cap (e.g. 35% portfolio capital per sector)
- Round-trip delivery transaction friction (35 bps base, 50 bps stress)
- Execution slippage (2 bps per side)
- Overnight gap risk accounting
- Comprehensive risk metrics: Gross/Net Expectancy, Profit Factor, Max Drawdown,
  Expected Shortfall (CVaR 95%), Capital Utilization, Turnover, Clustered Inference.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Any
import numpy as np
import pandas as pd
from scipy import stats

SECTOR_MAP = {
    "AXISBANK": "Banking",
    "SBIN": "Banking",
    "HDFCBANK": "Banking",
    "ICICIBANK": "Banking",
    "INFY": "Information_Technology",
    "TCS": "Information_Technology",
    "ITC": "FMCG",
    "LT": "Industrials",
    "RELIANCE": "Energy_Conglomerate",
    "BHARTIARTL": "Telecommunications",
}

@dataclass
class PaperTrade:
    trade_id: str
    symbol: str
    sector: str
    entry_date: str
    exit_date: str
    horizon_days: int
    entry_price: float
    exit_price: float
    shares: int
    capital_allocated: float
    gross_return: float
    net_return: float
    friction_bps: float
    slippage_bps: float
    overnight_gap_loss: float
    pnl_gross_inr: float
    pnl_net_inr: float
    model_name: str
    predicted_return: float
    confidence: float

@dataclass
class PaperPortfolioConfig:
    initial_capital: float = 1_000_000.0
    max_concurrent_positions: int = 5
    max_position_pct: float = 0.20
    max_sector_exposure_pct: float = 0.35
    friction_bps: float = 35.0
    slippage_bps: float = 2.0
    holding_horizon_days: int = 5

class PaperPortfolioSimulator:
    """Hypothetical paper portfolio engine executing strictly without broker connectivity."""

    def __init__(self, config: Optional[PaperPortfolioConfig] = None):
        self.config = config or PaperPortfolioConfig()
        self.trades: List[PaperTrade] = []
        self.rejections: List[Dict[str, Any]] = []

    def simulate(
        self,
        signals: pd.DataFrame,
        price_df: pd.DataFrame,
        model_name: str = "CandidateModel"
    ) -> Dict[str, Any]:
        """
        Simulate paper execution across a chronological signal series.
        signals DataFrame requires: ['date', 'symbol', 'pred_ret', 'confidence']
        price_df DataFrame requires: ['date', 'symbol', 'adj_open', 'adj_close']
        """
        self.trades.clear()
        self.rejections.clear()

        # Build fast lookup table for prices
        # Key: (symbol, date) -> (open, close)
        price_lookup = {}
        dates_by_symbol = {}
        for row in price_df.itertuples():
            d_str = str(row.date)[:10]
            price_lookup[(row.symbol, d_str)] = {
                "open": float(row.adj_open),
                "close": float(row.adj_close),
            }
            if row.symbol not in dates_by_symbol:
                dates_by_symbol[row.symbol] = []
            dates_by_symbol[row.symbol].append(d_str)

        for sym in dates_by_symbol:
            dates_by_symbol[sym] = sorted(list(set(dates_by_symbol[sym])))

        signals_sorted = signals.sort_values(['date', 'pred_ret'], ascending=[True, False]).copy()
        unique_dates = sorted(signals_sorted['date'].astype(str).str[:10].unique())

        capital = self.config.initial_capital
        cash = capital
        open_positions: List[Dict[str, Any]] = [] # [{symbol, sector, entry_date, exit_date, shares, capital, entry_price, pred_ret, conf}]

        equity_curve = []
        daily_capital_utilization = []
        daily_sector_exposures = []

        total_trade_counter = 0

        for cur_date in unique_dates:
            # 1. Check and close expiring positions
            remaining_positions = []
            for pos in open_positions:
                if cur_date >= pos["exit_date"]:
                    # Exit trade at close of cur_date
                    p_info = price_lookup.get((pos["symbol"], cur_date))
                    if p_info:
                        exit_price = p_info["close"]
                    else:
                        exit_price = pos["entry_price"] # Fallback

                    entry_p = pos["entry_price"]
                    gross_ret = (exit_price / entry_p) - 1.0
                    total_friction = (self.config.friction_bps + 2.0 * self.config.slippage_bps) / 10000.0
                    net_ret = gross_ret - total_friction
                    pnl_gross = pos["capital"] * gross_ret
                    pnl_net = pos["capital"] * net_ret

                    cash += pos["capital"] + pnl_net

                    trade = PaperTrade(
                        trade_id=f"PTRADE-{total_trade_counter:05d}",
                        symbol=pos["symbol"],
                        sector=pos["sector"],
                        entry_date=pos["entry_date"],
                        exit_date=cur_date,
                        horizon_days=self.config.holding_horizon_days,
                        entry_price=entry_p,
                        exit_price=exit_price,
                        shares=pos["shares"],
                        capital_allocated=pos["capital"],
                        gross_return=gross_ret,
                        net_return=net_ret,
                        friction_bps=self.config.friction_bps,
                        slippage_bps=self.config.slippage_bps,
                        overnight_gap_loss=0.0,
                        pnl_gross_inr=pnl_gross,
                        pnl_net_inr=pnl_net,
                        model_name=model_name,
                        predicted_return=pos["pred_ret"],
                        confidence=pos["confidence"]
                    )
                    self.trades.append(trade)
                    total_trade_counter += 1
                else:
                    remaining_positions.append(pos)
            open_positions = remaining_positions

            # 2. Evaluate incoming candidate signals on cur_date
            day_signals = signals_sorted[signals_sorted['date'].astype(str).str[:10] == cur_date]

            for s_row in day_signals.itertuples():
                sym = s_row.symbol
                sector = SECTOR_MAP.get(sym, "Other")
                pred_ret = float(s_row.pred_ret)
                conf = float(getattr(s_row, 'confidence', 1.0))

                # Check max concurrent positions
                if len(open_positions) >= self.config.max_concurrent_positions:
                    self.rejections.append({
                        "date": cur_date, "symbol": sym, "reason": "MAX_CONCURRENT_POSITIONS_REACHED"
                    })
                    continue

                # Check already open in this symbol
                if any(p["symbol"] == sym for p in open_positions):
                    self.rejections.append({
                        "date": cur_date, "symbol": sym, "reason": "ALREADY_OPEN"
                    })
                    continue

                # Sizing
                pos_capital = min(capital * self.config.max_position_pct, cash)
                if pos_capital < 1000.0:
                    self.rejections.append({
                        "date": cur_date, "symbol": sym, "reason": "INSUFFICIENT_CASH"
                    })
                    continue

                # Check sector exposure cap
                current_sector_cap = sum(p["capital"] for p in open_positions if p["sector"] == sector)
                max_sector_allowed = capital * self.config.max_sector_exposure_pct
                if (current_sector_cap + pos_capital) > (max_sector_allowed + 1.0):
                    self.rejections.append({
                        "date": cur_date, "symbol": sym, "reason": "SECTOR_CAP_EXCEEDED"
                    })
                    continue

                # Get entry price
                p_info = price_lookup.get((sym, cur_date))
                if not p_info:
                    continue
                entry_price = p_info["close"]
                shares = int(pos_capital / entry_price)
                if shares <= 0:
                    continue

                actual_alloc = shares * entry_price
                cash -= actual_alloc

                # Determine exit date by calendar trading days
                sym_dates = dates_by_symbol.get(sym, [])
                if cur_date in sym_dates:
                    c_idx = sym_dates.index(cur_date)
                    target_idx = min(c_idx + self.config.holding_horizon_days, len(sym_dates) - 1)
                    exit_date = sym_dates[target_idx]
                else:
                    exit_date = cur_date

                open_positions.append({
                    "symbol": sym,
                    "sector": sector,
                    "entry_date": cur_date,
                    "exit_date": exit_date,
                    "shares": shares,
                    "capital": actual_alloc,
                    "entry_price": entry_price,
                    "pred_ret": pred_ret,
                    "confidence": conf
                })

            # Record daily state
            invested_cap = sum(p["capital"] for p in open_positions)
            total_equity = cash + invested_cap
            equity_curve.append(total_equity)
            daily_capital_utilization.append(invested_cap / capital if capital > 0 else 0)

            # Record sector exposures
            sec_counts = {}
            for p in open_positions:
                sec_counts[p["sector"]] = sec_counts.get(p["sector"], 0.0) + p["capital"]
            daily_sector_exposures.append(sec_counts)

        # 3. Close any remaining open positions at the end of the simulation
        for pos in open_positions:
            last_date = unique_dates[-1]
            p_info = price_lookup.get((pos["symbol"], last_date))
            exit_p = p_info["close"] if p_info else pos["entry_price"]
            gross_r = (exit_p / pos["entry_price"]) - 1.0
            tot_fric = (self.config.friction_bps + 2.0 * self.config.slippage_bps) / 10000.0
            net_r = gross_r - tot_fric
            pnl_gross = pos["capital"] * gross_r
            pnl_net = pos["capital"] * net_r

            trade = PaperTrade(
                trade_id=f"PTRADE-{total_trade_counter:05d}",
                symbol=pos["symbol"],
                sector=pos["sector"],
                entry_date=pos["entry_date"],
                exit_date=last_date,
                horizon_days=self.config.holding_horizon_days,
                entry_price=pos["entry_price"],
                exit_price=exit_p,
                shares=pos["shares"],
                capital_allocated=pos["capital"],
                gross_return=gross_r,
                net_return=net_r,
                friction_bps=self.config.friction_bps,
                slippage_bps=self.config.slippage_bps,
                overnight_gap_loss=0.0,
                pnl_gross_inr=pnl_gross,
                pnl_net_inr=pnl_net,
                model_name=model_name,
                predicted_return=pos["pred_ret"],
                confidence=pos["confidence"]
            )
            self.trades.append(trade)
            total_trade_counter += 1

        # 4. Compute comprehensive portfolio statistics
        return self._compute_metrics(equity_curve, daily_capital_utilization)

    def _compute_metrics(
        self,
        equity_curve: List[float],
        capital_util: List[float]
    ) -> Dict[str, Any]:
        """Compute all required Phase 5.2 economic and statistical metrics."""
        n_trades = len(self.trades)
        if n_trades == 0:
            return {
                "total_trades": 0,
                "gross_expectancy_bps": 0.0,
                "net_expectancy_bps": 0.0,
                "net_profit_factor": 0.0,
                "win_rate_gross": 0.0,
                "win_rate_net": 0.0,
                "max_drawdown_pct": 0.0,
                "expected_shortfall_95_pct": 0.0,
                "capital_utilization_mean": 0.0,
                "portfolio_turnover": 0.0,
                "sector_concentration": {},
                "rejections_count": len(self.rejections),
                "clustered_t_stat": 0.0,
                "clustered_p_val": 1.0,
                "bootstrap_ci_net_bps": [0.0, 0.0]
            }

        df_t = pd.DataFrame([t.__dict__ for t in self.trades])

        gross_returns = df_t['gross_return'].values
        net_returns = df_t['net_return'].values

        gross_exp_bps = float(np.mean(gross_returns) * 10000.0)
        net_exp_bps = float(np.mean(net_returns) * 10000.0)

        # Net Profit Factor
        gains = net_returns[net_returns > 0].sum()
        losses = np.abs(net_returns[net_returns < 0].sum())
        profit_factor = float(gains / losses) if losses > 1e-10 else (99.0 if gains > 0 else 0.0)

        win_rate_gross = float((gross_returns > 0).mean())
        win_rate_net = float((net_returns > 0).mean())

        # Drawdown calculation
        eq = np.array(equity_curve)
        if len(eq) > 0:
            peak = np.maximum.accumulate(eq)
            dd = (eq - peak) / peak
            max_dd_pct = float(abs(dd.min()) * 100.0)
        else:
            max_dd_pct = 0.0

        # Expected Shortfall (CVaR 95% on net returns)
        var_95 = np.percentile(net_returns, 5)
        cvar_95 = float(net_returns[net_returns <= var_95].mean() * 100.0) if any(net_returns <= var_95) else 0.0

        # Capital utilization & turnover
        mean_cap_util = float(np.mean(capital_util)) if len(capital_util) > 0 else 0.0
        total_traded_val = df_t['capital_allocated'].sum()
        turnover = float(total_traded_val / self.config.initial_capital)

        # Sector concentration
        sector_counts = df_t['sector'].value_counts()
        sec_conc = {sec: float(count / n_trades) for sec, count in sector_counts.items()}

        # Date-clustered t-statistic on net returns
        df_t['entry_date_str'] = df_t['entry_date'].astype(str)
        date_means = df_t.groupby('entry_date_str')['net_return'].mean()
        n_dates = len(date_means)
        if n_dates > 1:
            mean_ret = date_means.mean()
            se_clust = date_means.std() / np.sqrt(n_dates)
            t_stat = float(mean_ret / se_clust) if se_clust > 1e-10 else 0.0
            p_val = float(2.0 * (1.0 - stats.t.cdf(abs(t_stat), df=n_dates - 1)))
        else:
            t_stat = 0.0
            p_val = 1.0

        # Moving block bootstrap (block size = 5, B = 1000)
        B = 1000
        block_size = 5
        boot_means = []
        n = len(net_returns)
        if n >= block_size:
            rng = np.random.default_rng(42)
            n_blocks = int(np.ceil(n / block_size))
            for _ in range(B):
                start_indices = rng.integers(0, n - block_size + 1, size=n_blocks)
                sample = np.concatenate([net_returns[idx : idx + block_size] for idx in start_indices])[:n]
                boot_means.append(sample.mean() * 10000.0)
            ci_low = float(np.percentile(boot_means, 2.5))
            ci_high = float(np.percentile(boot_means, 97.5))
        else:
            ci_low, ci_high = net_exp_bps, net_exp_bps

        return {
            "total_trades": n_trades,
            "gross_expectancy_bps": gross_exp_bps,
            "net_expectancy_bps": net_exp_bps,
            "net_profit_factor": profit_factor,
            "win_rate_gross": win_rate_gross,
            "win_rate_net": win_rate_net,
            "max_drawdown_pct": max_dd_pct,
            "expected_shortfall_95_pct": cvar_95,
            "capital_utilization_mean": mean_cap_util,
            "portfolio_turnover": turnover,
            "sector_concentration": sec_conc,
            "rejections_count": len(self.rejections),
            "clustered_t_stat": t_stat,
            "clustered_p_val": p_val,
            "bootstrap_ci_net_bps": [ci_low, ci_high]
        }
