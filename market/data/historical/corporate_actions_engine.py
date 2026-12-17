"""
Authoritative Corporate Action Processing Engine and Point-in-Time Universe Engine.

Provides versioned, mathematically certified adjustment calculations:
- Stock splits.
- Bonus issues.
- Cash dividends (Price Return vs Total Return).
- Rights issues (TERP).
- Demergers / Spinoffs (Discovered price vs Cost allocation).
- Point-in-time universe membership queries without survivorship bias or lookahead.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
import hashlib
import json
from pathlib import Path
from typing import Literal, Sequence

import numpy as np
import pandas as pd

from market.data.historical.corporate_actions import CorporateActionType


class AdjustmentSeriesType(str, Enum):
    """Return series adjustment convention."""
    PRICE_RETURN = "PRICE_RETURN"  # Splits, bonuses, rights, demergers adjusted; cash dividends unadjusted
    TOTAL_RETURN = "TOTAL_RETURN"  # All actions including cash dividends reinvested


@dataclass(frozen=True, slots=True)
class CorporateActionRecord:
    """Auditable corporate action event record."""
    symbol: str
    isin: str
    action_type: CorporateActionType
    ex_date: date
    source_circular_id: str
    source_sha256: str
    announcement_date: date | None = None
    record_date: date | None = None
    ratio_numerator: float | None = None
    ratio_denominator: float | None = None
    cash_amount: float | None = None
    rights_issue_price: float | None = None
    spinoff_discovered_price: float | None = None
    cost_allocation_ratio: float | None = None
    explicit_factor: float | None = None
    unresolved_semantics: bool = False
    unresolved_reason: str | None = None

    def calculate_factor(self, cum_price: float | None = None, series_type: AdjustmentSeriesType = AdjustmentSeriesType.PRICE_RETURN) -> float:
        """Calculate multiplicative price adjustment factor F <= 1.0."""
        if self.unresolved_semantics:
            raise ValueError(
                f"Cannot compute factor for unresolved corporate action {self.source_circular_id} ({self.symbol}): {self.unresolved_reason}"
            )
        
        # If explicit official exchange adjustment factor is certified, use it
        if self.explicit_factor is not None:
            return float(self.explicit_factor)

        if self.action_type == CorporateActionType.SPLIT:
            if self.ratio_numerator is None or self.ratio_denominator is None:
                raise ValueError(f"Split requires ratio numerator and denominator for {self.symbol}")
            # E.g., 10 to 2 split: old FV 10, new FV 2 (ratio 1:5) -> Factor = 2 / 10 = 0.2
            return float(self.ratio_denominator / self.ratio_numerator)

        elif self.action_type == CorporateActionType.BONUS:
            if self.ratio_numerator is None or self.ratio_denominator is None:
                raise ValueError(f"Bonus requires ratio numerator and denominator for {self.symbol}")
            # E.g., 1:2 bonus: 1 new share for 2 existing -> Factor = 2 / (2 + 1) = 2/3 = 0.66666667
            return float(self.ratio_denominator / (self.ratio_denominator + self.ratio_numerator))

        elif self.action_type == CorporateActionType.DIVIDEND:
            if series_type == AdjustmentSeriesType.PRICE_RETURN:
                # Under Price Return, cash dividends are NOT adjusted
                return 1.0
            # Under Total Return, reinvest dividend: (cum_price - dividend) / cum_price
            if self.cash_amount is None or self.cash_amount <= 0:
                return 1.0
            if cum_price is None or cum_price <= 0:
                raise ValueError(f"Total Return dividend adjustment requires valid cum_price for {self.symbol}")
            factor = (cum_price - self.cash_amount) / cum_price
            return float(max(0.01, min(1.0, factor)))

        elif self.action_type == CorporateActionType.RIGHTS:
            if cum_price is None or cum_price <= 0:
                raise ValueError(f"Rights issue adjustment requires valid cum_price for {self.symbol}")
            if self.ratio_numerator is None or self.ratio_denominator is None or self.rights_issue_price is None:
                raise ValueError(f"Rights issue requires ratio and rights_price for {self.symbol}")
            # TERP = (N_old * P_cum + N_rights * P_issue) / (N_old + N_rights)
            terp = (self.ratio_denominator * cum_price + self.ratio_numerator * self.rights_issue_price) / (self.ratio_denominator + self.ratio_numerator)
            factor = terp / cum_price
            return float(max(0.01, min(1.0, factor)))

        elif self.action_type == CorporateActionType.DEMERGER:
            if self.spinoff_discovered_price is not None:
                if cum_price is None or cum_price <= 0:
                    raise ValueError(f"Demerger adjustment requires cum_price when discovered_price is set for {self.symbol}")
                # Factor = (P_cum - P_discovered) / P_cum
                factor = (cum_price - self.spinoff_discovered_price) / cum_price
                return float(max(0.01, min(1.0, factor)))
            elif self.cost_allocation_ratio is not None:
                # Factor = 1.0 - cost_allocation_of_spun_off_entity
                return float(max(0.01, min(1.0, 1.0 - self.cost_allocation_ratio)))
            else:
                raise ValueError(f"Demerger requires spinoff_discovered_price or cost_allocation_ratio for {self.symbol}")

        elif self.action_type == CorporateActionType.MERGER:
            # Surviving entity price series requires no divisor adjustment unless shares exchanged
            return 1.0

        elif self.action_type == CorporateActionType.OTHER:
            return 1.0

        raise ValueError(f"Unsupported action_type: {self.action_type}")


class CorporateActionsEngine:
    """Authoritative corporate action processing engine."""
    ADJUSTMENT_VERSION = "CA_ENGINE_V4_4"

    def __init__(self, action_records: Sequence[CorporateActionRecord] | None = None):
        self.actions = list(action_records or [])

    def adjust_dataset(
        self,
        df_raw: pd.DataFrame,
        series_type: AdjustmentSeriesType = AdjustmentSeriesType.PRICE_RETURN,
        as_of_date: date | None = None,
    ) -> pd.DataFrame:
        """
        Apply backward corporate action adjustments to a raw OHLCV DataFrame.
        Guarantees:
        - Raw columns ('open', 'high', 'low', 'close', 'volume') remain untouched.
        - Outputs: 'adj_open', 'adj_high', 'adj_low', 'adj_close', 'adj_volume',
                   'adjustment_factor', 'corporate_action_flag', 'return_series_type', 'adjustment_version'.
        - Validates all OHLC price invariants.
        """
        required_cols = {'date', 'symbol', 'open', 'high', 'low', 'close', 'volume'}
        missing = required_cols - set(df_raw.columns)
        if missing:
            raise ValueError(f"df_raw missing required columns: {missing}")

        df = df_raw.copy()
        df['date'] = pd.to_datetime(df['date'])
        df = df.sort_values(['symbol', 'date']).reset_index(drop=True)

        # Output containers
        adj_dfs = []
        symbols = df['symbol'].unique()

        for sym in symbols:
            sub = df[df['symbol'] == sym].sort_values('date').reset_index(drop=True).copy()
            sub['corporate_action_flag'] = False
            sub['adjustment_factor'] = 1.0
            
            # Filter actions for this symbol
            sym_actions = [
                a for a in self.actions
                if a.symbol == sym
            ]
            
            # Point-in-time filter: if as_of_date is provided, ignore events after as_of_date
            if as_of_date is not None:
                sym_actions = [a for a in sym_actions if a.ex_date <= as_of_date]

            # Compute cumulative backward adjustment factors
            # Sort actions by ex_date descending
            sym_actions = sorted(sym_actions, key=lambda a: a.ex_date, reverse=True)
            
            # Initialize cumulative factor array
            n_rows = len(sub)
            factors = np.ones(n_rows, dtype=np.float64)
            ca_flags = np.zeros(n_rows, dtype=bool)

            for action in sym_actions:
                ex_d = pd.Timestamp(action.ex_date)
                # Find indices prior to ex_date
                prior_mask = (sub['date'] < ex_d).values
                ex_mask = (sub['date'] == ex_d).values
                
                if np.any(ex_mask):
                    ca_flags[ex_mask] = True

                # Determine cum_price (closing price on trading day immediately preceding ex_date)
                cum_price = None
                prior_indices = np.where(prior_mask)[0]
                if len(prior_indices) > 0:
                    cum_idx = prior_indices[-1]
                    cum_price = float(sub.loc[cum_idx, 'close'])

                # Compute factor
                try:
                    factor_k = action.calculate_factor(cum_price=cum_price, series_type=series_type)
                except ValueError as e:
                    if action.unresolved_semantics:
                        # Skip unresolved actions with warning or raise if strictly certifying
                        continue
                    raise e

                # Multiply prior factors by factor_k
                factors[prior_mask] *= factor_k

            sub['adjustment_factor'] = factors
            sub['corporate_action_flag'] = ca_flags
            sub['adj_open'] = sub['open'] * factors
            sub['adj_high'] = sub['high'] * factors
            sub['adj_low'] = sub['low'] * factors
            sub['adj_close'] = sub['close'] * factors
            sub['adj_volume'] = sub['volume'] / np.maximum(factors, 1e-8)
            sub['return_series_type'] = series_type.value
            sub['adjustment_version'] = self.ADJUSTMENT_VERSION

            # Validate Invariants
            self._validate_invariants(sub, sym)
            adj_dfs.append(sub)

        return pd.concat(adj_dfs, ignore_index=True)

    @staticmethod
    def _validate_invariants(df_sym: pd.DataFrame, symbol: str) -> None:
        """Verify strict OHLC and price validity invariants."""
        # Non-positive prices check
        for col in ['adj_open', 'adj_high', 'adj_low', 'adj_close']:
            if (df_sym[col] <= 0).any():
                raise ValueError(f"Invariant violation: non-positive price detected in {col} for {symbol}")

        # High < Low check
        if (df_sym['adj_high'] < df_sym['adj_low']).any():
            raise ValueError(f"Invariant violation: High < Low detected for {symbol}")

        # Bounds checks
        if (df_sym['adj_close'] > df_sym['adj_high']).any() or (df_sym['adj_close'] < df_sym['adj_low']).any():
            raise ValueError(f"Invariant violation: Close outside [Low, High] for {symbol}")

        if (df_sym['adj_open'] > df_sym['adj_high']).any() or (df_sym['adj_open'] < df_sym['adj_low']).any():
            raise ValueError(f"Invariant violation: Open outside [Low, High] for {symbol}")


class PointInTimeUniverseEngine:
    """Authoritative point-in-time index constituent engine."""

    def __init__(self, ledger_path: str = "data/reference/nse/index_reconstitution/nifty50_point_in_time_ledger_v4.json"):
        self.ledger_path = Path(ledger_path)
        if not self.ledger_path.exists():
            raise FileNotFoundError(f"Missing point-in-time universe ledger: {ledger_path}")
        with open(self.ledger_path) as f:
            self.ledger_data = json.load(f)
        self.intervals = self.ledger_data.get("intervals", [])

    def get_constituents_on_date(self, target_date: date | str) -> set[str]:
        """Query active constituents for an index on an exact trading session (no lookahead)."""
        d_str = target_date.strftime("%Y-%m-%d") if isinstance(target_date, date) else target_date
        constituents = set()
        for interval in self.intervals:
            ef_from = interval["effective_from"]
            ef_to = interval["effective_to"]
            # Half-open interval convention: [effective_from, effective_to)
            if ef_to is None:
                if ef_from <= d_str:
                    constituents.add(interval["symbol"])
            else:
                if ef_from <= d_str < ef_to:
                    constituents.add(interval["symbol"])
        return constituents

    def get_symbol_membership_intervals(self, symbol: str) -> list[dict]:
        """Return all historical membership intervals for a given symbol."""
        return [i for i in self.intervals if i["symbol"] == symbol]

    def get_all_historical_constituents(self) -> set[str]:
        """Return complete point-in-time constituent set (including historical exits)."""
        return {i["symbol"] for i in self.intervals}
