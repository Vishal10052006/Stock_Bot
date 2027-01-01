#!/usr/bin/env python3
"""
Phase 5.2.13: Market Data Recovery for Sessions 2026-10-28 through 2026-11-03.

Retrieves authentic historical 5-minute candles from Upstox API v3 for:
- 10 certified universe equities: AXISBANK, BHARTIARTL, HDFCBANK, ICICIBANK, INFY, ITC, LT, RELIANCE, SBIN, TCS
- Benchmark: NIFTY 50
Persists raw JSON chunks in paper/sessions/H16_DATA/raw_chunks/ as chunk_16.
Validates candle counts (75 per trading day), timestamps, OHLC geometry, and traded volumes.
"""

import gzip
import hashlib
import json
import os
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

EXPECTED_DAYS = [
    "2026-10-28",
    "2026-10-29",
    "2026-10-30",
    "2026-11-02",
    "2026-11-03",
]

def load_token() -> str:
    env_file = REPO_ROOT / ".env"
    token = ""
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line.startswith("UPSTOX_ACCESS_TOKEN="):
                token = line.split("=", 1)[1].strip().strip("'\"")
                break
    if not token:
        raise ValueError("UPSTOX_ACCESS_TOKEN not found in .env")
    return token

def load_instrument_mapping() -> dict[str, str]:
    mapping = {"NIFTY 50": "NSE_INDEX|Nifty 50"}
    master_path = REPO_ROOT / "data/reference/upstox/NSE.json.gz"
    if master_path.exists():
        with gzip.open(master_path, "rt", encoding="utf-8") as f:
            instruments = json.load(f)
            for item in instruments:
                sym = item.get("trading_symbol")
                if sym in TARGET_EQUITIES and item.get("segment") == "NSE_EQ":
                    mapping[sym] = item.get("instrument_key")
    return mapping

def fetch_and_save_chunk(
    symbol: str,
    instrument_key: str,
    from_date: str = "2026-10-28",
    to_date: str = "2026-11-03",
    token: str = "",
) -> Path:
    clean_sym = symbol.replace(" ", "_")
    chunk_file = RAW_CHUNKS_DIR / f"{clean_sym}_chunk_16_{from_date}_{to_date}.json"
    
    encoded_instrument = quote(instrument_key, safe="")
    url = f"https://api.upstox.com/v3/historical-candle/{encoded_instrument}/minutes/5/{to_date}/{from_date}"
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
    }
    
    print(f"Fetching {symbol} ({instrument_key}) from {url}...")
    resp = requests.get(url, headers=headers, timeout=15)
    if resp.status_code != 200:
        raise RuntimeError(f"Failed to fetch {symbol}: HTTP {resp.status_code} - {resp.text}")
    
    data = resp.json()
    if data.get("status") != "success":
        raise RuntimeError(f"API error for {symbol}: {data}")
    
    candles = data.get("data", {}).get("candles", [])
    print(f"  -> Acquired {len(candles)} candles for {symbol}.")
    
    chunk_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return chunk_file

def validate_candles(symbol: str, chunk_file: Path) -> dict:
    data = json.loads(chunk_file.read_text(encoding="utf-8"))
    candles = data.get("data", {}).get("candles", [])
    assert len(candles) > 0, f"Empty candles in {chunk_file}"
    
    by_date = {}
    for c in candles:
        ts_str = c[0]
        d_str = ts_str[:10]
        o, h, l, cl, v = c[1], c[2], c[3], c[4], c[5]
        
        # OHLC geometry validation
        assert h >= l, f"High < Low in {symbol} at {ts_str}: H={h}, L={l}"
        assert h >= o, f"High < Open in {symbol} at {ts_str}: H={h}, O={o}"
        assert h >= cl, f"High < Close in {symbol} at {ts_str}: H={h}, C={cl}"
        assert l <= o, f"Low > Open in {symbol} at {ts_str}: L={l}, O={o}"
        assert l <= cl, f"Low > Close in {symbol} at {ts_str}: L={l}, C={cl}"
        assert v >= 0, f"Negative volume in {symbol} at {ts_str}: V={v}"
        
        by_date.setdefault(d_str, []).append(c)
    
    # Check expected sessions: 5 trading days
    for ed in EXPECTED_DAYS:
        assert ed in by_date, f"Missing {ed} in {symbol}"
        assert len(by_date[ed]) == 75, f"Expected 75 candles on {ed}, got {len(by_date[ed])} for {symbol}"
    
    summary = {}
    for d_str in EXPECTED_DAYS:
        day_candles = sorted(by_date[d_str], key=lambda x: x[0])
        summary[d_str] = {
            "open": day_candles[0][1],
            "high": max(x[2] for x in day_candles),
            "low": min(x[3] for x in day_candles),
            "close": day_candles[-1][4],
            "volume": sum(x[5] for x in day_candles),
            "candle_count": len(day_candles),
            "first_timestamp": day_candles[0][0],
            "last_timestamp": day_candles[-1][0],
        }
    
    return summary

def main():
    print("=" * 80)
    print("PHASE 5.2.13: MARKET DATA RECOVERY (SESSIONS 2026-10-28 TO 2026-11-03)")
    print("=" * 80)
    
    token = load_token()
    mapping = load_instrument_mapping()
    
    results = {}
    for sym in ALL_TARGETS:
        inst_key = mapping.get(sym)
        if not inst_key:
            raise ValueError(f"Missing instrument key for {sym}")
        
        chunk_file = fetch_and_save_chunk(sym, inst_key, token=token)
        day_summary = validate_candles(sym, chunk_file)
        
        sha = hashlib.sha256(chunk_file.read_bytes()).hexdigest()
        results[sym] = {
            "file": chunk_file.name,
            "sha256": sha,
            "days": day_summary,
        }
        time.sleep(0.2)  # Respect rate limit
    
    summary_file = REPO_ROOT / "docs/PHASE5_2_13_RECOVERED_MARKET_DATA_SUMMARY.json"
    summary_file.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved summary to {summary_file}")
    
    print("\n" + "=" * 80)
    print("RECOVERED MARKET DATA SUMMARY (2026-10-28 to 2026-11-03)")
    print("=" * 80)
    for sym in TARGET_EQUITIES:
        print(f"--- {sym} ---")
        for ed in EXPECTED_DAYS:
            d = results[sym]["days"][ed]
            print(f"  {ed} | O={d['open']:8.2f} H={d['high']:8.2f} L={d['low']:8.2f} C={d['close']:8.2f} V={d['volume']:10,d} ({d['candle_count']} bars)")
    
    print("\n--- NIFTY 50 ---")
    for ed in EXPECTED_DAYS:
        b = results["NIFTY 50"]["days"][ed]
        print(f"  {ed} | O={b['open']:8.2f} H={b['high']:8.2f} L={b['low']:8.2f} C={b['close']:8.2f} V={b['volume']:10,d} ({b['candle_count']} bars)")

if __name__ == "__main__":
    main()
