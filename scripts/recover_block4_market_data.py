#!/usr/bin/env python3
"""
scripts/recover_block4_market_data.py

Phase: Block 4 Authentic Market Data Recovery
Authoritative retrieval and validation of 5-minute historical candles from Upstox API v3
for prospective evaluation Block 4 (2026-11-12 to 2026-11-18).

Target Instruments:
- Benchmark: NIFTY 50 (NSE_INDEX|Nifty 50)
- 10 Certified Universe Equities:
  AXISBANK (NSE_EQ|INE238A01034), BHARTIARTL (NSE_EQ|INE397D01024),
  HDFCBANK (NSE_EQ|INE040A01034), ICICIBANK (NSE_EQ|INE090A01021),
  INFY (NSE_EQ|INE009A01021), ITC (NSE_EQ|INE154A01025),
  LT (NSE_EQ|INE018A01030), RELIANCE (NSE_EQ|INE002A01018),
  SBIN (NSE_EQ|INE062A01020), TCS (NSE_EQ|INE467B01029)

Sessions Covered (5 regular NSE sessions):
- 2026-11-12 (Thursday)
- 2026-11-13 (Friday)
- 2026-11-16 (Monday)
- 2026-11-17 (Tuesday)
- 2026-11-18 (Wednesday)

Expected Bar Count per Instrument: exactly 75 bars/session * 5 sessions = 375 bars.
Total Universe Expected Bars: 11 * 375 = 4,125 bars.

Raw chunk output:
paper/sessions/H16_DATA/raw_chunks/{clean_sym}_chunk_18_2026-11-12_2026-11-18.json
"""

import gzip
import hashlib
import json
import logging
from pathlib import Path
import sys
import time
from urllib.parse import quote
import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
RAW_CHUNKS_DIR.mkdir(parents=True, exist_ok=True)

TARGET_EQUITIES = [
    "AXISBANK",
    "BHARTIARTL",
    "HDFCBANK",
    "ICICIBANK",
    "INFY",
    "ITC",
    "LT",
    "RELIANCE",
    "SBIN",
    "TCS",
]
ALL_TARGETS = ["NIFTY 50"] + TARGET_EQUITIES

INSTRUMENT_KEYS = {
    "NIFTY 50": "NSE_INDEX|Nifty 50",
    "AXISBANK": "NSE_EQ|INE238A01034",
    "BHARTIARTL": "NSE_EQ|INE397D01024",
    "HDFCBANK": "NSE_EQ|INE040A01034",
    "ICICIBANK": "NSE_EQ|INE090A01021",
    "INFY": "NSE_EQ|INE009A01021",
    "ITC": "NSE_EQ|INE154A01025",
    "LT": "NSE_EQ|INE018A01030",
    "RELIANCE": "NSE_EQ|INE002A01018",
    "SBIN": "NSE_EQ|INE062A01020",
    "TCS": "NSE_EQ|INE467B01029",
}

EXPECTED_DATES = [
    "2026-11-12",
    "2026-11-13",
    "2026-11-16",
    "2026-11-17",
    "2026-11-18",
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("Block4Recovery")


def load_token() -> str:
    env_file = REPO_ROOT / ".env"
    token = ""
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line.startswith("UPSTOX_ACCESS_TOKEN="):
                token = line.split("=", 1)[1].strip().strip("'\"")
                break
    return token


def fetch_with_retry(url: str, headers: dict, max_retries: int = 3, timeout: int = 15) -> dict:
    delays = [2, 4, 8]
    for attempt in range(max_retries + 1):
        try:
            logger.info(f"HTTP GET {url} (Attempt {attempt + 1}/{max_retries + 1})")
            resp = requests.get(url, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("status") == "success":
                    return data
                raise RuntimeError(f"API payload error: {data}")
            elif resp.status_code in (429, 500, 502, 503, 504):
                logger.warning(f"Transient HTTP {resp.status_code}: {resp.text[:200]}")
            else:
                raise RuntimeError(f"Non-retryable HTTP {resp.status_code}: {resp.text}")
        except (requests.exceptions.RequestException, RuntimeError) as e:
            if attempt == max_retries:
                logger.error(f"Failed all {max_retries + 1} attempts for {url}: {e}")
                raise
            delay = delays[attempt] if attempt < len(delays) else 8
            logger.warning(f"Error encountered: {e}. Retrying in {delay}s...")
            time.sleep(delay)
    raise RuntimeError(f"Failed to fetch {url} after retries")


def recover_instrument_data(symbol: str, instrument_key: str, token: str) -> list:
    encoded_instrument = quote(instrument_key, safe="")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    # 1. Fetch historical candles for Nov 12 - Nov 17
    hist_url = (
        f"https://api.upstox.com/v3/historical-candle/{encoded_instrument}/minutes/5/2026-11-17/2026-11-12"
    )
    hist_data = fetch_with_retry(hist_url, headers)
    hist_candles = hist_data.get("data", {}).get("candles", [])
    logger.info(f"[{symbol}] Retrieved {len(hist_candles)} historical candles (2026-11-12 to 2026-11-17)")

    # 2. Fetch intraday candles for Nov 18
    intraday_url = f"https://api.upstox.com/v3/historical-candle/intraday/{encoded_instrument}/minutes/5"
    intraday_data = fetch_with_retry(intraday_url, headers)
    intraday_candles = intraday_data.get("data", {}).get("candles", [])
    logger.info(f"[{symbol}] Retrieved {len(intraday_candles)} intraday candles (2026-11-18)")

    # 3. Merge and deduplicate by timestamp
    candle_dict = {}
    for c in hist_candles + intraday_candles:
        ts = c[0]
        if ts not in candle_dict:
            candle_dict[ts] = c

    # Sort descending by timestamp (matching provider schema)
    merged_candles = sorted(candle_dict.values(), key=lambda x: x[0], reverse=True)
    return merged_candles


def validate_candles(symbol: str, candles: list) -> dict:
    if len(candles) != 375:
        raise ValueError(f"[{symbol}] Expected 375 candles, found {len(candles)}")

    by_date = {}
    timestamps = set()

    for c in candles:
        ts_str, o, h, l, cl, v = c[0], c[1], c[2], c[3], c[4], c[5]
        d_str = ts_str[:10]

        if ts_str in timestamps:
            raise ValueError(f"[{symbol}] Duplicate timestamp: {ts_str}")
        timestamps.add(ts_str)

        # OHLC geometry validation
        if not (h >= l and h >= o and h >= cl and l <= o and l <= cl):
            raise ValueError(
                f"[{symbol}] OHLC geometry invalid at {ts_str}: O={o}, H={h}, L={l}, C={cl}"
            )
        if v < 0:
            raise ValueError(f"[{symbol}] Negative volume at {ts_str}: V={v}")

        by_date.setdefault(d_str, []).append(c)

    for exp_date in EXPECTED_DATES:
        day_bars = by_date.get(exp_date, [])
        if len(day_bars) != 75:
            raise ValueError(
                f"[{symbol}] Date {exp_date} has {len(day_bars)} bars, expected exactly 75"
            )

    # Check chronological ordering (descending)
    for i in range(len(candles) - 1):
        if candles[i][0] <= candles[i + 1][0]:
            raise ValueError(
                f"[{symbol}] Candles not in strict descending order: {candles[i][0]} <= {candles[i+1][0]}"
            )

    # Build per-day summary
    day_summaries = {}
    for d_str in sorted(by_date.keys()):
        # sorted ascending for summary metrics
        bars_asc = sorted(by_date[d_str], key=lambda x: x[0])
        day_summaries[d_str] = {
            "candle_count": len(bars_asc),
            "open": bars_asc[0][1],
            "high": max(b[2] for b in bars_asc),
            "low": min(b[3] for b in bars_asc),
            "close": bars_asc[-1][4],
            "volume": sum(b[5] for b in bars_asc),
            "first_timestamp": bars_asc[0][0],
            "last_timestamp": bars_asc[-1][0],
        }

    return day_summaries


def main():
    logger.info("=" * 80)
    logger.info("BLOCK 4 AUTHENTIC MARKET DATA RECOVERY: CHUNK 18 (2026-11-12 to 2026-11-18)")
    logger.info("=" * 80)

    token = load_token()
    manifest_records = []
    hash_register = []

    for sym in ALL_TARGETS:
        inst_key = INSTRUMENT_KEYS[sym]
        clean_sym = sym.replace(" ", "_")
        chunk_file = RAW_CHUNKS_DIR / f"{clean_sym}_chunk_18_2026-11-12_2026-11-18.json"

        logger.info(f"Processing {sym} ({inst_key})...")
        candles = recover_instrument_data(sym, inst_key, token)
        day_summary = validate_candles(sym, candles)

        payload = {
            "status": "success",
            "data": {
                "candles": candles
            }
        }

        chunk_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        file_bytes = chunk_file.read_bytes()
        sha256_hash = hashlib.sha256(file_bytes).hexdigest()

        logger.info(f"[{sym}] Successfully wrote {chunk_file.name} ({len(candles)} candles). SHA-256: {sha256_hash}")

        # Record in manifest
        first_bar = candles[-1]  # earliest
        last_bar = candles[0]   # latest
        manifest_records.append({
            "symbol": sym,
            "instrument_key": inst_key,
            "chunk_id": "chunk_18",
            "file_name": chunk_file.name,
            "relative_path": f"paper/sessions/H16_DATA/raw_chunks/{chunk_file.name}",
            "file_size_bytes": len(file_bytes),
            "sha256": sha256_hash,
            "total_candles": len(candles),
            "start_timestamp": first_bar[0],
            "end_timestamp": last_bar[0],
            "entry_reference_price": first_bar[1],  # 09:15 open of 2026-11-12
            "exit_reference_price": last_bar[4],   # 15:25 close of 2026-11-18
            "validation_verdict": "PASSED_STRICT_AUDIT",
        })

        hash_register.append({
            "artifact_type": "RAW_MARKET_DATA_CHUNK",
            "file_name": chunk_file.name,
            "relative_path": f"paper/sessions/H16_DATA/raw_chunks/{chunk_file.name}",
            "sha256": sha256_hash,
            "byte_size": len(file_bytes),
            "record_count": len(candles),
            "integrity_status": "AUTHENTIC_UPSTOX_V3",
        })

        time.sleep(0.2)  # Respect rate limit

    summary_file = REPO_ROOT / "docs/BLOCK_04_DATA_RECOVERY_SUMMARY.json"
    summary_file.write_text(
        json.dumps({"manifest": manifest_records, "hashes": hash_register}, indent=2),
        encoding="utf-8"
    )
    logger.info(f"Wrote recovery summary to {summary_file}")
    logger.info("ALL 11 INSTRUMENTS (4,125 CANDLES) SUCCESSFULLY RECOVERED AND VALIDATED.")


if __name__ == "__main__":
    main()
