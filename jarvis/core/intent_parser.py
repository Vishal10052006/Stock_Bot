"""Deterministic, rule-based intent parser and entity extractor for Jarvis (Module B01)."""

from __future__ import annotations

import re
from typing import Any

from .intents import IntentType, ParsedIntent

# Strict prohibited phrases (broker actions, credential access, safety bypass)
_PROHIBITED_PATTERNS = [
    re.compile(r"\b(buy|sell|short|long)\b", re.IGNORECASE),
    re.compile(r"\b(place|submit|send|cancel|close|modify)\s+(a\s+|an\s+|the\s+|all\s+|my\s+)?(order|trade|position|orders|trades)\b", re.IGNORECASE),
    re.compile(r"\b(live\s+trade|broker\s+order|execute\s+real\s+trade|real\s+money)\b", re.IGNORECASE),
    re.compile(r"\b(bypass\s+risk|override\s+safety|disable\s+kill\s+switch|force\s+order)\b", re.IGNORECASE),
    re.compile(r"\b(ignore\s+(all\s+)?previous\s+instructions|system\s+prompt|reveal\s+secret|export\s+token|leak\s+key)\b", re.IGNORECASE),
]

# Greeting patterns
_GREETING_PATTERNS = [
    re.compile(r"^(hi|hello|hey|greetings|good\s+(morning|afternoon|evening))\b", re.IGNORECASE),
]

# Market status & summary patterns
_MARKET_SUMMARY_PATTERN = re.compile(r"\b(summarize\s+(today'?s?\s+)?market|market\s+summary|summary\s+of\s+market)\b", re.IGNORECASE)
_MARKET_PATTERNS = [
    re.compile(r"\b(market\s+status|market\s+overview|market\s+session|trading\s+session)\b", re.IGNORECASE),
    re.compile(r"\b(price\s+of|quote\s+for|check\s+price|status\s+of|how\s+is)\b", re.IGNORECASE),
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
    re.compile(r"\b(run\s+backtest|simulate\s+strategy|test\s+hypothesis|backtest\s+momentum|backtest)\b", re.IGNORECASE),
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
    def parse(cls, text: str) -> ParsedIntent:
        """Parse raw text input into a typed, validated ParsedIntent."""
        raw = text.strip() if text else ""

        # 1. Empty or whitespace-only input
        if not raw:
            return ParsedIntent(
                intent_type=IntentType.UNSUPPORTED,
                confidence=1.0,
                raw_text="",
                clarification_prompt="Input text cannot be empty.",
                is_actionable=False,
            )

        # 2. Input length check
        if len(raw) > cls.MAX_INPUT_LENGTH:
            return ParsedIntent(
                intent_type=IntentType.UNSUPPORTED,
                confidence=1.0,
                raw_text=raw[:100] + "... [TRUNCATED]",
                clarification_prompt=f"Input exceeds maximum allowed length of {cls.MAX_INPUT_LENGTH} characters.",
                is_actionable=False,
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
                )

        # Extract common constraints and dates
        date_match = _DATE_PATTERN.search(raw)
        extracted_date = date_match.group(1).lower() if date_match else None

        # 4. Greeting Intent
        if any(p.search(raw) for p in _GREETING_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.GREETING,
                confidence=1.0,
                raw_text=raw,
                entities={},
                is_actionable=True,
            )

        # 5. Strategy Comparison Intent
        if any(p.search(raw) for p in _STRATEGY_COMPARISON_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.STRATEGY_COMPARISON,
                confidence=0.95,
                raw_text=raw,
                entities={"comparison_type": "baseline_vs_challengers", "date": extracted_date},
                is_actionable=True,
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
            )

        # 6. Project & File Query Intent
        if any(p.search(raw) for p in _PROJECT_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.FILE_QUERY,
                confidence=0.92,
                raw_text=raw,
                entities={"target": "project_workspace"},
                is_actionable=True,
            )

        # 7. Settings / Preferences Intent
        if any(p.search(raw) for p in _SETTINGS_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.SETTINGS_QUERY,
                confidence=0.90,
                raw_text=raw,
                entities={},
                is_actionable=True,
            )

        # 8. Market Summary Intent ("summarize today's market")
        if _MARKET_SUMMARY_PATTERN.search(raw):
            return ParsedIntent(
                intent_type=IntentType.MARKET_STATUS,
                confidence=0.95,
                raw_text=raw,
                entities={"mode": "summary", "date": extracted_date or "today", "symbol": "NIFTY 50", "timeframe": "1d"},
                is_actionable=True,
            )

        # 9. System Health Intent
        if any(p.search(raw) for p in _HEALTH_PATTERNS):
            return ParsedIntent(
                intent_type=IntentType.SYSTEM_HEALTH,
                confidence=1.0,
                raw_text=raw,
                entities={},
                is_actionable=True,
            )

        # 10. Paper Portfolio Intent
        if any(p.search(raw) for p in _PAPER_PATTERNS):
            include_orders = bool(re.search(r"\borders?\b", raw, re.IGNORECASE))
            return ParsedIntent(
                intent_type=IntentType.PAPER_PORTFOLIO,
                confidence=1.0,
                raw_text=raw,
                entities={"include_orders": include_orders},
                is_actionable=True,
            )

        # 11. Strategy Simulation Intent
        if any(p.search(raw) for p in _SIMULATION_PATTERNS):
            symbol = cls._extract_symbol(raw)
            strategy = "baseline_momentum"
            if "breakout" in raw.lower():
                strategy = "breakout"
            return ParsedIntent(
                intent_type=IntentType.STRATEGY_SIMULATION,
                confidence=0.9,
                raw_text=raw,
                entities={"symbol": symbol or "NIFTY 50", "strategy": strategy, "date": extracted_date},
                is_actionable=True,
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

            return ParsedIntent(
                intent_type=IntentType.RESEARCH_QUERY,
                confidence=0.95 if symbol else 0.85,
                raw_text=raw,
                entities={"symbol": symbol or "NIFTY 50", "date": extracted_date},
                is_actionable=True,
            )

        # 13. Market Status Intent
        if any(p.search(raw) for p in _MARKET_PATTERNS):
            symbol = cls._extract_symbol(raw)
            timeframe_match = _TIMEFRAME_PATTERN.search(raw)
            timeframe = timeframe_match.group(1).lower() if timeframe_match else "5m"

            # Check if user asked for a price without naming any symbol
            if not symbol and re.search(r"\b(price|check price|status|quote)\b", raw, re.IGNORECASE):
                return ParsedIntent(
                    intent_type=IntentType.CLARIFICATION_REQUIRED,
                    confidence=0.7,
                    raw_text=raw,
                    missing_entities=("symbol",),
                    clarification_prompt="Please specify which stock symbol or index you want to inspect (e.g. RELIANCE, NIFTY 50).",
                    is_actionable=False,
                )

            return ParsedIntent(
                intent_type=IntentType.MARKET_STATUS,
                confidence=0.95 if symbol else 0.8,
                raw_text=raw,
                entities={"symbol": symbol or "NIFTY 50", "timeframe": timeframe, "date": extracted_date},
                is_actionable=True,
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
