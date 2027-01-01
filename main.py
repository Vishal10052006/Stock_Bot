"""STOCK_BOT application entry point."""

from __future__ import annotations

from core.environment import load_environment
from trading.runtime_cli import main as runtime_main


if __name__ == "__main__":
    load_environment()
    raise SystemExit(runtime_main())
