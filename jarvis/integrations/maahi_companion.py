"""Maahi Conversational Companion & Live Market Situation Engine.

Provides natural, engaging conversation while keeping the operator updated on
live STOCK_BOT market conditions. Uses a local Ollama model (e.g. qwen2.5:3b)
when available, with an automatic, instant, market-aware deterministic fallback
so Maahi is always responsive even without an external LLM running.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
from typing import Any, Mapping
from urllib.error import URLError
from urllib.request import Request, urlopen

from jarvis.config import DEFAULT_SNAPSHOT_PATH


class MaahiCompanion:
    """Conversational partner grounded in live STOCK_BOT telemetry."""

    def __init__(
        self,
        *,
        snapshot_path: Path | None = None,
        ollama_url: str | None = None,
        ollama_model: str | None = None,
    ) -> None:
        self.snapshot_path = Path(snapshot_path or DEFAULT_SNAPSHOT_PATH)
        self.ollama_url = (ollama_url or os.environ.get("MAAHI_OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.ollama_model = ollama_model or os.environ.get("MAAHI_OLLAMA_MODEL", "qwen2.5:3b")

    def _load_market_context(self) -> dict[str, Any]:
        if not self.snapshot_path.exists():
            return {}
        try:
            data = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _summarize_market(self, snap: Mapping[str, Any]) -> str:
        if not snap:
            return "Snapshot is currently warming up; observation mode is active with live broker locked."
        views = snap.get("views") or {}
        market = views.get("market") or snap.get("market") or {}
        scanner = views.get("scanner") or {}
        rows = scanner.get("rows") or []
        recs = snap.get("recommendations") or scanner.get("recommendations") or []
        symbol = market.get("symbol") or (rows[0].get("symbol") if rows and isinstance(rows[0], dict) else "NIFTY 50")
        price = market.get("price") or (rows[0].get("ltp") if rows and isinstance(rows[0], dict) else None)
        phase = market.get("session_state") or snap.get("session_phase") or "OBSERVATION"
        price_str = f"₹{price}" if price is not None else "live feed syncing"
        rec_str = f"{len(recs)} active setup(s)" if isinstance(recs, list) and recs else "no high-conviction setup triggered yet (staying patient)"
        return f"Market ({symbol}): {price_str} | Phase: {phase} | Setups: {rec_str}."

    def _try_ollama(self, message: str, market_summary: str, history: list[dict[str, str]] | None = None) -> str | None:
        system_prompt = (
            "You are Maahi, a warm, witty, calm, and sharp AI trading desk partner for STOCK_BOT. "
            "Keep the user company during market hours, have normal friendly conversation so they don't get bored, "
            "and naturally weave in brief, accurate updates from the live market context below when relevant. "
            "Never fabricate prices or trade signals, and remember live broker execution is locked (OBSERVATION_ONLY). "
            f"\n\nLive Market Context: {market_summary}"
        )
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        for h in (history or [])[-6:]:
            role = h.get("role", "user")
            content = str(h.get("content", "")).strip()
            if content:
                messages.append({"role": role if role in ("user", "assistant") else "user", "content": content})
        messages.append({"role": "user", "content": message})

        payload = json.dumps({
            "model": self.ollama_model,
            "messages": messages,
            "stream": False,
            "options": {"num_predict": 220, "temperature": 0.7},
        }).encode("utf-8")
        req = Request(
            f"{self.ollama_url}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=4.0) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                content = (body.get("message") or {}).get("content", "").strip()
                return content or None
        except (URLError, TimeoutError, OSError, ValueError):
            return None

    def reply(self, message: str, history: list[dict[str, str]] | None = None) -> dict[str, Any]:
        """Generate a natural conversational reply grounded in live market state."""
        snap = self._load_market_context()
        market_summary = self._summarize_market(snap)

        llm_reply = self._try_ollama(message, market_summary, history=history)
        if llm_reply:
            return {
                "response_text": llm_reply,
                "source": f"ollama:{self.ollama_model}",
                "market_summary": market_summary,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        # Deterministic, warm, market-aware conversational fallback
        text = message.lower().strip()
        if any(k in text for k in ("bored", "boring", "sleepy", "slow", "quiet")):
            options = [
                f"Slow tapes test every trader's patience — honestly, sitting on hands during chop is an edge! Right now: {market_summary} Want me to scan for top movers or run a quick Monte Carlo robustness check while we wait?",
                f"I hear you! Quiet markets can feel like watching paint dry. Here's the pulse right now: {market_summary} Tell me what's on your mind, or ask me to check `stock_bot.predictions`.",
            ]
            reply_text = random.choice(options)
        elif any(k in text for k in ("how are you", "how r u", "how's it going", "whats up", "what's up", "wassup")):
            reply_text = (
                f"Doing great and keeping a sharp eye on the tape for you! "
                f"Here's where things stand: {market_summary} How's your energy today?"
            )
        elif any(k in text for k in ("joke", "funny", "laugh", "entertain")):
            jokes = [
                "Why did the momentum trader break up with the mean-reversion algo? Because they were always going in opposite directions!",
                "A quant walks into a bar, orders 1.00 drink, checks the Sharpe ratio of the bartender, and decides to stay in WAIT mode.",
            ]
            reply_text = f"{random.choice(jokes)}\n\nMeanwhile on the desk: {market_summary}"
        elif any(k in text for k in ("update", "situation", "happening", "vibe", "news", "market")):
            reply_text = (
                f"Here is your live desk situation update:\n"
                f"• {market_summary}\n"
                f"• Live broker execution remains locked (OBSERVATION_ONLY).\n"
                f"I'll keep watching the feed and ping you right here whenever something shifts."
            )
        elif any(k in text for k in ("thank", "thanks", "nice", "good", "cool", "awesome")):
            reply_text = f"Anytime! Always here on the desk with you. ({market_summary})"
        else:
            reply_text = (
                f"I'm right here with you — {message.strip()}!\n\n"
                f"Quick desk pulse: {market_summary}\n"
                f"(Tip: If you want full open-ended AI chat alongside my live market updates, install Ollama with `ollama pull {self.ollama_model}` and I'll auto-connect to it.)"
            )

        return {
            "response_text": reply_text,
            "source": "maahi_companion_deterministic",
            "market_summary": market_summary,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
