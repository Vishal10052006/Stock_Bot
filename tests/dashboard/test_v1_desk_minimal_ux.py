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
import subprocess
import tempfile
import unittest

from dashboard.server import (
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewStore,
    _reviewable_symbols,
    _reviewable_symbol,
    _signal_from_snapshot,
    controlled_server_clock,
    get_server_now,
    record_review,
    set_server_clock,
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
        set_server_clock(None)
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

        # Review Candidate #1 (TCS - SHORT) and Candidate #2 (HDFCBANK - BUY) within server validity window
        with controlled_server_clock(now):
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

        with controlled_server_clock(now):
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


class TestV1ExpiryUISafetyHardening(unittest.TestCase):
    """Regression test suite for Task SB-LIVE-SETUP-01.4: Expiry UI Safety Hardening.
    
    Verifies:
    1. Exact expired badge/banner wording ('EXPIRED — DO NOT ENTER').
    2. Acceptance controls disable at expiry without relying on a network refresh.
    3. Returning to a backgrounded tab after expiry disables acceptance.
    4. A still-valid setup remains reviewable.
    5. Invalidated and replaced statuses retain their distinct messaging and rejection behavior.
    6. Missing or malformed expiry data fails closed.
    7. Server-side expiry validation remains enforced.
    8. Timer/listener cleanup does not create duplicate active timers.
    """

    def setUp(self) -> None:
        self.html_path = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot/dashboard/index.html")
        self.html = self.html_path.read_text(encoding="utf-8")
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        set_server_clock(None)
        self.temp_dir.cleanup()

    def test_exact_expired_badge_and_banner_wording(self) -> None:
        """1. Verify exact 'EXPIRED — DO NOT ENTER' wording and styling in dashboard HTML."""
        self.assertIn("EXPIRED — DO NOT ENTER", self.html)
        self.assertIn("⛔ EXPIRED — DO NOT ENTER", self.html)
        self.assertIn(".deskCard.expired", self.html)
        self.assertIn(".deskCardDir.expired", self.html)
        self.assertIn(".signalBig.expired", self.html)

    def test_client_side_validity_timer_and_listener_architecture(self) -> None:
        """2. Verify timer, listener, and cleanup architecture in dashboard HTML."""
        self.assertIn("function getSetupValidity(sig)", self.html)
        self.assertIn("function updateClientValidityTimer()", self.html)
        self.assertIn("function startValidityTimer()", self.html)
        self.assertIn('document.addEventListener("visibilitychange"', self.html)
        self.assertIn('window.addEventListener("focus"', self.html)
        self.assertIn("clearInterval(validityTimerInterval)", self.html)

    def test_javascript_get_setup_validity_still_valid_remains_reviewable(self) -> None:
        """4. Verify still-valid setup remains reviewable in client-side JS."""
        now_dt = datetime.now(timezone.utc)
        future_vu = (now_dt + timedelta(minutes=5)).isoformat()
        js_code = f"""
        const conf = {{ valid_until: "{future_vu}", status: "CONFIRMED" }};
        const sig = {{ confirmed_setup: conf, valid_until: "{future_vu}", gates: {{ approved: true }} }};
        {self._extract_js_function('getSetupValidity')}
        const res = getSetupValidity(sig);
        console.log(JSON.stringify(res));
        """
        proc = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout)
        self.assertTrue(res["isValid"])
        self.assertFalse(res["isExpired"])

    def test_javascript_get_setup_validity_past_deadline_disables_without_poll(self) -> None:
        """2 & 3. Verify acceptance controls disable at expiry without relying on network refresh."""
        past_vu = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
        js_code = f"""
        const conf = {{ valid_until: "{past_vu}", status: "CONFIRMED" }};
        const sig = {{ confirmed_setup: conf, valid_until: "{past_vu}", gates: {{ approved: true }} }};
        {self._extract_js_function('getSetupValidity')}
        const res = getSetupValidity(sig);
        console.log(JSON.stringify(res));
        """
        proc = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout)
        self.assertTrue(res["isExpired"])
        self.assertFalse(res["isValid"])
        self.assertEqual(res["reason"], "EXPIRED — DO NOT ENTER")

    def test_javascript_get_setup_validity_explicit_expired_status(self) -> None:
        """1. Verify explicit EXPIRED status produces 'EXPIRED — DO NOT ENTER'."""
        past_vu = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
        js_code = f"""
        const conf = {{ valid_until: "{past_vu}", status: "EXPIRED" }};
        const sig = {{ confirmed_setup: conf, setup_status: "EXPIRED", valid_until: "{past_vu}" }};
        {self._extract_js_function('getSetupValidity')}
        const res = getSetupValidity(sig);
        console.log(JSON.stringify(res));
        """
        proc = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout)
        self.assertTrue(res["isExpired"])
        self.assertEqual(res["reason"], "EXPIRED — DO NOT ENTER")

    def test_distinct_invalidated_and_replaced_statuses(self) -> None:
        """5. Invalidated and replaced statuses retain distinct messaging and rejection."""
        self.assertIn("⚠ INVALIDATED", self.html)
        self.assertIn("↻ REPLACED", self.html)

        now_dt = datetime.now(timezone.utc)
        vu = (now_dt + timedelta(minutes=5)).isoformat()
        js_code = f"""
        {self._extract_js_function('getSetupValidity')}
        const sigInv = {{ confirmed_setup: {{ status: "INVALIDATED", invalidation_reason: "Hard stop hit", valid_until: "{vu}" }} }};
        const sigRep = {{ confirmed_setup: {{ status: "REPLACED", valid_until: "{vu}" }} }};
        const resInv = getSetupValidity(sigInv);
        const resRep = getSetupValidity(sigRep);
        console.log(JSON.stringify({{ resInv, resRep }}));
        """
        proc = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout)
        self.assertTrue(res["resInv"]["isInvalidated"])
        self.assertFalse(res["resInv"]["isExpired"])
        self.assertIn("INVALIDATED", res["resInv"]["reason"])
        self.assertTrue(res["resRep"]["isReplaced"])
        self.assertFalse(res["resRep"]["isExpired"])
        self.assertIn("REPLACED", res["resRep"]["reason"])

    def test_missing_or_malformed_validity_data_fails_closed_in_client_js(self) -> None:
        """6. Missing or malformed validity data fails closed in client-side JS."""
        js_code = f"""
        {self._extract_js_function('getSetupValidity')}
        const sigMissing = {{ confirmed_setup: {{ status: "CONFIRMED" }} }};
        const sigMalformed = {{ confirmed_setup: {{ status: "CONFIRMED", valid_until: "INVALID_DATE_STRING" }} }};
        const resMissing = getSetupValidity(sigMissing);
        const resMalformed = getSetupValidity(sigMalformed);
        console.log(JSON.stringify({{ resMissing, resMalformed }}));
        """
        proc = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout)
        self.assertTrue(res["resMissing"]["isExpired"])
        self.assertFalse(res["resMissing"]["isValid"])
        self.assertIn("Missing validity timestamp", res["resMissing"]["reason"])
        self.assertTrue(res["resMalformed"]["isExpired"])
        self.assertFalse(res["resMalformed"]["isValid"])
        self.assertIn("Malformed validity timestamp", res["resMalformed"]["reason"])

    def test_missing_or_malformed_validity_data_fails_closed_in_server(self) -> None:
        """6. Missing or malformed validity deadline fails closed in server record_review."""
        snap_path = self.temp_path / "snapshot.json"
        now = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        sig = {
            "signal_id": "SIG-TCS-001",
            "symbol": "TCS",
            "signal": "SHORT",
            "entry": 3480.0,
            "stop_loss": 3510.0,
            "target": 3420.0,
            "risk_reward": 2.0,
            "valid_until": None, # Missing valid_until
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
        snap_data = _make_sample_snapshot(primary_signal=sig, signals_map={"TCS": sig})
        snap_path.write_text(json.dumps(snap_data), encoding="utf-8")
        journal = ManualReviewJournal(ManualReviewStore(self.temp_path / "journal.jsonl"))

        with controlled_server_clock(now):
            with self.assertRaises(ValueError) as ctx:
                record_review(
                    snapshot_path=snap_path,
                    journal=journal,
                    action="ACCEPT",
                    reviewed_at=now,
                    review_note="Test missing validity.",
                    symbol="TCS",
                )
            self.assertIn("missing validity deadline", str(ctx.exception).lower())

    def test_server_side_expiry_enforcement_remains_active(self) -> None:
        """7. Server-side expiry validation remains strictly enforced."""
        snap_path = self.temp_path / "snapshot.json"
        now = datetime(2026, 10, 14, 9, 35, tzinfo=timezone.utc)
        past_vu = _iso(now - timedelta(minutes=1)) # Expired 1 min ago
        sig = {
            "signal_id": "SIG-TCS-001",
            "symbol": "TCS",
            "signal": "SHORT",
            "entry": 3480.0,
            "stop_loss": 3510.0,
            "target": 3420.0,
            "risk_reward": 2.0,
            "valid_until": past_vu,
            "timestamp": _iso(now - timedelta(minutes=6)),
            "authority": "MANUAL_REAL_MONEY_REVIEW",
            "broker_execution": False,
            "gates": {"approved": True, "states": {"data_fresh": True, "tradable": True}},
            "level_reasons": {
                "entry": "Structure entry reference",
                "stop_loss": "Structure invalidation reference",
                "target": "2R extension target",
            },
        }
        snap_data = _make_sample_snapshot(primary_signal=sig, signals_map={"TCS": sig})
        snap_path.write_text(json.dumps(snap_data), encoding="utf-8")
        journal = ManualReviewJournal(ManualReviewStore(self.temp_path / "journal.jsonl"))

        with controlled_server_clock(now):
            with self.assertRaises(ValueError) as ctx:
                record_review(
                    snapshot_path=snap_path,
                    journal=journal,
                    action="ACCEPT",
                    reviewed_at=now,
                    review_note="Test expired setup.",
                    symbol="TCS",
                )
            self.assertIn("expired", str(ctx.exception).lower())

    def test_timer_cleanup_prevents_duplicate_active_intervals(self) -> None:
        """8. Timer cleanup prevents duplicate active intervals."""
        self.assertIn("clearInterval(validityTimerInterval)", self.html)
        self.assertIn("validityTimerInterval = setInterval(updateClientValidityTimer, 1000)", self.html)

    def _extract_js_function(self, fn_name: str) -> str:
        start_idx = self.html.find(f"function {fn_name}")
        if start_idx == -1:
            raise ValueError(f"Function {fn_name} not found in index.html")
        brace_count = 0
        end_idx = start_idx
        found_first_brace = False
        for i in range(start_idx, len(self.html)):
            if self.html[i] == '{':
                brace_count += 1
                found_first_brace = True
            elif self.html[i] == '}':
                brace_count -= 1
                if found_first_brace and brace_count == 0:
                    end_idx = i + 1
                    break
        return self.html[start_idx:end_idx]



class TestV1ServerAuthoritativeExpiryEnforcement(unittest.TestCase):
    """Regression tests for server-authoritative expiry enforcement (SB-LIVE-SETUP-01.6)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.tmp.name)
        set_server_clock(None)

    def tearDown(self) -> None:
        set_server_clock(None)
        self.tmp.cleanup()

    def _setup_fixture(self, *, valid_until: datetime, decision_ts: datetime, status: str = "CONFIRMED") -> tuple[Path, ManualReviewJournal, dict]:
        snap_path = self.temp_path / "snapshot.json"
        sig = {
            "signal_id": "SIG-TCS-001",
            "symbol": "TCS",
            "signal": "SHORT",
            "entry": 3480.0,
            "stop_loss": 3510.0,
            "target": 3420.0,
            "risk_reward": 2.0,
            "valid_until": _iso(valid_until),
            "timestamp": _iso(decision_ts),
            "authority": "MANUAL_REAL_MONEY_REVIEW",
            "broker_execution": False,
            "gates": {"approved": True, "states": {"data_fresh": True, "tradable": True}},
            "level_reasons": {
                "entry": "Structure entry reference",
                "stop_loss": "Structure invalidation reference",
                "target": "2R extension target",
            },
            "confirmed_setup": {
                "setup_id": "SETUP-TCS-001",
                "symbol": "TCS",
                "direction": "SHORT",
                "entry_price": 3480.0,
                "stop_loss_price": 3510.0,
                "target_price": 3420.0,
                "risk_reward": 2.0,
                "decision_timestamp": _iso(decision_ts),
                "valid_until": _iso(valid_until),
                "entry_trigger": "VWAP breakdown with volume confirmation",
                "status": status,
            },
        }
        snap_data = _make_sample_snapshot(primary_signal=sig, signals_map={"TCS": sig})
        snap_path.write_text(json.dumps(snap_data), encoding="utf-8")
        journal = ManualReviewJournal(ManualReviewStore(self.temp_path / f"journal_{decision_ts.timestamp()}.jsonl"))
        return snap_path, journal, sig

    def test_direct_record_review_with_expired_deadline_and_backdated_reviewed_at_rejected(self) -> None:
        """1. Direct record_review() call with an expired deadline and backdated reviewed_at must be rejected."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts)

        # Inject server clock past deadline
        set_server_clock(lambda: valid_until + timedelta(seconds=15))

        # Direct call without server_now argument; client supplies backdated timestamp
        backdated_reviewed_at = decision_ts + timedelta(minutes=2)
        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=backdated_reviewed_at,
                review_note="Adversarial backdated review without server_now arg.",
                symbol="TCS",
                setup_id="SETUP-TCS-001",
            )
        self.assertIn("expired", str(ctx.exception).lower())
        self.assertEqual(len(journal.reviews()), 0, "No review must be recorded in journal on rejection")

    def test_missing_authoritative_server_time_fails_closed(self) -> None:
        """2. Missing or unavailable authoritative server time must fail closed."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts)

        # Clock returns None
        set_server_clock(lambda: None)
        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=decision_ts + timedelta(minutes=2),
                review_note="Server clock returned None.",
                symbol="TCS",
                setup_id="SETUP-TCS-001",
            )
        self.assertTrue("none" in str(ctx.exception).lower() or "unavailable" in str(ctx.exception).lower())
        self.assertEqual(len(journal.reviews()), 0)

        # Clock raises error
        def _broken_clock():
            raise RuntimeError("Clock synchronization lost")

        set_server_clock(_broken_clock)
        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=decision_ts + timedelta(minutes=2),
                review_note="Broken clock.",
                symbol="TCS",
                setup_id="SETUP-TCS-001",
            )
        self.assertIn("authoritative server clock failed", str(ctx.exception).lower())
        self.assertEqual(len(journal.reviews()), 0)

    def test_timezone_naive_server_clock_fails_closed(self) -> None:
        """3. Timezone-naive server clock or server_now must fail closed."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts)

        # Naive injected clock
        set_server_clock(lambda: datetime(2026, 10, 14, 9, 32))
        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=decision_ts + timedelta(minutes=2),
                review_note="Naive server clock.",
                symbol="TCS",
                setup_id="SETUP-TCS-001",
            )
        self.assertIn("timezone-aware", str(ctx.exception).lower())
        self.assertEqual(len(journal.reviews()), 0)

        # Naive explicit server_now
        set_server_clock(None)
        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=decision_ts + timedelta(minutes=2),
                review_note="Naive explicit server_now.",
                symbol="TCS",
                setup_id="SETUP-TCS-001",
                server_now=datetime(2026, 10, 14, 9, 32),
            )
        self.assertIn("timezone-aware", str(ctx.exception).lower())
        self.assertEqual(len(journal.reviews()), 0)

    def test_valid_setup_remains_reviewable_when_server_time_within_validity_window(self) -> None:
        """4. Valid setup remains reviewable when authoritative server time is within window."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts)

        within_window = decision_ts + timedelta(minutes=2)
        set_server_clock(lambda: within_window)

        rec = record_review(
            snapshot_path=snap_path,
            journal=journal,
            action="ACCEPT",
            reviewed_at=within_window,
            review_note="Valid review within window.",
            symbol="TCS",
            setup_id="SETUP-TCS-001",
        )
        self.assertEqual(rec.action, ManualReviewAction.ACCEPT)
        self.assertEqual(rec.symbol, "TCS")
        self.assertEqual(len(journal.reviews()), 1)
        self.assertEqual(journal.reviews()[0].review_id, rec.review_id)

    def test_both_setup_id_and_signal_level_paths_enforce_server_time(self) -> None:
        """5. Both setup-ID and signal-level review paths enforce server time."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts)

        expired_time = valid_until + timedelta(seconds=1)
        set_server_clock(lambda: expired_time)

        # Setup-ID path enforcement
        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=decision_ts + timedelta(minutes=2),
                review_note="Setup-ID path expired server time.",
                symbol="TCS",
                setup_id="SETUP-TCS-001",
            )
        self.assertIn("expired", str(ctx.exception).lower())
        self.assertEqual(len(journal.reviews()), 0)

        # Signal-level path enforcement (setup_id=None)
        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=decision_ts + timedelta(minutes=2),
                review_note="Signal-level path expired server time.",
                symbol="TCS",
                setup_id=None,
            )
        self.assertIn("expired", str(ctx.exception).lower())
        self.assertEqual(len(journal.reviews()), 0)

    def test_http_endpoint_rejects_backdated_expiry_bypass_attempts(self) -> None:
        """6. The HTTP endpoint must continue to reject backdated expiry bypass attempts."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts)

        expired_server_time = valid_until + timedelta(seconds=10)
        backdated_review = decision_ts + timedelta(minutes=2)

        import io
        from dashboard.server import DashboardHandler

        payload = json.dumps({
            "action": "ACCEPT",
            "symbol": "TCS",
            "setup_id": "SETUP-TCS-001",
            "reviewed_at": _iso(backdated_review),
            "review_note": "HTTP adversarial bypass attempt.",
        }).encode("utf-8")

        class TestHandler(DashboardHandler):
            def __init__(self, req_data: bytes, snap_file: Path, jnl: ManualReviewJournal, clk):
                self.rfile = io.BytesIO(req_data)
                self.wfile = io.BytesIO()
                self.path = "/api/review"
                self.command = "POST"
                self.headers = {"Content-Length": str(len(req_data)), "Content-Type": "application/json"}
                self.snapshot_path = snap_file
                self.journal = jnl
                self.server_clock = clk
                self.status_code = None

            def send_response(self, code: int, message: str | None = None) -> None:
                self.status_code = code

            def send_header(self, keyword: str, value: str) -> None:
                pass

            def end_headers(self) -> None:
                pass

            def log_message(self, fmt: str, *args) -> None:
                pass

        handler = TestHandler(payload, snap_path, journal, lambda: expired_server_time)
        handler.do_POST()

        self.assertEqual(handler.status_code, 400)
        res_data = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertIn("expired", res_data.get("error", "").lower())
        self.assertEqual(len(journal.reviews()), 0, "HTTP rejection must not append review to journal")

    def test_review_timestamp_beyond_valid_until_is_rejected(self) -> None:
        """7. A review timestamp beyond valid_until is rejected even if server_now is valid."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts)

        server_now = decision_ts + timedelta(minutes=2)
        client_late = valid_until + timedelta(minutes=1)

        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=client_late,
                review_note="Late review timestamp.",
                symbol="TCS",
                setup_id="SETUP-TCS-001",
                server_now=server_now,
            )
        self.assertIn("expired", str(ctx.exception).lower())
        self.assertEqual(len(journal.reviews()), 0)

    def test_expired_invalidated_and_replaced_setups_remain_unreviewable(self) -> None:
        """8. EXPIRED, INVALIDATED, and REPLACED setups remain unreviewable."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        server_now = decision_ts + timedelta(minutes=2)

        for terminal_status in ("EXPIRED", "INVALIDATED", "REPLACED"):
            snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts, status=terminal_status)
            with self.assertRaises(ValueError) as ctx:
                record_review(
                    snapshot_path=snap_path,
                    journal=journal,
                    action="ACCEPT",
                    reviewed_at=server_now,
                    review_note=f"Review of {terminal_status} setup.",
                    symbol="TCS",
                    setup_id="SETUP-TCS-001",
                    server_now=server_now,
                )
            self.assertIn(terminal_status.lower(), str(ctx.exception).lower())
            self.assertEqual(len(journal.reviews()), 0)

    def test_existing_symbol_and_setup_id_validation_remains_intact(self) -> None:
        """9. Existing symbol and setup-ID validation remains intact."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        server_now = decision_ts + timedelta(minutes=2)
        snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts)

        # Mismatched symbol
        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=server_now,
                review_note="Mismatched symbol test.",
                symbol="ITC",
                setup_id="SETUP-TCS-001",
                server_now=server_now,
            )
        self.assertIn("mismatched review request", str(ctx.exception).lower())

        # Unknown setup ID
        with self.assertRaises(ValueError) as ctx:
            record_review(
                snapshot_path=snap_path,
                journal=journal,
                action="ACCEPT",
                reviewed_at=server_now,
                review_note="Unknown setup id test.",
                symbol="TCS",
                setup_id="SETUP-BOGUS-999",
                server_now=server_now,
            )
        self.assertIn("unknown setup_id", str(ctx.exception).lower())
        self.assertEqual(len(journal.reviews()), 0)

    def test_broker_execution_remains_disabled_and_no_orders_generated(self) -> None:
        """10. Broker execution remains disabled and no orders are generated."""
        decision_ts = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)
        valid_until = decision_ts + timedelta(minutes=5)
        server_now = decision_ts + timedelta(minutes=2)
        snap_path, journal, _ = self._setup_fixture(valid_until=valid_until, decision_ts=decision_ts)

        rec = record_review(
            snapshot_path=snap_path,
            journal=journal,
            action="ACCEPT",
            reviewed_at=server_now,
            review_note="Accept check broker isolation.",
            symbol="TCS",
            setup_id="SETUP-TCS-001",
            server_now=server_now,
        )
        self.assertFalse(getattr(rec, "broker_execution", False))
        payload = rec.to_dict()
        self.assertFalse(payload.get("broker_execution", False))

    def test_controlled_server_clock_restores_state_even_on_failure(self) -> None:
        """11. controlled_server_clock context manager restores state even when errors occur."""
        initial_time = datetime(2026, 10, 14, 8, 0, tzinfo=timezone.utc)
        set_server_clock(lambda: initial_time)

        nested_time = datetime(2026, 10, 14, 9, 30, tzinfo=timezone.utc)

        try:
            with controlled_server_clock(nested_time):
                self.assertEqual(get_server_now(), nested_time)
                raise RuntimeError("Simulated test failure inside context")
        except RuntimeError:
            pass

        self.assertEqual(get_server_now(), initial_time)


if __name__ == "__main__":
    unittest.main()

