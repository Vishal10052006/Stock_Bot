"""Maahi Conversational Companion & Live Market Situation Engine.

Provides natural, engaging conversation while keeping the operator updated on
live STOCK_BOT market conditions. Automatically uses:
1. Gemini API (if GEMINI_API_KEY or GOOGLE_API_KEY is set),
2. Local Ollama (if running on MAAHI_OLLAMA_URL, default http://127.0.0.1:11434), or
3. A fast, natural, live-market-grounded conversational engine.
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
        gemini_model: str | None = None,
    ) -> None:
        self.snapshot_path = Path(snapshot_path or DEFAULT_SNAPSHOT_PATH)
        self.ollama_url = (ollama_url or os.environ.get("MAAHI_OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.ollama_model = ollama_model or os.environ.get("MAAHI_OLLAMA_MODEL", "qwen2.5:3b")
        self.gemini_model = gemini_model or os.environ.get("MAAHI_GEMINI_MODEL", "gemini-2.5-flash")
        self.groq_model = os.environ.get("MAAHI_GROQ_MODEL", "openai/gpt-oss-20b")

    def _load_market_context(self) -> dict[str, Any]:
        if not self.snapshot_path.exists():
            return {}
        try:
            data = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _extract_live_facts(self, snap: Mapping[str, Any]) -> dict[str, Any]:
        views = snap.get("views") or {}
        market = views.get("market") or snap.get("market") or {}
        scanner = views.get("scanner") or {}
        prediction = views.get("prediction") or {}
        health = views.get("health") or {}
        rows = scanner.get("rows") or []
        recs = snap.get("recommendations") or scanner.get("recommendations") or []

        symbol = market.get("symbol") or (rows[0].get("symbol") if rows and isinstance(rows[0], dict) else "NIFTY 50")
        price = market.get("price") or (rows[0].get("ltp") if rows and isinstance(rows[0], dict) else None)
        phase = market.get("session_state") or snap.get("session_phase") or "OBSERVATION"
        cb = health.get("circuit_breaker") or "CLOSED"

        top_movers: list[str] = []
        if isinstance(rows, list):
            for r in rows[:4]:
                if isinstance(r, dict) and r.get("symbol"):
                    ltp = r.get("ltp") or r.get("price")
                    chg = r.get("change_pct") or r.get("pct_change")
                    chg_str = f" ({float(chg):+.2f}%)" if chg is not None else ""
                    ltp_str = f" ₹{ltp}" if ltp is not None else ""
                    top_movers.append(f"{r['symbol']}{ltp_str}{chg_str}")

        long_p = prediction.get("long_success")
        short_p = prediction.get("short_success")
        pred_str = ""
        if long_p is not None or short_p is not None:
            pred_str = f"Long prob: {long_p}, Short prob: {short_p}"

        return {
            "symbol": symbol,
            "price": price,
            "phase": phase,
            "circuit_breaker": cb,
            "rec_count": len(recs) if isinstance(recs, list) else 0,
            "top_movers": top_movers,
            "pred_str": pred_str,
        }

    def _summarize_market(self, snap: Mapping[str, Any]) -> str:
        if not snap:
            return "Snapshot is warming up; observation mode is active (live broker locked)."
        f = self._extract_live_facts(snap)
        price_str = f"₹{f['price']}" if f["price"] is not None else "syncing"
        rec_str = f"{f['rec_count']} active setup(s)" if f["rec_count"] else "no high-conviction setup yet (WAIT mode)"
        movers = f" | Watchlist: {', '.join(f['top_movers'])}" if f["top_movers"] else ""
        return f"{f['symbol']}: {price_str} | Phase: {f['phase']} | Setups: {rec_str}{movers}"

    def _system_prompt(self, market_summary: str) -> str:
        return (
            "You are Maahi, a warm, sharp, friendly AI trading desk partner for STOCK_BOT. "
            "Have natural, engaging conversation so the operator doesn't get bored watching the market, "
            "and keep them updated on the live market situation using ONLY the real context below. "
            "Be concise, human, and conversational — never dump a robotic command menu unless asked. "
            "Live broker execution is locked (OBSERVATION_ONLY). "
            f"\n\nLive Market Context: {market_summary}"
        )

    def _try_gemini(self, message: str, market_summary: str, history: list[dict[str, str]] | None = None) -> str | None:
        api_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
        if not api_key:
            return None
        contents: list[dict[str, Any]] = []
        for h in (history or [])[-6:]:
            txt = str(h.get("content", "")).strip()
            if txt:
                role = "model" if h.get("role") == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": txt}]})
        contents.append({"role": "user", "parts": [{"text": message}]})
        payload = json.dumps({
            "system_instruction": {"parts": [{"text": self._system_prompt(market_summary)}]},
            "contents": contents,
            "generationConfig": {"maxOutputTokens": 250, "temperature": 0.75},
        }).encode("utf-8")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent?key={api_key}"
        req = Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(req, timeout=6.0) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                cands = body.get("candidates") or []
                if cands:
                    parts = (cands[0].get("content") or {}).get("parts") or []
                    text = "".join(str(p.get("text", "")) for p in parts).strip()
                    return text or None
        except (URLError, TimeoutError, OSError, ValueError):
            return None
        return None

    def _try_groq(self, message: str, market_summary: str, history: list[dict[str, str]] | None = None) -> str | None:
        api_key = (os.environ.get("GROQ_API_KEY") or "").strip()
        if not api_key:
            return None
        messages: list[dict[str, str]] = [{"role": "system", "content": self._system_prompt(market_summary)}]
        for h in (history or [])[-6:]:
            txt = str(h.get("content", "")).strip()
            if txt:
                role = "assistant" if h.get("role") == "assistant" else "user"
                messages.append({"role": role, "content": txt})
        messages.append({"role": "user", "content": message})
        payload = json.dumps({
            "model": self.groq_model,
            "messages": messages,
            "max_tokens": 450,
            "temperature": 0.75,
        }).encode("utf-8")
        req = Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "STOCK_BOT-Maahi/1.0",
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=6.0) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                choices = body.get("choices") or []
                if choices:
                    content = ((choices[0].get("message") or {}).get("content") or "").strip()
                    return content or None
        except (URLError, TimeoutError, OSError, ValueError):
            return None
        return None

    def _try_ollama(self, message: str, market_summary: str, history: list[dict[str, str]] | None = None) -> str | None:
        messages: list[dict[str, str]] = [{"role": "system", "content": self._system_prompt(market_summary)}]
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
            "options": {"num_predict": 220, "temperature": 0.75},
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
        facts = self._extract_live_facts(snap)

        for source_name, fn in (
            (f"gemini:{self.gemini_model}", self._try_gemini),
            (f"groq:{self.groq_model}", self._try_groq),
            (f"ollama:{self.ollama_model}", self._try_ollama),
        ):
            llm_reply = fn(message, market_summary, history=history)
            if llm_reply:
                return {
                    "response_text": llm_reply,
                    "source": source_name,
                    "market_summary": market_summary,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

        text = message.lower().strip()
        sym = facts["symbol"]
        price_str = f"₹{facts['price']}" if facts["price"] is not None else "live feed syncing"
        movers_str = ", ".join(facts["top_movers"]) if facts["top_movers"] else "waiting on watchlist ticks"

        if any(k in text for k in ("your name", "who are you", "who r u", "what are you")):
            reply_text = (
                f"I'm Maahi, your autonomous trading and research partner on the STOCK_BOT desk! "
                f"Right now I'm watching {sym} ({price_str}, {facts['phase']})."
            )
        elif text in ("hi", "hello", "hey", "hii", "yo", "hola", "namaste") or text.startswith(("good morning", "good afternoon", "good evening", "hey maahi", "hi maahi")):
            greetings = [
                f"Hey! I'm right here on the desk with you. Currently watching {sym} ({price_str}, {facts['phase']}). Everything is calm — {facts['rec_count']} active setup(s) so far. How's the session looking on your end?",
                f"Hi there! Good to have you here. Quick pulse: {sym} is at {price_str} ({facts['phase']}), watchlist: {movers_str}. What are you eyeing right now?",
            ]
            reply_text = random.choice(greetings)
        elif any(k in text for k in ("bored", "boring", "sleepy", "slow", "quiet")):
            reply_text = (
                f"Slow markets really test patience, don't they? Honestly, not forcing trades during chop is half the battle.\n"
                f"Right now: {sym} is at {price_str} ({facts['phase']}) and we have {facts['rec_count']} active setup(s). "
                f"Want to chat, check `top movers`, or run a quick strategy robustness check while we wait?"
            )
        elif any(k in text for k in ("how are you", "how r u", "how's it going", "whats up", "what's up", "wassup")):
            reply_text = (
                f"Doing great and keeping both eyes on the tape for you! "
                f"{sym} is at {price_str} ({facts['phase']}), circuit breaker is {facts['circuit_breaker']}. How are you feeling today?"
            )
        elif any(k in text for k in ("why no trade", "no setup", "any setup", "setup", "signal", "trade")):
            pred_info = f" ({facts['pred_str']})" if facts["pred_str"] else ""
            reply_text = (
                f"Right now there are {facts['rec_count']} active setup(s) on {sym} ({price_str}){pred_info}. "
                f"When confidence doesn't clear our threshold, staying in WAIT mode protects capital. I'll ping you here the moment a setup triggers!"
            )
        elif any(k in text for k in ("mover", "watchlist", "stocks", "nifty", "banknifty", "bank nifty")):
            reply_text = (
                f"Here's what's on the radar right now:\n"
                f"• Primary: {sym} at {price_str} ({facts['phase']})\n"
                f"• Watchlist: {movers_str}\n"
                f"• Active setups: {facts['rec_count']}"
            )
        elif any(k in text for k in ("joke", "funny", "laugh", "entertain")):
            jokes = [
                "Why did the momentum trader break up with the mean-reversion algo? Because they were always going in opposite directions!",
                "A quant walks into a bar, checks the Sharpe ratio of the bartender, and decides to stay in WAIT mode.",
                "Rule #1 of intraday trading: never fall in love with a candle that hasn't closed yet!",
            ]
            reply_text = f"{random.choice(jokes)}\n\nMeanwhile: {sym} is at {price_str} ({facts['phase']})."
        elif any(k in text for k in ("update", "situation", "happening", "vibe", "news", "market")):
            reply_text = (
                f"Live Desk Situation:\n"
                f"• {sym}: {price_str} ({facts['phase']})\n"
                f"• Watchlist: {movers_str}\n"
                f"• Setups: {facts['rec_count']} active | Circuit Breaker: {facts['circuit_breaker']}\n"
                f"I'm watching every tick and will post updates here automatically when something shifts."
            )
        elif any(k in text for k in ("thank", "thanks", "nice", "good", "cool", "awesome", "ok", "okay")):
            reply_text = f"Anytime! Right here with you on the desk. ({sym}: {price_str})"
        else:
            reply_text = (
                f"Got you — \"{message.strip()}\".\n"
                f"On the desk right now: {sym} is at {price_str} ({facts['phase']}), {facts['rec_count']} active setup(s). "
                f"Ask me about setups, watchlist movers, or just chat while we watch the tape!"
            )

        return {
            "response_text": reply_text,
            "source": "maahi_companion_deterministic",
            "market_summary": market_summary,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def transcribe_audio(self, audio_bytes: bytes, *, filename: str = "speech.webm", mime_type: str = "audio/webm") -> dict[str, Any]:
        """Transcribe recorded microphone audio via Groq Whisper (whisper-large-v3-turbo)."""
        api_key = (os.environ.get("GROQ_API_KEY") or "").strip()
        if not api_key:
            return {"text": "", "error": "GROQ_API_KEY not configured for speech transcription."}
        if not audio_bytes:
            return {"text": "", "error": "Empty audio payload."}

        boundary = f"----MaahiBoundary{uuid.uuid4().hex}" if "uuid" in globals() else "----MaahiBoundary7f9a2c"
        parts: list[bytes] = []
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="model"\r\n\r\n'
            f"whisper-large-v3-turbo\r\n".encode("utf-8")
        )
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="language"\r\n\r\n'
            f"en\r\n".encode("utf-8")
        )
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n".encode("utf-8")
        )
        parts.append(audio_bytes)
        parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(parts)

        req = Request(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "STOCK_BOT-Maahi/1.0",
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=12.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return {"text": str(data.get("text") or "").strip(), "model": "whisper-large-v3-turbo"}
        except Exception as exc:
            return {"text": "", "error": f"Transcription failed: {exc}"}
