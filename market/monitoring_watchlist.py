"""Production-grade Monitoring Watchlist and Pin Persistence for Market Dashboard.

Provides session-aware persistence for pinned stock monitors, with automatic expiration
based on the active NSE trading session date (Asia/Kolkata).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_STORAGE_PATH = Path(".stock_bot_runtime/market/pinned_monitors.json")
HISTORY_STORAGE_PATH = Path(".stock_bot_runtime/market/pinned_monitors_history.jsonl")

# Standard known NSE Universe symbols and descriptions
KNOWN_NSE_SYMBOLS: dict[str, str] = {
    "RELIANCE": "Reliance Industries Ltd",
    "TCS": "Tata Consultancy Services Ltd",
    "INFY": "Infosys Ltd",
    "HDFCBANK": "HDFC Bank Ltd",
    "ICICIBANK": "ICICI Bank Ltd",
    "ITC": "ITC Limited",
    "SBIN": "State Bank of India",
    "BHARTIARTL": "Bharti Airtel Ltd",
    "LT": "Larsen & Toubro Ltd",
    "KOTAKBANK": "Kotak Mahindra Bank Ltd",
    "HINDUNILVR": "Hindustan Unilever Ltd",
    "AXISBANK": "Axis Bank Ltd",
    "BAJFINANCE": "Bajaj Finance Ltd",
    "ASIANPAINT": "Asian Paints Ltd",
    "MARUTI": "Maruti Suzuki India Ltd",
    "SUNPHARMA": "Sun Pharmaceutical Industries Ltd",
    "TITAN": "Titan Company Ltd",
    "ULTRACEMCO": "UltraTech Cement Ltd",
    "WIPRO": "Wipro Ltd",
    "TATAMOTORS": "Tata Motors Ltd",
    "EICHERMOT": "Eicher Motors Ltd",
}


def get_current_session_date(as_of: datetime | None = None) -> str:
    """Return the current trading session date in YYYY-MM-DD format (Asia/Kolkata)."""
    now_ist = (as_of or datetime.now(timezone.utc)).astimezone(IST)
    return now_ist.strftime("%Y-%m-%d")


@dataclass(frozen=True, slots=True)
class PinnedStockRecord:
    symbol: str
    company_name: str
    pinned_at: str
    session_date: str
    user_id: str = "default"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class MonitoringWatchlistService:
    """Thread-safe persistent store for daily pinned stock monitors."""

    def __init__(
        self,
        storage_path: Path | str | None = None,
        history_path: Path | str | None = None,
    ) -> None:
        self.storage_path = Path(storage_path or DEFAULT_STORAGE_PATH)
        self.history_path = Path(history_path or HISTORY_STORAGE_PATH)
        self._lock = threading.RLock()

    def _ensure_dir(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path.parent.mkdir(parents=True, exist_ok=True)

    def get_pinned_records(self, session_date: str | None = None) -> list[PinnedStockRecord]:
        """Retrieve active pinned stocks for the current session, automatically expiring prior dates."""
        cur_date = session_date or get_current_session_date()
        with self._lock:
            if not self.storage_path.exists():
                return []
            try:
                raw_text = self.storage_path.read_text(encoding="utf-8")
                if not raw_text.strip():
                    return []
                data = json.loads(raw_text)
            except Exception as exc:
                logger.warning(f"Error reading pinned monitors: {exc}")
                return []

            stored_date = str(data.get("session_date", ""))
            items = data.get("pinned", [])

            # Check daily session expiration
            if stored_date and stored_date != cur_date:
                # Expired: Archive expired records to history and reset for new session
                self._archive_expired_unlocked(stored_date, items)
                # Reinitialize empty for today's session
                new_payload = {"session_date": cur_date, "pinned": []}
                try:
                    self.storage_path.write_text(json.dumps(new_payload, indent=2), encoding="utf-8")
                except Exception as exc:
                    logger.warning(f"Error resetting expired monitors: {exc}")
                return []

            records: list[PinnedStockRecord] = []
            for item in items:
                if isinstance(item, dict) and item.get("symbol"):
                    sym = str(item["symbol"]).strip().upper()
                    records.append(
                        PinnedStockRecord(
                            symbol=sym,
                            company_name=str(item.get("company_name") or KNOWN_NSE_SYMBOLS.get(sym, f"{sym} Ltd")),
                            pinned_at=str(item.get("pinned_at") or datetime.now(timezone.utc).isoformat()),
                            session_date=cur_date,
                            user_id=str(item.get("user_id", "default")),
                        )
                    )
            return records

    def _archive_expired_unlocked(self, expired_date: str, items: Sequence[Mapping[str, Any]]) -> None:
        """Append expired pins to history without deleting historical trade or decision logs."""
        if not items:
            return
        try:
            self.history_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.history_path, "a", encoding="utf-8") as f:
                for it in items:
                    entry = dict(it)
                    entry["expired_session_date"] = expired_date
                    entry["archived_at"] = datetime.now(timezone.utc).isoformat()
                    f.write(json.dumps(entry) + "\n")
        except Exception as exc:
            logger.warning(f"Failed to archive expired pinned stocks: {exc}")

    def pin_symbol(self, symbol: str, user_id: str = "default") -> PinnedStockRecord:
        """Pin a stock for the current trading day."""
        clean_sym = symbol.strip().upper()
        if not clean_sym:
            raise ValueError("Stock symbol cannot be empty")

        cur_date = get_current_session_date()
        co_name = KNOWN_NSE_SYMBOLS.get(clean_sym, f"{clean_sym} Ltd")
        now_iso = datetime.now(timezone.utc).isoformat()

        with self._lock:
            self._ensure_dir()
            current_records = self.get_pinned_records(session_date=cur_date)
            # Find existing or create new
            existing = [r for r in current_records if r.symbol == clean_sym]
            filtered = [r for r in current_records if r.symbol != clean_sym]
            target_record = existing[0] if existing else PinnedStockRecord(
                symbol=clean_sym,
                company_name=co_name,
                pinned_at=now_iso,
                session_date=cur_date,
                user_id=user_id,
            )
            # Place pinned stock at the top of the pinned list
            updated = [target_record] + filtered
            payload = {
                "session_date": cur_date,
                "pinned": [r.as_dict() for r in updated],
                "last_updated": now_iso,
            }
            tmp_path = self.storage_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp_path.replace(self.storage_path)
            return target_record

    def unpin_symbol(self, symbol: str) -> bool:
        """Unpin a stock for the current trading day."""
        clean_sym = symbol.strip().upper()
        cur_date = get_current_session_date()

        with self._lock:
            self._ensure_dir()
            current_records = self.get_pinned_records(session_date=cur_date)
            filtered = [r for r in current_records if r.symbol != clean_sym]
            if len(filtered) == len(current_records):
                return False  # Was not pinned

            now_iso = datetime.now(timezone.utc).isoformat()
            payload = {
                "session_date": cur_date,
                "pinned": [r.as_dict() for r in filtered],
                "last_updated": now_iso,
            }
            tmp_path = self.storage_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp_path.replace(self.storage_path)
            return True

    def is_pinned(self, symbol: str) -> bool:
        clean_sym = symbol.strip().upper()
        records = self.get_pinned_records()
        return any(r.symbol == clean_sym for r in records)

    @classmethod
    def get_searchable_symbols(cls) -> list[dict[str, Any]]:
        """Return full list of searchable universe equities."""
        res = []
        for sym, name in sorted(KNOWN_NSE_SYMBOLS.items()):
            res.append({
                "symbol": sym,
                "company_name": name,
                "exchange": "NSE",
            })
        return res


_GLOBAL_WATCHLIST_SERVICE: MonitoringWatchlistService | None = None


def get_monitoring_watchlist_service() -> MonitoringWatchlistService:
    global _GLOBAL_WATCHLIST_SERVICE
    if _GLOBAL_WATCHLIST_SERVICE is None:
        _GLOBAL_WATCHLIST_SERVICE = MonitoringWatchlistService()
    return _GLOBAL_WATCHLIST_SERVICE
