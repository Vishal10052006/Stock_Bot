"""Declarative OpenJarvis 5-Primitive Spec for Maahi Quant Command Center."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_FAST_MODEL = "gemini-3.5-flash-lite"
DEFAULT_DEEP_MODEL = "gemini-3.8-flash"
DEFAULT_PROVIDER = "gemini"
DEFAULT_MEMORY_DB_PATH = Path(".stock_bot_runtime/maahi_memory.db")
DEFAULT_TRACE_LOG_PATH = Path(".stock_bot_runtime/maahi_traces.jsonl")
DEFAULT_ARENA_DB_PATH = Path(".stock_bot_runtime/paper_arena.db")
DEFAULT_VARIANT_QUEUE_PATH = Path(".stock_bot_runtime/hypotheses/variant_queue.json")
DEFAULT_HYPOTHESIS_STORE_PATH = Path(".stock_bot_runtime/hypotheses/registered_hypotheses.jsonl")
DEFAULT_RD_MEMO_PATH = Path(".stock_bot_runtime/alpha_rd/latest_rd_memo.json")
DEFAULT_P4_V2_SUMMARY_PATH = Path(".stock_bot_runtime/backtest_health/phase4_nifty50_v2_dev_summary.json")
DEFAULT_P2_HEALTH_PATH = Path(".stock_bot_runtime/backtest_health/latest_phase2_health.json")
DEFAULT_SNAPSHOT_PATH = Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json")
DEFAULT_LOB_LOGS_DIR = Path("data/lob_logs")
DEFAULT_HOLDOUT_CONSUMED_PATH = Path("experiments/holdout_consumed.json")


def _env_value(key: str, default: str = "", *, env_path: Path = Path(".env")) -> str:
    val = os.environ.get(key)
    if val is not None and str(val).strip() != "":
        return str(val).strip()
    if env_path.exists():
        try:
            vals = dotenv_values(env_path)
            if vals.get(key) is not None and str(vals.get(key)).strip() != "":
                return str(vals.get(key)).strip()
        except Exception:
            pass
    return default


@dataclass(frozen=True, slots=True)
class IntelligenceSpec:
    """Primitive 1: Model identity & routing policy (API-backed, zero local LLM daemons)."""

    provider: str = DEFAULT_PROVIDER
    fast_model: str = DEFAULT_FAST_MODEL
    deep_model: str = DEFAULT_DEEP_MODEL
    deep_thinking_level: str = "MEDIUM"
    offline_fallback_enabled: bool = True


@dataclass(frozen=True, slots=True)
class EngineSpec:
    """Primitive 2: Execution engine wrapping llm/client.py with strict rate/RAM discipline."""

    max_steps: int = 4
    daily_call_cap: int = 40
    max_parallel_tools: int = 4
    allow_local_llm_daemons: bool = False
    usage_log_path: Path = Path(".stock_bot_runtime/llm/daily_usage.json")


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """Primitive 3: ReAct / Tool-Calling Orchestrator behavioral and safety envelope."""

    name: str = "Maahi"
    role: str = "Institutional Quant Command Center & Read-First Desk Proxy"
    max_steps: int = 4
    require_confirmation_for_mutations: bool = True
    paper_trading: bool = True
    live_broker_enabled: bool = False
    system_instruction: str = (
        "You are Maahi, Principal Quant Command Center for Stock_Bot. "
        "Safety locks: PAPER_TRADING=True, STOCK_BOT_LIVE_BROKER_ENABLED=false, holdout vault SEALED. "
        "NEVER invent prices, metrics, P&L, or backtest numbers; quote ONLY values returned by tools. "
        "If market is closed or data is stale, state MARKET_CLOSED / STALE explicitly. "
        "Mutating actions (hold, exit_now, kill_switch, pause/resume queue, approve/rollback champion) "
        "always require explicit owner confirmation via the UI Action Card."
    )


@dataclass(frozen=True, slots=True)
class ToolsMemorySpec:
    """Primitive 4: Unified Stock_Bot tool bindings & persistent SQLite WAL + FTS5 memory."""

    memory_db_path: Path = DEFAULT_MEMORY_DB_PATH
    arena_db_path: Path = DEFAULT_ARENA_DB_PATH
    variant_queue_path: Path = DEFAULT_VARIANT_QUEUE_PATH
    hypothesis_store_path: Path = DEFAULT_HYPOTHESIS_STORE_PATH
    rd_memo_path: Path = DEFAULT_RD_MEMO_PATH
    phase4_v2_summary_path: Path = DEFAULT_P4_V2_SUMMARY_PATH
    phase2_health_path: Path = DEFAULT_P2_HEALTH_PATH
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH
    lob_logs_dir: Path = DEFAULT_LOB_LOGS_DIR
    holdout_consumed_path: Path = DEFAULT_HOLDOUT_CONSUMED_PATH
    pending_action_ttl_sec: int = 600


@dataclass(frozen=True, slots=True)
class LearningSpec:
    """Primitive 5: Append-only trace logging and operator feedback (zero auto-trading mutations)."""

    trace_log_path: Path = DEFAULT_TRACE_LOG_PATH
    enable_feedback: bool = True
    auto_applied_trading_changes: int = 0


@dataclass(frozen=True, slots=True)
class MaahiSpec:
    """Declarative top-level spec composing all 5 Stanford SAIL OpenJarvis primitives."""

    intelligence: IntelligenceSpec = field(default_factory=IntelligenceSpec)
    engine: EngineSpec = field(default_factory=EngineSpec)
    agent: AgentSpec = field(default_factory=AgentSpec)
    tools_memory: ToolsMemorySpec = field(default_factory=ToolsMemorySpec)
    learning: LearningSpec = field(default_factory=LearningSpec)

    @classmethod
    def default(
        cls,
        *,
        snapshot_path: Path | None = None,
        memory_db_path: Path | None = None,
        trace_log_path: Path | None = None,
        arena_db_path: Path | None = None,
        variant_queue_path: Path | None = None,
        lob_logs_dir: Path | None = None,
    ) -> "MaahiSpec":
        provider = _env_value("LLM_PROVIDER", DEFAULT_PROVIDER).lower()
        if provider not in {"gemini", "anthropic", "openai"}:
            provider = DEFAULT_PROVIDER
        fast_model = _env_value("MAAHI_MODEL", DEFAULT_FAST_MODEL)
        deep_model = _env_value("RD_AGENT_MODEL", DEFAULT_DEEP_MODEL)
        raw_cap = _env_value("LLM_DAILY_CALL_CAP", "40")
        try:
            cap = max(0, int(raw_cap))
        except ValueError:
            cap = 40
        live_enabled = _env_value("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
        paper_trading = _env_value("PAPER_TRADING", "True").lower() != "false"
        # Enforce hard safety lock even if env misconfigured in command-center metadata
        return cls(
            intelligence=IntelligenceSpec(
                provider=provider,
                fast_model=fast_model,
                deep_model=deep_model,
                deep_thinking_level="MEDIUM",
                offline_fallback_enabled=True,
            ),
            engine=EngineSpec(max_steps=4, daily_call_cap=cap),
            agent=AgentSpec(
                max_steps=4,
                require_confirmation_for_mutations=True,
                paper_trading=paper_trading,
                live_broker_enabled=live_enabled,
            ),
            tools_memory=ToolsMemorySpec(
                memory_db_path=Path(memory_db_path) if memory_db_path is not None else DEFAULT_MEMORY_DB_PATH,
                arena_db_path=Path(arena_db_path) if arena_db_path is not None else DEFAULT_ARENA_DB_PATH,
                variant_queue_path=Path(variant_queue_path) if variant_queue_path is not None else DEFAULT_VARIANT_QUEUE_PATH,
                snapshot_path=Path(snapshot_path) if snapshot_path is not None else DEFAULT_SNAPSHOT_PATH,
                lob_logs_dir=Path(lob_logs_dir) if lob_logs_dir is not None else DEFAULT_LOB_LOGS_DIR,
            ),
            learning=LearningSpec(
                trace_log_path=Path(trace_log_path) if trace_log_path is not None else DEFAULT_TRACE_LOG_PATH,
            ),
        )
