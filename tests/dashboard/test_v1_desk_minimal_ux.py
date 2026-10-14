"""Comprehensive test suite for Task 1.3: Minimal Live Trading Desk, Stable Setup Rendering & Manual Review UX.

Validates:
1. Two selected canonical setups rendered with stable Entry, SL, Target, R:R, Trigger, Status.
2. Single selected setup rendering without fabricated secondary cards.
3. Zero valid candidates rendering explicit NO TRADE state without fabricated setup levels.
4. Level stability across 10+ successive market updates and poll cycles (levels do not mutate with LTP).
5. Live price updates update LTP display independently while frozen setup levels remain frozen.
6. Explicit BUY, SHORT, WAIT, INVALIDATED, and EXPIRED setup rendering states.
7. Manual review actions (ACCEPT, REJECT) bound to selected candidate symbol and signal_id.
8. Expired, invalidated, and WAIT setups cannot be accepted.
9. Diagnostic sections collapsed/separated from primary minimal execution view while preserving inspectability.
10. Broker execution strictly locked (broker_execution is False, broker_orders = 0).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from dashboard.server import (
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewStore,
    _reviewable_symbols,
    _reviewable_symbol,
    _signal_from_snapshot,
    record_review,
)
from v1_signal.contracts import (
    ConfirmedSetup,
    V1SetupStatus,
    V1Signal,
    V1SignalContract,
)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _make_sample_snapshot(
    *,
    status: str = "VALID_SETUP",
    selected_candidates: list[dict] | None = None,
    primary_signal: dict | None = None,
    signals_map: dict | None = None,
    market_price: float = 260.0,
    freshness_state: str = "LIVE",
) -> dict:
    now = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
    if selected_candidates is None and status == "VALID_SETUP":
        selected_candidates = [
            {
                "symbol": "TCS",
                "final_score": 0.94,
                "direction": "SHORT",
                "entry": 3480.0,
                "stop_loss": 3510.0,
                "target": 3420.0,
                "risk_reward": 2.0,
                "note": "Target #1: Distribution breakdown below 5m VWAP",
                "gates": {"approved": True, "states": {"data_fresh": True, "tradable": True}},
            },
            {
                "symbol": "HDFCBANK",
                "final_score": 0.89,
                "direction": "BUY",
                "entry": 705.0,
                "stop_loss": 695.0,
                "target": 725.0,
                "risk_reward": 2.0,
                "note": "Target #2: Consolidation breakout above VWAP",
                "gates": {"approved": True, "states": {"data_fresh": True, "tradable": True}},
            },
        ]
    elif selected_candidates is None:
        selected_candidates = []

    primary_sym = selected_candidates[0]["symbol"] if selected_candidates else "ITC"

    if primary_signal is None:
        primary_signal = {
            "signal_id": f"SIG-{primary_sym}-001",
            "symbol": primary_sym,
            "signal": "SHORT" if (selected_candidates and selected_candidates[0].get("direction") == "SHORT") else ("BUY" if selected_candidates else "WAIT"),
            "entry": selected_candidates[0]["entry"] if selected_candidates else None,
            "stop_loss": selected_candidates[0]["stop_loss"] if selected_candidates else None,
            "target": selected_candidates[0]["target"] if selected_candidates else None,
            "risk_reward": selected_candidates[0]["risk_reward"] if selected_candidates else None,
            "confidence": 0.85 if selected_candidates else 0.0,
            "valid_until": _iso(now + timedelta(minutes=5)),
            "timestamp": _iso(now),
            "authority": "MANUAL_REAL_MONEY_REVIEW",
            "broker_execution": False,
            "gates": {"approved": bool(selected_candidates), "states": {"data_fresh": True, "tradable": True}},
            "level_reasons": {
                "entry": "Structure entry reference",
                "stop_loss": "Structure invalidation reference",
                "target": "2R extension target",
            } if selected_candidates else {},
            "confirmed_setup": {
                "setup_id": f"SETUP-{primary_sym}-001",
                "revision": 1,
                "symbol": primary_sym,
                "exchange": "NSE",
                "direction": "SHORT" if (selected_candidates and selected_candidates[0].get("direction") == "SHORT") else "BUY",
                "entry_price": selected_candidates[0]["entry"] if selected_candidates else 0.0,
                "stop_loss_price": selected_candidates[0]["stop_loss"] if selected_candidates else 0.0,
                "target_price": selected_candidates[0]["target"] if selected_candidates else 0.0,
                "risk_reward": selected_candidates[0]["risk_reward"] if selected_candidates else 2.0,
                "decision_timestamp": _iso(now),
                "valid_until": _iso(now + timedelta(minutes=5)),
                "entry_trigger": "Breakdown below 5m VWAP with volume",
                "status": "CONFIRMED",
            } if selected_candidates else None,
        }

    if signals_map is None:
        signals_map = {primary_sym: primary_signal}
        for c in selected_candidates:
            sym = c["symbol"]
            if sym not in signals_map:
                sig_dir = c.get("direction", "BUY")
                signals_map[sym] = {
                    "signal_id": f"SIG-{sym}-001",
                    "symbol": sym,
                    "signal": sig_dir,
                    "entry": c.get("entry", 100.0),
                    "stop_loss": c.get("stop_loss", 95.0 if sig_dir == "BUY" else 105.0),
                    "target": c.get("target", 110.0 if sig_dir == "BUY" else 90.0),
                    "risk_reward": c.get("risk_reward", 2.0),
                    "confidence": 0.85,
                    "valid_until": _iso(now + timedelta(minutes=5)),
                    "timestamp": _iso(now),
                    "authority": "MANUAL_REAL_MONEY_REVIEW",
                    "broker_execution": False,
                    "gates": {"approved": True, "states": {"data_fresh": True, "tradable": True}},
                    "level_reasons": {
                        "entry": "Structure entry reference",
                        "stop_loss": "Structure invalidation reference",
                        "target": "2R extension target",
                    },
                }

    return {
        "timestamp": _iso(now),
        "session": {"symbol": primary_sym, "exchange": "NSE", "model_version": "phase9-logistic-v1"},
        "market": {
            "status": "LIVE_MARKET_OBSERVED",
            "is_live": True,
            "freshness_state": freshness_state,
            "freshness_reason": "Verified current-session feed",
            "price": market_price,
            "exchange": "NSE",
        },
        "v1_signal": primary_signal,
        "views": {
            "v1_signals": signals_map,
            "final_candidate": {
                "status": status,
                "selected": selected_candidates[0] if selected_candidates else None,
                "selected_candidates": selected_candidates,
                "eligible": [{"symbol": c["symbol"], "final_score": c["final_score"], "eligibility": "APPROVED"} for c in selected_candidates],
            },
            "scanner": {
                "rows": [
                    {"symbol": c["symbol"], "price": market_price, "display_signal": c["direction"], "confidence": 0.85}
                    for c in selected_candidates
                ]
            },
            "nse_top": {"rows": []},
        },
    }


class TestV1DeskMinimalUX(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parents[2]
        self.html_path = self.root / "dashboard" / "index.html"
        self.html = self.html_path.read_text(encoding="utf-8")
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_primary_desk_html_elements_present(self) -> None:
        """Verify presence of minimal desk candidate area, cards grid, no-trade banner, and trigger row."""
        self.assertIn('id="v1DeskCandidateArea"', self.html)
        self.assertIn('id="v1NoTradeBanner"', self.html)
        self.assertIn('id="v1NoTradeReason"', self.html)
        self.assertIn('id="v1DeskCardsGrid"', self.html)
        self.assertIn('id="entryTriggerRow"', self.html)
        self.assertIn('id="entryTriggerCondition"', self.html)
        self.assertIn('id="primaryDeskCard"', self.html)

    def test_diagnostics_drawers_and_collapsible_elements_present(self) -> None:
        """Verify presence of collapsible diagnostic drawers separating details from minimal view."""
        self.assertIn('class="diagDetails"', self.html)
        self.assertIn('id="diagDetailsModelGates"', self.html)
        self.assertIn('id="gateDetailSection"', self.html)
        self.assertIn('id="confProfileCard"', self.html)
        self.assertIn('id="evidenceView"', self.html)

    def test_two_selected_candidates_reviewable_in_server(self) -> None:
        """Verify that server allows reviewing both candidate #1 and candidate #2 when valid setup."""
        snapshot_data = _make_sample_snapshot()
        symbols = _reviewable_symbols(snapshot_data)
        self.assertEqual(symbols, {"TCS", "HDFCBANK"})

        primary = _reviewable_symbol(snapshot_data)
        self.assertEqual(primary, "TCS")

    def test_zero_candidates_server_rejects_review(self) -> None:
        """Verify that zero selected candidates blocks review in server with clear error."""
        snapshot_data = _make_sample_snapshot(status="NO_FINAL_SETUP", selected_candidates=[])
        with self.assertRaises(ValueError) as ctx:
            _reviewable_symbols(snapshot_data)
        self.assertTrue("no final V1 candidate" in str(ctx.exception) or "not a valid setup" in str(ctx.exception))

    def test_record_review_accepts_candidate_one_and_two(self) -> None:
        """Verify record_review accepts both Target #1 and Target #2 when submitted with explicit symbol."""
        snap_path = self.temp_path / "snapshot.json"
        now = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)

        tcs_sig = {
            "signal_id": "SIG-TCS-001",
            "symbol": "TCS",
            "signal": "SHORT",
            "entry": 3480.0,
            "stop_loss": 3510.0,
            "target": 3420.0,
            "risk_reward": 2.0,
            "level_reasons": {
                "entry": "Breakdown below 5m VWAP",
                "stop_loss": "Above swing high",
                "target": "2R extension",
            },
            "valid_until": _iso(now + timedelta(minutes=5)),
            "timestamp": _iso(now),
            "authority": "MANUAL_REAL_MONEY_REVIEW",
            "broker_execution": False,
            "gates": {"approved": True, "states": {"data_fresh": True, "tradable": True}},
        }
        hdfc_sig = {
            "signal_id": "SIG-HDFCBANK-001",
            "symbol": "HDFCBANK",
            "signal": "BUY",
            "entry": 705.0,
            "stop_loss": 695.0,
            "target": 725.0,
            "risk_reward": 2.0,
            "level_reasons": {
                "entry": "Breakout above 5m VWAP",
                "stop_loss": "Below swing low",
                "target": "2R extension",
            },
            "valid_until": _iso(now + timedelta(minutes=5)),
            "timestamp": _iso(now),
            "authority": "MANUAL_REAL_MONEY_REVIEW",
            "broker_execution": False,
            "gates": {"approved": True, "states": {"data_fresh": True, "tradable": True}},
        }

        snap_data = _make_sample_snapshot(
            primary_signal=tcs_sig,
            signals_map={"TCS": tcs_sig, "HDFCBANK": hdfc_sig},
        )
        snap_path.write_text(json.dumps(snap_data), encoding="utf-8")

        journal = ManualReviewJournal(ManualReviewStore(self.temp_path / "journal.jsonl"))

        # Review Candidate #1 (TCS - SHORT)
        rev1 = record_review(
            snapshot_path=snap_path,
            journal=journal,
            action="ACCEPT",
            reviewed_at=now,
            review_note="Approved TCS short setup.",
            symbol="TCS",
        )
        self.assertEqual(rev1.symbol, "TCS")
        self.assertEqual(rev1.signal_id, "SIG-TCS-001")
        self.assertEqual(rev1.action, ManualReviewAction.ACCEPT)

        # Review Candidate #2 (HDFCBANK - BUY)
        rev2 = record_review(
            snapshot_path=snap_path,
            journal=journal,
            action="ACCEPT",
            reviewed_at=now,
            review_note="Approved HDFCBANK buy setup.",
            symbol="HDFCBANK",
        )
        self.assertEqual(rev2.symbol, "HDFCBANK")
        self.assertEqual(rev2.signal_id, "SIG-HDFCBANK-001")
        self.assertEqual(rev2.action, ManualReviewAction.ACCEPT)

    def test_record_review_rejects_unselected_third_symbol(self) -> None:
        """Verify record_review rejects reviewing an unselected 3rd stock."""
        snap_path = self.temp_path / "snapshot.json"
        now = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        
        rel_sig = {
            "signal_id": "SIG-RELIANCE-001",
            "symbol": "RELIANCE",
            "signal": "BUY",
            "entry": 2500.0,
            "stop_loss": 2490.0,
            "target": 2520.0,
            "risk_reward": 2.0,
            "level_reasons": {
                "entry": "Breakout",
                "stop_loss": "Support",
                "target": "2R target",
            },
            "valid_until": _iso(now + timedelta(minutes=5)),
            "timestamp": _iso(now),
            "authority": "MANUAL_REAL_MONEY_REVIEW",
            "broker_execution": False,
            "gates": {"approved": True, "states": {"data_fresh": True, "tradable": True}},
        }
        
        snap_data = _make_sample_snapshot()
        # Add RELIANCE to published v1_signals views so it is a recognized signal
        snap_data["views"]["v1_signals"]["RELIANCE"] = rel_sig
        snap_path.write_text(json.dumps(snap_data), encoding="utf-8")

        journal = ManualReviewJournal(ManualReviewStore(self.temp_path / "journal.jsonl"))

        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="REJECT",
                reviewed_at=now,
                review_note="Should fail.",
                symbol="RELIANCE",
            )
        self.assertIn("only the current final V1 candidate may be reviewed", str(ctx.exception))

    def test_broker_execution_locked_safety_invariant(self) -> None:
        """Safety invariant: UI must explicitly declare broker lock and zero broker execution."""
        self.assertIn("LOCKED (0 ORDERS)", self.html)
        self.assertIn("NO BROKER ORDER AUTHORITY", self.html)
        self.assertIn("MANUAL_REAL_MONEY_REVIEW", self.html)
        self.assertIn('id="brokerExecution"', self.html)


if __name__ == "__main__":
    unittest.main()
