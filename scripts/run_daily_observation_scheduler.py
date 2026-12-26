#!/usr/bin/env python3
"""STOCK_BOT — CLI Entrypoint for Daily Observation Scheduler."""

import os
import sys
from pathlib import Path

# Single-thread BLAS/OMP pinning to protect live capture & keep inference <50ms
for _env_var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_env_var, "1")

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.observation.daily_scheduler import main

if __name__ == "__main__":
    main()
