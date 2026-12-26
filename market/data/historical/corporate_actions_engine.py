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
import logging
from pathlib import Path
from typing import Any, Literal, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from market.data.historical.corporate_actions import CorporateAction, CorporateActionType

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CIRCULARS_DIR = _REPO_ROOT / "data" / "reference" / "nse" / "corporate_actions" / "raw_circulars"
DEFAULT_CA_MANIFEST_PATH = _REPO_ROOT / "data" / "reference" / "nse" / "corporate_actions" / "manifest.json"
DEFAULT_ADJUSTED_DAILY_PATH = (
    _REPO_ROOT / "data" / "processed" / "phase4_4_daily_pilot10_adjusted.parquet"
)
_IST_ZONE = ZoneInfo("Asia/Kolkata")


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


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_optional_date(val: Any) -> date | None:
    if val is None or str(val).strip() == "":
        return None
    return date.fromisoformat(str(val).strip()[:10])


def load_nse_circular_actions(
    circulars_dir: str | Path = DEFAULT_CIRCULARS_DIR,
    *,
    manifest_path: str | Path | None = DEFAULT_CA_MANIFEST_PATH,
    include_unresolved: bool = True,
) -> list[CorporateActionRecord]:
    """Load corporate actions from NSE official circular JSON files under ``circulars_dir``."""
    cdir = Path(circulars_dir)
    if not cdir.is_dir():
        raise FileNotFoundError(f"Corporate action circulars directory not found: {cdir}")

    manifest_hashes: dict[str, str] = {}
    if manifest_path is not None and Path(manifest_path).is_file():
        m_payload = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        for rec in m_payload.get("records", []):
            if "filename" in rec and "sha256" in rec:
                manifest_hashes[str(rec["filename"])] = str(rec["sha256"])

    type_map: dict[str, CorporateActionType] = {
        "BONUS": CorporateActionType.BONUS,
        "SPLIT": CorporateActionType.SPLIT,
        "CONSOLIDATION": CorporateActionType.SPLIT,
        "RIGHTS_ISSUE": CorporateActionType.RIGHTS,
        "RIGHTS": CorporateActionType.RIGHTS,
        "DEMERGER_SPINOFF": CorporateActionType.DEMERGER,
        "DEMERGER": CorporateActionType.DEMERGER,
        "MERGER_AMALGAMATION": CorporateActionType.MERGER,
        "MERGER": CorporateActionType.MERGER,
        "CASH_DIVIDEND": CorporateActionType.DIVIDEND,
        "DIVIDEND": CorporateActionType.DIVIDEND,
        "VERIFIED_ABSENCE_AUDIT": CorporateActionType.OTHER,
    }

    records: list[CorporateActionRecord] = []
    for json_path in sorted(cdir.glob("*.json")):
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        actual_sha = _sha256_file(json_path)
        expected_sha = manifest_hashes.get(json_path.name)
        if expected_sha is not None and actual_sha != expected_sha:
            logger.warning(
                "SHA-256 mismatch for %s (expected %s, got %s)",
                json_path.name,
                expected_sha,
                actual_sha,
            )

        raw_type = str(payload.get("action_type", "OTHER")).strip().upper()
        ca_type = type_map.get(raw_type, CorporateActionType.OTHER)
        details = payload.get("details") or {}
        unresolved = bool(details.get("unresolved_semantics", False))
        if not include_unresolved and unresolved:
            continue

        ex_d = _parse_optional_date(payload.get("ex_date") or payload.get("effective_date"))
        if ex_d is None:
            continue
        ann_d = _parse_optional_date(payload.get("circular_date"))
        rec_d = _parse_optional_date(payload.get("record_date"))

        ratio_num: float | None = None
        ratio_den: float | None = None
        explicit_factor: float | None = (
            float(details["price_factor"]) if details.get("price_factor") is not None else None
        )
        rights_px: float | None = None
        spinoff_px: float | None = None
        cost_alloc: float | None = None
        cash_amt: float | None = None
        unresolved_reason: str | None = None

        if ca_type == CorporateActionType.BONUS:
            rf = details.get("ratio_from")
            rt = details.get("ratio_to")
            if rf is not None and rt is not None:
                ratio_den = float(rf)
                ratio_num = float(rt) - float(rf)
        elif ca_type == CorporateActionType.SPLIT:
            fv_old = details.get("face_value_old")
            fv_new = details.get("face_value_new")
            if fv_old is not None and fv_new is not None:
                ratio_num = float(fv_old)
                ratio_den = float(fv_new)
            elif details.get("ratio_from") is not None and details.get("ratio_to") is not None:
                ratio_den = float(details["ratio_from"])
                ratio_num = float(details["ratio_to"])
        elif ca_type == CorporateActionType.RIGHTS:
            rf = details.get("ratio_from")
            rt = details.get("ratio_to")
            if rf is not None and rt is not None:
                ratio_den = float(rf)
                ratio_num = float(rt) - float(rf)
            if details.get("rights_price") is not None:
                rights_px = float(details["rights_price"])
        elif ca_type == CorporateActionType.DEMERGER:
            if details.get("discovered_price") is not None:
                spinoff_px = float(details["discovered_price"])
            if details.get("cost_allocation_ratio") is not None:
                cost_alloc = float(details["cost_allocation_ratio"])
        elif ca_type == CorporateActionType.MERGER:
            if details.get("price_adjustment_required") is False and explicit_factor is None:
                explicit_factor = 1.0
        elif ca_type == CorporateActionType.DIVIDEND:
            if details.get("amount") is not None:
                cash_amt = float(details["amount"])

        if unresolved:
            unresolved_reason = str(
                details.get("terms")
                or details.get("notes")
                or payload.get("subject")
                or "unresolved_semantics"
            )

        records.append(
            CorporateActionRecord(
                symbol=str(payload["symbol"]).strip().upper(),
                isin=str(payload.get("isin", "")).strip().upper(),
                action_type=ca_type,
                ex_date=ex_d,
                source_circular_id=str(payload.get("circular_id", json_path.stem)),
                source_sha256=actual_sha,
                announcement_date=ann_d,
                record_date=rec_d,
                ratio_numerator=ratio_num,
                ratio_denominator=ratio_den,
                cash_amount=cash_amt,
                rights_issue_price=rights_px,
                spinoff_discovered_price=spinoff_px,
                cost_allocation_ratio=cost_alloc,
                explicit_factor=explicit_factor,
                unresolved_semantics=unresolved,
                unresolved_reason=unresolved_reason,
            )
        )
    return records


def save_raw_and_adjusted_series(
    df_raw: pd.DataFrame,
    raw_path: str | Path,
    adjusted_path: str | Path,
    *,
    action_records: Sequence[CorporateActionRecord] | None = None,
    series_type: AdjustmentSeriesType = AdjustmentSeriesType.PRICE_RETURN,
    as_of_date: date | None = None,
    overwrite_adjusted: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Store RAW and ADJUSTED OHLCV series in completely separate files; never overwrite raw."""
    raw_p = Path(raw_path)
    adj_p = Path(adjusted_path)
    if raw_p.resolve() == adj_p.resolve():
        raise ValueError("raw_path and adjusted_path must be distinct paths")

    raw_cols = ["date", "symbol", "open", "high", "low", "close", "volume"]
    missing = set(raw_cols) - set(df_raw.columns)
    if missing:
        raise ValueError(f"df_raw missing required columns: {sorted(missing)}")

    raw_clean = df_raw[raw_cols].copy(deep=True)
    if raw_p.exists():
        existing = pd.read_parquet(raw_p) if raw_p.suffix == ".parquet" else pd.read_csv(raw_p)
        if len(existing) != len(raw_clean):
            raise FileExistsError(
                f"Refusing to overwrite immutable raw series at {raw_p}"
            )
    else:
        raw_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_raw = raw_p.with_suffix(raw_p.suffix + ".tmp")
        if raw_p.suffix == ".parquet":
            raw_clean.to_parquet(tmp_raw, index=False)
        else:
            raw_clean.to_csv(tmp_raw, index=False)
        tmp_raw.replace(raw_p)

    actions = (
        list(action_records)
        if action_records is not None
        else load_nse_circular_actions(include_unresolved=True)
    )
    engine = CorporateActionsEngine(actions)
    adj_df = engine.adjust_dataset(raw_clean, series_type=series_type, as_of_date=as_of_date)

    if adj_p.exists() and not overwrite_adjusted:
        raise FileExistsError(f"Adjusted series already exists at {adj_p}")
    adj_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_adj = adj_p.with_suffix(adj_p.suffix + ".tmp")
    if adj_p.suffix == ".parquet":
        adj_df.to_parquet(tmp_adj, index=False)
    else:
        adj_df.to_csv(tmp_adj, index=False)
    tmp_adj.replace(adj_p)

    return raw_clean, adj_df


def detect_unexplained_overnight_gaps(
    df: pd.DataFrame,
    corporate_actions: Sequence[CorporateActionRecord | CorporateAction | dict[str, Any]],
    threshold_pct: float = 8.0,
) -> pd.DataFrame:
    """Flag overnight gaps exceeding ``threshold_pct`` (%) with no corporate action on file.

    Note: ``threshold_pct=8.0`` is a configurable initial heuristic to be tuned
    from empirical NSE data (circuit bands, earnings moves, and split magnitudes).
    """
    if not np.isfinite(float(threshold_pct)) or float(threshold_pct) <= 0:
        raise ValueError(f"threshold_pct must be finite and > 0, got {threshold_pct!r}")
    if df.empty:
        return pd.DataFrame(
            columns=[
                "symbol",
                "prev_date",
                "date",
                "prev_close",
                "current_price",
                "gap_pct",
                "abs_gap_pct",
                "threshold_pct",
                "reason",
            ]
        )

    date_col = "date" if "date" in df.columns else ("timestamp" if "timestamp" in df.columns else None)
    if date_col is None or "symbol" not in df.columns or "close" not in df.columns:
        raise ValueError("df must contain 'symbol', 'close', and 'date' or 'timestamp'")

    actions_by_sym: dict[str, list[date]] = {}
    for act in corporate_actions:
        if isinstance(act, dict):
            sym = str(act.get("symbol", "")).strip().upper()
            ex_d = _parse_optional_date(act.get("ex_date") or act.get("effective_date"))
            atype = act.get("action_type")
        else:
            sym = str(getattr(act, "symbol", getattr(act, "isin", ""))).strip().upper()
            ex_d = getattr(act, "ex_date", None)
            atype = getattr(act, "action_type", None)
        if sym and isinstance(ex_d, date):
            if atype in (CorporateActionType.OTHER, "VERIFIED_ABSENCE_AUDIT"):
                continue
            actions_by_sym.setdefault(sym, []).append(ex_d)

    working = df.copy()
    working["_dt"] = pd.to_datetime(working[date_col]).dt.date
    working["_sym"] = working["symbol"].astype(str).str.strip().str.upper()
    working = working.sort_values(["_sym", "_dt"], kind="stable")

    flagged: list[dict[str, Any]] = []
    thresh = float(threshold_pct)
    for sym, grp in working.groupby("_sym", sort=False):
        rows = grp.reset_index(drop=True)
        sym_dates = actions_by_sym.get(str(sym), [])
        for idx in range(1, len(rows)):
            prev_row = rows.iloc[idx - 1]
            curr_row = rows.iloc[idx]
            prev_close = float(prev_row["close"])
            if not np.isfinite(prev_close) or prev_close <= 0:
                continue
            curr_px = (
                float(curr_row["open"])
                if "open" in rows.columns and pd.notna(curr_row["open"])
                else float(curr_row["close"])
            )
            if not np.isfinite(curr_px) or curr_px <= 0:
                continue
            gap_pct = (curr_px - prev_close) / prev_close * 100.0
            abs_gap = abs(gap_pct)
            if abs_gap <= thresh:
                continue

            prev_d: date = prev_row["_dt"]
            curr_d: date = curr_row["_dt"]
            explained = any(prev_d < ex_d <= curr_d for ex_d in sym_dates)
            if not explained:
                flagged.append(
                    {
                        "symbol": str(sym),
                        "prev_date": prev_d.isoformat(),
                        "date": curr_d.isoformat(),
                        "prev_close": prev_close,
                        "current_price": curr_px,
                        "gap_pct": round(gap_pct, 4),
                        "abs_gap_pct": round(abs_gap, 4),
                        "threshold_pct": thresh,
                        "reason": "UNEXPLAINED_OVERNIGHT_GAP_NO_CA_ON_FILE",
                    }
                )

    return pd.DataFrame(
        flagged,
        columns=[
            "symbol",
            "prev_date",
            "date",
            "prev_close",
            "current_price",
            "gap_pct",
            "abs_gap_pct",
            "threshold_pct",
            "reason",
        ],
    )


def _extract_ist_trading_dates(series: pd.Series) -> list[date]:
    """Convert a timestamp/date Series into per-row IST calendar dates causally."""
    if pd.api.types.is_integer_dtype(series):
        ts = pd.to_datetime(series, unit="ns", utc=True).dt.tz_convert(_IST_ZONE)
        return list(ts.dt.date)
    if isinstance(series.dtype, pd.DatetimeTZDtype):
        return list(series.dt.tz_convert(_IST_ZONE).dt.date)
    if pd.api.types.is_datetime64_any_dtype(series):
        return list(series.dt.date)
    parsed = pd.to_datetime(series)
    if isinstance(parsed.dtype, pd.DatetimeTZDtype):
        return list(parsed.dt.tz_convert(_IST_ZONE).dt.date)
    return list(parsed.dt.date)


def attach_causal_corp_action_context_to_5m(
    bars_df: pd.DataFrame,
    *,
    adjusted_daily_path: str | Path | None = DEFAULT_ADJUSTED_DAILY_PATH,
    action_records: Sequence[CorporateActionRecord] | None = None,
    symbol_col: str = "symbol",
    timestamp_col: str | None = None,
    circulars_dir: str | Path = DEFAULT_CIRCULARS_DIR,
) -> pd.DataFrame:
    """Attach strictly causal corporate-action factor and ex-date flags to 5m OHLCV bars.

    Joins ``adjustment_factor`` by ``(symbol, trading_date)`` from
    ``data/processed/phase4_4_daily_pilot10_adjusted.parquet`` (defaulting to ``1.0``
    for out-of-range dates or symbols without adjustment history) and flags
    ``is_corp_action_ex_date`` using verified/declared circulars matching that bar's
    IST ``trading_date`` (excluding non-action absence-audit records).

    Every output column on row ``i`` is computed solely from ``row_i``'s
    ``(symbol, trading_date)`` and static reference tables—never reading rows ``> i``
    in ``bars_df``—guaranteeing 100% prefix invariance under arbitrary truncation.
    """
    out = bars_df.copy()
    ohlc_cols = [c for c in ("open", "high", "low", "close") if c in out.columns]
    has_vol = "volume" in out.columns

    if out.empty:
        out["trading_date"] = pd.Series(dtype="object")
        out["adjustment_factor"] = pd.Series(dtype="float64")
        out["is_corp_action_ex_date"] = pd.Series(dtype="bool")
        out["corp_action_types"] = pd.Series(dtype="object")
        for c in ohlc_cols:
            out[f"adj_{c}"] = pd.Series(dtype="float64")
        if has_vol:
            out["adj_volume"] = pd.Series(dtype="float64")
        return out

    if symbol_col not in out.columns:
        raise ValueError(f"bars_df missing required symbol column {symbol_col!r}")

    ts_col = timestamp_col
    if ts_col is None:
        for cand in ("timestamp", "bar_start_ts", "event_ts", "ts", "datetime", "date"):
            if cand in out.columns:
                ts_col = cand
                break
    if ts_col is None or ts_col not in out.columns:
        raise ValueError(
            "bars_df missing a recognized timestamp/date column "
            "(expected one of timestamp, bar_start_ts, event_ts, ts, datetime, date)"
        )

    factor_lookup: dict[tuple[str, date], float] = {}
    if adjusted_daily_path is not None:
        adj_p = Path(adjusted_daily_path)
        if adj_p.is_file():
            daily_df = pd.read_parquet(adj_p, columns=["symbol", "date", "adjustment_factor"])
            daily_syms = daily_df["symbol"].astype(str).str.strip().str.upper()
            daily_dates = _extract_ist_trading_dates(daily_df["date"])
            daily_factors = daily_df["adjustment_factor"].astype(float).tolist()
            for sym_v, dt_v, fac_v in zip(daily_syms, daily_dates, daily_factors):
                if np.isfinite(fac_v) and fac_v > 0:
                    factor_lookup[(sym_v, dt_v)] = float(fac_v)

    actions = (
        list(action_records)
        if action_records is not None
        else load_nse_circular_actions(circulars_dir=circulars_dir, include_unresolved=True)
    )
    ex_date_types: dict[tuple[str, date], list[str]] = {}
    for act in actions:
        if isinstance(act, dict):
            sym_a = str(act.get("symbol", "")).strip().upper()
            ex_a = _parse_optional_date(act.get("ex_date") or act.get("effective_date"))
            atype = act.get("action_type")
        else:
            sym_a = str(getattr(act, "symbol", "")).strip().upper()
            ex_a = getattr(act, "ex_date", None)
            atype = getattr(act, "action_type", None)
        if not sym_a or not isinstance(ex_a, date):
            continue
        if atype in (CorporateActionType.OTHER, "VERIFIED_ABSENCE_AUDIT"):
            continue
        atype_name = (
            str(atype.value if isinstance(atype, CorporateActionType) else (atype or "CORP_ACTION"))
            .strip()
            .upper()
        )
        bucket = ex_date_types.setdefault((sym_a, ex_a), [])
        if atype_name not in bucket:
            bucket.append(atype_name)

    syms = out[symbol_col].astype(str).str.strip().str.upper().tolist()
    trading_dates = _extract_ist_trading_dates(out[ts_col])

    factors: list[float] = []
    ex_flags: list[bool] = []
    type_strs: list[str] = []
    for sym_v, td_v in zip(syms, trading_dates):
        key = (sym_v, td_v)
        factors.append(factor_lookup.get(key, 1.0))
        types = ex_date_types.get(key, ())
        ex_flags.append(bool(types))
        type_strs.append("|".join(types) if types else "")

    fac_arr = np.asarray(factors, dtype=np.float64)
    out["trading_date"] = trading_dates
    out["adjustment_factor"] = fac_arr
    out["is_corp_action_ex_date"] = np.asarray(ex_flags, dtype=bool)
    out["corp_action_types"] = type_strs

    for col in ohlc_cols:
        out[f"adj_{col}"] = out[col].astype(float).to_numpy() * fac_arr
    if has_vol:
        out["adj_volume"] = out["volume"].astype(float).to_numpy() / np.maximum(fac_arr, 1e-8)

    return out


