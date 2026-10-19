"""Comprehensive regression and acceptance test suite for CERT-08 Campaign Aggregator (SB-PAPER-01.5).

Verifies multi-session paper-soak campaign aggregation, dual validation engines,
cadence gap tracking, fail-closed safety gates, deterministic fingerprinting,
and CLI operation.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.cert08_paper_soak import build_cert08_evidence, main as cli_main
from trading.paper.campaign_aggregator import (
    CampaignEvidence,
    CampaignStatus,
    MultiSessionCampaignAggregator,
    aggregate_paper_soak_campaign,
)
from trading.paper.paper_journal import (
    JournalEventType,
    JournalEvent,
    PaperJournalWriter,
)


def _create_mock_unified_session(
    base_dir: Path,
    session_id: str,
    start_iso: str,
    end_iso: str,
    broker_orders: int = 0,
    corrupt_journal: bool = False,
) -> Path:
    """Helper to generate a structurally valid unified paper session directory."""
    vs_dir = base_dir / "virtual_sessions" / session_id
    j_dir = base_dir / "journals"
    vs_dir.mkdir(parents=True, exist_ok=True)
    j_dir.mkdir(parents=True, exist_ok=True)

    journal_path = j_dir / f"{session_id}.jsonl"

    if corrupt_journal:
        # Corrupt JSON line
        journal_path.write_text("NOT_VALID_JSON\n", encoding="utf-8")
    else:
        # Write valid journal events
        writer = PaperJournalWriter(journal_path, session_id=session_id)
        from datetime import datetime, timezone
        t0 = datetime.fromisoformat(start_iso).astimezone(timezone.utc)
        t1 = datetime.fromisoformat(end_iso).astimezone(timezone.utc)

        init_payload = {
            "initial_equity": 100_000.0,
            "fee_bps": 3.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15:00",
            "market_timezone": "Asia/Kolkata",
        }
        writer.append(JournalEventType.SESSION_INIT, init_payload, timestamp=t0)

        finalize_payload = {
            "final_equity": 100_000.0,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "gross_exposure": 0.0,
            "open_positions": 0,
            "completed_trades": 0,
        }
        writer.append(JournalEventType.SESSION_FINALIZE, finalize_payload, timestamp=t1)

    # Write account summary
    summary = {
        "session_id": session_id,
        "initial_equity": 100_000.0,
        "final_equity": 100_000.0,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "gross_exposure": 0.0,
        "open_positions": 0,
        "completed_trades": 0,
        "live_broker_orders": broker_orders,
    }
    canonical = json.dumps(summary, sort_keys=True, separators=(",", ":"))
    import hashlib
    summary["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    (vs_dir / "account_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    # Write account ledger
    rows = [
        {
            "timestamp": start_iso,
            "equity": 100_000.0,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "gross_exposure": 0.0,
            "open_positions": 0,
        },
        {
            "timestamp": end_iso,
            "equity": 100_000.0,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "gross_exposure": 0.0,
            "open_positions": 0,
        },
    ]
    (vs_dir / "account_ledger.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n",
        encoding="utf-8",
    )
    return vs_dir


class TestMultiSessionCampaignAggregator:
    """Comprehensive test suite for MultiSessionCampaignAggregator."""

    def test_single_unified_session_duration_pass(self, tmp_path: Path):
        session_dir = _create_mock_unified_session(
            tmp_path,
            session_id="UNIFIED-01",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
        )
        evidence = aggregate_paper_soak_campaign(session_dir, required_hours=6.0)

        assert evidence.status is CampaignStatus.PASS
        assert evidence.observed_duration_seconds == 21_600.0
        assert evidence.session_count == 1
        assert evidence.session_ids == ("UNIFIED-01",)
        assert evidence.validator_status == "PASS"
        assert evidence.cadence_status == "PASS"
        assert evidence.live_broker_orders == 0
        assert len(evidence.fingerprint) == 64

    def test_single_unified_session_duration_partial(self, tmp_path: Path):
        session_dir = _create_mock_unified_session(
            tmp_path,
            session_id="UNIFIED-02",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T12:15:00+05:30",  # Only 3 hours
        )
        evidence = aggregate_paper_soak_campaign(session_dir, required_hours=6.0)

        assert evidence.status is CampaignStatus.PARTIAL
        assert evidence.observed_duration_seconds == 10_800.0
        assert evidence.validator_status == "PASS"

    def test_multi_session_aggregation_omits_overnight_gaps(self, tmp_path: Path):
        # Day 1: 6 hours
        s1 = _create_mock_unified_session(
            tmp_path / "day1",
            session_id="DAY-1",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
        )
        # Day 2: 6 hours
        s2 = _create_mock_unified_session(
            tmp_path / "day2",
            session_id="DAY-2",
            start_iso="2026-10-16T09:15:00+05:30",
            end_iso="2026-10-16T15:15:00+05:30",
        )

        evidence = aggregate_paper_soak_campaign([s1, s2], required_hours=12.0)

        # 6h + 6h = 12h (43,200s). Overnight 18h gap MUST NOT be counted!
        assert evidence.status is CampaignStatus.PASS
        assert evidence.session_count == 2
        assert evidence.observed_duration_seconds == 43_200.0
        assert set(evidence.session_ids) == {"DAY-1", "DAY-2"}

    def test_campaign_directory_auto_discovery(self, tmp_path: Path):
        campaign_dir = tmp_path / "campaign_root"
        _create_mock_unified_session(
            campaign_dir,
            session_id="SESSION-A",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
        )
        _create_mock_unified_session(
            campaign_dir,
            session_id="SESSION-B",
            start_iso="2026-10-16T09:15:00+05:30",
            end_iso="2026-10-16T15:15:00+05:30",
        )

        # Pass campaign root directly
        evidence = aggregate_paper_soak_campaign(campaign_dir, required_hours=12.0)

        assert evidence.status is CampaignStatus.PASS
        assert evidence.session_count == 2
        assert "SESSION-A" in evidence.session_ids
        assert "SESSION-B" in evidence.session_ids

    def test_cadence_gap_violation_marks_partial(self, tmp_path: Path):
        # 6 hours between 2 ledger points -> 360 min gap > 15 min limit
        session_dir = _create_mock_unified_session(
            tmp_path,
            session_id="GAP-TEST",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
        )
        evidence = aggregate_paper_soak_campaign(
            session_dir,
            required_hours=6.0,
            max_gap_minutes=15.0,
        )

        assert evidence.status is CampaignStatus.PARTIAL
        assert evidence.cadence_status == "PARTIAL"
        assert evidence.sessions[0].gap_violation is True
        assert evidence.sessions[0].max_gap_seconds == 21_600.0

    def test_fail_closed_on_nonzero_broker_orders(self, tmp_path: Path):
        session_dir = _create_mock_unified_session(
            tmp_path,
            session_id="BAD-BROKER",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
            broker_orders=1,
        )
        with pytest.raises(ValueError, match="live broker orders"):
            aggregate_paper_soak_campaign(session_dir, required_hours=6.0)

    def test_fail_on_corrupt_journal(self, tmp_path: Path):
        session_dir = _create_mock_unified_session(
            tmp_path,
            session_id="CORRUPT-JOURNAL",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
            corrupt_journal=True,
        )
        evidence = aggregate_paper_soak_campaign(session_dir, required_hours=6.0)

        assert evidence.status is CampaignStatus.FAIL
        assert evidence.validator_status == "FAIL"
        assert evidence.sessions[0].validator_status == "FAIL"

    def test_duplicate_session_id_rejection(self, tmp_path: Path):
        s1 = _create_mock_unified_session(
            tmp_path / "copy1",
            session_id="SAME-ID",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
        )
        s2 = _create_mock_unified_session(
            tmp_path / "copy2",
            session_id="SAME-ID",
            start_iso="2026-10-16T09:15:00+05:30",
            end_iso="2026-10-16T15:15:00+05:30",
        )
        with pytest.raises(ValueError, match="duplicate session_id in CERT-08 campaign"):
            aggregate_paper_soak_campaign([s1, s2], required_hours=12.0)

    def test_invalid_parameters_handling(self, tmp_path: Path):
        s = _create_mock_unified_session(
            tmp_path,
            session_id="VAL-TEST",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
        )
        with pytest.raises(ValueError, match="required_hours must be positive"):
            aggregate_paper_soak_campaign(s, required_hours=-1.0)

        with pytest.raises(ValueError, match="max_gap_minutes must be positive"):
            aggregate_paper_soak_campaign(s, required_hours=6.0, max_gap_minutes=0.0)

        with pytest.raises(FileNotFoundError, match="session target does not exist"):
            aggregate_paper_soak_campaign(tmp_path / "does_not_exist", required_hours=6.0)

    def test_markdown_report_formatting(self, tmp_path: Path):
        s = _create_mock_unified_session(
            tmp_path,
            session_id="MD-TEST",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
        )
        evidence = aggregate_paper_soak_campaign(s, required_hours=6.0)
        md = evidence.to_markdown()

        assert "# STOCK_BOT — CERT-08 Multi-Session Paper Soak Certification Report" in md
        assert "## 1. Executive Certification Gate" in md
        assert "## 2. Aggregated Trading & Account Reconciliation" in md
        assert "## 3. Individual Session Breakdown" in md
        assert "## 4. Non-Negotiable Safety & Governance Attestation" in md
        assert "Zero Live Broker Orders" in md
        assert "`MD-TEST`" in md


class TestCert08CLI:
    """Tests for the updated scripts/cert08_paper_soak.py CLI interface."""

    def test_cli_success_exit_code_and_outputs(self, tmp_path: Path, monkeypatch):
        s = _create_mock_unified_session(
            tmp_path,
            session_id="CLI-PASS",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T15:15:00+05:30",
        )
        out_json = tmp_path / "out" / "cert08.json"
        out_md = tmp_path / "out" / "cert08.md"

        monkeypatch.setattr(
            "sys.argv",
            [
                "cert08_paper_soak.py",
                str(s),
                "--required-hours",
                "6.0",
                "--output",
                str(out_json),
                "--report-md",
                str(out_md),
            ],
        )

        exit_code = cli_main()
        assert exit_code == 0
        assert out_json.is_file()
        assert out_md.is_file()

        saved = json.loads(out_json.read_text(encoding="utf-8"))
        assert saved["status"] == "PASS"
        assert saved["session_ids"] == ["CLI-PASS"]

    def test_cli_strict_exit_code_partial(self, tmp_path: Path, monkeypatch):
        s = _create_mock_unified_session(
            tmp_path,
            session_id="CLI-PARTIAL",
            start_iso="2026-10-15T09:15:00+05:30",
            end_iso="2026-10-15T11:15:00+05:30",  # Only 2 hours
        )
        out_json = tmp_path / "out" / "cert08_part.json"

        monkeypatch.setattr(
            "sys.argv",
            [
                "cert08_paper_soak.py",
                str(s),
                "--required-hours",
                "6.0",
                "--output",
                str(out_json),
                "--strict-exit-code",
            ],
        )

        exit_code = cli_main()
        assert exit_code == 2  # Strict exit code for PARTIAL


class TestRealRuntimePaperSoakEvidence:
    """Verifies campaign aggregation on the actual historical paper soak runtime dataset."""

    def test_real_two_day_runtime_campaign(self):
        runtime_path = REPO_ROOT / ".stock_bot_runtime" / "paper_soak_20261015_20261016"
        if not runtime_path.exists():
            pytest.skip("Runtime soak data not present in environment")

        evidence = aggregate_paper_soak_campaign(
            runtime_path,
            required_hours=12.0,
            max_gap_minutes=10.0,
        )

        assert evidence.status is CampaignStatus.PASS
        assert evidence.session_count == 2
        assert "REPLAY-20261015-4C889197" in evidence.session_ids
        assert "REPLAY-20261016-15D09735" in evidence.session_ids
        assert evidence.observed_duration_seconds == 44_400.0  # Exactly 12.33 hours
        assert evidence.cadence_status == "PASS"
        assert evidence.live_broker_orders == 0
        assert evidence.validator_status == "PASS"
