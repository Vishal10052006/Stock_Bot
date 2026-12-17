#!/usr/bin/env python3
"""STOCK_BOT — CLI Entrypoint for Daily Observation Scheduler."""

import os
import sys
from pathlib import Path

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.observation.daily_scheduler import main

if __name__ == "__main__":
    main()
