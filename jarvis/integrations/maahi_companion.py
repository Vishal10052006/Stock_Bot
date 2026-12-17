"""Maahi Conversational Companion, Multi-Provider Router, Privacy Shield & Neural TTS.

OpenUltron-inspired local-first assistant architecture integrated with STOCK_BOT:
1. Privacy Shield: Redacts API keys, tokens, OTPs, and card numbers before any cloud call.
2. Sub-Second Fast-Paths: Instant (<5ms) deterministic replies for time/date, math,
   and live snapshot price lookups without hitting an external LLM.
3. Multi-Provider Cloud + Local Fallback:
   Groq -> Gemini -> OpenRouter (:free) -> NVIDIA NIM -> Ollama (local) -> Deterministic.
4. Safe Read-Only Tool Execution: Grounds replies in live STOCK_BOT telemetry & tools.
5. Neural Voice: Edge Neural TTS (en-IN-NeerjaNeural) + Groq Whisper STT.
"""

from __future__ import annotations

import ast
import asyncio
from datetime import datetime, timedelta, timezone
import json
import operator
import os
from pathlib import Path
import random
import re
import time
from typing import Any, Mapping
from urllib.error import URLError
from urllib.request import Request, urlopen
import uuid

from jarvis.config import DEFAULT_SNAPSHOT_PATH

_IST = timezone(timedelta(hours=5, minutes=30))

_SECRET_PATTERNS = (
    re.compile(r"\b(gsk_[A-Za-z0-9]{16,}|nvapi-[A-Za-z0-9_-]{16,}|sk-or-[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,})\b"),
    re.compile(r"\b(eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"),
    re.compile(r"(?i)\b(otp|pin|password|passcode|secret)\s*[:=]?\s*([0-9]{4,8}|\S{6,})"),
    re.compile(r"\b(?:\d[ -]*?){13,19}\b"),
)

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def redact_secrets(text: str) -> str:
    """Scrub API keys, JWTs, OTPs, passwords, and card numbers before cloud egress."""
    cleaned = str(text or "")
    for pat in _SECRET_PATTERNS:
        cleaned = pat.sub("[REDACTED]", cleaned)
    return cleaned


def _safe_eval_math(expr: str) -> float | None:
    """Safely evaluate basic arithmetic expressions without eval()."""
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return None

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
            return float(_SAFE_OPS[type(node.op)](_eval(node.left), _eval(node.right)))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
            return float(_SAFE_OPS[type(node.op)](_eval(node.operand)))
        raise ValueError("Unsupported expression")

    try:
        res = _eval(tree)
        return res
    except Exception:
        return None


class MaahiCompanion:
    """Conversational partner grounded in live STOCK_BOT telemetry."""

    def __init__(
        self,
        *,
        snapshot_path: Path | None = None,
        ollama_url: str | None = None,
        ollama_model: str | None = None,
        gemini_model: str | None = None,
        tts_voice: str | None = None,
    ) -> None:
        self.snapshot_path = Path(snapshot_path or DEFAULT_SNAPSHOT_PATH)
        self.ollama_url = (ollama_url or os.environ.get("MAAHI_OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.ollama_model = ollama_model or os.environ.get("MAAHI_OLLAMA_MODEL", "qwen3.5:2b")
        self.gemini_model = gemini_model or os.environ.get("MAAHI_GEMINI_MODEL", "gemini-2.5-flash")
        self.groq_model = os.environ.get("MAAHI_GROQ_MODEL", "openai/gpt-oss-20b")
        self.openrouter_model = os.environ.get("MAAHI_OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
        self.nvidia_model = os.environ.get("MAAHI_NVIDIA_MODEL", "nvidia/llama-3.1-nemotron-70b-instruct")
        self.tts_voice = tts_voice or os.environ.get("MAAHI_TTS_VOICE", "en-IN-NeerjaNeural")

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
        price_map: dict[str, float] = {}
        if symbol and price is not None:
            try:
                price_map[str(symbol).upper()] = float(price)
            except (TypeError, ValueError):
                pass
        if isinstance(rows, list):
            for r in rows[:15]:
                if isinstance(r, dict) and r.get("symbol"):
                    s = str(r["symbol"]).upper()
                    ltp = r.get("ltp") or r.get("price")
                    if ltp is not None:
                        try:
                            price_map[s] = float(ltp)
                        except (TypeError, ValueError):
                            pass
                    if len(top_movers) < 5:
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
            "price_map": price_map,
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

    def _try_fast_path(self, message: str, facts: Mapping[str, Any]) -> tuple[str, str | None] | None:
        """Sub-second (<5ms) local path for time, date, arithmetic, and direct price checks."""
        text = message.strip().lower()
        now_ist = datetime.now(_IST)

        if re.fullmatch(r"(what('?s| is) the )?(current )?(time|time now|ist time)\??", text):
            return f"It's {now_ist.strftime('%I:%M %p IST')} ({now_ist.strftime('%A, %d %b %Y')}).", "local.clock"
        if re.fullmatch(r"(what('?s| is) )?(today'?s |the )?date\??", text):
            return f"Today is {now_ist.strftime('%A, %d %B %Y')} (IST).", "local.clock"

        math_match = re.match(r"^(?:calculate|calc|what is|what's)?\s*([0-9+\-*/().%\s]+)\??$", text)
        if math_match and any(op in math_match.group(1) for op in "+-*/%"):
            val = _safe_eval_math(math_match.group(1))
            if val is not None:
                formatted = str(int(val)) if val.is_integer() else f"{val:.4f}".rstrip("0").rstrip(".")
                return f"That equals {formatted}.", "local.math"

        # Direct single-symbol price lookup from live snapshot
        price_match = re.match(r"^(?:price of|ltp of|what is|check)\s+([a-z0-9_&-]{2,15})(?:\s+price|\s+ltp)?\??$", text)
        if price_match:
            sym = price_match.group(1).upper()
            pmap = facts.get("price_map") or {}
            if sym in pmap:
                return f"{sym} is currently at ₹{pmap[sym]:,.2f} ({facts.get('phase', 'OBSERVATION')}).", "stock_bot.market_data"

        return None

    def _run_relevant_tool(self, message: str) -> tuple[str | None, str | None]:
        """Run safe read-only STOCK_BOT tools when the user asks about portfolio/risk/backtest/experiments."""
        text = message.lower()
        try:
            from jarvis.integrations.quant_workbench import QuantWorkbenchAdapter
            wb = QuantWorkbenchAdapter(snapshot_path=self.snapshot_path)
            if any(k in text for k in ("paper portfolio", "portfolio", "paper equity", "paper cash")):
                return "paper.get_portfolio", json.dumps(wb.get_paper_portfolio({}), default=str)
            if any(k in text for k in ("paper position", "open position")):
                return "paper.get_positions", json.dumps(wb.get_paper_positions({}), default=str)
            if any(k in text for k in ("risk telemetry", "circuit breaker", "exposure")):
                return "stock_bot.risk_telemetry", json.dumps(wb.get_risk_telemetry({}), default=str)
            if any(k in text for k in ("latest backtest", "backtest result")):
                return "backtest.get_result", json.dumps(wb.get_backtest_result({}), default=str)
            if any(k in text for k in ("query experiment", "experiments", "research report")):
                return "research.query_experiments", json.dumps(wb.query_experiments({}), default=str)
        except Exception:
            return None, None
        return None, None

    def _system_prompt(self, market_summary: str, tool_context: str | None = None) -> str:
        tool_block = f"\n\nLive Tool Output:\n{tool_context}" if tool_context else ""
        return (
            "You are Maahi, a warm, sharp, friendly AI trading desk partner for STOCK_BOT (inspired by OpenUltron). "
            "Have natural, engaging conversation so the operator doesn't get bored watching the market, "
            "and keep them updated on the live market situation using ONLY the real context below. "
            "Keep spoken replies concise (2-4 natural sentences unless details are asked for). "
            "Live broker execution is locked (OBSERVATION_ONLY). "
            f"\n\nLive Market Context: {market_summary}{tool_block}"
        )

    def _sanitize_history(self, history: list[dict[str, str]] | None) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        for h in (history or [])[-6:]:
            txt = redact_secrets(str(h.get("content", "")).strip())
            if txt:
                role = "assistant" if h.get("role") == "assistant" else "user"
                out.append({"role": role, "content": txt})
        return out

    def _try_openai_compatible(
        self,
        *,
        url: str,
        api_key: str,
        model: str,
        message: str,
        system_prompt: str,
        history: list[dict[str, str]] | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> str | None:
        if not api_key:
            return None
        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(self._sanitize_history(history))
        messages.append({"role": "user", "content": redact_secrets(message)})
        payload = json.dumps({
            "model": model,
            "messages": messages,
            "max_tokens": 240,
            "temperature": 0.35,
        }).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "STOCK_BOT-Maahi/1.0",
        }
        if extra_headers:
            headers.update(extra_headers)
        req = Request(url, data=payload, headers=headers, method="POST")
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

    def _try_gemini(self, message: str, system_prompt: str, history: list[dict[str, str]] | None = None) -> str | None:
        api_key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
        if not api_key:
            return None
        contents: list[dict[str, Any]] = []
        for h in self._sanitize_history(history):
            role = "model" if h["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": h["content"]}]})
        contents.append({"role": "user", "parts": [{"text": redact_secrets(message)}]})
        payload = json.dumps({
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"maxOutputTokens": 450, "temperature": 0.75},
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

    def _try_ollama(self, message: str, system_prompt: str, history: list[dict[str, str]] | None = None) -> str | None:
        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(self._sanitize_history(history))
        messages.append({"role": "user", "content": redact_secrets(message)})
        payload = json.dumps({
            "model": self.ollama_model,
            "messages": messages,
            "stream": False,
            "options": {"num_predict": 300, "temperature": 0.75},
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
        t0 = time.perf_counter()
        snap = self._load_market_context()
        market_summary = self._summarize_market(snap)
        facts = self._extract_live_facts(snap)

        # 1. Sub-second local fast-path (<5ms)
        fast = self._try_fast_path(message, facts)
        if fast is not None:
            fast_text, fast_tool = fast
            return {
                "response_text": fast_text,
                "source": "local_fast_path",
                "tool_used": fast_tool,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "secrets_redacted": True,
                "market_summary": market_summary,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        # 2. Safe read-only tool grounding when relevant
        tool_used, tool_ctx = self._run_relevant_tool(message)
        sys_prompt = self._system_prompt(market_summary, tool_context=tool_ctx)

        # 3. Multi-provider cloud + local fallback chain
        providers: list[tuple[str, str | None]] = [
            (
                f"groq:{self.groq_model}",
                self._try_openai_compatible(
                    url="https://api.groq.com/openai/v1/chat/completions",
                    api_key=(os.environ.get("GROQ_API_KEY") or "").strip(),
                    model=self.groq_model,
                    message=message,
                    system_prompt=sys_prompt,
                    history=history,
                ),
            ),
        ]
        # Only invoke remaining providers if earlier ones returned None
        for idx in range(len(providers)):
            src, ans = providers[idx]
            if ans:
                return {
                    "response_text": ans,
                    "source": src,
                    "tool_used": tool_used,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "secrets_redacted": True,
                    "market_summary": market_summary,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

        for src, fn in (
            (f"gemini:{self.gemini_model}", lambda: self._try_gemini(message, sys_prompt, history=history)),
            (
                f"openrouter:{self.openrouter_model}",
                lambda: self._try_openai_compatible(
                    url="https://openrouter.ai/api/v1/chat/completions",
                    api_key=(os.environ.get("OPENROUTER_API_KEY") or "").strip(),
                    model=self.openrouter_model,
                    message=message,
                    system_prompt=sys_prompt,
                    history=history,
                    extra_headers={"HTTP-Referer": "http://127.0.0.1:8766", "X-Title": "STOCK_BOT Maahi"},
                ),
            ),
            (
                f"nvidia:{self.nvidia_model}",
                lambda: self._try_openai_compatible(
                    url="https://integrate.api.nvidia.com/v1/chat/completions",
                    api_key=(os.environ.get("NVIDIA_API_KEY") or "").strip(),
                    model=self.nvidia_model,
                    message=message,
                    system_prompt=sys_prompt,
                    history=history,
                ),
            ),
            (f"ollama:{self.ollama_model}", lambda: self._try_ollama(message, sys_prompt, history=history)),
        ):
            ans = fn()
            if ans:
                return {
                    "response_text": ans,
                    "source": src,
                    "tool_used": tool_used,
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "secrets_redacted": True,
                    "market_summary": market_summary,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

        # 4. Deterministic market-aware fallback
        text = redact_secrets(message).lower().strip()
        sym = facts["symbol"]
        price_str = f"₹{facts['price']}" if facts["price"] is not None else "live feed syncing"
        movers_str = ", ".join(facts["top_movers"]) if facts["top_movers"] else "waiting on watchlist ticks"

        if any(k in text for k in ("your name", "who are you", "who r u", "what are you")):
            reply_text = f"I'm Maahi, your autonomous trading and research partner on the STOCK_BOT desk! Currently watching {sym} ({price_str}, {facts['phase']})."
        elif text in ("hi", "hello", "hey", "hii", "yo", "hola", "namaste") or text.startswith(("good morning", "good afternoon", "good evening", "hey maahi", "hi maahi")):
            reply_text = random.choice([
                f"Hey! I'm right here on the desk with you. Currently watching {sym} ({price_str}, {facts['phase']}). {facts['rec_count']} active setup(s) so far — how's your session going?",
                f"Hi there! Quick pulse: {sym} is at {price_str} ({facts['phase']}), watchlist: {movers_str}. What are you eyeing right now?",
            ])
        elif any(k in text for k in ("bored", "boring", "sleepy", "slow", "quiet")):
            reply_text = f"Slow markets really test patience! Right now {sym} is at {price_str} ({facts['phase']}) with {facts['rec_count']} active setup(s). Want to check top movers or run a quick backtest?"
        elif any(k in text for k in ("why no trade", "no setup", "any setup", "setup", "signal", "trade")):
            reply_text = f"There are {facts['rec_count']} active setup(s) on {sym} ({price_str}). Staying in WAIT mode protects capital until confidence clears the threshold."
        elif any(k in text for k in ("update", "situation", "happening", "vibe", "news", "market")):
            reply_text = f"Live Desk: {sym} at {price_str} ({facts['phase']}) | Watchlist: {movers_str} | Setups: {facts['rec_count']} | Circuit Breaker: {facts['circuit_breaker']}."
        else:
            reply_text = f"Got you — \"{redact_secrets(message).strip()}\". On the desk: {sym} at {price_str} ({facts['phase']}), {facts['rec_count']} active setup(s)."

        return {
            "response_text": reply_text,
            "source": "maahi_companion_deterministic",
            "tool_used": tool_used,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "secrets_redacted": True,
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

        whisper_prompt = (
            "Maahi, STOCK_BOT, NIFTY 50, BANKNIFTY, RELIANCE, HDFCBANK, TCS, ITC, "
            "EICHERMOT, INFY, SBIN, ICICIBANK, paper portfolio, backtest, stop loss, target."
        )
        boundary = f"----MaahiBoundary{uuid.uuid4().hex}"
        parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\nwhisper-large-v3-turbo\r\n'.encode("utf-8"),
            f'--{boundary}\r\nContent-Disposition: form-data; name="language"\r\n\r\nen\r\n'.encode("utf-8"),
            f'--{boundary}\r\nContent-Disposition: form-data; name="temperature"\r\n\r\n0\r\n'.encode("utf-8"),
            f'--{boundary}\r\nContent-Disposition: form-data; name="prompt"\r\n\r\n{whisper_prompt}\r\n'.encode("utf-8"),
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: {mime_type}\r\n\r\n'.encode("utf-8"),
            audio_bytes,
            f"\r\n--{boundary}--\r\n".encode("utf-8"),
        ]
        req = Request(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            data=b"".join(parts),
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

    def synthesize_speech(self, text: str, *, voice: str | None = None) -> bytes | None:
        """Synthesize natural neural speech (MP3 bytes) via edge-tts."""
        clean = re.sub(r"[`*#📡⚡🛡️✅🔒•]+", " ", str(text or "")).strip()
        clean = re.sub(r"\s+", " ", clean)
        if not clean:
            return None
        target_voice = voice or self.tts_voice
        try:
            import edge_tts

            async def _run() -> bytes:
                comm = edge_tts.Communicate(clean[:1000], target_voice)
                chunks: list[bytes] = []
                async for msg in comm.stream():
                    if msg.get("type") == "audio" and msg.get("data"):
                        chunks.append(msg["data"])
                return b"".join(chunks)

            return asyncio.run(_run())
        except Exception:
            return None
