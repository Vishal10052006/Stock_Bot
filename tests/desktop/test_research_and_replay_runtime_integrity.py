"""Automated regression suite for Research Dashboard & Session Replay runtime integrity.

Covers:
1. Finite float preservation without unnecessary precision alteration.
2. Positive Infinity normalization (+inf -> None / JSON null).
3. Negative Infinity normalization (-inf -> None / JSON null).
4. NaN normalization (nan -> None / JSON null).
5. Zero denominator handling in statistical calculations.
6. Strict JSON compliance (allow_nan=False, standard json.loads).
7. Experiments endpoint (/api/experiments) strict RFC 8259 compliance.
8. Hypotheses endpoint (/api/hypotheses) strict RFC 8259 compliance.
9. renderView function definition and scope in desktop/index.html.
10. Hypotheses view handling of empty, valid, and error states.
11. Frontend unavailable-value semantics (null/NaN -> "—").
12. Panel isolation between Research and Session Replay tabs.
"""

from __future__ import annotations

import json
import math
import re
import urllib.request
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest

from backtesting.metrics import BacktestMetrics, calculate_metrics
from desktop.server import DesktopHandler, _json_bytes, sanitize_for_json
from experiments.definition import ExperimentDefinition
from experiments.lineage import LineageRecord
from experiments.record import ExperimentRecord
from experiments.registry import ExperimentRegistry, RegisteredExperiment
from research.hypothesis import HypothesisStore, StrategyHypothesis


# ---------------------------------------------------------------------------
# 1. Finite Float Preservation
# ---------------------------------------------------------------------------
def test_01_finite_float_preservation() -> None:
    """Finite floats (standard metrics like 1.25, 0.0, -5.2) are preserved without distortion."""
    payload = {
        "pnl": 1250.75,
        "zero": 0.0,
        "negative": -45.2,
        "nested": {"val": 3.14159265},
        "list_vals": [1.0, 2.5, -0.01],
    }
    sanitized = sanitize_for_json(payload)
    serialized = _json_bytes(payload)
    parsed = json.loads(serialized.decode("utf-8"))

    assert parsed["pnl"] == 1250.75
    assert parsed["zero"] == 0.0
    assert parsed["negative"] == -45.2
    assert parsed["nested"]["val"] == pytest.approx(3.14159265)
    assert parsed["list_vals"] == [1.0, 2.5, -0.01]


# ---------------------------------------------------------------------------
# 2. Positive Infinity Normalization
# ---------------------------------------------------------------------------
def test_02_positive_infinity_normalized_to_null() -> None:
    """Positive Infinity (+inf) is normalized to None (JSON null) at serialization boundary."""
    payload = {
        "profit_factor": float("inf"),
        "t_factor": math.inf,
        "nested": [{"inf_val": float("inf")}],
    }
    sanitized = sanitize_for_json(payload)
    assert sanitized["profit_factor"] is None
    assert sanitized["t_factor"] is None
    assert sanitized["nested"][0]["inf_val"] is None

    serialized = _json_bytes(payload).decode("utf-8")
    assert "Infinity" not in serialized
    parsed = json.loads(serialized)
    assert parsed["profit_factor"] is None
    assert parsed["t_factor"] is None
    assert parsed["nested"][0]["inf_val"] is None


# ---------------------------------------------------------------------------
# 3. Negative Infinity Normalization
# ---------------------------------------------------------------------------
def test_03_negative_infinity_normalized_to_null() -> None:
    """Negative Infinity (-inf) is normalized to None (JSON null) at serialization boundary."""
    payload = {
        "min_metric": float("-inf"),
        "nested": {"z_score": -math.inf},
    }
    sanitized = sanitize_for_json(payload)
    assert sanitized["min_metric"] is None
    assert sanitized["nested"]["z_score"] is None

    serialized = _json_bytes(payload).decode("utf-8")
    assert "-Infinity" not in serialized
    parsed = json.loads(serialized)
    assert parsed["min_metric"] is None
    assert parsed["nested"]["z_score"] is None


# ---------------------------------------------------------------------------
# 4. NaN Normalization
# ---------------------------------------------------------------------------
def test_04_nan_normalized_to_null() -> None:
    """NaN is normalized to None (JSON null) at serialization boundary."""
    payload = {
        "ece": float("nan"),
        "std_dev": math.nan,
        "series": [float("nan"), 10.0, float("nan")],
    }
    sanitized = sanitize_for_json(payload)
    assert sanitized["ece"] is None
    assert sanitized["std_dev"] is None
    assert sanitized["series"] == [None, 10.0, None]

    serialized = _json_bytes(payload).decode("utf-8")
    assert "NaN" not in serialized
    parsed = json.loads(serialized)
    assert parsed["ece"] is None
    assert parsed["std_dev"] is None
    assert parsed["series"] == [None, 10.0, None]


# ---------------------------------------------------------------------------
# 5. Zero Denominator Handling
# ---------------------------------------------------------------------------
def test_05_zero_denominator_handling() -> None:
    """Profit factor, Sharpe, and Sortino handle zero denominators safely."""
    # A single winning trade produces gross_losses == 0
    import pandas as pd
    from trading.paper.lifecycle import TradeOutcome
    from trading.strategy.models import StrategyDirection
    now = pd.Timestamp.now(tz="Asia/Kolkata")
    trade = TradeOutcome(
        symbol="ITC",
        direction=StrategyDirection.LONG,
        entry_time=now,
        exit_time=now + pd.Timedelta(minutes=5),
        entry_price=400.0,
        exit_price=410.0,
        quantity=10,
        gross_pnl=100.0,
        fees=2.0,
        slippage_cost=1.0,
        net_pnl=97.0,
        holding_minutes=5.0,
        mae=0.0,
        mfe=10.0,
    )
    metrics = calculate_metrics([trade])
    assert metrics.winning_trades == 1
    assert metrics.losing_trades == 0
    # profit_factor is math.inf internally
    assert math.isinf(metrics.profit_factor)
    assert metrics.sharpe_ratio == 0.0

    # When serialized via _json_bytes, it produces standard null without exception
    ser = _json_bytes({"metrics": {"profit_factor": metrics.profit_factor, "sharpe": metrics.sharpe_ratio}})
    loaded = json.loads(ser.decode("utf-8"))
    assert loaded["metrics"]["profit_factor"] is None
    assert loaded["metrics"]["sharpe"] == 0.0


# ---------------------------------------------------------------------------
# 6. Strict JSON Compliance (allow_nan=False)
# ---------------------------------------------------------------------------
def test_06_strict_json_compliance() -> None:
    """_json_bytes enforces allow_nan=False and strict RFC 8259 format."""
    payload = {
        "test_inf": float("inf"),
        "test_nan": float("nan"),
        "test_neg_inf": float("-inf"),
        "label": "VALID_METRIC",
    }
    raw_bytes = _json_bytes(payload)
    # Must parse cleanly with standard json.loads
    parsed = json.loads(raw_bytes.decode("utf-8"))
    assert parsed["test_inf"] is None
    assert parsed["test_nan"] is None
    assert parsed["test_neg_inf"] is None
    assert parsed["label"] == "VALID_METRIC"


# ---------------------------------------------------------------------------
# 7. Experiments API Endpoint RFC 8259 Compliance
# ---------------------------------------------------------------------------
def test_07_experiments_endpoint_strict_json(tmp_path: Path) -> None:
    """Desktop HTTP endpoint /api/experiments returns RFC 8259 compliant JSON with no raw Inf/NaN tokens."""
    reg_file = tmp_path / "experiments.jsonl"
    reg = ExperimentRegistry(reg_file)

    # Register an experiment that has infinite profit factor
    defn = ExperimentDefinition(
        experiment_id="EXP-TEST-INF-01",
        research_question="Does zero loss cause JSON corruption?",
        hypothesis="Zero loss trades must serialize cleanly.",
        failure_criterion="min_profit_factor < 1.05",
        symbols=("ITC",),
        period_start="2026-08-01 09:15:00+05:30",
        period_end="2026-08-01 15:30:00+05:30",
        method="HISTORICAL_REPLAY",
        dataset_version="v1.0",
        code_version="v1.0",
    )
    rec = ExperimentRecord(
        definition_fingerprint=defn.fingerprint(),
        observations=1,
        label_distribution=(("LONG_SUCCESS", 1),),
        baseline_results={
            "total_trades": 1,
            "win_rate": 1.0,
            "profit_factor": float("inf"),
            "net_pnl": 500.0,
        },
        model_results={"is_falsified": False},
        stratified_results={},
        effective_sample_size_notes="",
        limitations=(),
        interpretation="Single winning trade with infinite profit factor.",
        decision="KEEP",
        root_cause="",
        lesson="",
        next_experiment="",
    )
    reg.register(defn, rec, metrics={"profit_factor": float("inf"), "net_pnl": 500.0})

    # Host lightweight server
    handler_cls = type("TestDesktopHandler", (DesktopHandler,), {"experiment_registry": reg})
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        url = f"http://127.0.0.1:{port}/api/experiments"
        with urllib.request.urlopen(url) as resp:
            assert resp.status == 200
            raw_body = resp.read().decode("utf-8")
            assert "Infinity" not in raw_body
            assert "NaN" not in raw_body
            parsed = json.loads(raw_body)
            assert parsed["total"] >= 1
            exp0 = parsed["experiments"][0]
            assert exp0["metrics"]["profit_factor"] is None
            assert exp0["record"]["baseline_results"]["profit_factor"] is None
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# 8. Hypotheses API Endpoint Strict JSON
# ---------------------------------------------------------------------------
def test_08_hypotheses_endpoint_strict_json(tmp_path: Path) -> None:
    """Desktop HTTP endpoint /api/hypotheses returns RFC 8259 compliant JSON."""
    hypo_file = tmp_path / "hypotheses.jsonl"
    store = HypothesisStore(hypo_file)

    handler_cls = type("TestDesktopHandler", (DesktopHandler,), {"hypothesis_store": store})
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        url = f"http://127.0.0.1:{port}/api/hypotheses"
        with urllib.request.urlopen(url) as resp:
            assert resp.status == 200
            raw_body = resp.read().decode("utf-8")
            parsed = json.loads(raw_body)
            assert "hypotheses" in parsed
            assert parsed["authority"] == "OBSERVATION_ONLY"
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# 9. renderView Definition in desktop/index.html
# ---------------------------------------------------------------------------
def test_09_render_view_defined_in_desktop_index() -> None:
    """desktop/index.html defines renderView globally and handles view refreshing."""
    index_path = Path("desktop/index.html")
    assert index_path.exists()
    content = index_path.read_text(encoding="utf-8")

    # Match renderView declaration
    match = re.search(r"function\s+renderView\s*\(\s*id\s*\)\s*\{", content)
    assert match is not None, "renderView(id) function definition not found in desktop/index.html"

    # Verify renderView implementation updates main element with render(targetId)
    body = content[match.start():match.start() + 400]
    assert "render(targetId)" in body or "render(id)" in body
    assert "mainEl.innerHTML" in body


# ---------------------------------------------------------------------------
# 10. Hypotheses Frontend Handling
# ---------------------------------------------------------------------------
def test_10_hypotheses_frontend_handling() -> None:
    """desktop/index.html loadHypothesesData checks response status and handles errors cleanly."""
    content = Path("desktop/index.html").read_text(encoding="utf-8")
    assert "function loadHypothesesData()" in content
    # Ensure defensive r.ok check
    assert "!r.ok" in content
    # Ensure catch block resets flags and doesn't rethrow unhandled rejection
    assert "isHypothesesLoaded = true;" in content


# ---------------------------------------------------------------------------
# 11. Frontend Unavailable-Value Semantics
# ---------------------------------------------------------------------------
def test_11_frontend_unavailable_value_semantics() -> None:
    """desktop/index.html uses Number.isFinite() to display em-dash for null/non-finite metrics."""
    content = Path("desktop/index.html").read_text(encoding="utf-8")
    # Verify Number.isFinite guards for profit_factor and other metrics
    assert "Number.isFinite(Number(m.profit_factor))" in content
    assert "Number.isFinite(Number(ev.profit_factor))" in content
    assert 'const pf = m.profit_factor != null && Number.isFinite(Number(m.profit_factor)) ? Number(m.profit_factor).toFixed(2) : "—";' in content or 'const pf = m.profit_factor != null && Number.isFinite(Number(m.profit_factor))' in content


# ---------------------------------------------------------------------------
# 12. Panel Isolation & Tab Switching
# ---------------------------------------------------------------------------
def test_12_panel_isolation_between_tabs() -> None:
    """Asynchronous research loads do not mutate DOM when user is on another tab (e.g. #replay)."""
    content = Path("desktop/index.html").read_text(encoding="utf-8")
    # Both loadExperimentsData and loadHypothesesData must guard renderView with active === "research"
    assert 'if (active === "research") renderView(active);' in content
