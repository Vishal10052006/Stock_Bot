#!/usr/bin/env python3
"""Backfill 20-year Daily (2006-2026) and 5-year 5m (2022-2026) OHLCV for NIFTY 50 + high-beta movers."""

from __future__ import annotations

import datetime as dt
import gzip
import json
import logging
from pathlib import Path
import time
from urllib.parse import quote

import pandas as pd
import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
NSE_GZ = REPO_ROOT / "data/reference/upstox/NSE.json.gz"
DAILY_OUT = REPO_ROOT / "data/paper/nifty50_daily_20y_2006_2026.parquet"
M5_OUT = REPO_ROOT / "data/paper/nifty25_5m_5y_2022_2026.parquet"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("BackfillNifty50_20Y")

NIFTY50_SYMBOLS = [
    "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK",
    "BAJAJ-AUTO", "BAJFINANCE", "BAJAJFINSV", "BEL", "BHARTIARTL",
    "BSE", "CIPLA", "COALINDIA", "DRREDDY", "EICHERMOT",
    "GRASIM", "HCLTECH", "HDFCBANK", "HDFCLIFE", "HEROMOTOCO",
    "HINDALCO", "HINDUNILVR", "ICICIBANK", "INDIGO", "INFY",
    "ITC", "JIOFIN", "JSWSTEEL", "KOTAKBANK", "LT",
    "M&M", "MARUTI", "MAXHEALTH", "NESTLEIND", "NTPC",
    "ONGC", "POWERGRID", "RELIANCE", "SBILIFE", "SBIN",
    "SHRIRAMFIN", "SUNPHARMA", "TATACONSUM", "TATASTEEL", "TCS",
    "TECHM", "TITAN", "TRENT", "ULTRACEMCO", "WIPRO",
]


def load_token() -> str:
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        return ""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("UPSTOX_ACCESS_TOKEN="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def load_instrument_map() -> dict[str, str]:
    with gzip.open(NSE_GZ, "rt", encoding="utf-8") as fh:
        data = json.load(fh)
    eq = {
        r.get("trading_symbol"): r.get("instrument_key")
        for r in data
        if r.get("segment") == "NSE_EQ" and r.get("instrument_type") == "EQ"
    }
    out = {"NIFTY 50": "NSE_INDEX|Nifty 50"}
    for s in NIFTY50_SYMBOLS:
        if s in eq:
            out[s] = eq[s]
    return out


def fetch_candles(sess: requests.Session, ikey: str, unit: str, interval: int, f_str: str, t_str: str) -> list[list]:
    clean_key = quote(ikey, safe="")
    url = f"https://api.upstox.com/v3/historical-candle/{clean_key}/{unit}/{interval}/{t_str}/{f_str}"
    for attempt in range(3):
        try:
            r = sess.get(url, timeout=20.0)
            if r.status_code == 200:
                return r.json().get("data", {}).get("candles", []) or []
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            return []
        except requests.RequestException:
            time.sleep(1.5 * (attempt + 1))
    return []


def backfill_20y_daily(sess: requests.Session, imap: dict[str, str]) -> pd.DataFrame:
    # Upstox V3 days/1 accepts up to 10-year ranges per call -> use 5-6 year chunks for 2006-2026
    windows = [
        ("2006-01-01", "2010-12-31"),
        ("2011-01-01", "2015-12-31"),
        ("2016-01-01", "2020-12-31"),
        ("2021-01-01", "2026-12-17"),
    ]
    rows: list[dict] = []
    for sym, ikey in imap.items():
        cnt = 0
        for f_str, t_str in windows:
            for c in fetch_candles(sess, ikey, "days", 1, f_str, t_str):
                if len(c) >= 6:
                    rows.append(
                        {
                            "timestamp": c[0],
                            "symbol": sym,
                            "open": float(c[1]),
                            "high": float(c[2]),
                            "low": float(c[3]),
                            "close": float(c[4]),
                            "volume": float(c[5]),
                        }
                    )
                    cnt += 1
            time.sleep(0.05)
        logger.info("Daily 20Y %-12s -> %d bars", sym, cnt)
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.drop_duplicates(subset=["symbol", "timestamp"]).sort_values(["symbol", "timestamp"]).reset_index(drop=True)
    DAILY_OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(DAILY_OUT, index=False)
    logger.info("Saved 20Y Daily parquet: %s (%d rows, %s -> %s)", DAILY_OUT, len(df), df["timestamp"].min(), df["timestamp"].max())
    return df


def main() -> int:
    tok = load_token()
    if not tok:
        logger.error("UPSTOX_ACCESS_TOKEN missing")
        return 1
    imap = load_instrument_map()
    logger.info("Loaded %d instruments from NSE.json.gz", len(imap))
    sess = requests.Session()
    sess.headers.update({"Accept": "application/json", "Authorization": f"Bearer {tok}", "Api-Version": "3.0"})
    backfill_20y_daily(sess, imap)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
