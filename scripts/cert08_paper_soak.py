#!/usr/bin/env python3
"""CERT-08 paper-soak evidence harness (SB-PAPER-01.5).

The harness validates already-produced virtual-session artifacts. It never
creates trades, contacts a broker, or fabricates duration/evidence.

One or more session directories can be supplied. For multiple trading days,
aggregate duration is the sum of each validated session's observed session
window; overnight time is never counted.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper.campaign_aggregator import (
    CampaignEvidence,
    CampaignStatus,
    MultiSessionCampaignAggregator,
    aggregate_paper_soak_campaign,
)


def build_cert08_evidence(
    session_dir: Path | Iterable[Path],
    *,
    required_hours: float,
    max_gap_minutes: float | None = None,
    allow_partial: bool = False,
) -> dict[str, object]:
    """Build aggregate CERT-08 evidence from one or more real paper sessions."""
    evidence = aggregate_paper_soak_campaign(
        session_dir,
        required_hours=required_hours,
        max_gap_minutes=max_gap_minutes,
        allow_partial=allow_partial,
    )
    return evidence.to_dict()


def main() -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session_dirs", nargs="+", type=Path, help="One or more session directories, campaign folders, or journals")
    parser.add_argument("--required-hours", type=float, required=True, help="Total minimum aggregated market hours required")
    parser.add_argument("--max-gap-minutes", type=float, default=None, help="Maximum allowed gap between ticks/marks in minutes")
    parser.add_argument("--output", type=Path, required=True, help="Path to write JSON evidence output")
    parser.add_argument("--report-md", type=Path, default=None, help="Optional path to write Markdown certification report")
    parser.add_argument("--allow-partial", action="store_true", help="Allow unfinalized paper sessions")
    parser.add_argument("--strict-exit-code", action="store_true", help="Return 2 for PARTIAL, 1 for FAIL, 0 for PASS")
    args = parser.parse_args()

    aggregator = MultiSessionCampaignAggregator(
        required_hours=args.required_hours,
        max_gap_minutes=args.max_gap_minutes,
        allow_partial=args.allow_partial,
    )
    evidence_obj = aggregator.aggregate(args.session_dirs)
    evidence = evidence_obj.to_dict()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(evidence, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(evidence_obj.to_markdown(), encoding="utf-8")

    print(json.dumps(evidence, indent=2, sort_keys=True))

    if args.strict_exit_code:
        if evidence["status"] == "PASS":
            return 0
        elif evidence["status"] == "PARTIAL":
            return 2
        else:
            return 1

    return 0 if evidence["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
