"""CLI entrypoint for Phase 1 D2 offline raw frame decoder."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from market_data.decode.decoder import decode_raw_day


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Decode Phase 1 raw Upstox V3 Parquet frames")
    parser.add_argument("--date", required=True, help="Session date YYYY-MM-DD")
    parser.add_argument("--raw-root", default="data/raw", help="Input raw root directory")
    parser.add_argument("--output-root", default="data", help="Output data root directory")
    args = parser.parse_args(argv)

    result = decode_raw_day(
        args.date,
        raw_root=Path(args.raw_root),
        output_root=Path(args.output_root),
    )
    print(json.dumps(result.to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
