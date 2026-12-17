"""Interactive Telegram Subscription, Payment & Trade Forwarding Bot."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import html
import json
import os
from pathlib import Path
import sqlite3
from threading import Event, RLock, Thread
from typing import Any, Callable, Iterator, Mapping
import urllib.request
import uuid

from desktop.accept_trade_notifier import is_accept_active


DEFAULT_SUBSCRIBERS_PATH = Path(".stock_bot_runtime") / "telegram_subscribers.json"
DEFAULT_SUBSCRIPTION_DB_PATH = Path(".stock_bot_runtime") / "telegram_subscriptions.db"
DEFAULT_UPI_QR_PATH = Path(__file__).resolve().parent / "assets" / "upi_payment_qr.png"
DEFAULT_SUPPORT_USERNAME = "@vishal"
DEFAULT_CHANNEL_URL = "https://t.me/trade_withai"
DEFAULT_FORCE_JOIN_CHANNEL = "@trade_withai"
_IST = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True, slots=True)
class SubscriptionPlan:
    """Definition of a time-bound Telegram signal subscription plan."""

    plan_id: str
    title: str
    days: int
    amount_paise: int
    currency: str = "INR"
    description: str = ""
    one_time_only: bool = False
    duration_minutes: int | None = None

    @property
    def duration_delta(self) -> timedelta:
        if self.duration_minutes is not None:
            return timedelta(minutes=self.duration_minutes)
        return timedelta(days=self.days)

    @property
    def duration_label(self) -> str:
        if self.duration_minutes is not None:
            return f"{self.duration_minutes} mins"
        return f"{self.days} days"

    @property
    def display_price(self) -> str:
        if self.amount_paise <= 0:
            return "FREE"
        rupees = self.amount_paise / 100.0
        if rupees.is_integer():
            return f"₹{int(rupees):,}"
        return f"₹{rupees:,.2f}"


SUBSCRIPTION_PLANS: dict[str, SubscriptionPlan] = {
    "plan_early_bird": SubscriptionPlan(
        plan_id="plan_early_bird",
        title="Early Bird Offer (30 Days)",
        days=30,
        amount_paise=500,
        description="One-time 30-day Early Bird Offer for ₹5 (Admin approval required).",
        one_time_only=True,
    ),
    "plan_free_trial_30d": SubscriptionPlan(
        plan_id="plan_free_trial_30d",
        title="30 Days Free Trial",
        days=30,
        amount_paise=0,
        description="One-time 30-day Free Trial (Admin approval required).",
        one_time_only=True,
    ),
    "plan_7d": SubscriptionPlan(
        plan_id="plan_7d",
        title="7 Days Trial Pass",
        days=7,
        amount_paise=19900,
        description="Full access to live ACCEPT TRADE alerts & chart proof for 7 days.",
    ),
    "plan_1m": SubscriptionPlan(
        plan_id="plan_1m",
        title="1 Month Pro",
        days=30,
        amount_paise=49900,
        description="Full access to live ACCEPT TRADE alerts & chart proof for 30 days.",
    ),
    "plan_3m": SubscriptionPlan(
        plan_id="plan_3m",
        title="3 Months Quarterly",
        days=90,
        amount_paise=129900,
        description="Full access to live ACCEPT TRADE alerts & chart proof for 90 days.",
    ),
    "plan_1y": SubscriptionPlan(
        plan_id="plan_1y",
        title="1 Year Annual VIP",
        days=365,
        amount_paise=399900,
        description="Full access to live ACCEPT TRADE alerts & chart proof for 365 days.",
    ),
}


@dataclass(frozen=True, slots=True)
class UserSubscription:
    """Snapshot of a user's subscription record from SQLite."""

    chat_id: str
    username: str
    first_name: str
    plan_id: str | None
    subscription_started_at: datetime | None
    subscription_expires_at: datetime | None
    is_active: bool
    early_bird_claimed: bool = False
    notified_milestones: str = ""
    countdown_message_id: int | None = None
    countdown_updated_at: datetime | None = None

    def is_valid_at(self, now: datetime | None = None) -> bool:
        if not self.is_active or self.subscription_expires_at is None:
            return False
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        exp = self.subscription_expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return exp > ref


@dataclass(frozen=True, slots=True)
class PaymentRequestRecord:
    """Manual UPI UTR payment verification request."""

    request_id: str
    chat_id: str
    username: str
    first_name: str
    plan_id: str
    plan_title: str
    amount_paise: int
    utr: str
    status: str
    decline_reason: str
    submitted_at: str
    reviewed_at: str | None

    def as_dict(self) -> dict[str, Any]:
        rupees = self.amount_paise / 100.0
        sub_dt = _parse_iso(self.submitted_at)
        ist_dt = sub_dt.astimezone(_IST) if sub_dt is not None else None
        return {
            "request_id": self.request_id,
            "chat_id": self.chat_id,
            "username": self.username,
            "first_name": self.first_name,
            "plan_id": self.plan_id,
            "plan_title": self.plan_title,
            "amount_paise": self.amount_paise,
            "amount_inr": rupees,
            "amount_display": "FREE" if self.amount_paise <= 0 else (f"₹{int(rupees):,}" if rupees.is_integer() else f"₹{rupees:,.2f}"),
            "utr": self.utr,
            "status": self.status,
            "decline_reason": self.decline_reason,
            "submitted_at": self.submitted_at,
            "submitted_date_ist": ist_dt.strftime("%Y-%m-%d") if ist_dt else "",
            "submitted_time_ist": ist_dt.strftime("%H:%M:%S IST") if ist_dt else "",
            "reviewed_at": self.reviewed_at,
        }


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def format_ist_datetime(dt: datetime | None) -> str:
    """Format a datetime in Indian Standard Time (IST)."""
    if dt is None:
        return "N/A"
    aware = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return aware.astimezone(_IST).strftime("%d %b %Y, %I:%M %p IST")


class TelegramSubscriptionStore:
    """SQLite-backed store tracking time-bound Telegram user subscriptions and payments."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path or DEFAULT_SUBSCRIPTION_DB_PATH)
        self._lock = RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            conn.row_factory = sqlite3.Row
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        chat_id TEXT PRIMARY KEY,
                        username TEXT NOT NULL DEFAULT '',
                        first_name TEXT NOT NULL DEFAULT '',
                        plan_id TEXT,
                        pending_plan_id TEXT,
                        subscription_started_at TEXT,
                        subscription_expires_at TEXT,
                        is_active INTEGER NOT NULL DEFAULT 0,
                        early_bird_claimed INTEGER NOT NULL DEFAULT 0,
                        notified_milestones TEXT NOT NULL DEFAULT '',
                        countdown_message_id INTEGER,
                        countdown_updated_at TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS payments (
                        payment_id TEXT PRIMARY KEY,
                        chat_id TEXT NOT NULL,
                        plan_id TEXT NOT NULL,
                        amount_paise INTEGER NOT NULL,
                        currency TEXT NOT NULL DEFAULT 'INR',
                        provider_payment_charge_id TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS payment_requests (
                        request_id TEXT PRIMARY KEY,
                        chat_id TEXT NOT NULL,
                        username TEXT NOT NULL DEFAULT '',
                        first_name TEXT NOT NULL DEFAULT '',
                        plan_id TEXT NOT NULL,
                        amount_paise INTEGER NOT NULL,
                        utr TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'PENDING',
                        decline_reason TEXT NOT NULL DEFAULT '',
                        submitted_at TEXT NOT NULL,
                        reviewed_at TEXT
                    );

                    CREATE INDEX IF NOT EXISTS idx_users_active_expiry
                        ON users (is_active, subscription_expires_at);
                    CREATE INDEX IF NOT EXISTS idx_payment_requests_status
                        ON payment_requests (status, submitted_at);
                    """
                )
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
                if "pending_plan_id" not in cols:
                    conn.execute("ALTER TABLE users ADD COLUMN pending_plan_id TEXT")
                if "early_bird_claimed" not in cols:
                    conn.execute("ALTER TABLE users ADD COLUMN early_bird_claimed INTEGER NOT NULL DEFAULT 0")
                if "notified_milestones" not in cols:
                    conn.execute("ALTER TABLE users ADD COLUMN notified_milestones TEXT NOT NULL DEFAULT ''")
                if "countdown_message_id" not in cols:
                    conn.execute("ALTER TABLE users ADD COLUMN countdown_message_id INTEGER")
                if "countdown_updated_at" not in cols:
                    conn.execute("ALTER TABLE users ADD COLUMN countdown_updated_at TEXT")

    def upsert_user(self, chat_id: str | int, *, username: str = "", first_name: str = "") -> UserSubscription:
        cid = str(chat_id).strip()
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (chat_id, username, first_name, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, 0, ?, ?)
                    ON CONFLICT(chat_id) DO UPDATE SET
                        username = CASE WHEN excluded.username != '' THEN excluded.username ELSE users.username END,
                        first_name = CASE WHEN excluded.first_name != '' THEN excluded.first_name ELSE users.first_name END,
                        updated_at = excluded.updated_at
                    """,
                    (cid, username, first_name, now_iso, now_iso),
                )
        sub = self.get_user(cid)
        assert sub is not None
        return sub

    def set_pending_plan(self, chat_id: str | int, plan_id: str | None) -> None:
        cid = str(chat_id).strip()
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (chat_id, pending_plan_id, is_active, created_at, updated_at)
                    VALUES (?, ?, 0, ?, ?)
                    ON CONFLICT(chat_id) DO UPDATE SET
                        pending_plan_id = excluded.pending_plan_id,
                        updated_at = excluded.updated_at
                    """,
                    (cid, plan_id, now_iso, now_iso),
                )

    def get_pending_plan(self, chat_id: str | int) -> str | None:
        cid = str(chat_id).strip()
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT pending_plan_id FROM users WHERE chat_id = ?", (cid,)).fetchone()
        if row is None:
            return None
        val = row["pending_plan_id"]
        return str(val) if val else None

    def submit_payment_request(
        self,
        chat_id: str | int,
        plan_id: str,
        utr: str,
        *,
        username: str = "",
        first_name: str = "",
        now: datetime | None = None,
    ) -> PaymentRequestRecord:
        plan = SUBSCRIPTION_PLANS[plan_id]
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        cid = str(chat_id).strip()
        clean_utr = utr.strip().upper()
        req_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
        now_iso = ref.isoformat()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO payment_requests (
                        request_id, chat_id, username, first_name, plan_id,
                        amount_paise, utr, status, decline_reason, submitted_at, reviewed_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', '', ?, NULL)
                    """,
                    (req_id, cid, username, first_name, plan.plan_id, plan.amount_paise, clean_utr, now_iso),
                )
                conn.execute(
                    "UPDATE users SET pending_plan_id = NULL, updated_at = ? WHERE chat_id = ?",
                    (now_iso, cid),
                )
        return self.get_payment_request(req_id)  # type: ignore[return-value]

    def get_payment_request(self, request_id: str) -> PaymentRequestRecord | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM payment_requests WHERE request_id = ?", (request_id,)).fetchone()
        if row is None:
            return None
        plan = SUBSCRIPTION_PLANS.get(row["plan_id"])
        return PaymentRequestRecord(
            request_id=row["request_id"],
            chat_id=row["chat_id"],
            username=row["username"] or "",
            first_name=row["first_name"] or "",
            plan_id=row["plan_id"],
            plan_title=plan.title if plan else row["plan_id"],
            amount_paise=int(row["amount_paise"]),
            utr=row["utr"],
            status=row["status"],
            decline_reason=row["decline_reason"] or "",
            submitted_at=row["submitted_at"],
            reviewed_at=row["reviewed_at"],
        )

    def list_payment_requests(self, *, status: str | None = None, limit: int = 50) -> list[PaymentRequestRecord]:
        with self._lock:
            with self._connect() as conn:
                if status:
                    rows = conn.execute(
                        "SELECT * FROM payment_requests WHERE status = ? ORDER BY submitted_at DESC LIMIT ?",
                        (status.upper(), int(limit)),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM payment_requests ORDER BY submitted_at DESC LIMIT ?",
                        (int(limit),),
                    ).fetchall()
        out: list[PaymentRequestRecord] = []
        for row in rows:
            plan = SUBSCRIPTION_PLANS.get(row["plan_id"])
            out.append(
                PaymentRequestRecord(
                    request_id=row["request_id"],
                    chat_id=row["chat_id"],
                    username=row["username"] or "",
                    first_name=row["first_name"] or "",
                    plan_id=row["plan_id"],
                    plan_title=plan.title if plan else row["plan_id"],
                    amount_paise=int(row["amount_paise"]),
                    utr=row["utr"],
                    status=row["status"],
                    decline_reason=row["decline_reason"] or "",
                    submitted_at=row["submitted_at"],
                    reviewed_at=row["reviewed_at"],
                )
            )
        return out

    def approve_payment_request(
        self,
        request_id: str,
        *,
        now: datetime | None = None,
    ) -> tuple[PaymentRequestRecord, UserSubscription]:
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        now_iso = ref.isoformat()
        with self._lock:
            rec = self.get_payment_request(request_id)
            if rec is None:
                raise KeyError(f"Payment request not found: {request_id}")
            if rec.status != "PENDING":
                raise ValueError(f"Payment request {request_id} is already {rec.status}")
            sub = self.activate_subscription(
                rec.chat_id,
                rec.plan_id,
                provider_charge_id=f"UTR:{rec.utr}",
                username=rec.username,
                first_name=rec.first_name,
                now=ref,
            )
            with self._connect() as conn:
                conn.execute(
                    "UPDATE payment_requests SET status = 'APPROVED', reviewed_at = ? WHERE request_id = ?",
                    (now_iso, request_id),
                )
            updated = self.get_payment_request(request_id)
            assert updated is not None
            return updated, sub

    def decline_payment_request(
        self,
        request_id: str,
        *,
        reason: str = "",
        now: datetime | None = None,
    ) -> PaymentRequestRecord:
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        now_iso = ref.isoformat()
        with self._lock:
            rec = self.get_payment_request(request_id)
            if rec is None:
                raise KeyError(f"Payment request not found: {request_id}")
            if rec.status != "PENDING":
                raise ValueError(f"Payment request {request_id} is already {rec.status}")
            with self._connect() as conn:
                conn.execute(
                    "UPDATE payment_requests SET status = 'DECLINED', decline_reason = ?, reviewed_at = ? WHERE request_id = ?",
                    (reason.strip(), now_iso, request_id),
                )
            updated = self.get_payment_request(request_id)
            assert updated is not None
            return updated

    def get_user(self, chat_id: str | int) -> UserSubscription | None:
        cid = str(chat_id).strip()
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM users WHERE chat_id = ?", (cid,)).fetchone()
        if row is None:
            return None
        return UserSubscription(
            chat_id=row["chat_id"],
            username=row["username"] or "",
            first_name=row["first_name"] or "",
            plan_id=row["plan_id"],
            subscription_started_at=_parse_iso(row["subscription_started_at"]),
            subscription_expires_at=_parse_iso(row["subscription_expires_at"]),
            is_active=bool(row["is_active"]),
            early_bird_claimed=bool(row["early_bird_claimed"]) if "early_bird_claimed" in row.keys() else False,
            notified_milestones=str(row["notified_milestones"] or "") if "notified_milestones" in row.keys() else "",
            countdown_message_id=int(row["countdown_message_id"]) if ("countdown_message_id" in row.keys() and row["countdown_message_id"] is not None) else None,
            countdown_updated_at=_parse_iso(row["countdown_updated_at"]) if "countdown_updated_at" in row.keys() else None,
        )

    def has_claimed_early_bird(self, chat_id: str | int) -> bool:
        cid = str(chat_id).strip()
        sub = self.get_user(cid)
        if sub is not None and sub.early_bird_claimed:
            return True
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    SELECT 1 FROM payment_requests
                    WHERE chat_id = ? AND plan_id = 'plan_early_bird' AND status IN ('PENDING', 'APPROVED')
                    LIMIT 1
                    """,
                    (cid,),
                ).fetchone()
                if row is not None:
                    return True
                row2 = conn.execute(
                    """
                    SELECT 1 FROM payments
                    WHERE chat_id = ? AND plan_id = 'plan_early_bird' AND status = 'SUCCEEDED'
                    LIMIT 1
                    """,
                    (cid,),
                ).fetchone()
                return row2 is not None

    def activate_subscription(
        self,
        chat_id: str | int,
        plan_id: str,
        *,
        provider_charge_id: str = "",
        username: str = "",
        first_name: str = "",
        now: datetime | None = None,
    ) -> UserSubscription:
        plan = SUBSCRIPTION_PLANS[plan_id]
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        cid = str(chat_id).strip()

        with self._lock:
            existing = self.get_user(cid)
            base_start = ref
            if existing is not None and existing.is_valid_at(ref) and existing.subscription_expires_at is not None:
                base_start = existing.subscription_expires_at
            expires_at = base_start + plan.duration_delta
            now_iso = ref.isoformat()
            payment_id = f"pay_{uuid.uuid4().hex[:12]}"

            early_bird_flag = 1 if (plan.one_time_only or (existing is not None and existing.early_bird_claimed)) else 0
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (
                        chat_id, username, first_name, plan_id,
                        subscription_started_at, subscription_expires_at,
                        is_active, early_bird_claimed, notified_milestones,
                        countdown_message_id, countdown_updated_at,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 1, ?, '', NULL, NULL, ?, ?)
                    ON CONFLICT(chat_id) DO UPDATE SET
                        username = CASE WHEN excluded.username != '' THEN excluded.username ELSE users.username END,
                        first_name = CASE WHEN excluded.first_name != '' THEN excluded.first_name ELSE users.first_name END,
                        plan_id = excluded.plan_id,
                        subscription_started_at = excluded.subscription_started_at,
                        subscription_expires_at = excluded.subscription_expires_at,
                        is_active = 1,
                        early_bird_claimed = CASE WHEN excluded.early_bird_claimed = 1 THEN 1 ELSE users.early_bird_claimed END,
                        pending_plan_id = NULL,
                        notified_milestones = '',
                        countdown_message_id = NULL,
                        countdown_updated_at = NULL,
                        updated_at = excluded.updated_at
                    """,
                    (
                        cid,
                        username,
                        first_name,
                        plan.plan_id,
                        now_iso,
                        expires_at.isoformat(),
                        early_bird_flag,
                        now_iso,
                        now_iso,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO payments (
                        payment_id, chat_id, plan_id, amount_paise,
                        currency, provider_payment_charge_id, status, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 'SUCCEEDED', ?)
                    """,
                    (
                        payment_id,
                        cid,
                        plan.plan_id,
                        plan.amount_paise,
                        plan.currency,
                        provider_charge_id,
                        now_iso,
                    ),
                )
        sub = self.get_user(cid)
        assert sub is not None
        return sub

    def set_pending_plan(self, chat_id: str | int, plan_id: str | None) -> None:
        cid = str(chat_id).strip()
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO users (chat_id, pending_plan_id, is_active, created_at, updated_at)
                    VALUES (?, ?, 0, ?, ?)
                    ON CONFLICT(chat_id) DO UPDATE SET
                        pending_plan_id = excluded.pending_plan_id,
                        updated_at = excluded.updated_at
                    """,
                    (cid, plan_id, now_iso, now_iso),
                )

    def get_pending_plan(self, chat_id: str | int) -> str | None:
        cid = str(chat_id).strip()
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT pending_plan_id FROM users WHERE chat_id = ?", (cid,)).fetchone()
        if row is None:
            return None
        val = row["pending_plan_id"]
        return str(val) if val else None

    def submit_payment_request(
        self,
        chat_id: str | int,
        plan_id: str,
        utr: str,
        *,
        username: str = "",
        first_name: str = "",
        now: datetime | None = None,
    ) -> PaymentRequestRecord:
        plan = SUBSCRIPTION_PLANS[plan_id]
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        cid = str(chat_id).strip()
        clean_utr = utr.strip().upper()
        req_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
        now_iso = ref.isoformat()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO payment_requests (
                        request_id, chat_id, username, first_name, plan_id,
                        amount_paise, utr, status, decline_reason, submitted_at, reviewed_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', '', ?, NULL)
                    """,
                    (req_id, cid, username, first_name, plan.plan_id, plan.amount_paise, clean_utr, now_iso),
                )
                conn.execute(
                    "UPDATE users SET pending_plan_id = NULL, updated_at = ? WHERE chat_id = ?",
                    (now_iso, cid),
                )
        return self.get_payment_request(req_id)  # type: ignore[return-value]

    def get_payment_request(self, request_id: str) -> PaymentRequestRecord | None:
        with self._lock:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM payment_requests WHERE request_id = ?", (request_id,)).fetchone()
        if row is None:
            return None
        plan = SUBSCRIPTION_PLANS.get(row["plan_id"])
        return PaymentRequestRecord(
            request_id=row["request_id"],
            chat_id=row["chat_id"],
            username=row["username"] or "",
            first_name=row["first_name"] or "",
            plan_id=row["plan_id"],
            plan_title=plan.title if plan else row["plan_id"],
            amount_paise=int(row["amount_paise"]),
            utr=row["utr"],
            status=row["status"],
            decline_reason=row["decline_reason"] or "",
            submitted_at=row["submitted_at"],
            reviewed_at=row["reviewed_at"],
        )

    def list_payment_requests(self, *, status: str | None = None, limit: int = 50) -> list[PaymentRequestRecord]:
        with self._lock:
            with self._connect() as conn:
                if status:
                    rows = conn.execute(
                        "SELECT * FROM payment_requests WHERE status = ? ORDER BY submitted_at DESC LIMIT ?",
                        (status.upper(), int(limit)),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM payment_requests ORDER BY submitted_at DESC LIMIT ?",
                        (int(limit),),
                    ).fetchall()
        out: list[PaymentRequestRecord] = []
        for row in rows:
            plan = SUBSCRIPTION_PLANS.get(row["plan_id"])
            out.append(
                PaymentRequestRecord(
                    request_id=row["request_id"],
                    chat_id=row["chat_id"],
                    username=row["username"] or "",
                    first_name=row["first_name"] or "",
                    plan_id=row["plan_id"],
                    plan_title=plan.title if plan else row["plan_id"],
                    amount_paise=int(row["amount_paise"]),
                    utr=row["utr"],
                    status=row["status"],
                    decline_reason=row["decline_reason"] or "",
                    submitted_at=row["submitted_at"],
                    reviewed_at=row["reviewed_at"],
                )
            )
        return out

    def approve_payment_request(
        self,
        request_id: str,
        *,
        now: datetime | None = None,
    ) -> tuple[PaymentRequestRecord, UserSubscription]:
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        now_iso = ref.isoformat()
        with self._lock:
            rec = self.get_payment_request(request_id)
            if rec is None:
                raise KeyError(f"Payment request not found: {request_id}")
            if rec.status != "PENDING":
                raise ValueError(f"Payment request {request_id} is already {rec.status}")
            sub = self.activate_subscription(
                rec.chat_id,
                rec.plan_id,
                provider_charge_id=f"UTR:{rec.utr}",
                username=rec.username,
                first_name=rec.first_name,
                now=ref,
            )
            with self._connect() as conn:
                conn.execute(
                    "UPDATE payment_requests SET status = 'APPROVED', reviewed_at = ? WHERE request_id = ?",
                    (now_iso, request_id),
                )
            updated = self.get_payment_request(request_id)
            assert updated is not None
            return updated, sub

    def decline_payment_request(
        self,
        request_id: str,
        *,
        reason: str = "",
        now: datetime | None = None,
    ) -> PaymentRequestRecord:
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        now_iso = ref.isoformat()
        with self._lock:
            rec = self.get_payment_request(request_id)
            if rec is None:
                raise KeyError(f"Payment request not found: {request_id}")
            if rec.status != "PENDING":
                raise ValueError(f"Payment request {request_id} is already {rec.status}")
            with self._connect() as conn:
                conn.execute(
                    "UPDATE payment_requests SET status = 'DECLINED', decline_reason = ?, reviewed_at = ? WHERE request_id = ?",
                    (reason.strip(), now_iso, request_id),
                )
            updated = self.get_payment_request(request_id)
            assert updated is not None
            return updated

    def revoke_subscription(self, chat_id: str | int) -> bool:
        cid = str(chat_id).strip()
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(
                    "UPDATE users SET is_active = 0, updated_at = ? WHERE chat_id = ? AND is_active = 1",
                    (now_iso, cid),
                )
                return cur.rowcount > 0

    def expire_overdue_subscriptions(self, now: datetime | None = None) -> list[UserSubscription]:
        """Deactivate overdue subscriptions and return the users that just expired."""
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        ref_iso = ref.isoformat()
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM users
                    WHERE is_active = 1
                      AND (subscription_expires_at IS NULL OR subscription_expires_at <= ?)
                    """,
                    (ref_iso,),
                ).fetchall()
                if not rows:
                    return []
                conn.execute(
                    """
                    UPDATE users
                    SET is_active = 0, updated_at = ?
                    WHERE is_active = 1
                      AND (subscription_expires_at IS NULL OR subscription_expires_at <= ?)
                    """,
                    (ref_iso, ref_iso),
                )
        expired: list[UserSubscription] = []
        for row in rows:
            expired.append(
                UserSubscription(
                    chat_id=row["chat_id"],
                    username=row["username"] or "",
                    first_name=row["first_name"] or "",
                    plan_id=row["plan_id"],
                    subscription_started_at=_parse_iso(row["subscription_started_at"]),
                    subscription_expires_at=_parse_iso(row["subscription_expires_at"]),
                    is_active=False,
                    early_bird_claimed=bool(row["early_bird_claimed"]) if "early_bird_claimed" in row.keys() else False,
                )
            )
        return expired

    def is_user_active(self, chat_id: str | int, now: datetime | None = None) -> bool:
        self.expire_overdue_subscriptions(now=now)
        sub = self.get_user(chat_id)
        return sub.is_valid_at(now=now) if sub is not None else False

    def list_active_chat_ids(self, now: datetime | None = None) -> list[str]:
        self.expire_overdue_subscriptions(now=now)
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        ref_iso = ref.isoformat()
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT chat_id FROM users
                    WHERE is_active = 1 AND subscription_expires_at > ?
                    ORDER BY created_at ASC
                    """,
                    (ref_iso,),
                ).fetchall()
        return [str(r["chat_id"]) for r in rows]

    def list_active_users(self, now: datetime | None = None) -> list[UserSubscription]:
        self.expire_overdue_subscriptions(now=now)
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        ref_iso = ref.isoformat()
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM users
                    WHERE is_active = 1 AND subscription_expires_at > ?
                    ORDER BY created_at ASC
                    """,
                    (ref_iso,),
                ).fetchall()
        return [
            UserSubscription(
                chat_id=row["chat_id"],
                username=row["username"] or "",
                first_name=row["first_name"] or "",
                plan_id=row["plan_id"],
                subscription_started_at=_parse_iso(row["subscription_started_at"]),
                subscription_expires_at=_parse_iso(row["subscription_expires_at"]),
                is_active=bool(row["is_active"]),
                early_bird_claimed=bool(row["early_bird_claimed"]) if "early_bird_claimed" in row.keys() else False,
                notified_milestones=str(row["notified_milestones"] or "") if "notified_milestones" in row.keys() else "",
                countdown_message_id=int(row["countdown_message_id"]) if ("countdown_message_id" in row.keys() and row["countdown_message_id"] is not None) else None,
                countdown_updated_at=_parse_iso(row["countdown_updated_at"]) if "countdown_updated_at" in row.keys() else None,
            )
            for row in rows
        ]

    def list_all_users(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Return all registered Telegram users and their Chat IDs for the admin dashboard."""
        self.expire_overdue_subscriptions(now=now)
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM users
                    ORDER BY is_active DESC, updated_at DESC
                    """
                ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            pid = row["plan_id"]
            plan = SUBSCRIPTION_PLANS.get(str(pid or ""))
            exp_dt = _parse_iso(row["subscription_expires_at"])
            is_act = bool(row["is_active"])
            status = "ACTIVE" if is_act else ("EXPIRED" if exp_dt is not None else "NEW")
            out.append(
                {
                    "chat_id": str(row["chat_id"]),
                    "username": str(row["username"] or ""),
                    "first_name": str(row["first_name"] or ""),
                    "plan_id": pid or "",
                    "plan_title": plan.title if plan else (str(pid) if pid else "—"),
                    "is_active": is_act,
                    "status": status,
                    "expires_ist": format_ist_datetime(exp_dt) if exp_dt else "—",
                }
            )
        return out

    def mark_milestone_sent(
        self,
        chat_id: str | int,
        milestone: str,
        *,
        countdown_message_id: int | None = None,
        now: datetime | None = None,
    ) -> None:
        cid = str(chat_id).strip()
        ref = now or datetime.now(timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        ref_iso = ref.isoformat()
        with self._lock:
            sub = self.get_user(cid)
            if sub is None:
                return
            existing = [m for m in sub.notified_milestones.split(",") if m]
            if milestone and milestone not in existing:
                existing.append(milestone)
            new_ms = ",".join(existing)
            with self._connect() as conn:
                if countdown_message_id is not None:
                    conn.execute(
                        """
                        UPDATE users
                        SET notified_milestones = ?, countdown_message_id = ?, countdown_updated_at = ?, updated_at = ?
                        WHERE chat_id = ?
                        """,
                        (new_ms, int(countdown_message_id), ref_iso, ref_iso, cid),
                    )
                else:
                    conn.execute(
                        "UPDATE users SET notified_milestones = ?, updated_at = ? WHERE chat_id = ?",
                        (new_ms, ref_iso, cid),
                    )

    def get_user_transactions(self, chat_id: str | int, *, limit: int = 10) -> list[dict[str, Any]]:
        """Return past payment & subscription request logs for a user, newest first."""
        cid = str(chat_id).strip()
        records: list[dict[str, Any]] = []
        with self._lock:
            with self._connect() as conn:
                req_rows = conn.execute(
                    """
                    SELECT request_id, plan_id, amount_paise, utr, status, submitted_at
                    FROM payment_requests
                    WHERE chat_id = ?
                    ORDER BY submitted_at DESC
                    LIMIT ?
                    """,
                    (cid, int(limit)),
                ).fetchall()
                pay_rows = conn.execute(
                    """
                    SELECT payment_id, plan_id, amount_paise, provider_payment_charge_id, status, created_at
                    FROM payments
                    WHERE chat_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (cid, int(limit)),
                ).fetchall()

        seen_utrs: set[str] = set()
        for r in req_rows:
            plan = SUBSCRIPTION_PLANS.get(r["plan_id"])
            rupees = int(r["amount_paise"]) / 100.0
            amt = f"₹{int(rupees):,}" if rupees.is_integer() else f"₹{rupees:,.2f}"
            utr = str(r["utr"] or "")
            if utr:
                seen_utrs.add(f"UTR:{utr}")
                seen_utrs.add(utr)
            records.append(
                {
                    "id": r["request_id"],
                    "plan_title": plan.title if plan else r["plan_id"],
                    "amount_display": amt,
                    "ref": utr,
                    "status": r["status"],
                    "timestamp": r["submitted_at"],
                }
            )
        for p in pay_rows:
            charge = str(p["provider_payment_charge_id"] or "")
            if charge and charge in seen_utrs:
                continue
            plan = SUBSCRIPTION_PLANS.get(p["plan_id"])
            rupees = int(p["amount_paise"]) / 100.0
            amt = f"₹{int(rupees):,}" if rupees.is_integer() else f"₹{rupees:,.2f}"
            records.append(
                {
                    "id": p["payment_id"],
                    "plan_title": plan.title if plan else p["plan_id"],
                    "amount_display": amt,
                    "ref": charge or p["payment_id"],
                    "status": p["status"],
                    "timestamp": p["created_at"],
                }
            )
        records.sort(key=lambda x: str(x.get("timestamp") or ""), reverse=True)
        return records[:limit]


class TelegramSubscriberStore(TelegramSubscriptionStore):
    """Backwards-compatible alias supporting simple subscribe/unsubscribe in tests."""

    def subscribe(self, chat_id: str | int, *, username: str = "", first_name: str = "") -> bool:
        existing = self.get_user(chat_id)
        is_new = existing is None or not existing.is_valid_at()
        self.activate_subscription(chat_id, "plan_1m", username=username, first_name=first_name)
        return is_new

    def unsubscribe(self, chat_id: str | int) -> bool:
        return self.revoke_subscription(chat_id)

    def list_chat_ids(self) -> list[str]:
        return self.list_active_chat_ids()


def _format_stock_reply(sym: str, setup: Mapping[str, Any]) -> str:
    price = setup.get("price")
    price_str = f"₹{float(price):,.2f}" if isinstance(price, (int, float)) else "N/A"
    direction = str(setup.get("direction") or setup.get("signal") or "STAND_ASIDE").upper()
    status = str(setup.get("setup_status") or "NO_TRADE")
    active = is_accept_active(setup)
    dir_emoji = "📈" if direction in ("LONG", "BUY") else ("📉" if direction in ("SHORT", "SELL") else "⏸️")

    lines = [
        f"<b>{html.escape(sym)}</b>  |  <b>{html.escape(price_str)}</b>",
        f"{dir_emoji} <b>Direction:</b> {html.escape(direction)}",
        f"{'✅' if active else '⏳'} <b>Status:</b> {html.escape(status)}",
    ]
    if setup.get("entry") and active:
        ez = str(setup.get("entry_zone") or f"₹{float(setup['entry']):,.2f}")
        lines.append(f"💰 <b>Entry:</b> {html.escape(ez)}")
    if setup.get("stop_loss"):
        lines.append(f"🛑 <b>Stop Loss:</b> ₹{float(setup['stop_loss']):,.2f}")
    if setup.get("target_1") and active:
        t_str = f"🎯 <b>Target 1:</b> ₹{float(setup['target_1']):,.2f}"
        if setup.get("target_2"):
            t_str += f"  |  <b>Target 2:</b> ₹{float(setup['target_2']):,.2f}"
        lines.append(t_str)
    if setup.get("rvol") is not None:
        lines.append(f"📊 <b>RVOL:</b> {float(setup['rvol']):.2f}x")
    return "\n".join(lines)


class TelegramBotResponder:
    """Handles subscription plans, payments, /start flows, and trade forwarding for any Telegram user."""

    def __init__(
        self,
        bot_token: str,
        *,
        subscriber_store: TelegramSubscriptionStore | None = None,
        state_provider: Callable[[], Mapping[str, Any]] | None = None,
        send_fn: Callable[[str, str, Mapping[str, Any] | None], bool] | None = None,
        send_photo_fn: Callable[[str, bytes, str], bool] | None = None,
        api_fn: Callable[[str, Mapping[str, Any]], bool] | None = None,
        admin_chat_ids: set[str] | None = None,
        payment_provider_token: str | None = None,
        qr_image_path: Path | None = None,
        support_username: str | None = None,
        channel_url: str | None = None,
        force_join_channel: str | None = None,
        channel_member_fn: Callable[[str, str], bool | None] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._bot_token = bot_token.strip()
        self._store = subscriber_store or TelegramSubscriptionStore()
        self._state_provider = state_provider
        self._send_fn = send_fn or self._default_send
        self._send_photo_fn = send_photo_fn or self._default_send_photo
        self._api_fn = api_fn or self._default_api_call
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._qr_image_path = Path(qr_image_path) if qr_image_path is not None else DEFAULT_UPI_QR_PATH
        raw_support = (
            support_username
            if support_username is not None
            else os.environ.get("TELEGRAM_SUPPORT_USERNAME", DEFAULT_SUPPORT_USERNAME)
        ).strip()
        self._support_username = raw_support.lstrip("@") or DEFAULT_SUPPORT_USERNAME.lstrip("@")
        self._channel_url = (
            channel_url
            if channel_url is not None
            else os.environ.get("TELEGRAM_CHANNEL_URL", DEFAULT_CHANNEL_URL)
        ).strip() or DEFAULT_CHANNEL_URL
        self._force_join_channel = (
            force_join_channel
            if force_join_channel is not None
            else os.environ.get("TELEGRAM_FORCE_JOIN_CHANNEL", DEFAULT_FORCE_JOIN_CHANNEL)
        ).strip()
        self._channel_member_fn = channel_member_fn or self._default_is_channel_member
        if admin_chat_ids is not None:
            self._admin_chat_ids = {str(c).strip() for c in admin_chat_ids if str(c).strip()}
        else:
            raw_admins = os.environ.get("TELEGRAM_CHAT_ID", "")
            self._admin_chat_ids = {
                c.strip() for c in raw_admins.split(",") if c.strip() and not c.strip().startswith("@")
            }
        self._payment_provider_token = (
            payment_provider_token
            if payment_provider_token is not None
            else os.environ.get("TELEGRAM_PAYMENT_PROVIDER_TOKEN", "")
        ).strip()

    def _default_api_call_json(self, method: str, body: Mapping[str, Any]) -> dict[str, Any] | None:
        url = f"https://api.telegram.org/bot{self._bot_token}/{method}"
        payload = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": "StockBot-Responder/2.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                if 200 <= int(getattr(resp, "status", 200)) < 300:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception:
            pass
        return None

    def _default_api_call(self, method: str, body: Mapping[str, Any]) -> bool:
        return self._default_api_call_json(method, body) is not None

    def _default_is_channel_member(self, channel: str, user_id: str) -> bool | None:
        """Check whether user_id is a member of channel via Telegram getChatMember."""
        if not channel:
            return True
        res = self._default_api_call_json(
            "getChatMember",
            {"chat_id": channel, "user_id": int(user_id) if user_id.lstrip("-").isdigit() else user_id},
        )
        if not isinstance(res, Mapping) or not res.get("ok"):
            return None
        member = res.get("result")
        if not isinstance(member, Mapping):
            return None
        status = str(member.get("status") or "").lower()
        if status in ("creator", "administrator", "member"):
            return True
        if status == "restricted":
            return bool(member.get("is_member", True))
        return False

    def _is_joined_channel(self, chat_id: str) -> bool:
        if not self._force_join_channel or chat_id in self._admin_chat_ids:
            return True
        res = self._channel_member_fn(self._force_join_channel, chat_id)
        # If API check succeeded, enforce strictly; if API unavailable (None), fail open
        return True if res is None else bool(res)

    def _send_force_join_prompt(self, chat_id: str) -> bool:
        text = (
            "🔐 <b>Channel Access Required</b>\n\n"
            "📢 Join our official channel to unlock this bot.\n\n"
            "⬇️ Tap <b>Join Channel</b>, then press <b>✅ I Have Joined</b>."
        )
        markup = {
            "inline_keyboard": [
                [{"text": "📢 Join Channel", "url": self._channel_url}],
                [{"text": "✅ I Have Joined", "callback_data": "verify_channel_join"}],
            ]
        }
        return self._send_fn(chat_id, text, markup)

    def _default_send(self, chat_id: str, html_text: str, reply_markup: Mapping[str, Any] | None = None) -> bool:
        body: dict[str, Any] = {
            "chat_id": str(chat_id),
            "text": html_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            body["reply_markup"] = dict(reply_markup)
        return self._api_fn("sendMessage", body)

    def _default_send_photo(self, chat_id: str, image_bytes: bytes, caption_html: str) -> bool:
        from jarvis.tasks.notifications import _build_telegram_photo_multipart

        url = f"https://api.telegram.org/bot{self._bot_token}/sendPhoto"
        body, content_type = _build_telegram_photo_multipart(
            str(chat_id),
            caption_html,
            image_bytes,
            filename="upi_qr.png",
        )
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": content_type, "User-Agent": "StockBot-Responder/2.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return 200 <= int(getattr(resp, "status", 200)) < 300
        except Exception:
            return False

    def _get_state(self) -> Mapping[str, Any]:
        if self._state_provider is not None:
            try:
                res = self._state_provider()
                if isinstance(res, Mapping):
                    return res
            except Exception:
                pass
        return {}

    def _is_privileged_or_active(self, chat_id: str | int) -> bool:
        cid = str(chat_id).strip()
        if cid in self._admin_chat_ids:
            return True
        return self._store.is_user_active(cid, now=self._clock())

    @staticmethod
    def _subscription_menu_markup(
        *,
        include_early_bird: bool = True,
        channel_url: str | None = None,
    ) -> dict[str, Any]:
        rows = []
        for plan in SUBSCRIPTION_PLANS.values():
            if plan.one_time_only and not include_early_bird:
                continue
            prefix = "🎉" if plan.one_time_only else "💳"
            rows.append(
                [
                    {
                        "text": f"{prefix} {plan.title} — {plan.display_price}",
                        "callback_data": f"buy:{plan.plan_id}",
                    }
                ]
            )
        if channel_url:
            rows.append([{"text": "📢 Join Channel (Trade With AI)", "url": channel_url}])
        return {"inline_keyboard": rows}

    @staticmethod
    def _main_menu_reply_keyboard() -> dict[str, Any]:
        return {
            "keyboard": [
                [{"text": "💳 My Plan"}, {"text": "🔄 Renew Plan"}],
                [{"text": "📜 Transaction History"}, {"text": "❓ Help"}],
            ],
            "resize_keyboard": True,
            "is_persistent": True,
        }

    def _help_contact_markup(self) -> dict[str, Any]:
        return {
            "inline_keyboard": [
                [{"text": f"💬 Message @{self._support_username}", "url": f"https://t.me/{self._support_username}"}]
            ]
        }

    def _format_transaction_history(self, chat_id: str | int) -> str:
        txns = self._store.get_user_transactions(chat_id, limit=10)
        if not txns:
            return "📜 <b>Transaction History</b>\n\nNo past payments or subscription records found."
        lines = ["📜 <b>Transaction History</b>\n"]
        for t in txns:
            dt = _parse_iso(t.get("timestamp"))
            dt_str = dt.astimezone(_IST).strftime("%d %b %Y, %I:%M %p IST") if dt else str(t.get("timestamp") or "")
            status = str(t.get("status") or "")
            icon = "✅" if status in ("APPROVED", "SUCCEEDED") else ("⏳" if status == "PENDING" else "❌")
            lines.append(
                f"{icon} <b>{html.escape(str(t['plan_title']))}</b> ({html.escape(str(t['amount_display']))}) — <b>{html.escape(status)}</b>\n"
                f"   Ref/UTR: <code>{html.escape(str(t['ref']))}</code> · {html.escape(dt_str)}"
            )
        return "\n".join(lines)

    @staticmethod
    def _normalize_command(text: str) -> str:
        raw = (text or "").strip()
        aliases = {
            "💳 my plan": "/plan",
            "🔄 renew plan": "/renew",
            "📜 transaction history": "/history",
            "❓ help": "/help",
        }
        lowered = raw.lower()
        if lowered in aliases:
            return aliases[lowered]
        return raw.split()[0].lower().split("@")[0] if raw else ""

    @staticmethod
    def _admin_approval_markup(request_id: str) -> dict[str, Any]:
        return {
            "inline_keyboard": [
                [
                    {"text": "✅ Accept", "callback_data": f"admin_approve:{request_id}"},
                    {"text": "❌ Decline", "callback_data": f"admin_decline:{request_id}"},
                ]
            ]
        }

    def _notify_admins_of_payment(self, req_rec: PaymentRequestRecord, plan: SubscriptionPlan) -> None:
        d = req_rec.as_dict()
        user_label = html.escape(req_rec.first_name or req_rec.username or req_rec.chat_id)
        msg = (
            f"🔔 <b>New Payment Approval Request</b>\n"
            f"• <b>User:</b> {user_label} (<code>{html.escape(req_rec.chat_id)}</code>)\n"
            f"• <b>Plan:</b> {html.escape(plan.title)} ({plan.display_price})\n"
            f"• <b>UTR / Ref:</b> <code>{html.escape(req_rec.utr)}</code>\n"
            f"• <b>Date:</b> {html.escape(d['submitted_date_ist'])} · <b>Time:</b> {html.escape(d['submitted_time_ist'])}\n\n"
            "Click <b>✅ Accept</b> below (or in Desktop Dashboard → <b>Notification &amp; News</b>) to activate."
        )
        markup = self._admin_approval_markup(req_rec.request_id)
        for admin_cid in self._admin_chat_ids:
            self._send_fn(admin_cid, msg, markup)

    def _send_subscription_menu(
        self,
        chat_id: str,
        first_name: str,
        *,
        expired: bool = False,
        is_renew: bool = False,
    ) -> bool:
        name = html.escape(first_name or "Trader")
        already_claimed = self._store.has_claimed_early_bird(chat_id)
        include_early_bird = (not expired) and (not is_renew) and (not already_claimed)
        if expired or is_renew:
            header = f"🔄 Hi <b>{name}</b>, renew your subscription below:"
        else:
            header = f"👋 Welcome <b>{name}</b> to <b>INTRADAY TRADE ANALYSER</b>!"
        text = (
            f"{header}\n\n"
            "Unlock real-time NSE <b>ACCEPT TRADE</b> alerts with live 5m candlestick chart proof.\n\n"
            "<b>Choose a subscription plan below to activate access:</b>"
        )
        return self._send_fn(
            chat_id,
            text,
            self._subscription_menu_markup(
                include_early_bird=include_early_bird,
                channel_url=None,
            ),
        )

    def _handle_callback_query(self, cq: Mapping[str, Any]) -> bool:
        cq_id = str(cq.get("id") or "")
        data = str(cq.get("data") or "")
        msg = cq.get("message") if isinstance(cq.get("message"), Mapping) else {}
        chat = msg.get("chat") if isinstance(msg.get("chat"), Mapping) else {}
        sender = cq.get("from") if isinstance(cq.get("from"), Mapping) else {}
        actor_id = str(sender.get("id") or chat.get("id") or "")
        chat_id = str(chat.get("id") or "")

        if cq_id:
            self._api_fn("answerCallbackQuery", {"callback_query_id": cq_id})

        if data == "verify_channel_join" and chat_id:
            if not self._is_joined_channel(actor_id or chat_id):
                self._send_fn(
                    chat_id,
                    "⚠️ We couldn't verify your membership yet. Please tap <b>📢 Join Channel</b> first, then press <b>✅ I Have Joined</b>.",
                    None,
                )
                return self._send_force_join_prompt(chat_id)
            existing = self._store.get_user(chat_id)
            if self._is_privileged_or_active(chat_id):
                name = html.escape((existing.first_name if existing else "") or "Trader")
                return self._send_fn(
                    chat_id,
                    f"✅ Verified! Welcome back, <b>{name}</b>! Your subscription is active.",
                    self._main_menu_reply_keyboard(),
                )
            had_expired = existing is not None and existing.subscription_expires_at is not None
            return self._send_subscription_menu(
                chat_id,
                existing.first_name if existing else "",
                expired=had_expired,
            )

        # Main menu inline button callbacks
        if data.startswith("menu:") and chat_id:
            action = data.split(":", 1)[1].strip()
            if action == "plan":
                return self._send_fn(chat_id, self.build_reply("/plan", chat_id), self._main_menu_reply_keyboard())
            if action == "renew":
                existing = self._store.get_user(chat_id)
                return self._send_subscription_menu(
                    chat_id,
                    existing.first_name if existing else "",
                    is_renew=True,
                )
            if action == "history":
                return self._send_fn(
                    chat_id,
                    self._format_transaction_history(chat_id),
                    self._main_menu_reply_keyboard(),
                )
            return False

        # Admin inline Accept / Decline button handlers
        if data.startswith("admin_approve:") or data.startswith("admin_decline:"):
            if actor_id not in self._admin_chat_ids and chat_id not in self._admin_chat_ids:
                return False
            req_id = data.split(":", 1)[1].strip()
            if data.startswith("admin_approve:"):
                try:
                    updated_req, sub = self._store.approve_payment_request(req_id, now=self._clock())
                except Exception as exc:
                    return self._send_fn(chat_id, f"⚠️ Cannot approve <code>{html.escape(req_id)}</code>: {html.escape(str(exc))}", None)
                plan = SUBSCRIPTION_PLANS.get(updated_req.plan_id)
                plan_name = plan.title if plan else updated_req.plan_id
                exp_str = format_ist_datetime(sub.subscription_expires_at)
                self._send_fn(
                    updated_req.chat_id,
                    (
                        f"🎉 <b>Payment Approved!</b>\n\n"
                        f"✅ <b>Plan:</b> {html.escape(plan_name)} ({updated_req.as_dict()['amount_display']})\n"
                        f"🧾 <b>UTR:</b> <code>{html.escape(updated_req.utr)}</code>\n"
                        f"⏳ <b>Valid Until:</b> {html.escape(exp_str)}\n\n"
                        "You now have full access! Live <b>ACCEPT TRADE</b> alerts will arrive here automatically."
                    ),
                    self._main_menu_reply_keyboard(),
                )
                return self._send_fn(
                    chat_id,
                    f"✅ Approved <code>{html.escape(req_id)}</code> — activated <b>{html.escape(plan_name)}</b> for <code>{html.escape(updated_req.chat_id)}</code> until {html.escape(exp_str)}.",
                    None,
                )
            else:
                try:
                    updated_req = self._store.decline_payment_request(req_id, reason="Declined by Admin", now=self._clock())
                except Exception as exc:
                    return self._send_fn(chat_id, f"⚠️ Cannot decline <code>{html.escape(req_id)}</code>: {html.escape(str(exc))}", None)
                self._send_fn(
                    updated_req.chat_id,
                    (
                        f"❌ <b>Payment Verification Declined</b>\n\n"
                        f"🧾 <b>UTR:</b> <code>{html.escape(updated_req.utr)}</code>\n"
                        "Please send /start to select a plan and submit a valid UTR."
                    ),
                    None,
                )
                return self._send_fn(chat_id, f"❌ Declined <code>{html.escape(req_id)}</code>.", None)

        if not chat_id or not data.startswith("buy:"):
            return False

        plan_id = data.split(":", 1)[1].strip()
        plan = SUBSCRIPTION_PLANS.get(plan_id)
        if plan is None:
            return False

        existing = self._store.get_user(chat_id)
        if plan.one_time_only and (
            self._store.has_claimed_early_bird(chat_id)
            or (existing is not None and existing.subscription_expires_at is not None)
        ):
            self._send_fn(
                chat_id,
                "⚠️ The <b>Early Bird Offer (30 Days)</b> is strictly a one-time offer for new users and is no longer available for your account.",
                None,
            )
            return self._send_subscription_menu(chat_id, existing.first_name if existing else "", is_renew=True)

        if plan.amount_paise <= 0:
            sender_obj = cq.get("from") if isinstance(cq.get("from"), Mapping) else {}
            uname = str(sender_obj.get("username") or (existing.username if existing else ""))
            fname = str(sender_obj.get("first_name") or (existing.first_name if existing else ""))
            req_rec = self._store.submit_payment_request(
                chat_id,
                plan.plan_id,
                "FREE-TRIAL",
                username=uname,
                first_name=fname,
                now=self._clock(),
            )
            self._notify_admins_of_payment(req_rec, plan)
            return self._send_fn(
                chat_id,
                (
                    f"⏳ <b>Free Trial Request Submitted!</b>\n\n"
                    f"🎉 <b>Plan:</b> {html.escape(plan.title)} ({plan.display_price})\n"
                    f"🆔 <b>Request ID:</b> <code>{html.escape(req_rec.request_id)}</code>\n\n"
                    "Your 30-day free trial will begin as soon as the Admin clicks <b>Accept</b>."
                ),
                None,
            )

        self._store.set_pending_plan(chat_id, plan.plan_id)

        if self._payment_provider_token:
            return self._api_fn(
                "sendInvoice",
                {
                    "chat_id": chat_id,
                    "title": plan.title,
                    "description": plan.description,
                    "payload": f"sub:{plan.plan_id}:{chat_id}",
                    "provider_token": self._payment_provider_token,
                    "currency": plan.currency,
                    "prices": [{"label": plan.title, "amount": plan.amount_paise}],
                },
            )

        caption = (
            f"💳 <b>Selected Plan:</b> {html.escape(plan.title)} ({plan.display_price} / {plan.duration_label})\n"
            f"🆔 <b>Your Chat ID:</b> <code>{html.escape(chat_id)}</code>\n\n"
            f"📲 <b>Scan this QR &amp; pay {plan.display_price}</b> via PhonePe / GPay / Paytm / any UPI app.\n\n"
            "✍️ <b>After paying, reply here with your 12-digit UTR / Transaction Reference Number</b> to verify your payment."
        )
        if self._qr_image_path.exists():
            try:
                qr_bytes = self._qr_image_path.read_bytes()
                if self._send_photo_fn(chat_id, qr_bytes, caption):
                    return True
            except Exception:
                pass
        return self._send_fn(chat_id, caption, None)

    def _handle_pre_checkout(self, pcq: Mapping[str, Any]) -> bool:
        pcq_id = str(pcq.get("id") or "")
        if not pcq_id:
            return False
        payload = str(pcq.get("invoice_payload") or "")
        valid = payload.startswith("sub:")
        return self._api_fn(
            "answerPreCheckoutQuery",
            {
                "pre_checkout_query_id": pcq_id,
                "ok": valid,
                **({} if valid else {"error_message": "Invalid subscription payload."}),
            },
        )

    def _handle_successful_payment(self, msg: Mapping[str, Any], chat_id: str, username: str, first_name: str) -> bool:
        sp = msg.get("successful_payment")
        if not isinstance(sp, Mapping):
            return False
        payload = str(sp.get("invoice_payload") or "")
        parts = payload.split(":")
        plan_id = parts[1] if len(parts) >= 2 and parts[1] in SUBSCRIPTION_PLANS else "plan_1m"
        charge_id = str(sp.get("provider_payment_charge_id") or "")
        plan = SUBSCRIPTION_PLANS[plan_id]
        if plan.one_time_only:
            req_rec = self._store.submit_payment_request(
                chat_id,
                plan_id,
                charge_id or f"TG-{uuid.uuid4().hex[:8].upper()}",
                username=username,
                first_name=first_name,
                now=self._clock(),
            )
            self._notify_admins_of_payment(req_rec, plan)
            return self._send_fn(
                chat_id,
                (
                    f"⏳ <b>Payment Received — Pending Admin Approval</b>\n\n"
                    f"🎉 <b>Plan:</b> {html.escape(plan.title)} ({plan.display_price})\n"
                    f"🧾 <b>Ref:</b> <code>{html.escape(req_rec.utr)}</code>\n\n"
                    "Your 1-month access will begin as soon as the Admin clicks <b>Accept</b>."
                ),
                None,
            )
        sub = self._store.activate_subscription(
            chat_id,
            plan_id,
            provider_charge_id=charge_id,
            username=username,
            first_name=first_name,
            now=self._clock(),
        )
        exp_str = format_ist_datetime(sub.subscription_expires_at)
        return self._send_fn(
            chat_id,
            (
                f"🎉 <b>Payment Confirmed!</b>\n\n"
                f"✅ <b>Plan:</b> {html.escape(plan.title)}\n"
                f"⏳ <b>Valid Until:</b> {html.escape(exp_str)}\n\n"
                "You now have full access to automated live trade alerts!"
            ),
            self._main_menu_reply_keyboard(),
        )

    def build_reply(self, text: str, chat_id: str | int, *, username: str = "", first_name: str = "") -> str:
        raw = (text or "").strip()
        cmd = self._normalize_command(raw)
        cid = str(chat_id).strip()

        if cmd == "/help":
            return (
                f"❓ <b>Need Help?</b>\n\n"
                f"Tap the button below to chat directly with Support (@{html.escape(self._support_username)})."
            )

        if cmd == "/plan":
            if cid in self._admin_chat_ids:
                return "👑 <b>Admin Account:</b> Unlimited lifetime access."
            sub = self._store.get_user(cid)
            if sub is not None and sub.is_valid_at(self._clock()):
                plan_obj = SUBSCRIPTION_PLANS.get(str(sub.plan_id or ""))
                plan_name = plan_obj.title if plan_obj else str(sub.plan_id or "")
                exp = format_ist_datetime(sub.subscription_expires_at)
                return f"✅ <b>Active Plan:</b> {html.escape(plan_name)}\n⏳ <b>Expires:</b> {html.escape(exp)}"
            if sub is not None and sub.subscription_expires_at is not None:
                plan_obj = SUBSCRIPTION_PLANS.get(str(sub.plan_id or ""))
                plan_name = plan_obj.title if plan_obj else str(sub.plan_id or "")
                exp = format_ist_datetime(sub.subscription_expires_at)
                return (
                    f"⏳ <b>Subscription Expired</b>\n"
                    f"• <b>Last Plan:</b> {html.escape(plan_name)}\n"
                    f"• <b>Expired On:</b> {html.escape(exp)}\n\n"
                    "Tap <b>🔄 Renew Plan</b> or send /renew to continue receiving live alerts."
                )
            return "⏳ You do not have an active subscription. Send /start to view plans."

        if cmd == "/history":
            return self._format_transaction_history(cid)

        if cmd in ("/stop", "/unsubscribe"):
            removed = self._store.revoke_subscription(cid)
            if removed:
                return "🔕 Alerts paused for your account. Send /start anytime to renew."
            return "ℹ️ You do not have an active subscription."

        # Admin-only commands: /grant <chat_id> <plan_id> and /broadcast <message>
        if cid in self._admin_chat_ids:
            if cmd == "/grant":
                parts = raw.split()
                if len(parts) >= 3 and parts[2] in SUBSCRIPTION_PLANS:
                    target_cid, pid = parts[1].strip(), parts[2].strip()
                    sub = self._store.activate_subscription(target_cid, pid, now=self._clock())
                    exp = format_ist_datetime(sub.subscription_expires_at)
                    self._send_fn(
                        target_cid,
                        f"🎉 <b>Subscription Activated!</b>\nPlan: {html.escape(SUBSCRIPTION_PLANS[pid].title)}\nValid Until: {html.escape(exp)}",
                        None,
                    )
                    return f"✅ Granted <b>{html.escape(pid)}</b> to <code>{html.escape(target_cid)}</code> until {html.escape(exp)}."
                return "Usage: <code>/grant &lt;chat_id&gt; &lt;plan_7d|plan_1m|plan_3m|plan_1y&gt;</code>"

            if cmd == "/broadcast":
                msg_body = raw[len(parts[0]) if (parts := raw.split(maxsplit=1)) else 10:].strip()
                if not msg_body:
                    return "Usage: <code>/broadcast &lt;trade signal message&gt;</code>"
                active_ids = self._store.list_active_chat_ids(now=self._clock())
                sent_cnt = 0
                for sub_cid in active_ids:
                    if sub_cid != cid and self._send_fn(sub_cid, f"📢 <b>Admin Signal</b>\n\n{html.escape(msg_body)}", None):
                        sent_cnt += 1
                return f"✅ Forwarded signal to <b>{sent_cnt}</b> active subscriber(s)."

        state = self._get_state()
        setups = state.get("multi_trade_setups") if isinstance(state.get("multi_trade_setups"), Mapping) else {}
        upper_map = {str(k).upper(): v for k, v in setups.items() if isinstance(v, Mapping)}

        if cmd == "/status":
            session_lbl = html.escape(str(state.get("market_session") or state.get("session_status") or "UNKNOWN"))
            freshness = html.escape(str(state.get("data_freshness") or "UNKNOWN"))
            feed = html.escape(str(state.get("feed_status") or "UNKNOWN"))
            active_cnt = sum(1 for s in upper_map.values() if is_accept_active(s))
            return (
                "<b>📊 STOCK_BOT Live Status</b>\n\n"
                f"• <b>Session:</b> {session_lbl}\n"
                f"• <b>Feed:</b> {feed} ({freshness})\n"
                f"• <b>Monitored Stocks:</b> {len(upper_map)}\n"
                f"• <b>Active ACCEPT TRADE:</b> {active_cnt}"
            )

        if cmd == "/signals":
            active_lines = []
            other_lines = []
            for sym, s in upper_map.items():
                if is_accept_active(s):
                    active_lines.append(_format_stock_reply(sym, s))
                else:
                    direction = str(s.get("direction") or "STAND_ASIDE")
                    st = str(s.get("setup_status") or "NO_TRADE")
                    p = s.get("price")
                    p_str = f"₹{float(p):,.2f}" if isinstance(p, (int, float)) else "N/A"
                    other_lines.append(f"• <b>{html.escape(sym)}</b> ({p_str}): {html.escape(direction)} — {html.escape(st)}")
            if active_lines:
                return "🚨 <b>Active ACCEPT TRADE Setups</b>\n\n" + "\n\n".join(active_lines)
            if other_lines:
                return "⏳ <b>No active ACCEPT TRADE right now.</b>\n\n" + "\n".join(other_lines[:8])
            return "⏳ No market setups loaded yet. Market data updates during live NSE hours."

        tokens = [t.strip(".,?!:/").upper() for t in raw.split() if t.strip()]
        target_sym = None
        if cmd == "/stock" and len(tokens) >= 2:
            target_sym = tokens[1]
        else:
            for tok in tokens:
                if tok in upper_map:
                    target_sym = tok
                    break

        if target_sym:
            if target_sym in upper_map:
                return _format_stock_reply(target_sym, upper_map[target_sym])
            avail = ", ".join(sorted(upper_map.keys())[:10]) or "none loaded yet"
            return f"❓ Symbol <b>{html.escape(target_sym)}</b> is not in the live monitor right now.\nAvailable: {html.escape(avail)}"

        active_syms = [sym for sym, s in upper_map.items() if is_accept_active(s)]
        if active_syms:
            return (
                f"👋 Welcome back! Currently <b>ACCEPT TRADE</b> is active for: <b>{html.escape(', '.join(active_syms))}</b>.\n"
                "Send /signals for full entry/SL/targets, or type a stock symbol like <code>HDFCBANK</code>."
            )
        return (
            "👋 Welcome back to <b>INTRADAY TRADE ANALYSER</b>!\n"
            "Send /signals for current setups, /status for market status, /plan for your expiry, "
            "or type a stock name like <code>HDFCBANK</code> or <code>ITC</code>."
        )

    def handle_update(self, update: Mapping[str, Any]) -> bool:
        if isinstance(update.get("pre_checkout_query"), Mapping):
            return self._handle_pre_checkout(update["pre_checkout_query"])
        if isinstance(update.get("callback_query"), Mapping):
            return self._handle_callback_query(update["callback_query"])

        msg = update.get("message") or update.get("edited_message")
        if not isinstance(msg, Mapping):
            return False
        chat = msg.get("chat")
        if not isinstance(chat, Mapping) or str(chat.get("type") or "") == "channel":
            return False
        chat_id = chat.get("id")
        if chat_id is None:
            return False
        cid = str(chat_id)

        sender = msg.get("from") if isinstance(msg.get("from"), Mapping) else {}
        username = str(sender.get("username") or "")
        first_name = str(sender.get("first_name") or chat.get("first_name") or "")

        if isinstance(msg.get("successful_payment"), Mapping):
            return self._handle_successful_payment(msg, cid, username, first_name)

        text = str(msg.get("text") or "").strip()
        if not text:
            return False

        existing = self._store.get_user(cid)
        self._store.upsert_user(cid, username=username, first_name=first_name)
        cmd = self._normalize_command(text)

        # Enforce Force Join + subscription gate for non-admin users
        is_active = self._is_privileged_or_active(cid)
        if not is_active and not self._is_joined_channel(cid):
            return self._send_force_join_prompt(cid)

        if cmd == "/start":
            self._store.set_pending_plan(cid, None)
            if not is_active:
                had_expired = existing is not None and existing.subscription_expires_at is not None
                return self._send_subscription_menu(cid, first_name, expired=had_expired)
            name = html.escape(first_name or username or "Trader")
            return self._send_fn(
                cid,
                (
                    f"👋 Welcome back, <b>{name}</b>! Your subscription is active.\n\n"
                    "You will receive all live <b>ACCEPT TRADE</b> alerts automatically—no commands needed."
                ),
                self._main_menu_reply_keyboard(),
            )

        if cmd == "/renew":
            return self._send_subscription_menu(cid, first_name, is_renew=True)

        if cmd == "/help":
            return self._send_fn(
                cid,
                self.build_reply("/help", cid, username=username, first_name=first_name),
                self._help_contact_markup(),
            )

        # Handle UTR submission whenever user (new OR active renewing) has a pending plan selection
        pending_pid = self._store.get_pending_plan(cid)
        if pending_pid and pending_pid in SUBSCRIPTION_PLANS and not cmd.startswith("/"):
            raw_utr = text
            if raw_utr.upper().startswith("UTR"):
                raw_utr = raw_utr[3:].lstrip(": -")
            clean_utr = "".join(ch for ch in raw_utr if not ch.isspace())
            if clean_utr.isdigit() and 12 <= len(clean_utr) <= 22:
                req_rec = self._store.submit_payment_request(
                    cid,
                    pending_pid,
                    clean_utr,
                    username=username,
                    first_name=first_name,
                    now=self._clock(),
                )
                plan = SUBSCRIPTION_PLANS[pending_pid]
                self._notify_admins_of_payment(req_rec, plan)
                return self._send_fn(
                    cid,
                    (
                        f"⏳ <b>Payment Submitted for Admin Approval!</b>\n\n"
                        f"• <b>Plan:</b> {html.escape(plan.title)} ({plan.display_price})\n"
                        f"• <b>UTR:</b> <code>{html.escape(req_rec.utr)}</code>\n"
                        f"• <b>Request ID:</b> <code>{html.escape(req_rec.request_id)}</code>\n\n"
                        "Your subscription will start as soon as the Admin clicks <b>Accept</b>."
                    ),
                    None,
                )
            return self._send_fn(
                cid,
                (
                    "❌ <b>Invalid UTR Number!</b>\n\n"
                    "A valid UPI UTR / Transaction Reference Number must be <b>12 digits (numbers only, no letters)</b>, "
                    "e.g. <code>434012345678</code>.\n\n"
                    "Please check your payment receipt and reply with the exact 12-digit UTR, or send /start to pick a plan again."
                ),
                None,
            )

        if not is_active and cmd not in ("/help", "/plan", "/history"):
            had_expired = existing is not None and existing.subscription_expires_at is not None
            return self._send_subscription_menu(cid, first_name, expired=had_expired)

        # Admin forwarding: if admin sends a non-command message starting with "SIGNAL:" or forwards a message, auto-forward to active subscribers
        if cid in self._admin_chat_ids and not cmd.startswith("/") and (
            text.upper().startswith("SIGNAL:") or msg.get("forward_origin") is not None or msg.get("forward_date") is not None
        ):
            active_ids = self._store.list_active_chat_ids(now=self._clock())
            sent_cnt = 0
            for sub_cid in active_ids:
                if sub_cid != cid and self._send_fn(sub_cid, f"📢 <b>Trade Signal</b>\n\n{html.escape(text)}", None):
                    sent_cnt += 1
            return self._send_fn(cid, f"✅ Signal forwarded to <b>{sent_cnt}</b> active subscriber(s).", None)

        reply = self.build_reply(text, cid, username=username, first_name=first_name)
        return self._send_fn(cid, reply, None)

    def notify_expired_subscriptions(self) -> list[str]:
        """Auto-send plan expiry details & renew options to users whose subscription just expired."""
        expired_users = self._store.expire_overdue_subscriptions(now=self._clock())
        notified: list[str] = []
        for sub in expired_users:
            if sub.chat_id in self._admin_chat_ids:
                continue
            plan = SUBSCRIPTION_PLANS.get(str(sub.plan_id or ""))
            plan_title = plan.title if plan else str(sub.plan_id or "Subscription")
            price_str = plan.display_price if plan else ""
            started_str = format_ist_datetime(sub.subscription_started_at)
            expired_str = format_ist_datetime(sub.subscription_expires_at)
            name = html.escape(sub.first_name or sub.username or "Trader")
            price_part = f" ({price_str})" if price_str else ""
            msg = (
                f"⏳ <b>Your Subscription Has Expired</b>\n\n"
                f"Hi <b>{name}</b>, your plan has ended and live trade alerts are now paused:\n"
                f"• <b>Plan:</b> {html.escape(plan_title)}{html.escape(price_part)}\n"
                f"• <b>Started:</b> {html.escape(started_str)}\n"
                f"• <b>Expired:</b> {html.escape(expired_str)}\n\n"
                "Choose a plan below to renew and continue receiving live signals:"
            )
            if self._send_fn(sub.chat_id, msg, self._subscription_menu_markup(include_early_bird=False)):
                notified.append(sub.chat_id)
        return notified

    @staticmethod
    def _format_remaining_hms(remaining: timedelta) -> str:
        total_secs = max(0, int(remaining.total_seconds()))
        hrs, rem = divmod(total_secs, 3600)
        mins, secs = divmod(rem, 60)
        if hrs > 0:
            return f"{hrs:02d}h {mins:02d}m {secs:02d}s"
        return f"{mins:02d}m {secs:02d}s"

    def check_and_send_expiry_reminders(self) -> list[tuple[str, str]]:
        """Send 5-day, 1-day, and live 2-hour countdown timer reminders before subscription expiry."""
        now = self._clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        active_users = self._store.list_active_users(now=now)
        actions: list[tuple[str, str]] = []

        for sub in active_users:
            if sub.chat_id in self._admin_chat_ids or sub.subscription_expires_at is None:
                continue
            exp = sub.subscription_expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            remaining = exp - now
            if remaining.total_seconds() <= 0:
                continue

            plan = SUBSCRIPTION_PLANS.get(str(sub.plan_id or ""))
            plan_title = plan.title if plan else str(sub.plan_id or "Subscription")
            exp_ist = format_ist_datetime(exp)
            sent_set = {m for m in sub.notified_milestones.split(",") if m}
            renew_markup = self._subscription_menu_markup(include_early_bird=False)

            # 1. 5 Days Left reminder (for plans > 5 days, when 1 day < remaining <= 5 days)
            if (
                timedelta(days=1) < remaining <= timedelta(days=5)
                and "5d" not in sent_set
                and (plan is None or plan.duration_delta > timedelta(days=5))
            ):
                days_left = max(1, remaining.days)
                msg = (
                    f"⏰ <b>Subscription Reminder: {days_left} Days Left</b>\n\n"
                    f"• <b>Plan:</b> {html.escape(plan_title)}\n"
                    f"• <b>Expires:</b> {html.escape(exp_ist)}\n\n"
                    "Renew anytime below to keep uninterrupted live alerts:"
                )
                if self._send_fn(sub.chat_id, msg, renew_markup):
                    self._store.mark_milestone_sent(sub.chat_id, "5d", now=now)
                    actions.append((sub.chat_id, "5d"))
                continue

            # 2. 1 Day (24h) Left reminder (when 2 hours < remaining <= 1 day)
            if (
                timedelta(hours=2) < remaining <= timedelta(days=1)
                and "1d" not in sent_set
                and (plan is None or plan.duration_delta > timedelta(days=1))
            ):
                hrs_left = max(1, int(remaining.total_seconds() // 3600))
                msg = (
                    f"⚠️ <b>Subscription Reminder: ~{hrs_left} Hours (1 Day) Left</b>\n\n"
                    f"• <b>Plan:</b> {html.escape(plan_title)}\n"
                    f"• <b>Expires:</b> {html.escape(exp_ist)}\n\n"
                    "Renew below before expiry to avoid missing live signals:"
                )
                if self._send_fn(sub.chat_id, msg, renew_markup):
                    self._store.mark_milestone_sent(sub.chat_id, "1d", now=now)
                    actions.append((sub.chat_id, "1d"))
                continue

            # 3. Final 2-Hour Live Countdown Timer (0 < remaining <= 2 hours)
            if remaining <= timedelta(hours=2) and (plan is None or plan.duration_delta > timedelta(minutes=15)):
                timer_text = (
                    f"⏳ <b>Subscription Expiring Soon — Live Timer</b>\n\n"
                    f"⏱️ <b>Time Left:</b> <code>{self._format_remaining_hms(remaining)}</code>\n"
                    f"• <b>Plan:</b> {html.escape(plan_title)}\n"
                    f"• <b>Expires:</b> {html.escape(exp_ist)}\n\n"
                    "Renew below before the timer hits 00:00:"
                )
                if "2h" not in sent_set:
                    # Try to capture message_id for in-place countdown edits
                    res = self._default_api_call_json(
                        "sendMessage",
                        {
                            "chat_id": sub.chat_id,
                            "text": timer_text,
                            "parse_mode": "HTML",
                            "reply_markup": renew_markup,
                        },
                    ) if self._send_fn == self._default_send else None
                    if res is not None and isinstance(res.get("result"), Mapping):
                        msg_id = int(res["result"]["message_id"])
                        self._store.mark_milestone_sent(sub.chat_id, "2h", countdown_message_id=msg_id, now=now)
                        actions.append((sub.chat_id, "2h"))
                    elif self._send_fn(sub.chat_id, timer_text, renew_markup):
                        self._store.mark_milestone_sent(sub.chat_id, "2h", now=now)
                        actions.append((sub.chat_id, "2h"))
                elif (
                    sub.countdown_message_id is not None
                    and (sub.countdown_updated_at is None or (now - sub.countdown_updated_at).total_seconds() >= 60.0)
                ):
                    ok = self._api_fn(
                        "editMessageText",
                        {
                            "chat_id": sub.chat_id,
                            "message_id": sub.countdown_message_id,
                            "text": timer_text,
                            "parse_mode": "HTML",
                            "reply_markup": renew_markup,
                        },
                    )
                    if ok:
                        self._store.mark_milestone_sent(
                            sub.chat_id,
                            "2h",
                            countdown_message_id=sub.countdown_message_id,
                            now=now,
                        )
                        actions.append((sub.chat_id, "2h_tick"))

        return actions


class TelegramBotPoller:
    """Background long-polling worker that answers incoming Telegram messages from any user."""

    def __init__(self, responder: TelegramBotResponder, bot_token: str) -> None:
        self._responder = responder
        self._bot_token = bot_token.strip()
        self._stop_event = Event()
        self._thread: Thread | None = None
        self._offset: int | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._run, name="telegram-bot-poller", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._responder.notify_expired_subscriptions()
                self._responder.check_and_send_expiry_reminders()
            except Exception:
                pass
            try:
                url = f"https://api.telegram.org/bot{self._bot_token}/getUpdates?timeout=5"
                if self._offset is not None:
                    url += f"&offset={self._offset}"
                req = urllib.request.Request(url, method="GET", headers={"User-Agent": "StockBot-Poller/2.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                for upd in data.get("result", []):
                    uid = upd.get("update_id")
                    if isinstance(uid, int):
                        self._offset = uid + 1
                    try:
                        self._responder.handle_update(upd)
                    except Exception:
                        pass
            except Exception:
                self._stop_event.wait(3.0)
