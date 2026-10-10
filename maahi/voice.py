"""Voice and speech copilot interface for Maahi.

Implements Phase 4: MAAHI Voice and Interaction.
1. Voice control state machine: DISABLED, LISTENING, PROCESSING, SPEAKING, ERROR.
2. Answering spoken requests:
   - "Summarize the market."
   - "Why is <symbol> on WAIT / BUY / SELL?"
   - "Explain the risk on this setup."
   - "Read my morning briefing."
   - "Summarize my paper-trading results."
3. Answering strictly using canonical snapshot and evidence store.
   Identifies stale, missing, or unavailable information.
4. Explains each gate result, supporting/contradicting factors, signal expiry,
   and the distinction between uncalibrated model scores and calibrated probabilities.
5. Concise spoken alerts for feed failures, stale data, signal expiry, and risk blocks.
6. Morning audio briefing generation from verified data with timestamps and source attribution.
7. Permission-controlled microphone access, mute, stop-speaking, and text-only controls.
8. Critical safeguard: Voice CANNOT submit broker orders or alter risk settings.
9. Consistent with dashboard canonical decision state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Mapping, Sequence

from .hardening import PermissionManager, PermissionType, SecretRedactor


class VoiceState(str, Enum):
    """Voice control state machine."""
    DISABLED = "DISABLED"
    LISTENING = "LISTENING"
    PROCESSING = "PROCESSING"
    SPEAKING = "SPEAKING"
    ERROR = "ERROR"


@dataclass(frozen=True, slots=True)
class VoiceAlert:
    """Spoken speech notification emitted by Maahi."""
    alert_id: str
    message: str
    category: str
    priority: str
    created_at: str


@dataclass(frozen=True, slots=True)
class MorningBriefing:
    """Verified morning desk audio briefing."""
    headline: str
    script: str
    timestamp: str
    source_attribution: tuple[str, ...]
    symbols_covered: tuple[str, ...]
    market_open_status: str
    feed_health: str


@dataclass(frozen=True, slots=True)
class VoiceResponse:
    """Structured response from the voice copilot."""
    text: str
    spoken_text: str
    state: VoiceState
    intent: str
    error: str | None = None
    source_attribution: tuple[str, ...] = ()
    confidence_calibrated: bool = False
    is_stale: bool = False
    broker_execution_blocked: bool = True  # Safeguard: always True for voice


class MaahiVoice:
    """Speech dialogue generation, state machine, and copilot partner for Maahi."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        mic_permitted: bool = False,
        permission_manager: PermissionManager | None = None,
    ) -> None:
        self.enabled = enabled
        self.permission_manager = permission_manager
        if permission_manager is not None and not mic_permitted:
            mic_permitted = permission_manager.is_permitted(PermissionType.MICROPHONE)
        self.mic_permitted = mic_permitted
        self.redactor = SecretRedactor()

        if not enabled:
            self._state: VoiceState = VoiceState.DISABLED
        elif mic_permitted:
            self._state = VoiceState.LISTENING
        else:
            self._state = VoiceState.PROCESSING

        self._history: list[VoiceAlert] = []
        self._last_spoken_signal: str | None = None
        self._interrupted: bool = False
        self._last_error: str | None = None

    @property
    def state(self) -> VoiceState:
        return self._state

    def set_permission(self, granted: bool) -> None:
        """Explicit operator permission grant/revoke for microphone."""
        self.mic_permitted = granted
        if self.permission_manager is not None:
            if granted:
                self.permission_manager.grant(PermissionType.MICROPHONE, reason="Granted via MaahiVoice")
            else:
                self.permission_manager.revoke(PermissionType.MICROPHONE, reason="Revoked via MaahiVoice")

        if not self.enabled:
            self._state = VoiceState.DISABLED
        elif granted:
            self._state = VoiceState.LISTENING
        else:
            self._state = VoiceState.PROCESSING

    def set_enabled(self, enabled: bool) -> None:
        """Mute / Unmute voice output."""
        self.enabled = enabled
        if not enabled:
            self._state = VoiceState.DISABLED
        elif self.mic_permitted:
            self._state = VoiceState.LISTENING
        else:
            self._state = VoiceState.PROCESSING

    def stop_speaking(self) -> None:
        """Interrupt current speech immediately."""
        self._interrupted = True
        if self.enabled:
            self._state = VoiceState.LISTENING if self.mic_permitted else VoiceState.PROCESSING
        else:
            self._state = VoiceState.DISABLED

    # =========================================================================
    # Spoken Alerts
    # =========================================================================

    def format_feed_failure_alert(self, symbol: str, error_detail: str) -> VoiceAlert:
        msg = f"Alert: Market feed failure on {symbol}. {error_detail}. All trade setup approvals are blocked."
        return self.create_alert(msg, category="FEED_FAILURE", priority="HIGH")

    def format_stale_data_alert(self, symbol: str, age_seconds: float) -> VoiceAlert:
        msg = f"Warning: Market data for {symbol} is stale by {int(age_seconds)} seconds. Freshness gate closed; setup acceptance disabled."
        return self.create_alert(msg, category="STALE_DATA", priority="HIGH")

    def format_signal_expiry_alert(self, symbol: str, signal_id: str) -> VoiceAlert:
        msg = f"Attention: Signal {signal_id} on {symbol} has expired. Levels are no longer valid."
        return self.create_alert(msg, category="SIGNAL_EXPIRY", priority="NORMAL")

    def format_risk_block_alert(self, symbol: str, reason: str) -> VoiceAlert:
        msg = f"Risk block: Trade setup on {symbol} rejected by risk controller. Reason: {reason}."
        return self.create_alert(msg, category="RISK_BLOCK", priority="HIGH")

    def create_alert(
        self,
        message: str,
        category: str = "SIGNAL",
        priority: str = "NORMAL",
    ) -> VoiceAlert:
        alert = VoiceAlert(
            alert_id=f"VOICE-{len(self._history) + 1}",
            message=message,
            category=category,
            priority=priority,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._history.append(alert)
        return alert

    # =========================================================================
    # Signal Announcement
    # =========================================================================

    def format_signal_announcement(self, signal: Mapping[str, Any]) -> str:
        """Construct natural spoken voice announcement for a newly generated signal."""
        action = signal.get("signal", "WAIT")
        symbol = signal.get("symbol", "the stock")
        entry = signal.get("entry")
        target = signal.get("target")
        stop = signal.get("stop_loss")
        rr = signal.get("risk_reward")

        if action in {"BUY", "SELL"}:
            direction = "BUY" if action == "BUY" else "SHORT SELL"
            parts = [
                f"Maahi here. Valid {direction} setup identified on {symbol}.",
            ]
            if entry is not None:
                parts.append(f"Entry level is ₹{float(entry):.2f}.")
            if target is not None:
                parts.append(f"Target is ₹{float(target):.2f}.")
            if stop is not None:
                parts.append(f"Stop loss is ₹{float(stop):.2f}.")
            if rr is not None:
                parts.append(f"Payoff is {float(rr):.2f} R.")
            return " ".join(parts)
        return f"Maahi monitoring {symbol}. No actionable setup authorized. Staying patient in WAIT mode."

    def format_target_hit(self, symbol: str, price: float, target: float) -> str:
        return f"Attention: Target reached on {symbol} at ₹{price:.2f}. Setup captured full projected reward."

    def format_stop_hit(self, symbol: str, price: float, stop: float) -> str:
        return f"Alert: Stop loss touched on {symbol} at ₹{price:.2f}. Capital protection gate active."

    def should_announce_signal(self, signal_id: str) -> bool:
        if not signal_id or signal_id == self._last_spoken_signal:
            return False
        self._last_spoken_signal = signal_id
        return True

    # =========================================================================
    # Spoken Request Routing & Copilot Answering
    # =========================================================================

    def answer_query(
        self,
        query: str,
        *,
        snapshot: Mapping[str, Any] | None = None,
        paper_results: Mapping[str, Any] | None = None,
    ) -> VoiceResponse:
        """Process natural spoken or typed question against canonical evidence.
        
        Strictly prevents order execution or risk configuration modifications.
        """
        self._interrupted = False
        query_clean = query.strip()
        query_lower = query_clean.lower()

        # Check for order execution or risk mutation attempt
        order_mutation_keywords = [
            "buy 10", "sell 10", "execute order", "place order", "send order",
            "submit order", "change risk", "increase stop", "modify risk",
            "execute trade", "accept setup", "bypass gate",
        ]
        if any(kw in query_lower for kw in order_mutation_keywords):
            spoken = "I cannot submit orders or alter risk settings via voice. Orders and risk controls require manual operator execution."
            return VoiceResponse(
                text=spoken,
                spoken_text=spoken,
                state=VoiceState.PROCESSING,
                intent="BLOCKED_EXECUTION",
                error="VOICE_ORDER_EXECUTION_DISALLOWED",
                broker_execution_blocked=True,
            )

        # 1. Market Summary Request
        if any(kw in query_lower for kw in ("summarize the market", "market summary", "market status")):
            return self._handle_market_summary(snapshot)

        # 2. Why <symbol> is on WAIT / BUY / SELL
        if "why" in query_lower or "reason" in query_lower:
            return self._handle_why_signal(query_lower, snapshot)

        # 3. Explain risk on this setup
        if any(kw in query_lower for kw in ("risk", "stop loss", "gates")):
            return self._handle_risk_explanation(snapshot)

        # 4. Morning briefing request
        if any(kw in query_lower for kw in ("morning brief", "morning briefing", "daily brief")):
            return self._handle_morning_briefing(snapshot)

        # 5. Paper-trading results request
        if any(kw in query_lower for kw in ("paper", "virtual account", "paper-trading", "simulation")):
            return self._handle_paper_summary(paper_results, snapshot)

        # Default fallback
        return self._handle_default_brief(snapshot)

    def _handle_market_summary(self, snapshot: Mapping[str, Any] | None) -> VoiceResponse:
        if not snapshot:
            spoken = "Market summary is unavailable. No canonical snapshot has been loaded."
            return VoiceResponse(
                text=spoken,
                spoken_text=spoken,
                state=VoiceState.PROCESSING,
                intent="MARKET_SUMMARY",
                is_stale=True,
                source_attribution=(),
            )

        market = snapshot.get("market", {})
        session = snapshot.get("session", {})
        metadata = snapshot.get("metadata", {})
        status = market.get("status", "UNKNOWN")
        freshness = market.get("freshness_state", "UNAVAILABLE")
        symbol = session.get("symbol", market.get("symbol", "NSE"))
        price = market.get("price", "—")
        exchange = session.get("exchange", "NSE")
        session_date = session.get("session_date", "current session")
        provider = session.get("data_provider", "Upstox V3")

        is_stale = freshness in ("STALE", "UNAVAILABLE")

        if is_stale:
            spoken = f"Market summary for {exchange} on {session_date}. Data from {provider} is currently {freshness}. Last observed price on {symbol} was ₹{price}. Live setups are halted until fresh ticks arrive."
        else:
            spoken = f"Market summary for {exchange} on {session_date}. Status is {status} with verified {freshness} data from {provider}. Active asset {symbol} trading at ₹{price}."

        return VoiceResponse(
            text=spoken,
            spoken_text=spoken,
            state=VoiceState.PROCESSING,
            intent="MARKET_SUMMARY",
            is_stale=is_stale,
            source_attribution=(provider, f"session:{session_date}"),
        )

    def _handle_why_signal(self, query_lower: str, snapshot: Mapping[str, Any] | None) -> VoiceResponse:
        if not snapshot:
            spoken = "Cannot explain signal. Canonical snapshot is missing."
            return VoiceResponse(text=spoken, spoken_text=spoken, state=VoiceState.PROCESSING, intent="EXPLAIN_SIGNAL", error="SNAPSHOT_MISSING")

        v1_sig = snapshot.get("v1_signal", {})
        gates = v1_sig.get("gates", {})
        symbol = v1_sig.get("symbol", "selected asset")
        action = v1_sig.get("signal", "WAIT")
        is_fresh = gates.get("states", {}).get("data_fresh", True)
        failed_gates = gates.get("failed", [])
        failure_reasons = gates.get("failure_reasons", gates.get("reasons", {}))
        supporting = v1_sig.get("supporting_factors", [])
        contradicting = v1_sig.get("contradicting_factors", [])
        valid_until = v1_sig.get("valid_until", "N/A")

        # Explain model score vs calibrated probability
        pred_evidence = v1_sig.get("prediction_evidence", {})
        calibrated_status = "calibrated" if pred_evidence.get("is_calibrated") or snapshot.get("session", {}).get("calibration_version") else "uncalibrated"
        prob = pred_evidence.get("probabilities", {}).get("LONG_SUCCESS", v1_sig.get("confidence", 0.0))

        if action == "WAIT":
            if not is_fresh or "data_fresh" in failed_gates:
                reason = failure_reasons.get("data_fresh", "Market data freshness validation failed.")
                spoken = f"{symbol} is on WAIT because data freshness failed: {reason}. Signal valid until {valid_until}."
            elif failed_gates:
                reasons_str = "; ".join(f"{g}: {failure_reasons.get(g, 'gate closed')}" for g in failed_gates)
                spoken = f"{symbol} is on WAIT due to closed hard gates: {reasons_str}. Model score is {prob:.2f} ({calibrated_status})."
            else:
                spoken = f"{symbol} is in WAIT mode. No actionable edge authorized by strategy rules. Signal expires at {valid_until}."
        else:
            sup_str = ". ".join(supporting[:2]) if supporting else "Technical and volume indicators aligned"
            contra_str = f" Contradictions observed: {'. '.join(contradicting[:1])}." if contradicting else ""
            spoken = f"{symbol} is authorized for {action}. {sup_str}.{contra_str} Calibrated probability is {prob:.0%}. Signal valid until {valid_until}."

        return VoiceResponse(
            text=spoken,
            spoken_text=spoken,
            state=VoiceState.PROCESSING,
            intent="EXPLAIN_SIGNAL",
            source_attribution=("v1_signal_contract", "v1_hard_gates"),
            confidence_calibrated=(calibrated_status == "calibrated"),
            is_stale=(not is_fresh),
        )

    def _handle_risk_explanation(self, snapshot: Mapping[str, Any] | None) -> VoiceResponse:
        if not snapshot:
            spoken = "Risk evidence is unavailable."
            return VoiceResponse(text=spoken, spoken_text=spoken, state=VoiceState.PROCESSING, intent="EXPLAIN_RISK", error="SNAPSHOT_MISSING")

        v1_sig = snapshot.get("v1_signal", {})
        symbol = v1_sig.get("symbol", "asset")
        entry = v1_sig.get("entry")
        sl = v1_sig.get("stop_loss")
        target = v1_sig.get("target")
        rr = v1_sig.get("risk_reward")
        risk_status = snapshot.get("risk", {}).get("status", "APPROVED" if v1_sig.get("gates", {}).get("states", {}).get("risk_approved") else "WAIT")
        risk_reason = snapshot.get("risk", {}).get("reason", v1_sig.get("level_reasons", {}).get("stop_loss", "Standard risk limits applied."))

        if entry is not None and sl is not None:
            per_share_risk = abs(entry - sl)
            spoken = f"Risk report for {symbol}: Risk status is {risk_status}. Entry at ₹{entry:.2f}, Stop loss at ₹{sl:.2f}, creating ₹{per_share_risk:.2f} risk per share. Target is ₹{target:.2f} with {rr:.2f} R payoff. {risk_reason}"
        else:
            spoken = f"Risk gate is {risk_status}. {risk_reason}"

        return VoiceResponse(
            text=spoken,
            spoken_text=spoken,
            state=VoiceState.PROCESSING,
            intent="EXPLAIN_RISK",
            source_attribution=("risk_policy_v1", "level_reasons"),
        )

    def _handle_morning_briefing(self, snapshot: Mapping[str, Any] | None) -> VoiceResponse:
        briefing = self.generate_morning_briefing(snapshot)
        return VoiceResponse(
            text=briefing.script,
            spoken_text=briefing.script,
            state=VoiceState.PROCESSING,
            intent="MORNING_BRIEFING",
            source_attribution=briefing.source_attribution,
        )

    def _handle_paper_summary(
        self,
        paper_results: Mapping[str, Any] | None,
        snapshot: Mapping[str, Any] | None,
    ) -> VoiceResponse:
        if not paper_results:
            spoken = "No active paper trading session found. Virtual ledger is currently idle with 0 open positions."
            return VoiceResponse(
                text=spoken,
                spoken_text=spoken,
                state=VoiceState.PROCESSING,
                intent="PAPER_SUMMARY",
                source_attribution=("paper_runtime",),
            )

        equity = paper_results.get("equity", 100000.0)
        pnl = paper_results.get("realized_pnl", 0.0)
        open_pos = paper_results.get("open_positions", 0)
        trades_count = paper_results.get("trades_count", 0)
        win_rate = paper_results.get("win_rate", 0.0)

        spoken = f"Paper trading summary: Virtual account equity is ₹{equity:,.2f} with realized P&L of ₹{pnl:+.2f}. Total completed trades: {trades_count} with {win_rate:.0%} win rate. Current open positions: {open_pos}."
        return VoiceResponse(
            text=spoken,
            spoken_text=spoken,
            state=VoiceState.PROCESSING,
            intent="PAPER_SUMMARY",
            source_attribution=("virtual_account_ledger", "paper_session"),
        )

    def _handle_default_brief(self, snapshot: Mapping[str, Any] | None) -> VoiceResponse:
        if not snapshot:
            spoken = "Maahi desk partner active. Standing by for canonical market updates."
            return VoiceResponse(text=spoken, spoken_text=spoken, state=VoiceState.PROCESSING, intent="DEFAULT")

        v1_sig = snapshot.get("v1_signal", {})
        text = self.format_signal_announcement(v1_sig)
        return VoiceResponse(
            text=text,
            spoken_text=text,
            state=VoiceState.PROCESSING,
            intent="DEFAULT",
            source_attribution=("v1_signal",),
        )

    # =========================================================================
    # Morning Briefing Generator
    # =========================================================================

    def generate_morning_briefing(
        self,
        snapshot: Mapping[str, Any] | None = None,
    ) -> MorningBriefing:
        """Construct verified morning desk audio briefing with source attribution and timestamps."""
        now_str = datetime.now(timezone.utc).isoformat()
        if not snapshot:
            return MorningBriefing(
                headline="Maahi Pre-Market Standby",
                script="Good morning. Maahi desk partner online. Waiting for market open snapshot.",
                timestamp=now_str,
                source_attribution=("system",),
                symbols_covered=(),
                market_open_status="CLOSED",
                feed_health="STANDBY",
            )

        session = snapshot.get("session", {})
        market = snapshot.get("market", {})
        metadata = snapshot.get("metadata", {})
        symbols = session.get("symbols", ["ITC", "RELIANCE", "TCS"])
        symbols_tuple = tuple(symbols)
        provider = session.get("data_provider", "Upstox V3 API")
        session_date = str(session.get("session_date", "Today"))
        feed_health = "HEALTHY" if metadata.get("provider_health", {}).get("healthy", True) else "DEGRADED"
        is_open = "OPEN" if market.get("is_live") else "CLOSED"

        script_parts = [
            f"Good morning! Maahi desk intelligence briefing for {session_date}.",
            f"Data feed via {provider} is {feed_health}.",
            f"NSE cash market status is {market.get('status', 'PRE_MARKET')}.",
            f"Universe scanner monitoring {len(symbols)} liquid candidates including {', '.join(symbols[:3])}.",
            "All autonomous broker orders remain locked. Awaiting high-conviction 5-minute setups for manual operator review.",
        ]

        return MorningBriefing(
            headline=f"Maahi Desk Briefing — {session_date}",
            script=" ".join(script_parts),
            timestamp=now_str,
            source_attribution=(provider, f"session:{session_date}", "nse_cash_universe"),
            symbols_covered=symbols_tuple,
            market_open_status=is_open,
            feed_health=feed_health,
        )
