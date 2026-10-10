"""STOCK_BOT application entry point."""

from __future__ import annotations

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from trading.runtime_cli import main as runtime_main


if __name__ == "__main__":
    raise SystemExit(runtime_main())
