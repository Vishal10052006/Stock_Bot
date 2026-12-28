"""Provider-agnostic LLM client (Gemini free-tier default, Anthropic/OpenAI plug-in).

Enforces:
- Strict ``gemini-3.8-flash`` parameter hygiene: NEVER passes deprecated/unsupported
  sampling parameters (``temperature``, ``top_p``, ``top_k``, ``candidate_count``,
  ``frequency_penalty``, ``presence_penalty``) and restricts ``thinking_level`` to
  ``LOW``, ``MEDIUM``, or ``HIGH`` (never ``MINIMAL``).
- Free-tier rate politeness: minimum 13s spacing on ``gemini-3.8-flash`` (<= 5 RPM),
  5s on ``gemini-3.5-flash-lite`` (<= 15 RPM), persistent daily call cap (default 40),
  exponential backoff with jitter on per-minute 429, and immediate graceful halt on
  daily quota exhaustion.
- Secret redaction before any outbound prompt leaves the machine.
- Deterministic offline fallback whenever API keys are missing, quota is exhausted,
  or provider packages are not installed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
import logging
import os
from pathlib import Path
import random
import re
import threading
import time
from typing import Any, Callable, Mapping
from zoneinfo import ZoneInfo

from dotenv import dotenv_values

logger = logging.getLogger("stock_bot.llm")
IST = ZoneInfo("Asia/Kolkata")

DEFAULT_PROVIDER = "gemini"
DEFAULT_RD_AGENT_MODEL = "gemini-3.8-flash"
DEFAULT_MAAHI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_DAILY_CALL_CAP = 40
DEFAULT_USAGE_LOG_PATH = Path(".stock_bot_runtime/llm/daily_usage.json")

FORBIDDEN_GEMINI_38_PARAMS: frozenset[str] = frozenset(
    {
        "temperature",
        "top_p",
        "top_k",
        "candidate_count",
        "frequency_penalty",
        "presence_penalty",
    }
)
VALID_GEMINI_38_THINKING_LEVELS: frozenset[str] = frozenset({"LOW", "MEDIUM", "HIGH"})

_MIN_SPACING_BY_MODEL: dict[str, float] = {
    "gemini-3.8-flash": 13.0,      # <= 5 RPM free-tier politeness
    "gemini-3.5-flash-lite": 5.0,  # <= 15 RPM free-tier politeness
}

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"sk-[0-9A-Za-z_\-]{16,}"),
    re.compile(r"gsk_[0-9A-Za-z_\-]{16,}"),
    re.compile(r"eyJ[0-9A-Za-z_\-]{12,}\.[0-9A-Za-z_\-]{12,}\.[0-9A-Za-z_\-]{8,}"),
    re.compile(r"(?i)(bearer\s+)[0-9A-Za-z_\-\.=]{12,}"),
    re.compile(r"(?i)((?:api[_-]?key|access[_-]?token|bot[_-]?token|secret|password)\s*[=:]\s*)['\"]?[^\s'\",;]{6,}['\"]?"),
    re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    re.compile(r"(?<![0-9A-Za-z:])(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{1,4}(?![0-9A-Za-z:])"),
)

_SENSITIVE_ENV_KEY_SUBSTRINGS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PUBLIC_IP", "CHAT_ID")


def _load_env_map(env_path: Path | None = None) -> dict[str, str]:
    """Load .env values merged beneath process environment variables (without mutating os.environ)."""
    path = env_path if env_path is not None else Path(".env")
    merged: dict[str, str] = {}
    if path.exists():
        try:
            for k, v in dotenv_values(path).items():
                if k and v is not None:
                    merged[str(k)] = str(v)
        except Exception:
            pass
    for k, v in os.environ.items():
        if v is not None:
            merged[str(k)] = str(v)
    return merged


def _collect_secret_literals(env_map: Mapping[str, str]) -> tuple[str, ...]:
    secrets: list[str] = []
    for k, v in env_map.items():
        ku = k.upper()
        val = str(v or "").strip()
        if len(val) >= 8 and any(sub in ku for sub in _SENSITIVE_ENV_KEY_SUBSTRINGS):
            secrets.append(val)
    return tuple(sorted(set(secrets), key=len, reverse=True))


def redact_secrets(text: str, *, extra_literals: tuple[str, ...] = ()) -> str:
    """Redact API keys, bearer tokens, account/IP literals, and secret env values from prompt text."""
    out = str(text or "")
    for lit in extra_literals:
        if lit and lit in out:
            out = out.replace(lit, "[REDACTED]")
    for pat in _SECRET_PATTERNS:
        if pat.groups >= 1:
            out = pat.sub(r"\1[REDACTED]", out)
        else:
            out = pat.sub("[REDACTED]", out)
    return out


def sanitize_gemini_options(
    model: str,
    *,
    thinking_level: str | None = None,
    extra_params: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate & sanitize Gemini request options, strictly enforcing gemini-3.8-flash rules."""
    model_norm = str(model or "").strip().lower()
    is_g38 = model_norm.startswith("gemini-3.8-flash")
    cleaned: dict[str, Any] = {}

    if extra_params:
        for k, v in extra_params.items():
            key_l = str(k).strip().lower()
            if key_l in FORBIDDEN_GEMINI_38_PARAMS:
                if is_g38:
                    raise ValueError(
                        f"Parameter {k!r} is forbidden/unsupported on {model!r}."
                    )
                continue
            cleaned[k] = v

    if thinking_level is not None and str(thinking_level).strip():
        lvl = str(thinking_level).strip().upper()
        if is_g38 and lvl not in VALID_GEMINI_38_THINKING_LEVELS:
            raise ValueError(
                f"Invalid thinking_level={thinking_level!r} for {model!r}; "
                f"only {sorted(VALID_GEMINI_38_THINKING_LEVELS)} are allowed (never MINIMAL)."
            )
        if lvl in {"LOW", "MEDIUM", "HIGH"}:
            cleaned["thinking_level"] = lvl
    elif is_g38:
        cleaned["thinking_level"] = "MEDIUM"

    return cleaned


@dataclass(frozen=True, slots=True)
class LLMConfig:
    provider: str = DEFAULT_PROVIDER
    gemini_api_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    rd_agent_model: str = DEFAULT_RD_AGENT_MODEL
    maahi_model: str = DEFAULT_MAAHI_MODEL
    daily_call_cap: int = DEFAULT_DAILY_CALL_CAP
    usage_log_path: Path = DEFAULT_USAGE_LOG_PATH
    secret_literals: tuple[str, ...] = field(default_factory=tuple, repr=False)

    @classmethod
    def from_env(
        cls,
        *,
        env_path: Path | None = None,
        usage_log_path: Path | str | None = None,
    ) -> "LLMConfig":
        env_map = _load_env_map(env_path)
        provider = str(env_map.get("LLM_PROVIDER") or DEFAULT_PROVIDER).strip().lower()
        if provider not in {"gemini", "anthropic", "openai"}:
            provider = DEFAULT_PROVIDER
        raw_cap = env_map.get("LLM_DAILY_CALL_CAP") or str(DEFAULT_DAILY_CALL_CAP)
        try:
            cap = max(0, int(raw_cap))
        except ValueError:
            cap = DEFAULT_DAILY_CALL_CAP
        return cls(
            provider=provider,
            gemini_api_key=str(env_map.get("GEMINI_API_KEY") or "").strip(),
            anthropic_api_key=str(env_map.get("ANTHROPIC_API_KEY") or "").strip(),
            openai_api_key=str(env_map.get("OPENAI_API_KEY") or "").strip(),
            rd_agent_model=str(env_map.get("RD_AGENT_MODEL") or DEFAULT_RD_AGENT_MODEL).strip(),
            maahi_model=str(env_map.get("MAAHI_MODEL") or DEFAULT_MAAHI_MODEL).strip(),
            daily_call_cap=cap,
            usage_log_path=Path(usage_log_path) if usage_log_path is not None else DEFAULT_USAGE_LOG_PATH,
            secret_literals=_collect_secret_literals(env_map),
        )


@dataclass(frozen=True, slots=True)
class LLMResponse:
    ok: bool
    provider: str
    model: str
    text: str
    data: dict[str, Any] | None = None
    fallback_used: bool = False
    error: str | None = None
    calls_today: int = 0
    daily_cap: int = DEFAULT_DAILY_CALL_CAP


def _is_429_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code == 429:
        return True
    msg = str(exc).lower()
    return "429" in msg or "rate limit" in msg or "resource_exhausted" in msg or "quota" in msg


def _is_503_unavailable_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code == 503:
        return True
    msg = str(exc).lower()
    return "503" in msg or "unavailable" in msg or "overloaded" in msg


def _is_daily_quota_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in (
            "per day",
            "perday",
            "daily",
            "quota exceeded",
            "exceeded your current quota",
            "billing",
            "free_tier_requests",
        )
    )


def _strip_json_fences(raw: str) -> str:
    txt = str(raw or "").strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    return txt


class LLMClient:
    """Thread-safe, rate-polite, provider-agnostic LLM client with deterministic fallback."""

    def __init__(
        self,
        config: LLMConfig | None = None,
        *,
        sleep_fn: Callable[[float], None] = time.sleep,
        clock_fn: Callable[[], float] = time.monotonic,
        now_fn: Callable[[], datetime] | None = None,
        gemini_client_factory: Callable[[str], Any] | None = None,
        anthropic_client_factory: Callable[[str], Any] | None = None,
        openai_client_factory: Callable[[str], Any] | None = None,
        max_retries: int = 2,
    ) -> None:
        self.config = config or LLMConfig.from_env()
        self._sleep_fn = sleep_fn
        self._clock_fn = clock_fn
        self._now_fn = now_fn or (lambda: datetime.now(IST))
        self._gemini_factory = gemini_client_factory
        self._anthropic_factory = anthropic_client_factory
        self._openai_factory = openai_client_factory
        self._max_retries = max(0, int(max_retries))
        self._lock = threading.RLock()
        self._last_call_ts_by_model: dict[str, float] = {}

    def _today_key(self) -> str:
        return self._now_fn().astimezone(IST).date().isoformat()

    def _read_usage(self) -> dict[str, Any]:
        today = self._today_key()
        p = self.config.usage_log_path
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and raw.get("date_ist") == today:
                    return raw
            except (OSError, json.JSONDecodeError):
                pass
        return {
            "date_ist": today,
            "calls": 0,
            "daily_exhausted": False,
            "last_error": None,
            "by_model": {},
        }

    def _write_usage(self, usage: Mapping[str, Any]) -> None:
        p = self.config.usage_log_path
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(dict(usage), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, p)

    def usage_snapshot(self) -> dict[str, Any]:
        with self._lock:
            u = self._read_usage()
            return {
                "date_ist": u.get("date_ist"),
                "calls_today": int(u.get("calls", 0)),
                "daily_cap": self.config.daily_call_cap,
                "daily_exhausted": bool(u.get("daily_exhausted", False)),
                "provider": self.config.provider,
            }

    def _min_spacing_for(self, model: str) -> float:
        m = str(model or "").lower()
        for prefix, spacing in _MIN_SPACING_BY_MODEL.items():
            if m.startswith(prefix):
                return spacing
        return 5.0

    def _respect_rate_spacing(self, model: str) -> None:
        min_gap = self._min_spacing_for(model)
        last = self._last_call_ts_by_model.get(model)
        if last is not None:
            elapsed = self._clock_fn() - last
            if elapsed < min_gap:
                self._sleep_fn(min_gap - elapsed)
        self._last_call_ts_by_model[model] = self._clock_fn()

    def _record_call(self, model: str, *, daily_exhausted: bool = False, error: str | None = None) -> int:
        u = self._read_usage()
        u["calls"] = int(u.get("calls", 0)) + 1
        by_model = dict(u.get("by_model") or {})
        by_model[model] = int(by_model.get(model, 0)) + 1
        u["by_model"] = by_model
        if daily_exhausted:
            u["daily_exhausted"] = True
        u["last_error"] = error
        self._write_usage(u)
        return int(u["calls"])

    def _mark_daily_exhausted(self, error: str) -> int:
        u = self._read_usage()
        u["daily_exhausted"] = True
        u["last_error"] = error[:300]
        self._write_usage(u)
        return int(u.get("calls", 0))

    def _call_gemini(
        self,
        *,
        model: str,
        prompt: str,
        system_instruction: str | None,
        json_schema: dict[str, Any] | None,
        thinking_level: str | None,
        extra_params: Mapping[str, Any] | None,
    ) -> str:
        sanitized = sanitize_gemini_options(
            model,
            thinking_level=thinking_level,
            extra_params=extra_params,
        )
        from google import genai
        from google.genai import types

        if self._gemini_factory is not None:
            client = self._gemini_factory(self.config.gemini_api_key)
        else:
            client = genai.Client(api_key=self.config.gemini_api_key)

        cfg_kwargs: dict[str, Any] = {}
        if system_instruction:
            cfg_kwargs["system_instruction"] = system_instruction
        if json_schema is not None:
            cfg_kwargs["response_mime_type"] = "application/json"
            cfg_kwargs["response_schema"] = json_schema
        if "thinking_level" in sanitized:
            lvl_name = str(sanitized["thinking_level"]).upper()
            tl_enum = getattr(types.ThinkingLevel, lvl_name, lvl_name)
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=tl_enum)

        # Final guardrail: never allow forbidden sampling params into GenerateContentConfig.
        for bad in FORBIDDEN_GEMINI_38_PARAMS:
            cfg_kwargs.pop(bad, None)

        config = types.GenerateContentConfig(**cfg_kwargs)
        resp = client.models.generate_content(
            model=model,
            contents=prompt,
            config=config,
        )
        text = getattr(resp, "text", None)
        return str(text or "")

    def _call_anthropic(
        self,
        *,
        model: str,
        prompt: str,
        system_instruction: str | None,
        max_tokens: int = 2048,
    ) -> str:
        if self._anthropic_factory is not None:
            client = self._anthropic_factory(self.config.anthropic_api_key)
        else:
            import anthropic  # type: ignore[import-not-found]

            client = anthropic.Anthropic(api_key=self.config.anthropic_api_key)
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system_instruction:
            kwargs["system"] = system_instruction
        msg = client.messages.create(**kwargs)
        blocks = getattr(msg, "content", []) or []
        return "".join(str(getattr(b, "text", "")) for b in blocks)

    def _call_openai(
        self,
        *,
        model: str,
        prompt: str,
        system_instruction: str | None,
        json_schema: dict[str, Any] | None,
    ) -> str:
        if self._openai_factory is not None:
            client = self._openai_factory(self.config.openai_api_key)
        else:
            import openai  # type: ignore[import-not-found]

            client = openai.OpenAI(api_key=self.config.openai_api_key)
        messages: list[dict[str, str]] = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})
        kwargs: dict[str, Any] = {"model": model, "messages": messages}
        if json_schema is not None:
            kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions.create(**kwargs)
        choices = getattr(resp, "choices", []) or []
        if not choices:
            return ""
        return str(getattr(choices[0].message, "content", "") or "")

    def generate(
        self,
        prompt: str,
        *,
        model: str | None = None,
        system_instruction: str | None = None,
        json_schema: dict[str, Any] | None = None,
        thinking_level: str | None = None,
        extra_params: Mapping[str, Any] | None = None,
        fallback_text: str = "",
        fallback_data: dict[str, Any] | None = None,
        offline: bool = False,
    ) -> LLMResponse:
        """Execute a secret-redacted, rate-limited LLM call with graceful offline fallback."""
        provider = self.config.provider
        eff_model = str(model or self.config.maahi_model).strip()

        # Always validate forbidden params upfront on Gemini 3.8 Flash so bugs fail fast in tests.
        if provider == "gemini":
            sanitize_gemini_options(eff_model, thinking_level=thinking_level, extra_params=extra_params)

        clean_prompt = redact_secrets(prompt, extra_literals=self.config.secret_literals)
        clean_sys = redact_secrets(system_instruction, extra_literals=self.config.secret_literals) if system_instruction else None

        with self._lock:
            usage = self._read_usage()
            calls_today = int(usage.get("calls", 0))

            if offline:
                return LLMResponse(
                    ok=False, provider=provider, model=eff_model, text=fallback_text,
                    data=fallback_data, fallback_used=True, error="OFFLINE_MODE",
                    calls_today=calls_today, daily_cap=self.config.daily_call_cap,
                )

            if bool(usage.get("daily_exhausted", False)):
                return LLMResponse(
                    ok=False, provider=provider, model=eff_model, text=fallback_text,
                    data=fallback_data, fallback_used=True, error="DAILY_QUOTA_EXHAUSTED",
                    calls_today=calls_today, daily_cap=self.config.daily_call_cap,
                )

            if calls_today >= self.config.daily_call_cap:
                return LLMResponse(
                    ok=False, provider=provider, model=eff_model, text=fallback_text,
                    data=fallback_data, fallback_used=True, error="DAILY_CALL_CAP_REACHED",
                    calls_today=calls_today, daily_cap=self.config.daily_call_cap,
                )

            key_map = {
                "gemini": self.config.gemini_api_key,
                "anthropic": self.config.anthropic_api_key,
                "openai": self.config.openai_api_key,
            }
            if not key_map.get(provider, ""):
                return LLMResponse(
                    ok=False, provider=provider, model=eff_model, text=fallback_text,
                    data=fallback_data, fallback_used=True, error=f"MISSING_API_KEY:{provider.upper()}",
                    calls_today=calls_today, daily_cap=self.config.daily_call_cap,
                )

            last_err: str | None = None
            fallback_model_tried = False
            attempt = 0
            while attempt <= self._max_retries:
                self._respect_rate_spacing(eff_model)
                try:
                    if provider == "gemini":
                        raw_text = self._call_gemini(
                            model=eff_model,
                            prompt=clean_prompt,
                            system_instruction=clean_sys,
                            json_schema=json_schema,
                            thinking_level=thinking_level,
                            extra_params=extra_params,
                        )
                    elif provider == "anthropic":
                        raw_text = self._call_anthropic(
                            model=eff_model,
                            prompt=clean_prompt,
                            system_instruction=clean_sys,
                        )
                    else:
                        raw_text = self._call_openai(
                            model=eff_model,
                            prompt=clean_prompt,
                            system_instruction=clean_sys,
                            json_schema=json_schema,
                        )
                    calls_now = self._record_call(eff_model)
                    parsed: dict[str, Any] | None = None
                    if json_schema is not None:
                        try:
                            obj = json.loads(_strip_json_fences(raw_text))
                            parsed = obj if isinstance(obj, dict) else {"items": obj}
                        except json.JSONDecodeError as je:
                            return LLMResponse(
                                ok=False, provider=provider, model=eff_model,
                                text=fallback_text or raw_text, data=fallback_data,
                                fallback_used=True, error=f"INVALID_JSON_OUTPUT:{je}",
                                calls_today=calls_now, daily_cap=self.config.daily_call_cap,
                            )
                    return LLMResponse(
                        ok=True, provider=provider, model=eff_model,
                        text=raw_text.strip(), data=parsed, fallback_used=False,
                        error=None, calls_today=calls_now, daily_cap=self.config.daily_call_cap,
                    )
                except ImportError as exc:
                    last_err = f"PROVIDER_PACKAGE_MISSING:{provider}:{exc}"
                    logger.warning("LLM provider package missing: %s", redact_secrets(last_err, extra_literals=self.config.secret_literals))
                    break
                except Exception as exc:
                    safe_msg = redact_secrets(str(exc), extra_literals=self.config.secret_literals)
                    if _is_429_error(exc):
                        if _is_daily_quota_error(exc):
                            calls_now = self._mark_daily_exhausted(safe_msg)
                            logger.warning("LLM daily quota exhausted on %s/%s; halting cleanly.", provider, eff_model)
                            return LLMResponse(
                                ok=False, provider=provider, model=eff_model,
                                text=fallback_text, data=fallback_data,
                                fallback_used=True, error="DAILY_QUOTA_EXHAUSTED",
                                calls_today=calls_now, daily_cap=self.config.daily_call_cap,
                            )
                        self._record_call(eff_model, error=f"429_RPM:{safe_msg[:180]}")
                        last_err = f"RATE_LIMIT_429:{safe_msg[:180]}"
                        if attempt < self._max_retries:
                            backoff = (2.0 ** attempt) * self._min_spacing_for(eff_model) + random.uniform(0.5, 2.0)
                            self._sleep_fn(backoff)
                            attempt += 1
                            continue
                        break
                    if (
                        provider == "gemini"
                        and _is_503_unavailable_error(exc)
                        and not fallback_model_tried
                        and self.config.maahi_model
                        and eff_model != self.config.maahi_model
                    ):
                        fallback_model_tried = True
                        prev_model = eff_model
                        eff_model = self.config.maahi_model
                        last_err = f"LLM_503_FALLBACK:{prev_model}->{eff_model}:{safe_msg[:160]}"
                        logger.warning("Gemini %s returned 503 UNAVAILABLE; falling back once to %s", prev_model, eff_model)
                        continue
                    last_err = f"LLM_ERROR:{type(exc).__name__}:{safe_msg[:220]}"
                    logger.warning("LLM call failed (%s/%s): %s", provider, eff_model, last_err)
                    break

            return LLMResponse(
                ok=False, provider=provider, model=eff_model,
                text=fallback_text, data=fallback_data, fallback_used=True,
                error=last_err or "LLM_FALLBACK",
                calls_today=int(self._read_usage().get("calls", 0)),
                daily_cap=self.config.daily_call_cap,
            )
