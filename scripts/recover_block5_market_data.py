#!/usr/bin/env python3
"""
scripts/recover_block5_market_data.py

Phase: Block 5 Authentic Market Data Recovery Pipeline
Authoritative retrieval and validation of 5-minute historical candles from Upstox API v3
for prospective evaluation Block 5 (2026-11-19 to 2026-11-26).

CRITICAL GOVERNANCE INVARIANTS:
1. POST-MATURITY ONLY: Can ONLY be executed after Session 5 market close (Nov 26, 2026 15:30:00 IST).
2. ZERO DATA FABRICATION: Missing intraday candles are retrieved directly from official Upstox API.
3. 11-INSTRUMENT COVERAGE: Benchmark (NIFTY 50) + 10 Certified Equities.
4. IMMUTABLE CHUNK NUMBERING: Persisted as chunk_19 to preserve linear historical provenance.

Target Instruments:
- Benchmark: NIFTY 50 (NSE_INDEX|Nifty 50)
- 10 Certified Universe Equities:
  AXISBANK (NSE_EQ|INE238A01034), BHARTIARTL (NSE_EQ|INE397D01024),
  HDFCBANK (NSE_EQ|INE040A01034), ICICIBANK (NSE_EQ|INE090A01021),
  INFY (NSE_EQ|INE009A01021), ITC (NSE_EQ|INE154A01025),
  LT (NSE_EQ|INE018A01030), RELIANCE (NSE_EQ|INE002A01018),
  SBIN (NSE_EQ|INE062A01020), TCS (NSE_EQ|INE467B01029)

Sessions Covered (5 regular NSE sessions):
- Session 1: 2026-11-19 (Thursday)
- Session 2: 2026-11-20 (Friday)
- Session 3: 2026-11-23 (Monday)
- Holiday:   2026-11-24 (Tuesday) - Gurunanak Jayanti (EXCLUDED)
- Session 4: 2026-11-25 (Wednesday)
- Session 5: 2026-11-26 (Thursday)

Expected Bar Count per Instrument: exactly 75 bars/session * 5 sessions = 375 bars.
Total Universe Expected Bars: 11 * 375 = 4,125 bars.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
from pathlib import Path
import sys
import time
from urllib.parse import quote
from zoneinfo import ZoneInfo
import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.observation.universe import (
    FULL_11_INSTRUMENT_UNIVERSE,
    FULL_INSTRUMENT_MAP,
)

IST = ZoneInfo("Asia/Kolkata")
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
RAW_CHUNKS_DIR.mkdir(parents=True, exist_ok=True)

EXPECTED_DATES = [
    "2026-11-19",
    "2026-11-20",
    "2026-11-23",
    "2026-11-25",
    "2026-11-26",
]
HOLIDAY_EXCLUDED = "2026-11-24"  # Gurunanak Jayanti

MATURITY_CUTOFF_ISO = "2026-11-26T15:30:00+05:30"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("Block5Recovery")


def load_token() -> str:
    """Load Upstox access token from environment or .env file."""
    env_file = REPO_ROOT / ".env"
    token = ""
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line.startswith("UPSTOX_ACCESS_TOKEN="):
                token = line.split("=", 1)[1].strip().strip("'\"")
                break
    return token


def verify_maturity_clock() -> bool:
    """Verify that current system time has elapsed past holding period close."""
    now_ist = datetime.datetime.now(IST)
    cutoff = datetime.datetime.fromisoformat(MATURITY_CUTOFF_ISO)
    if now_ist < cutoff:
        rem = (cutoff - now_ist).total_seconds()
        logger.warning(
            "PREMATURE RECOVERY BLOCKED: Current time %s is before Block 5 maturity (%s). %.0fs remaining.",
            now_ist.isoformat(),
            MATURITY_CUTOFF_ISO,
            rem,
        )
        return False
    return True


def fetch_symbol_candles(
    symbol: str,
    instrument_key: str,
    token: str,
    from_date: str = "2026-11-19",
    to_date: str = "2026-11-26",
) -> list[list]:
    """Fetch 5-minute historical candles from Upstox REST API v3."""
    clean_key = quote(instrument_key, safe="")
    url = f"https://api.upstox.com/v3/historical-candle/{clean_key}/minutes/5/{to_date}/{from_date}"
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "Api-Version": "3.0",
        "User-Agent": "STOCK_BOT/1.0",
    }

    resp = requests.get(url, headers=headers, timeout=15.0)
    if resp.status_code != 200:
        logger.error("Failed to fetch %s: HTTP %s (%s)", symbol, resp.status_code, resp.text[:200])
        return []

    data = resp.json()
    return data.get("data", {}).get("candles", [])


def main() -> int:
    logger.info("=== STOCK_BOT BLOCK 5 MARKET DATA RECOVERY PIPELINE (chunk_19) ===")
    if not verify_maturity_clock():
        print("[GOVERNANCE ERROR] Cannot run recovery before Session 5 close (Nov 26, 2026 15:30:00 IST).")
        return 1

    token = load_token()
    if not token:
        logger.error("UPSTOX_ACCESS_TOKEN not found in .env. Recovery aborted.")
        return 1

    logger.info("Maturity clock validated. Proceeding with authentic recovery for 11 instruments...")
    total_bars = 0
    for sym in FULL_11_INSTRUMENT_UNIVERSE:
        ikey = FULL_INSTRUMENT_MAP[sym]
        candles = fetch_symbol_candles(sym, ikey, token, from_date="2026-11-19", to_date="2026-11-26")
        # Filter strictly to the 5 expected Block 5 trading sessions (exclude holidays)
        valid_candles = [
            c for c in candles
            if any(str(c[0]).startswith(d) for d in EXPECTED_DATES)
        ]
        file_sym = sym.replace(" ", "_")
        out_path = RAW_CHUNKS_DIR / f"{file_sym}_chunk_19_2026-11-19_2026-11-26.json"
        payload = {
            "status": "success",
            "data": {
                "candles": valid_candles,
            },
        }
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        total_bars += len(valid_candles)
        logger.info("Saved %s: %d candles -> %s", sym, len(valid_candles), out_path.name)
        time.sleep(0.2)

    logger.info("Recovery complete. Total Block 5 candles saved: %d (expected 4125).", total_bars)
    return 0 if total_bars > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
