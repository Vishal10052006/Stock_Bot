"""Local V1 human-review dashboard server.

The server is intentionally local and broker-free. It:
- serves dashboard/index.html;
- exposes the latest operator snapshot read-only;
- records explicit ACCEPT/REJECT review decisions;
- records only operator-supplied manual outcomes.

It never submits, modifies, cancels, or infers broker orders.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import ipaddress
import json
import os
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

_SERVER_CLOCK: Callable[[], datetime] | None = None


def get_server_now() -> datetime:
    """Return authoritative timezone-aware UTC server time. Fails closed if clock is invalid."""
    if _SERVER_CLOCK is not None:
        try:
            dt = _SERVER_CLOCK()
        except Exception as exc:
            raise ValueError(f"authoritative server clock failed: {exc}") from exc
    else:
        dt = datetime.now(timezone.utc)
    if dt is None:
        raise ValueError("authoritative server clock returned None")
    if not isinstance(dt, datetime):
        raise ValueError("authoritative server clock returned non-datetime value")
    if dt.tzinfo is None:
        raise ValueError("server clock must be timezone-aware")
    return dt


def set_server_clock(clock: Callable[[], datetime] | None) -> None:
    """Set or reset an injectable server clock for testing."""
    global _SERVER_CLOCK
    _SERVER_CLOCK = clock


@contextmanager
def controlled_server_clock(clock_or_dt: Callable[[], datetime] | datetime | None):
    """Context manager to temporarily set authoritative server clock and restore it afterwards.

    Guarantees restoration of previous clock state even upon assertion or unhandled errors.
    """
    old_clock = _SERVER_CLOCK
    try:
        if clock_or_dt is None:
            set_server_clock(None)
        elif callable(clock_or_dt):
            set_server_clock(clock_or_dt)
        elif isinstance(clock_or_dt, datetime):
            target_dt = clock_or_dt
            set_server_clock(lambda: target_dt)
        else:
            raise TypeError("clock_or_dt must be callable, datetime, or None")
        yield
    finally:
        set_server_clock(old_clock)


from dashboard.news_service import NewsDashboardService
from journal.manual_review import (
    ManualOutcomeRecord,
    ManualOutcomeStatus,
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewStore,
)
from v1_signal.contracts import ConfirmedSetup, V1SetupStatus, V1SignalContract
from v1_signal.store import SetupStore


class DashboardConfigurationError(RuntimeError):
    """Raised when a required dashboard runtime path is missing or invalid."""


def _parse_datetime_param(params: dict[str, list[str]], key: str) -> datetime | None:
    val = params.get(key, [None])[0]
    if not val:
        return None
    try:
        import pandas as pd
        ts = pd.Timestamp(val)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return ts.to_pydatetime().astimezone(timezone.utc)
    except Exception as exc:
        raise ValueError(f"query parameter '{key}' must be a valid ISO timestamp") from exc


def _parse_int_param(params: dict[str, list[str]], key: str, default: int) -> int:
    val = params.get(key, [None])[0]
    if val is None or val == "":
        return default
    try:
        return int(val)
    except ValueError as exc:
        raise ValueError(f"query parameter '{key}' must be an integer") from exc


def _validate_loopback_host(host: str) -> None:
    """Reject network-exposed dashboard binds; this surface is local-only."""
    if host.lower() == "localhost":
        return
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise DashboardConfigurationError(
            "dashboard host must be localhost or a loopback IP address"
        ) from exc
    if not address.is_loopback:
        raise DashboardConfigurationError(
            "dashboard host must be localhost or a loopback IP address"
        )


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DashboardConfigurationError(f"snapshot file does not exist: {path}") from exc
    except json.JSONDecodeError as exc:
        raise DashboardConfigurationError(f"snapshot file is not valid JSON: {path}") from exc
    if not isinstance(payload, dict):
        raise DashboardConfigurationError("operator snapshot must be a JSON object")
    return payload


def _signal_from_snapshot(
    snapshot: dict[str, Any],
    symbol: str | None = None,
) -> V1SignalContract:
    views = snapshot.get("views", {})
    payload = None
    if symbol:
        signals = views.get("v1_signals", {})
        if isinstance(signals, dict):
            payload = signals.get(symbol.strip().upper())
            if payload is None and signals:
                raise ValueError(f"no current V1 signal for symbol: {symbol.strip().upper()}")
    if payload is None:
        payload = snapshot.get("v1_signal")
    if payload is None:
        payload = views.get("v1_signal")
    if not isinstance(payload, dict):
        raise DashboardConfigurationError("snapshot does not contain a canonical v1_signal object")
    vu = payload.get("valid_until")
    if vu is None or str(vu).strip() in ("", "None", "null"):
        raise ValueError("signal has missing validity deadline")
    try:
        dt = datetime.fromisoformat(str(vu))
        if dt.tzinfo is None:
            raise ValueError("signal has missing validity deadline: must be timezone-aware")
    except Exception as exc:
        raise ValueError("signal has missing or unparseable validity deadline") from exc
    return V1SignalContract.from_dict(payload)


def _outcome_id(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return "OUT-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def _parse_optional_float(payload: dict[str, Any], key: str) -> float | None:
    value = payload.get(key)
    return None if value is None or value == "" else float(value)


def _parse_optional_datetime(payload: dict[str, Any], key: str) -> datetime | None:
    value = payload.get(key)
    return None if value in (None, "") else datetime.fromisoformat(str(value))


def build_journal(
    *,
    snapshot_path: Path,
    journal_path: Path,
) -> ManualReviewJournal:
    if not snapshot_path.is_absolute():
        snapshot_path = snapshot_path.resolve()
    if not journal_path.is_absolute():
        journal_path = journal_path.resolve()
    return ManualReviewJournal(ManualReviewStore(journal_path))


def _reviewable_symbols(snapshot: dict[str, Any], *, require_valid_setup: bool = True) -> set[str]:
    """Return the set of symbols eligible for V1 human review at this boundary."""
    final_candidate = snapshot.get("views", {}).get("final_candidate", {})
    if isinstance(final_candidate, dict) and final_candidate:
        selected = final_candidate.get("selected")
        selected_candidates = final_candidate.get("selected_candidates")
        has_selected = isinstance(selected, dict) and bool(selected.get("symbol"))
        has_selected_candidates = (
            isinstance(selected_candidates, (list, tuple))
            and any(isinstance(c, dict) and bool(c.get("symbol")) for c in selected_candidates)
        )
        if not has_selected and not has_selected_candidates:
            raise ValueError("no final V1 candidate is currently selected")
        if require_valid_setup and final_candidate.get("status") != "VALID_SETUP":
            raise ValueError("final V1 candidate status is not a valid setup")
        symbols = set()
        if isinstance(selected_candidates, (list, tuple)):
            for c in selected_candidates:
                if isinstance(c, dict):
                    sym = str(c.get("symbol", "")).strip().upper()
                    if sym:
                        symbols.add(sym)
        if not symbols and has_selected:
            symbols.add(str(selected["symbol"]).strip().upper())
        return symbols

    # Single-symbol runtime fallback: there is no multi-candidate final result,
    # so the session symbol is the only reviewable symbol.
    session_symbol = str(snapshot.get("session", {}).get("symbol", "")).split(",")[0].strip().upper()
    if not session_symbol:
        raise ValueError("snapshot has no reviewable session symbol")
    return {session_symbol}


def _reviewable_symbol(snapshot: dict[str, Any]) -> str:
    """Return the primary symbol eligible for V1 human review (backward compatibility)."""
    symbols = _reviewable_symbols(snapshot, require_valid_setup=False)
    final_candidate = snapshot.get("views", {}).get("final_candidate", {})
    if isinstance(final_candidate, dict):
        selected = final_candidate.get("selected")
        if isinstance(selected, dict):
            sym = str(selected.get("symbol", "")).strip().upper()
            if sym in symbols:
                return sym
    return sorted(symbols)[0]


def record_review(
    *,
    snapshot_path: Path,
    journal: ManualReviewJournal,
    action: str,
    reviewed_at: datetime,
    review_note: str,
    symbol: str | None = None,
    setup_id: str | None = None,
    setup_store: SetupStore | None = None,
    server_now: datetime | None = None,
):
    snapshot = _read_json(snapshot_path)

    if reviewed_at is None:
        raise ValueError("reviewed_at timestamp is required")
    if not isinstance(reviewed_at, datetime) or reviewed_at.tzinfo is None:
        raise ValueError("reviewed_at must be timezone-aware")

    # Authoritative server clock resolution (strictly NO fallback to client-supplied reviewed_at)
    if server_now is not None:
        if not isinstance(server_now, datetime) or server_now.tzinfo is None:
            raise ValueError("server_now must be timezone-aware")
        effective_server_now = server_now
    else:
        effective_server_now = get_server_now()

    if effective_server_now is None or getattr(effective_server_now, "tzinfo", None) is None:
        raise ValueError("authoritative server time is unavailable or timezone-naive")

    # Validate setup_id binding, status, and validity window if provided or present
    target_setup = None
    target_setup_dict = None
    if setup_store is None:
        try:
            setup_store = SetupStore()
        except Exception:
            setup_store = None

    if setup_id:
        if setup_store is not None:
            try:
                target_setup = setup_store.get_setup(setup_id)
            except Exception:
                target_setup = None

        if target_setup is None:
            for sig_key, sig_val in snapshot.get("views", {}).get("v1_signals", {}).items():
                if isinstance(sig_val, dict):
                    conf = sig_val.get("confirmed_setup")
                    if isinstance(conf, dict) and conf.get("setup_id") == setup_id:
                        target_setup_dict = conf
                        break
            if target_setup_dict is None:
                final_cand = snapshot.get("views", {}).get("final_candidate", {})
                for c in final_cand.get("selected_candidates", []):
                    if isinstance(c, dict) and c.get("setup_id") == setup_id:
                        target_setup_dict = c
                        break
            if target_setup is None and target_setup_dict is None:
                raise ValueError(f"unknown setup_id '{setup_id}'")

        setup_sym = target_setup.symbol if target_setup else target_setup_dict.get("symbol")
        if symbol and setup_sym and symbol.strip().upper() != setup_sym.strip().upper():
            raise ValueError(
                f"mismatched review request: setup_id '{setup_id}' belongs to {setup_sym}, not {symbol}"
            )
        if not symbol and setup_sym:
            symbol = setup_sym

        setup_status = target_setup.status.value if target_setup else target_setup_dict.get("status")
        if setup_status in (V1SetupStatus.EXPIRED.value, V1SetupStatus.INVALIDATED.value, V1SetupStatus.REPLACED.value):
            raise ValueError(f"setup '{setup_id}' cannot be reviewed: current status is {setup_status}")

        setup_valid_until = target_setup.valid_until if target_setup else None
        if setup_valid_until is None and target_setup_dict:
            vu_str = target_setup_dict.get("valid_until")
            if vu_str:
                try:
                    setup_valid_until = datetime.fromisoformat(vu_str)
                except Exception:
                    pass

        if setup_valid_until is None:
            raise ValueError(f"setup '{setup_id}' has missing or unparseable validity deadline")
        if setup_valid_until.tzinfo is None:
            raise ValueError(f"setup '{setup_id}' validity deadline must be timezone-aware")

        # Authoritative server clock validation (takes precedence over client-supplied reviewed_at)
        if effective_server_now > setup_valid_until:
            raise ValueError(
                f"setup '{setup_id}' has expired (server time {effective_server_now.isoformat()} is past validity deadline {setup_valid_until.isoformat()})"
            )
        elif reviewed_at > setup_valid_until:
            raise ValueError(f"setup '{setup_id}' has expired (validity ended {setup_valid_until.isoformat()})")

    signal = _signal_from_snapshot(snapshot, symbol=symbol)
    review_action = ManualReviewAction(action)

    if review_action is ManualReviewAction.ACCEPT:
        # 1. Candidate presence and selection: must have an active candidate
        final_candidate = snapshot.get("views", {}).get("final_candidate", {})
        if isinstance(final_candidate, dict) and final_candidate:
            selected = final_candidate.get("selected")
            selected_candidates = final_candidate.get("selected_candidates")
            has_selected = isinstance(selected, dict) and bool(selected.get("symbol"))
            has_selected_candidates = (
                isinstance(selected_candidates, (list, tuple))
                and any(isinstance(c, dict) and bool(c.get("symbol")) for c in selected_candidates)
            )
            if not has_selected and not has_selected_candidates:
                raise ValueError("no final V1 candidate is currently selected")

        # 2. Independent fail-closed validation of market data freshness and feed health
        market = snapshot.get("market", {})
        market_status = str(market.get("status", "")).strip().upper()
        gates_candidates = [g for g in (signal.gates, snapshot.get("gates")) if isinstance(g, dict)]
        for gates in gates_candidates:
            states = gates.get("states", {})
            if states.get("data_fresh") is False:
                reason = (
                    gates.get("failure_reasons", {}).get("data_fresh")
                    or gates.get("reasons", {}).get("data_fresh")
                    or "Market data freshness validation failed"
                )
                raise ValueError(
                    f"cannot accept setup with failed market data freshness: {reason}"
                )

        freshness_state = str(market.get("freshness_state", "")).strip().upper()
        if freshness_state and freshness_state != "LIVE":
            reason = market.get("freshness_reason") or f"market data is {freshness_state}"
            raise ValueError(
                f"cannot accept setup with non-live market data [{freshness_state}]: {reason}"
            )

        if "FEED_ERROR" in market_status or (market and market.get("is_live") is False):
            raise ValueError(
                f"cannot accept setup with failed market data freshness: feed status {market_status or 'not live'}"
            )

        # 3. WAIT signal and candidate status validation
        if signal.signal.value == "WAIT":
            raise ValueError("WAIT signals cannot be accepted as trade setups")

        if isinstance(final_candidate, dict) and final_candidate:
            if final_candidate.get("status") != "VALID_SETUP":
                raise ValueError("final V1 candidate status is not a valid setup")

        # 4. Signal expiration
        if signal.valid_until is None:
            raise ValueError("cannot accept setup with missing validity deadline")
        sig_vu = signal.valid_until
        if hasattr(sig_vu, "to_pydatetime"):
            sig_vu = sig_vu.to_pydatetime()
        if sig_vu.tzinfo is None:
            raise ValueError("signal validity deadline must be timezone-aware")

        # Authoritative server clock validation (takes precedence over client-supplied reviewed_at)
        if effective_server_now > sig_vu:
            raise ValueError("expired V1 signals cannot be accepted")
        if reviewed_at > sig_vu:
            raise ValueError("expired V1 signals cannot be accepted")

        # 5. V1 hard gates overall approval
        for gates in gates_candidates:
            if gates.get("approved") is False:
                failed = gates.get("failed", [])
                raise ValueError(
                    f"cannot accept setup when V1 hard gates have failed: {', '.join(failed) if failed else 'unapproved'}"
                )

    reviewable_symbols = _reviewable_symbols(snapshot, require_valid_setup=(review_action is ManualReviewAction.ACCEPT))
    if signal.symbol.strip().upper() not in reviewable_symbols:
        primary = _reviewable_symbol(snapshot)
        raise ValueError(
            f"only the current final V1 candidate may be reviewed: {primary}"
        )

    return journal.record_review(
        signal,
        action=review_action,
        reviewed_at=reviewed_at,
        review_note=review_note,
    )


def record_outcome(
    *,
    journal: ManualReviewJournal,
    payload: dict[str, Any],
) -> ManualOutcomeRecord:
    review_id = str(payload.get("review_id", "")).strip()
    if not review_id:
        raise ValueError("review_id is required")

    reviews = {review.review_id: review for review in journal.reviews()}
    review = reviews.get(review_id)
    if review is None:
        raise ValueError("review_id does not exist")

    raw_observed = payload.get("observed_at")
    if not raw_observed:
        observed_at = datetime.now(timezone.utc)
    else:
        observed_at = datetime.fromisoformat(str(raw_observed))
    status = ManualOutcomeStatus(str(payload["status"]))
    # Validate execution and exit timestamp causality
    exec_dt = _parse_optional_datetime(payload, "execution_timestamp")
    exit_dt = _parse_optional_datetime(payload, "exit_timestamp")
    if exec_dt is not None and exit_dt is not None:
        if exit_dt < exec_dt:
            raise ValueError("exit_timestamp cannot precede execution_timestamp")

    entry_p = _parse_optional_float(payload, "entry_price")
    exit_p = _parse_optional_float(payload, "exit_price")
    if entry_p is not None and entry_p <= 0:
        raise ValueError("entry_price must be positive")
    if exit_p is not None and exit_p <= 0:
        raise ValueError("exit_price must be positive")

    note_text = str(payload.get("note", ""))
    if "[PROVENANCE: UNVERIFIED_OPERATOR_INPUT]" not in note_text:
        note_text = f"[PROVENANCE: UNVERIFIED_OPERATOR_INPUT] {note_text}".strip()

    outcome_payload = {
        "review_id": review_id,
        "signal_id": review.signal_id,
        "observed_at": observed_at.isoformat(),
        "status": status.value,
        "execution_timestamp": (
            exec_dt.isoformat()
            if exec_dt is not None
            else None
        ),
        "entry_price": entry_p,
        "exit_timestamp": (
            exit_dt.isoformat()
            if exit_dt is not None
            else None
        ),
        "exit_price": exit_p,
        "quantity": _parse_optional_float(payload, "quantity"),
        "fees": _parse_optional_float(payload, "fees"),
        "slippage_cost": _parse_optional_float(payload, "slippage_cost"),
        "net_pnl": _parse_optional_float(payload, "net_pnl"),
        "note": note_text,
    }
    outcome = ManualOutcomeRecord(
        outcome_id=_outcome_id(outcome_payload),
        review_id=review_id,
        signal_id=review.signal_id,
        observed_at=observed_at,
        status=status,
        execution_timestamp=exec_dt,
        entry_price=entry_p,
        exit_timestamp=exit_dt,
        exit_price=exit_p,
        quantity=_parse_optional_float(payload, "quantity"),
        fees=_parse_optional_float(payload, "fees"),
        slippage_cost=_parse_optional_float(payload, "slippage_cost"),
        net_pnl=_parse_optional_float(payload, "net_pnl"),
        note=note_text,
    )
    journal.record_outcome(outcome)
    return outcome


def execute_order(
    *,
    snapshot_path: Path,
    payload: dict[str, Any],
    journal: ManualReviewJournal | None = None,
    server_now: datetime | None = None,
) -> dict[str, Any]:
    snapshot = _read_json(snapshot_path)
    symbol = str(payload.get("symbol", "")).strip().upper()
    if not symbol:
        symbol = _reviewable_symbol(snapshot)
    if not symbol:
        raise ValueError("symbol is required")

    side = str(payload.get("side", "BUY")).strip().upper()
    if side not in {"BUY", "SELL"}:
        raise ValueError("side must be BUY or SELL")

    try:
        quantity = float(payload.get("quantity", 1))
        if quantity <= 0:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("quantity must be a positive number")

    mode = str(payload.get("mode", "SIMULATED")).strip().upper()
    if mode not in {"SIMULATED", "LIVE"}:
        raise ValueError("mode must be SIMULATED or LIVE")

    order_type = str(payload.get("order_type", "MARKET")).strip().upper()
    if order_type not in {"MARKET", "LIMIT"}:
        raise ValueError("order_type must be MARKET or LIMIT")

    effective_now = server_now or get_server_now()

    price = _parse_optional_float(payload, "price")
    if price is None or price <= 0:
        mkt_p = None
        market = snapshot.get("market", {})
        if market.get("symbol") == symbol and market.get("price"):
            mkt_p = market.get("price")
        if mkt_p is None:
            v1_sig = snapshot.get("v1_signal", {})
            if v1_sig.get("symbol") == symbol and v1_sig.get("entry"):
                mkt_p = v1_sig.get("entry")
        if mkt_p is None:
            v1_sigs = snapshot.get("views", {}).get("v1_signals", {})
            if symbol in v1_sigs and isinstance(v1_sigs[symbol], dict):
                mkt_p = v1_sigs[symbol].get("entry")
        price = float(mkt_p) if mkt_p else 100.0

    stop_loss = _parse_optional_float(payload, "stop_loss")
    target = _parse_optional_float(payload, "target")
    setup_id = str(payload.get("setup_id", "")).strip() or None

    if mode == "LIVE":
        token = os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip()
        if not token:
            raise ValueError(
                "Live broker execution rejected: UPSTOX_ACCESS_TOKEN is not configured in the environment. "
                "Switch to SIMULATED mode for risk-free testing or configure credentials."
            )
        raise ValueError(
            "Live broker execution is guarded: Live trading lock is ACTIVE. "
            "Please use SIMULATED mode for today's verification."
        )

    # SIMULATED MODE:
    # 5 bps slippage, 2 bps fee
    adverse = 0.0005
    if side == "BUY":
        fill_price = round(price * (1.0 + adverse), 2)
    else:
        fill_price = round(price * (1.0 - adverse), 2)

    fee = round(fill_price * quantity * 0.0002, 2)
    slippage_cost = round(abs(fill_price - price) * quantity, 2)
    order_id = f"SIM-{symbol}-{int(effective_now.timestamp())}"

    record = {
        "status": "FILLED",
        "order_id": order_id,
        "client_order_id": f"CL-{order_id}",
        "symbol": symbol,
        "side": side,
        "quantity": quantity,
        "order_type": order_type,
        "requested_price": round(price, 2),
        "filled_price": fill_price,
        "stop_loss": stop_loss,
        "target": target,
        "fee": fee,
        "slippage": slippage_cost,
        "mode": "SIMULATED",
        "executed_at": effective_now.isoformat(),
        "setup_id": setup_id,
        "message": f"Simulated order filled: {side} {quantity} {symbol} @ ₹{fill_price:.2f}",
    }

    try:
        orders_file = snapshot_path.parent / "orders.json"
        orders: list[dict[str, Any]] = []
        if orders_file.exists():
            try:
                orders = json.loads(orders_file.read_text(encoding="utf-8"))
            except Exception:
                orders = []
        orders.append(record)
        orders_file.write_text(json.dumps(orders, indent=2), encoding="utf-8")
    except Exception:
        pass

    return record


def square_off_order(
    *,
    snapshot_path: Path,
    payload: dict[str, Any],
    journal: ManualReviewJournal | None = None,
    server_now: datetime | None = None,
) -> dict[str, Any]:
    snapshot = _read_json(snapshot_path)
    symbol = str(payload.get("symbol", "")).strip().upper()
    if not symbol:
        symbol = _reviewable_symbol(snapshot)
    if not symbol:
        raise ValueError("symbol is required")

    try:
        quantity = float(payload.get("quantity", 1))
        if quantity <= 0:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("quantity must be a positive number")

    side = str(payload.get("side", "BUY")).strip().upper()
    entry_price = _parse_optional_float(payload, "entry_price")
    exit_price = _parse_optional_float(payload, "exit_price")

    if exit_price is None or exit_price <= 0:
        market = snapshot.get("market", {})
        if market.get("symbol") == symbol and market.get("price"):
            exit_price = float(market["price"])
        elif entry_price:
            exit_price = entry_price
        else:
            exit_price = 100.0

    reason = str(payload.get("reason", "MANUAL_EXIT")).strip()
    effective_now = server_now or get_server_now()

    gross_pnl = 0.0
    if entry_price is not None:
        if side == "BUY":
            gross_pnl = (exit_price - entry_price) * quantity
        else:
            gross_pnl = (entry_price - exit_price) * quantity

    fee = round(exit_price * quantity * 0.0002, 2)
    net_pnl = round(gross_pnl - fee, 2)

    record = {
        "status": "SQUARED_OFF",
        "symbol": symbol,
        "quantity": quantity,
        "side": side,
        "entry_price": entry_price,
        "exit_price": round(exit_price, 2),
        "gross_pnl": round(gross_pnl, 2),
        "fee": fee,
        "net_pnl": net_pnl,
        "reason": reason,
        "squared_off_at": effective_now.isoformat(),
        "message": f"Position in {symbol} squared off at ₹{exit_price:.2f}. PnL: ₹{net_pnl:+.2f} ({reason})",
    }

    review_id = str(payload.get("review_id", "")).strip()
    if review_id and journal is not None:
        try:
            outcome_payload = {
                "review_id": review_id,
                "status": ManualOutcomeStatus.CLOSED.value,
                "observed_at": effective_now.isoformat(),
                "execution_timestamp": payload.get("execution_timestamp") or effective_now.isoformat(),
                "exit_timestamp": effective_now.isoformat(),
                "entry_price": entry_price if (entry_price and entry_price > 0) else exit_price,
                "exit_price": exit_price,
                "net_pnl": net_pnl,
                "quantity": quantity,
                "fees": fee,
                "note": f"[SEMI_AUTO_DESK] [{reason}] {record['message']}",
            }
            record_outcome(journal=journal, payload=outcome_payload)
            record["journal_recorded"] = True
        except Exception as e:
            record["journal_error"] = str(e)

    try:
        orders_file = snapshot_path.parent / "orders.json"
        orders: list[dict[str, Any]] = []
        if orders_file.exists():
            try:
                orders = json.loads(orders_file.read_text(encoding="utf-8"))
            except Exception:
                orders = []
        orders.append(record)
        orders_file.write_text(json.dumps(orders, indent=2), encoding="utf-8")
    except Exception:
        pass

    return record


class DashboardHandler(BaseHTTPRequestHandler):
    snapshot_path: Path
    journal: ManualReviewJournal
    dashboard_path: Path
    news_service: NewsDashboardService | None = None

    def get_news_service(self) -> NewsDashboardService:
        if self.news_service is not None:
            return self.news_service
        return NewsDashboardService()

    def _send_json(self, status: int, payload: Any) -> None:
        body = _json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _request_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("request body must be valid JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("request body must be a JSON object")
        return payload

    def do_GET(self) -> None:  # noqa: N802
        route = urlparse(self.path).path
        try:
            if route == "/":
                self._send_file(self.dashboard_path)
                return
            if route == "/api/snapshot":
                self._send_json(200, _read_json(self.snapshot_path))
                return
            if route == "/api/reviews":
                self._send_json(
                    200,
                    {
                        "reviews": [item.to_dict() for item in self.journal.reviews()],
                        "outcomes": [item.to_dict() for item in self.journal.outcomes()],
                    },
                )
                return
            if route == "/api/timeline":
                snapshot = _read_json(self.snapshot_path)
                timeline = snapshot.get("maahi", {}).get("timeline") or snapshot.get("timeline") or []
                self._send_json(200, {"timeline": timeline})
                return
            if route == "/api/subsystems":
                snapshot = _read_json(self.snapshot_path)
                subsystems = snapshot.get("maahi", {}).get("subsystems") or snapshot.get("subsystems") or {}
                self._send_json(200, {"subsystems": subsystems})
                return
            if route == "/api/lifecycle/history":
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                date_param = params.get("date", [None])[0]
                if not date_param:
                    from zoneinfo import ZoneInfo
                    date_param = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
                from maahi.lifecycle import MaahiLifecycleOrchestrator
                repo_root = getattr(self, "repo_root", None)
                if repo_root is None and hasattr(self, "snapshot_path") and self.snapshot_path:
                    try:
                        repo_root = self.snapshot_path.resolve().parents[3]
                    except Exception:
                        repo_root = None
                orch = MaahiLifecycleOrchestrator(repo_root=repo_root, dry_run=True)
                history_data = orch.get_history_by_date(date_param)
                self._send_json(200, history_data)
                return

            # M6 News Monitoring & Dashboard API routes
            if route == "/api/news/overview":
                self._send_json(200, self.get_news_service().get_overview().to_dict())
                return
            if route == "/api/news/providers":
                self._send_json(
                    200,
                    [p.to_dict() for p in self.get_news_service().get_provider_health()],
                )
                return
            if route == "/api/news/feed":
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                symbol = params.get("symbol", [None])[0]
                category = params.get("category", [None])[0]
                sentiment = params.get("sentiment", [None])[0]
                query = params.get("q", [None])[0]
                as_of = _parse_datetime_param(params, "as_of")
                limit = _parse_int_param(params, "limit", 20)
                offset = _parse_int_param(params, "offset", 0)
                res = self.get_news_service().get_news_feed(
                    symbol=symbol,
                    category=category,
                    sentiment=sentiment,
                    search_query=query,
                    as_of=as_of,
                    limit=limit,
                    offset=offset,
                )
                self._send_json(200, res.to_dict())
                return
            if route.startswith("/api/news/symbol"):
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                symbol = params.get("symbol", [None])[0]
                parts = route.strip("/").split("/")
                if not symbol and len(parts) >= 4:
                    symbol = parts[3]
                if not symbol:
                    raise ValueError("symbol query parameter is required")
                as_of = _parse_datetime_param(params, "as_of")
                res = self.get_news_service().get_symbol_news_risk(symbol=symbol, as_of=as_of)
                self._send_json(200, res.to_dict())
                return
            if route == "/api/decisions":
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                symbol = params.get("symbol", [None])[0]
                status = params.get("status", [None])[0]
                as_of = _parse_datetime_param(params, "as_of")
                limit = _parse_int_param(params, "limit", 20)
                offset = _parse_int_param(params, "offset", 0)
                res = self.get_news_service().get_decisions(
                    symbol=symbol,
                    status=status,
                    as_of=as_of,
                    limit=limit,
                    offset=offset,
                )
                self._send_json(200, res.to_dict())
                return
            if route.startswith("/api/decisions/"):
                decision_id = route.strip("/").split("/")[-1]
                rec = self.get_news_service().get_decision_detail(decision_id)
                if rec is None:
                    self._send_json(404, {"error": f"decision not found: {decision_id}"})
                else:
                    self._send_json(200, rec.to_dict())
                return
            if route == "/api/replay/runs":
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                limit = _parse_int_param(params, "limit", 10)
                offset = _parse_int_param(params, "offset", 0)
                res = self.get_news_service().list_replay_runs(limit=limit, offset=offset)
                self._send_json(200, res.to_dict())
                return
            if route.startswith("/api/replay/runs/"):
                replay_id = route.strip("/").split("/")[-1]
                detail = self.get_news_service().get_replay_detail(replay_id)
                if detail is None:
                    self._send_json(404, {"error": f"replay run not found: {replay_id}"})
                else:
                    self._send_json(200, detail)
                return
            if route == "/api/diagnostics":
                self._send_json(200, self.get_news_service().get_diagnostics())
                return
            if route == "/api/orders":
                orders_path = self.snapshot_path.parent / "orders.json"
                orders: list[dict[str, Any]] = []
                if orders_path.exists():
                    try:
                        orders = json.loads(orders_path.read_text(encoding="utf-8"))
                    except Exception:
                        orders = []
                self._send_json(200, {"orders": orders})
                return

            self._send_json(404, {"error": "not_found"})
        except (ValueError, KeyError) as exc:
            self._send_json(400, {"error": str(exc)})
        except DashboardConfigurationError as exc:
            self._send_json(503, {"error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        route = urlparse(self.path).path
        try:
            payload = self._request_json()
            if route == "/api/review":
                action = str(payload.get("action", "")).strip().upper()
                if action not in {item.value for item in ManualReviewAction}:
                    raise ValueError("action must be ACCEPT or REJECT")
                setup_id = str(payload.get("setup_id", "")).strip() or None
                raw_reviewed_at = payload.get("reviewed_at")
                if not raw_reviewed_at:
                    raise ValueError("reviewed_at is required")
                try:
                    reviewed_at = datetime.fromisoformat(str(raw_reviewed_at))
                except Exception as exc:
                    raise ValueError("reviewed_at must be a valid ISO timestamp") from exc
                if reviewed_at.tzinfo is None:
                    raise ValueError("reviewed_at must be timezone-aware")

                server_clock = getattr(self, "server_clock", None)
                if callable(server_clock):
                    server_now = server_clock()
                    if not isinstance(server_now, datetime) or server_now.tzinfo is None:
                        raise ValueError("server clock must be timezone-aware")
                else:
                    server_now = get_server_now()

                record = record_review(
                    snapshot_path=self.snapshot_path,
                    journal=self.journal,
                    action=action,
                    reviewed_at=reviewed_at,
                    review_note=str(payload.get("review_note", "")),
                    symbol=str(payload.get("symbol", "")).strip().upper() or None,
                    setup_id=setup_id,
                    server_now=server_now,
                )
                self._send_json(201, record.to_dict())
                return

            if route == "/api/outcome":
                record = record_outcome(journal=self.journal, payload=payload)
                self._send_json(201, record.to_dict())
                return

            if route == "/api/order/execute":
                server_clock = getattr(self, "server_clock", None)
                if callable(server_clock):
                    server_now = server_clock()
                    if not isinstance(server_now, datetime) or server_now.tzinfo is None:
                        raise ValueError("server clock must be timezone-aware")
                else:
                    server_now = get_server_now()

                record = execute_order(
                    snapshot_path=self.snapshot_path,
                    payload=payload,
                    journal=self.journal,
                    server_now=server_now,
                )
                self._send_json(201, record)
                return

            if route == "/api/order/square_off":
                server_clock = getattr(self, "server_clock", None)
                if callable(server_clock):
                    server_now = server_clock()
                    if not isinstance(server_now, datetime) or server_now.tzinfo is None:
                        raise ValueError("server clock must be timezone-aware")
                else:
                    server_now = get_server_now()

                record = square_off_order(
                    snapshot_path=self.snapshot_path,
                    payload=payload,
                    journal=self.journal,
                    server_now=server_now,
                )
                self._send_json(200, record)
                return

            self._send_json(404, {"error": "not_found"})
        except (DashboardConfigurationError, KeyError, TypeError, ValueError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[dashboard] {fmt % args}")


def serve(*, host: str, port: int, snapshot_path: Path, journal_path: Path) -> None:
    _validate_loopback_host(host)
    dashboard_path = Path(__file__).with_name("index.html")
    if not dashboard_path.exists():
        raise DashboardConfigurationError(f"dashboard index does not exist: {dashboard_path}")

    journal = build_journal(snapshot_path=snapshot_path, journal_path=journal_path)

    news_service = NewsDashboardService()

    handler = type(
        "ConfiguredDashboardHandler",
        (DashboardHandler,),
        {
            "snapshot_path": snapshot_path,
            "journal": journal,
            "dashboard_path": dashboard_path,
            "news_service": news_service,
        },
    )
    server = ThreadingHTTPServer((host, port), handler)
    print(f"STOCK_BOT V1 dashboard: http://{host}:{port}/")
    print(f"snapshot: {snapshot_path}")
    print(f"journal: {journal_path}")
    server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the local STOCK_BOT V1 manual-review dashboard.")
    default_snapshot = Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json")
    parser.add_argument("--snapshot-path", default=default_snapshot, type=Path, help="Path to operator snapshot JSON (default: LOCAL-REVIEW/operator_snapshot.json)")
    parser.add_argument("--journal-path", default=None, type=Path, help="Path to manual review journal JSONL (default: <snapshot_dir>/manual_review.jsonl)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8765, type=int)
    args = parser.parse_args()
    journal_path = args.journal_path or (args.snapshot_path.parent / "manual_review.jsonl")
    serve(
        host=args.host,
        port=args.port,
        snapshot_path=args.snapshot_path,
        journal_path=journal_path,
    )


if __name__ == "__main__":
    main()
