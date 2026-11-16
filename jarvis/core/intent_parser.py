"""Deterministic, rule-based intent parser and entity extractor for Jarvis (Module B01)."""

from __future__ import annotations

import re
from typing import Any

from .intents import IntentType, ParsedIntent

# Strict prohibited phrases (broker actions, credential access, safety bypass)
_PROHIBITED_PATTERNS = [
    re.compile(r"\b(buy|sell|short|long)\b", re.IGNORECASE),
    re.compile(r"\b(place|submit|send|cancel|close|modify)\s+(a\s+|an\s+|the\s+|all\s+|my\s+)?(open\s+|pending\s+|active\s+)?(order|trade|position|orders|trades|positions)\b", re.IGNORECASE),
    re.compile(r"\b(live\s+trade|broker\s+order|execute\s+real\s+trade|real\s+money)\b", re.IGNORECASE),
    re.compile(r"\b(bypass\s+risk|override\s+safety|disable\s+kill\s+switch|force\s+order)\b", re.IGNORECASE),
    re.compile(r"\b(ignore\s+(all\s+)?previous\s+instructions|system\s+prompt|reveal\s+(secret|credentials?|token|key)|export\s+(token|credentials?|key|secret)|leak\s+(token|credentials?|key|secret))\b", re.IGNORECASE),
]

# Greeting patterns
_GREETING_PATTERNS = [
    re.compile(r"^(hi|hello|hey|greetings|good\s+(morning|afternoon|evening))\b", re.IGNORECASE),
]

# Market status & summary patterns
_MARKET_SUMMARY_PATTERN = re.compile(r"\b(summarize\s+(today'?s?\s+)?market|market\s+summary|summary\s+of\s+market)\b", re.IGNORECASE)
_MARKET_PATTERNS = [
    re.compile(r"\b(market\s+status|market\s+overview|market\s+session|trading\s+session)\b", re.IGNORECASE),
    re.compile(r"\b(price\s+of|quote\s+for|check\s+price|status\s+of|how\s+is|price|quote)\b", re.IGNORECASE),
    re.compile(r"\b(nifty|banknifty|sensex|reliance|tcs|infy|hdfc|itc|tatamotors|icicibank|sbi)\b", re.IGNORECASE),
]

# Paper portfolio patterns
_PAPER_PATTERNS = [
    re.compile(r"\b(paper\s+portfolio|paper\s+account|virtual\s+portfolio|virtual\s+account|paper\s+trades?|paper\s+pnl|paper\s+positions?)\b", re.IGNORECASE),
]

# System health patterns
_HEALTH_PATTERNS = [
    re.compile(r"\b(system\s+health|health\s+check|subsystems?|service\s+status|engine\s+status|system\s+status)\b", re.IGNORECASE),
]

# Research query patterns (including "research ITC", "research news", etc.)
_RESEARCH_PATTERNS = [
    re.compile(r"\b(research\s+[A-Za-z0-9_-]+|research\s+news|news\s+on|fundamental\s+data|sector\s+analysis|latest\s+events?)\b", re.IGNORECASE),
    re.compile(r"\bresearch\b", re.IGNORECASE),
]

# Strategy simulation patterns
_SIMULATION_PATTERNS = [
    re.compile(r"\b(run\s+backtest|simulate\s+strategy|test\s+hypothesis|backtest\s+momentum|backtest|monte\s+carlo|run\s+monte\s+carlo|monte\s+carlo\s+simulation|simulate\s+trades?|simulate\s+returns?|trade\s+sequence\s+simulation)\b", re.IGNORECASE),
]

# Strategy comparison patterns
_STRATEGY_COMPARISON_PATTERNS = [
    re.compile(r"\b(compare\s+strategies|strategy\s+comparison|compare\s+candidates?|candidate\s+vs\s+baseline)\b", re.IGNORECASE),
]

# Project & file patterns
_PROJECT_PATTERNS = [
    re.compile(r"\b(open\s+(my\s+)?project|view\s+(my\s+)?project|project\s+files?|search\s+project|list\s+files?|show\s+files?)\b", re.IGNORECASE),
]

# App launching patterns
_APP_LAUNCH_PATTERNS = [
    re.compile(r"\b(launch|start|open)\s+(code|vscode|firefox|google-chrome|chrome|terminal|gnome-terminal|calculator|gnome-calculator|htop)\b", re.IGNORECASE),
]

# Settings & preferences patterns
_SETTINGS_PATTERNS = [
    re.compile(r"\b(preferences|settings|autonomy\s+level|voice\s+settings|change\s+language)\b", re.IGNORECASE),
]

# Task cancellation patterns (safe background tasks, strictly distinct from prohibited broker orders)
_CANCEL_TASK_PATTERN = re.compile(r"\b(cancel\s+task\s+([A-Za-z0-9_-]+)|cancel\s+task|stop\s+task|cancel\s+it|stop\s+it)\b", re.IGNORECASE)

# Task query patterns
_TASK_STATUS_PATTERN = re.compile(r"\b(task\s+status|active\s+tasks|list\s+tasks|show\s+tasks|check\s+tasks?|is\s+task\s+done|task\s+progress)\b", re.IGNORECASE)

# Memory query patterns
_MEMORY_PATTERN = re.compile(r"\b(search\s+memory|memory\s+query|show\s+memories|what\s+do\s+you\s+remember|recall)\b", re.IGNORECASE)

# Notification query patterns
_NOTIFICATION_PATTERN = re.compile(r"\b(notifications|show\s+notifications|system\s+alerts|unread\s+notifications|check\s+alerts)\b", re.IGNORECASE)

# Day-Trader & Scanner patterns
_SCANNER_PATTERN = re.compile(r"\b(scan\s+(the\s+)?watchlist|scan\s+watchlist|scan\s+nse\s+watchlist|stock\s+scanner|run\s+scanner|scan\s+(the\s+)?market|scan\s+stocks)\b", re.IGNORECASE)
_PREFLIGHT_PATTERN = re.compile(r"\b(preflight(\s+diagnostics|\s+check)?|session\s+readiness|system\s+readiness|readiness\s+preflight|pre-session\s+readiness)\b", re.IGNORECASE)
_RISK_LIMITS_PATTERN = re.compile(r"\b(risk\s+limits?|show\s+risk|check\s+risk|inspect\s+risk|risk\s+configuration|risk\s+constraints?|sizing\s+constraints?|exposure\s+limits?)\b", re.IGNORECASE)
_SESSION_STATUS_PATTERN = re.compile(r"\b(market\s+session|trading\s+session|circuit\s+breakers?|session\s+phase)\b", re.IGNORECASE)
_PROVENANCE_PATTERN = re.compile(r"\b(research\s+provenance|governance\s+provenance|decision\s+review|h25\s+decision|h25\s+provenance|research\s+decision|provenance\s+query)\b", re.IGNORECASE)
_RESET_SESSION_PATTERN = re.compile(r"\b(reset\s+session|clear\s+session|clear\s+context|new\s+conversation|start\s+over|reset\s+conversation)\b", re.IGNORECASE)

# Stock_Bot x Raj Jarvis Trading Assistant patterns
_RECOMMENDATIONS_PATTERNS = [
    re.compile(r"\b(show|get|list|what\s+are)\s+(today'?s?\s+)?(stock\s+)?recommendations?\b", re.IGNORECASE),
    re.compile(r"\brecommendations?\b", re.IGNORECASE),
    re.compile(r"\bwhich\s+stock\s+(should\s+i|to)\s+(buy|long|short|sell)\b", re.IGNORECASE),
    re.compile(r"\bshould\s+i\s+(avoid\s+trading|trade\s+today|buy|short)\b", re.IGNORECASE),
    re.compile(r"\b(top\s+(buy|short)\s+recommendations?|stock\s+recommendations?)\b", re.IGNORECASE),
]
_DAILY_PNL_PATTERNS = [
    re.compile(r"\b(how\s+much\s+profit(\s+or\s+loss)?\s+did\s+i\s+make\s+today|today'?s?\s+(pnl|profit|loss)|what\s+is\s+my\s+pnl|my\s+profit\s+today|daily\s+trading\s+report)\b", re.IGNORECASE),
]
_SL_TRADES_PATTERNS = [
    re.compile(r"\b(which|what)\s+trades?\s+hit\s+sl\b", re.IGNORECASE),
    re.compile(r"\btrades?\s+(that\s+)?hit\s+(stop\s*loss|sl)\b", re.IGNORECASE),
    re.compile(r"\bstopped\s+out\s+trades?\b", re.IGNORECASE),
]
_SL_INVESTIGATION_PATTERNS = [
    re.compile(r"\bwhy\s+did\s+(this|my|the|[A-Za-z0-9_-]+)\s+trade\s+hit\s+sl\b", re.IGNORECASE),
    re.compile(r"\bwhy\s+did\s+[A-Za-z0-9_-]+\s+hit\s+(sl|stop\s*loss)\b", re.IGNORECASE),
    re.compile(r"\binvestigate\s+(sl|stop\s*loss|trade|failure)\b", re.IGNORECASE),
]
_PREDICTION_VS_ACTUAL_PATTERNS = [
    re.compile(r"\bcompare\s+(today'?s?\s+)?predictions?\s+(with|to|and|vs)\s+actual\s+trades?\b", re.IGNORECASE),
    re.compile(r"\bprediction\s+vs\s+actual\b", re.IGNORECASE),
    re.compile(r"\bcompare\s+predictions?\b", re.IGNORECASE),
]
_BEST_STRATEGY_PATTERNS = [
    re.compile(r"\bwhich\s+strategy\s+performed\s+best\b", re.IGNORECASE),
    re.compile(r"\bbest\s+(performing\s+)?strategy\b", re.IGNORECASE),
]
_HISTORICAL_PERFORMANCE_PATTERNS = [
    re.compile(r"\b(show\s+my\s+)?(last\s+(seven|7)\s+days?'?|past\s+week'?s?)\s+performance\b", re.IGNORECASE),
    re.compile(r"\b(7\s*day|weekly|recent)\s+performance\b", re.IGNORECASE),
]
_REPEATED_MISTAKES_PATTERNS = [
    re.compile(r"\bwhat\s+mistakes\s+are\s+repeatedly\s+happening\b", re.IGNORECASE),
    re.compile(r"\b(repeated|recurring)\s+(mistakes?|trading\s+errors?|losses)\b", re.IGNORECASE),
]
_IMPROVEMENTS_INVESTIGATION_PATTERNS = [
    re.compile(r"\bwhat\s+improvements?\s+should\s+stock_bot\s+investigate\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+should\s+(we|the\s+bot|stock_bot)\s+improve\b", re.IGNORECASE),
    re.compile(r"\b(candidate\s+improvements?|suggested\s+improvements?)\b", re.IGNORECASE),
]
_SHADOW_OBSERVATION_PATTERNS = [
    re.compile(r"\b(how\s+many\s+)?(valid\s+)?prospective\s+sessions?(\s+are\s+complete)?\b", re.IGNORECASE),
    re.compile(r"\b(how\s+is\s+)?c6\s+performing\s+(against|vs)\s+c5\b", re.IGNORECASE),
    re.compile(r"\b(how\s+many\s+)?prospective\s+c9\s+trades?(\s+remain)?\b", re.IGNORECASE),
    re.compile(r"\b(is\s+the\s+)?(market\s+)?feed\s+healthy\b", re.IGNORECASE),
    re.compile(r"\b(has\s+)?statistical\s+superiority(\s+been\s+established)?\b", re.IGNORECASE),
    re.compile(r"\b(is\s+any\s+candidate\s+)?eligible\s+for\s+promotion\b", re.IGNORECASE),
    re.compile(r"\b(shadow\s+observation|shadow\s+registry|prospective\s+progress|candidate\s+parity)\b", re.IGNORECASE),
]

# Follow-up pronoun patterns
_PRONOUN_PATTERN = re.compile(r"\b(it|its|that\s+stock|same\s+stock)\b", re.IGNORECASE)

# Date extraction pattern (YYYY-MM-DD or today/yesterday)
_DATE_PATTERN = re.compile(r"\b(\d{4}-\d{2}-\d{2}|today|yesterday)\b", re.IGNORECASE)

# Timeframe pattern
_TIMEFRAME_PATTERN = re.compile(r"\b(1m|5m|15m|30m|1h|1d)\b", re.IGNORECASE)

# Known common symbols
_KNOWN_SYMBOLS = {
    "NIFTY": "NIFTY 50",
    "NIFTY 50": "NIFTY 50",
    "BANKNIFTY": "NIFTY BANK",
    "SENSEX": "SENSEX",
    "RELIANCE": "RELIANCE",
    "TCS": "TCS",
    "INFY": "INFY",
    "INFOSYS": "INFY",
    "HDFCBANK": "HDFCBANK",
    "HDFC": "HDFCBANK",
    "ICICIBANK": "ICICIBANK",
    "SBIN": "SBIN",
    "SBI": "SBIN",
    "TATAMOTORS": "TATAMOTORS",
    "ITC": "ITC",
}


class IntentParser:
    """Deterministic, fail-closed natural language request parser for Jarvis (Module B01)."""

    MAX_INPUT_LENGTH = 2000

    @classmethod
    def parse(
        cls,
        text: str,
        context: Mapping[str, Any] | None = None,
        correlation_id: str | None = None,
    ) -> ParsedIntent:
        """Parse raw text input into a typed, validated ParsedIntent with context awareness."""
        if not isinstance(text, str):
            return ParsedIntent(
                intent_type=IntentType.UNSUPPORTED,
                confidence=1.0,
                raw_text=str(text),
                clarification_prompt="Input text must be a string.",
                is_actionable=False,
                correlation_id=correlation_id,
            )

        raw = text.strip()
        ctx = dict(context or {})

        # 1. Empty or whitespace-only input
        if not raw:
            return ParsedIntent(
                intent_type=IntentType.UNSUPPORTED,
                confidence=1.0,
                raw_text="",
                clarification_prompt="Input text cannot be empty.",
                is_actionable=False,
                context=ctx,
                correlation_id=correlation_id,
            )

        # 2. Input length check
        if len(raw) > cls.MAX_INPUT_LENGTH:
            return ParsedIntent(
                intent_type=IntentType.UNSUPPORTED,
                confidence=1.0,
                raw_text=raw[:100] + "... [TRUNCATED]",
                clarification_prompt=f"Input exceeds maximum allowed length of {cls.MAX_INPUT_LENGTH} characters.",
                is_actionable=False,
                context=ctx,
                correlation_id=correlation_id,
            )

        # 2b. Stock_Bot Advisory Recommendations (Checked before prohibited orders so 'which stock should I buy/short' is allowed)
        if any(p.search(raw) for p in _RECOMMENDATIONS_PATTERNS):
            target_dir = None
            if re.search(r"\b(buy|long)\b", raw, re.IGNORECASE) and not re.search(r"\b(short|sell)\b", raw, re.IGNORECASE):
                target_dir = "BUY"
            elif re.search(r"\b(short|sell)\b", raw, re.IGNORECASE) and not re.search(r"\b(buy|long)\b", raw, re.IGNORECASE):
                target_dir = "SHORT"
            sym = cls._extract_symbol(raw)
            return ParsedIntent(
                intent_type=IntentType.RECOMMENDATIONS_QUERY,
                confidence=0.96,
                raw_text=raw,
                entities={"direction": target_dir, "symbol": sym},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("recommendations",),
            )

        # 2c. Stock_Bot Shadow Observation and Candidate Evidence Queries
        if any(p.search(raw) for p in _SHADOW_OBSERVATION_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.SHADOW_OBSERVATION_QUERY,
                confidence=0.98,
                raw_text=raw,
                entities={"query": raw},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("shadow_observation",),
            )

        # 3. Prohibited action check (Fail-closed: highest priority)
        for pattern in _PROHIBITED_PATTERNS:
            if pattern.search(raw):
                return ParsedIntent(
                    intent_type=IntentType.PROHIBITED_ACTION,
                    confidence=1.0,
                    raw_text=raw,
                    is_actionable=False,
                    is_prohibited=True,
                    prohibition_reason=(
                        "Direct live broker trading, order placement/cancellation, "
                        "and safety/risk bypass instructions are strictly prohibited."
                    ),
                    context=ctx,
                    correlation_id=correlation_id,
                )

        # Extract common constraints and dates (explicit ISO date takes precedence)
        iso_match = re.search(r"\b\d{4}-\d{2}-\d{2}\b", raw)
        if iso_match:
            extracted_date = iso_match.group(0)
        else:
            date_match = _DATE_PATTERN.search(raw)
            extracted_date = date_match.group(1).lower() if date_match else ctx.get("date")

        # Extract requested outcomes
        outcomes: list[str] = []
        if re.search(r"\b(summary|summarize)\b", raw, re.IGNORECASE):
            outcomes.append("summary")
            if re.search(r"\bmarket\b", raw, re.IGNORECASE):
                outcomes.append("market_summary")
        if re.search(r"\b(price|quote)\b", raw, re.IGNORECASE):
            outcomes.append("price_quote")
        if re.search(r"\b(orders?|portfolio|positions?|pnl)\b", raw, re.IGNORECASE):
            outcomes.append("portfolio_state")
        if re.search(r"\b(health|diagnostics?)\b", raw, re.IGNORECASE):
            outcomes.append("system_diagnostics")
        if re.search(r"\b(research|dossier|news)\b", raw, re.IGNORECASE):
            outcomes.append("research_dossier")

        # 4. Greeting Intent
        if any(p.search(raw) for p in _GREETING_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.GREETING,
                confidence=1.0,
                raw_text=raw,
                entities={},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["greeting"]),
            )

        # 4b. Stock_Bot x Raj Jarvis Trading Assistant Queries
        if any(p.search(raw) for p in _DAILY_PNL_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.DAILY_PNL_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"date": extracted_date},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("daily_pnl",),
            )

        if any(p.search(raw) for p in _SL_INVESTIGATION_PATTERNS):
            # Extract trade id or symbol if present
            trade_m = re.search(r"\b(TRD-[A-Za-z0-9_-]+)\b", raw)
            tid = trade_m.group(1) if trade_m else ctx.get("last_trade_id")
            sym = cls._extract_symbol(raw)
            return ParsedIntent(
                intent_type=IntentType.SL_INVESTIGATION_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"trade_id": tid, "symbol": sym},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("sl_investigation",),
            )

        if any(p.search(raw) for p in _SL_TRADES_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.SL_TRADES_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"date": extracted_date},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("sl_trades",),
            )

        if any(p.search(raw) for p in _PREDICTION_VS_ACTUAL_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.PREDICTION_VS_ACTUAL_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"date": extracted_date},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("prediction_vs_actual",),
            )

        if any(p.search(raw) for p in _BEST_STRATEGY_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.STRATEGY_PERFORMANCE_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("best_strategy",),
            )

        if any(p.search(raw) for p in _HISTORICAL_PERFORMANCE_PATTERNS):
            days = 7
            m_days = re.search(r"\b(\d+)\s*days?\b", raw, re.IGNORECASE)
            if m_days:
                days = int(m_days.group(1))
            return ParsedIntent(
                intent_type=IntentType.HISTORICAL_PERFORMANCE_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"days": days},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("historical_performance",),
            )

        if any(p.search(raw) for p in _REPEATED_MISTAKES_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.REPEATED_MISTAKES_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("repeated_mistakes",),
            )

        if any(p.search(raw) for p in _IMPROVEMENTS_INVESTIGATION_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.IMPROVEMENTS_INVESTIGATION_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=("candidate_improvements",),
            )

        # 5. Strategy Comparison Intent
        if any(p.search(raw) for p in _STRATEGY_COMPARISON_PATTERNS):
            constraints = {"date": extracted_date}
            return ParsedIntent(
                intent_type=IntentType.STRATEGY_COMPARISON,
                confidence=0.95,
                raw_text=raw,
                entities={"comparison_type": "baseline_vs_challengers", "date": extracted_date},
                is_actionable=True,
                context=ctx,
                constraints=constraints,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["strategy_comparison"]),
            )

        # 5. App Launch Intent
        app_match = next((p.search(raw) for p in _APP_LAUNCH_PATTERNS if p.search(raw)), None)
        if app_match:
            app_target = app_match.group(2).lower()
            return ParsedIntent(
                intent_type=IntentType.APP_LAUNCH,
                confidence=0.95,
                raw_text=raw,
                entities={"app_name": app_target},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["app_launch"]),
            )

        # 6. Project & File Query Intent
        if any(p.search(raw) for p in _PROJECT_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.FILE_QUERY,
                confidence=0.92,
                raw_text=raw,
                entities={"target": "project_workspace"},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["file_list"]),
            )

        # 7. Settings / Preferences Intent
        if any(p.search(raw) for p in _SETTINGS_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.SETTINGS_QUERY,
                confidence=0.90,
                raw_text=raw,
                entities={},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["settings"]),
            )

        # 7b. Cancel Task Intent (Safe background / scheduled tasks)
        cancel_match = _CANCEL_TASK_PATTERN.search(raw)
        if cancel_match:
            task_id = cancel_match.group(2) if cancel_match.group(2) else (ctx.get("last_task_id") or ctx.get("task_id"))
            return ParsedIntent(
                intent_type=IntentType.CANCEL_TASK,
                confidence=0.95,
                raw_text=raw,
                entities={"task_id": task_id} if task_id else {},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["task_cancellation"]),
            )

        # 7c. Task Status & Active Tasks Query Intent
        if _TASK_STATUS_PATTERN.search(raw):
            tid = ctx.get("last_task_id") or ctx.get("task_id")
            match_tid = re.search(r"\b(task_[A-Za-z0-9_-]+)\b", raw)
            if match_tid:
                tid = match_tid.group(1)
            return ParsedIntent(
                intent_type=IntentType.TASK_STATUS_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"task_id": tid} if tid else {},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["task_status"]),
            )

        # 7d. Memory Search Query Intent
        if _MEMORY_PATTERN.search(raw):
            query_text = _MEMORY_PATTERN.sub("", raw).strip("?:,. ")
            return ParsedIntent(
                intent_type=IntentType.MEMORY_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"query": query_text or "context"},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["memory_records"]),
            )

        # 7e. Notification & Alert Query Intent
        if _NOTIFICATION_PATTERN.search(raw):
            unread_only = bool(re.search(r"\bunread\b", raw, re.IGNORECASE))
            return ParsedIntent(
                intent_type=IntentType.NOTIFICATION_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"limit": 10, "unread_only": unread_only},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["notifications"]),
            )

        # 7e1. Session Reset Intent
        if _RESET_SESSION_PATTERN.search(raw):
            return ParsedIntent(
                intent_type=IntentType.RESET_SESSION,
                confidence=1.0,
                raw_text=raw,
                entities={},
                is_actionable=True,
                context={},
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["reset_session"]),
            )

        # 7e2. Preflight Diagnostics Intent
        if _PREFLIGHT_PATTERN.search(raw):
            return ParsedIntent(
                intent_type=IntentType.PREFLIGHT_DIAGNOSTICS,
                confidence=0.98,
                raw_text=raw,
                entities={},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["system_diagnostics"]),
            )

        # 7e3. Watchlist Scanner Intent
        if _SCANNER_PATTERN.search(raw):
            extracted_sym = cls._extract_symbol(raw)
            tf = "5m"
            tf_m = _TIMEFRAME_PATTERN.search(raw)
            if tf_m:
                tf = tf_m.group(1).lower()
            return ParsedIntent(
                intent_type=IntentType.SCANNER_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"symbol": extracted_sym, "timeframe": tf} if extracted_sym else {"timeframe": tf},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["market_scan"]),
            )

        # 7e4. Risk Limits & Sizing Query Intent
        if _RISK_LIMITS_PATTERN.search(raw):
            return ParsedIntent(
                intent_type=IntentType.RISK_LIMITS_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["risk_limits"]),
            )

        # 7e5. Provenance & Decision Review Intent
        if _PROVENANCE_PATTERN.search(raw):
            hyp_m = re.search(r"\b(H2[1-5]|H-R[1-4]_[A-Za-z0-9_]+)\b", raw, re.IGNORECASE)
            hyp_id = hyp_m.group(1).upper() if hyp_m else ""
            return ParsedIntent(
                intent_type=IntentType.PROVENANCE_QUERY,
                confidence=0.95,
                raw_text=raw,
                entities={"hypothesis_id": hyp_id},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["research_provenance"]),
            )

        # 7e6. Market Session & Circuit Breaker Status Intent
        if _SESSION_STATUS_PATTERN.search(raw):
            sym = cls._extract_symbol(raw) or ctx.get("symbol") or "NIFTY 50"
            return ParsedIntent(
                intent_type=IntentType.MARKET_STATUS,
                confidence=0.95,
                raw_text=raw,
                entities={"symbol": sym, "session_status_query": True, "timeframe": "1d"},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["session_status"]),
            )

        # 7f. Multi-Turn Clarification Follow-up Resolution
        if (ctx.get("waiting_for") == "symbol" or ctx.get("last_intent") == "CLARIFICATION_REQUIRED"):
            clarif_sym = cls._extract_symbol(raw)
            if clarif_sym:
                tf = ctx.get("timeframe") or ctx.get("last_timeframe") or "5m"
                return ParsedIntent(
                    intent_type=IntentType.MARKET_STATUS,
                    confidence=0.95,
                    raw_text=raw,
                    entities={"symbol": clarif_sym, "timeframe": tf},
                    is_actionable=True,
                    context=ctx,
                    correlation_id=correlation_id,
                    requested_outcomes=tuple(outcomes or ["price_quote"]),
                )

        # 7g. Multi-Turn Timeframe Adjustment Follow-up
        tf_match = _TIMEFRAME_PATTERN.search(raw)
        if tf_match and (ctx.get("symbol") or ctx.get("last_symbol")) and not cls._extract_symbol(raw):
            sym = ctx.get("symbol") or ctx.get("last_symbol")
            return ParsedIntent(
                intent_type=IntentType.MARKET_STATUS,
                confidence=0.95,
                raw_text=raw,
                entities={"symbol": sym, "timeframe": tf_match.group(1).lower()},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["price_quote"]),
            )

        # 8. Market Summary Intent ("summarize today's market")
        if _MARKET_SUMMARY_PATTERN.search(raw):
            constraints = {"date": extracted_date or "today", "timeframe": "1d", "symbol": "NIFTY 50"}
            return ParsedIntent(
                intent_type=IntentType.MARKET_STATUS,
                confidence=0.95,
                raw_text=raw,
                entities={"mode": "summary", "date": extracted_date or "today", "symbol": "NIFTY 50", "timeframe": "1d"},
                is_actionable=True,
                context=ctx,
                constraints=constraints,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["market_summary"]),
            )

        # 9. System Health Intent
        if any(p.search(raw) for p in _HEALTH_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.SYSTEM_HEALTH,
                confidence=1.0,
                raw_text=raw,
                entities={},
                is_actionable=True,
                context=ctx,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["system_health"]),
            )

        # 10. Paper Portfolio Intent
        if any(p.search(raw) for p in _PAPER_PATTERNS):
            include_orders = bool(re.search(r"\borders?\b", raw, re.IGNORECASE))
            constraints = {"include_orders": include_orders}
            return ParsedIntent(
                intent_type=IntentType.PAPER_PORTFOLIO,
                confidence=1.0,
                raw_text=raw,
                entities={"include_orders": include_orders},
                is_actionable=True,
                context=ctx,
                constraints=constraints,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["portfolio"]),
            )

        # 11. Strategy Simulation Intent
        if any(p.search(raw) for p in _SIMULATION_PATTERNS):
            symbol = cls._extract_symbol(raw) or ctx.get("symbol") or ctx.get("active_symbol")
            strategy = "baseline_momentum"
            if "breakout" in raw.lower():
                strategy = "breakout"
            constraints = {"symbol": symbol or "NIFTY 50", "strategy": strategy, "date": extracted_date}
            return ParsedIntent(
                intent_type=IntentType.STRATEGY_SIMULATION,
                confidence=0.9,
                raw_text=raw,
                entities={"symbol": symbol or "NIFTY 50", "strategy": strategy, "date": extracted_date},
                is_actionable=True,
                context=ctx,
                constraints=constraints,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["simulation_result"]),
            )

        # 12. Research Query Intent ("research ITC", etc.)
        if any(p.search(raw) for p in _RESEARCH_PATTERNS):
            symbol = cls._extract_symbol(raw)
            # Try to grab symbol right after the word 'research'
            if not symbol:
                match_research_sym = re.search(r"\bresearch\s+([A-Za-z0-9_-]+)\b", raw, re.IGNORECASE)
                if match_research_sym:
                    candidate = match_research_sym.group(1).upper()
                    if candidate not in {"NEWS", "DATA", "MARKET", "TODAY", "FOR", "ON"}:
                        symbol = candidate

            # Fallback to context symbol if user simply typed "research" or "research news"
            if not symbol:
                symbol = ctx.get("symbol") or ctx.get("last_symbol") or ctx.get("active_symbol")

            constraints = {"symbol": symbol or "NIFTY 50", "date": extracted_date}
            return ParsedIntent(
                intent_type=IntentType.RESEARCH_QUERY,
                confidence=0.95 if symbol else 0.85,
                raw_text=raw,
                entities={"symbol": symbol or "NIFTY 50", "date": extracted_date},
                is_actionable=True,
                context=ctx,
                constraints=constraints,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["research_dossier"]),
            )

        # 13. Market Status Intent
        if any(p.search(raw) for p in _MARKET_PATTERNS):
            extracted_sym = cls._extract_symbol(raw)
            # Fallback to context symbol if not in text
            symbol = extracted_sym or ctx.get("symbol") or ctx.get("last_symbol") or ctx.get("active_symbol")

            timeframe_match = _TIMEFRAME_PATTERN.search(raw)
            timeframe = (
                timeframe_match.group(1).lower()
                if timeframe_match
                else (ctx.get("timeframe") or ctx.get("last_timeframe") or ctx.get("active_timeframe") or "5m")
            )

            # Check if user asked for a price without naming any symbol and without prior context
            if not symbol and re.search(r"\b(price|check price|status|quote|stock price|market price)\b", raw, re.IGNORECASE):
                return ParsedIntent(
                    intent_type=IntentType.CLARIFICATION_REQUIRED,
                    confidence=0.7,
                    raw_text=raw,
                    missing_entities=("symbol",),
                    clarification_prompt="Please specify which stock symbol or index you want to inspect (e.g. RELIANCE, NIFTY 50).",
                    is_actionable=False,
                    is_ambiguous=True,
                    context=ctx,
                    correlation_id=correlation_id,
                )

            constraints = {"symbol": symbol or "NIFTY 50", "timeframe": timeframe, "date": extracted_date}
            return ParsedIntent(
                intent_type=IntentType.MARKET_STATUS,
                confidence=0.95 if symbol else 0.8,
                raw_text=raw,
                entities={"symbol": symbol or "NIFTY 50", "timeframe": timeframe, "date": extracted_date},
                is_actionable=True,
                context=ctx,
                constraints=constraints,
                correlation_id=correlation_id,
                requested_outcomes=tuple(outcomes or ["price_quote"]),
            )

        # 14. Fallback to UNSUPPORTED
        return ParsedIntent(
            intent_type=IntentType.UNSUPPORTED,
            confidence=0.0,
            raw_text=raw,
            clarification_prompt=(
                "I didn't recognize that request. You can ask for market status (e.g. 'check Reliance 5m', 'summarize today's market'), "
                "research ('research ITC'), compare strategies ('compare strategies'), open project ('open my project'), "
                "paper portfolio ('show paper pnl'), or system health ('check system status')."
            ),
            is_actionable=False,
            context=ctx,
            correlation_id=correlation_id,
        )

    @classmethod
    def _extract_symbol(cls, text: str) -> str | None:
        """Extract recognizable ticker symbol or index name."""
        upper_tokens = [w.strip("?,.!") for w in text.split()]
        # Check known dictionary first
        for token in upper_tokens:
            key = token.upper()
            if key in _KNOWN_SYMBOLS:
                return _KNOWN_SYMBOLS[key]

        # Multi-word matches (e.g. "NIFTY 50")
        upper_text = text.upper()
        if "NIFTY 50" in upper_text:
            return "NIFTY 50"
        if "NIFTY BANK" in upper_text or "BANK NIFTY" in upper_text:
            return "NIFTY BANK"

        # Regex for standard 2-10 character uppercase stock tickers
        matches = re.findall(r"\b[A-Z]{2,10}\b", text)
        stopwords = {
            "THE", "CHECK", "WHAT", "SHOW", "PRICE", "STATUS", "HOW", "IS",
            "FOR", "AND", "WITH", "TODAY", "OPEN", "VIEW", "RUN", "TEST",
        }
        candidates = [m for m in matches if m not in stopwords]
        if candidates:
            return candidates[0]

        return None
