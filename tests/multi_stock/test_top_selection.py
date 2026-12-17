"""Tests for Top 3 Intraday Stock Selection Engine.

Validates:
1. CandidateRankingWeights invariants (non-negative, sum to 1.0).
2. Hard eligibility gates (price, timestamp, lookahead bias, freshness, strategy, geometry, RR, risk, edge).
3. Deterministic scoring and multi-criteria ranking.
4. Non-forcing selection rules (0, 1, 2, 3 candidates; never forcing 3).
5. Rank cap handling (candidates beyond top 3 recorded as RANK_CAP_EXCEEDED).
6. 13 mandatory candidate fields and transparent rejection tracing.
7. OBSERVATION_ONLY authority and zero broker mutation locks.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
import pytest

from multi_stock.top_selection import (
    CandidateRankingWeights,
    CandidateRejection,
    RankedIntradayCandidate,
    TopIntradaySelectionEngine,
    TopIntradaySelectionResult,
    select_top_intraday_candidates,
)


class TestCandidateRankingWeights:
    """Validate ranking weight properties and constraints."""

    def test_default_weights_sum_to_one(self) -> None:
        w = CandidateRankingWeights()
        total = w.model_prob + w.predictive_edge + w.risk_reward + w.confidence + w.regime_alignment
        assert abs(total - 1.0) < 1e-5
        assert w.model_prob == 0.35
        assert w.predictive_edge == 0.25
        assert w.risk_reward == 0.20
        assert w.confidence == 0.10
        assert w.regime_alignment == 0.10

    def test_custom_valid_weights(self) -> None:
        w = CandidateRankingWeights(
            model_prob=0.40,
            predictive_edge=0.20,
            risk_reward=0.20,
            confidence=0.10,
            regime_alignment=0.10,
        )
        assert w.as_dict()["model_prob"] == 0.40

    def test_negative_weights_raise_value_error(self) -> None:
        with pytest.raises(ValueError, match="Ranking weights must be non-negative"):
            CandidateRankingWeights(model_prob=-0.10, predictive_edge=0.40, risk_reward=0.30, confidence=0.20, regime_alignment=0.20)

    def test_weights_not_summing_to_one_raise_value_error(self) -> None:
        with pytest.raises(ValueError, match="Ranking weights must sum to exactly 1.0"):
            CandidateRankingWeights(model_prob=0.50, predictive_edge=0.50, risk_reward=0.50, confidence=0.10, regime_alignment=0.10)


class TestTopIntradaySelectionGates:
    """Test all mandatory qualification gates."""

    @pytest.fixture
    def as_of_ts(self) -> str:
        return "2026-10-28T04:30:00+00:00"

    @pytest.fixture
    def valid_long_candidate(self, as_of_ts: str) -> dict:
        return {
            "symbol": "RELIANCE",
            "timestamp": "2026-10-28T04:29:45+00:00",  # 15s ago
            "price": 2500.0,
            "strategy": "LONG",
            "display_signal": "BUY",
            "predicted_class": "LONG_SUCCESS",
            "risk_status": "APPROVED",
            "entry_reference": 2490.0,
            "stop_reference": 2470.0,   # risk = 20
            "target_reference": 2540.0, # reward = 50 -> RR = 2.50
            "long_success": 0.68,
            "short_success": 0.12,
            "no_edge": 0.20,
            "confidence": 0.85,
            "regime": "UPTREND",
            "paper_order_status": "NONE",
            "trade_id": "TR-101",
        }

    def test_valid_long_candidate_passes_all_gates(self, valid_long_candidate: dict, as_of_ts: str) -> None:
        engine = TopIntradaySelectionEngine()
        result = engine.select([valid_long_candidate], as_of=as_of_ts)
        assert result.status == "QUALIFIED_PICKS_FOUND"
        assert len(result.candidates) == 1
        assert len(result.rejections) == 0
        cand = result.candidates[0]
        assert cand.symbol == "RELIANCE"
        assert cand.rank == 1
        assert cand.direction == "LONG"
        assert cand.ranking_score > 0.70
        assert cand.risk_reward == 2.50
        assert cand.company_name == "Reliance Industries Ltd"

    def test_gate1_missing_or_invalid_price(self, valid_long_candidate: dict, as_of_ts: str) -> None:
        engine = TopIntradaySelectionEngine()
        bad_price = dict(valid_long_candidate, price=-10.0)
        res = engine.select([bad_price], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "INVALID_OR_MISSING_PRICE"

    def test_gate2_lookahead_future_timestamp_rejected(self, valid_long_candidate: dict, as_of_ts: str) -> None:
        engine = TopIntradaySelectionEngine()
        future_cand = dict(valid_long_candidate, timestamp="2026-10-28T04:30:10+00:00")  # +10s in future
        res = engine.select([future_cand], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "LOOKAHEAD_TIMESTAMP_VIOLATION"

    def test_gate3_stale_market_data_rejected(self, valid_long_candidate: dict, as_of_ts: str) -> None:
        engine = TopIntradaySelectionEngine(max_data_age_seconds=300.0)
        stale_cand = dict(valid_long_candidate, timestamp="2026-10-28T04:24:00+00:00")  # 360s ago
        res = engine.select([stale_cand], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "STALE_MARKET_DATA"

    def test_gate4_strategy_no_trade_rejected(self, valid_long_candidate: dict, as_of_ts: str) -> None:
        engine = TopIntradaySelectionEngine()
        no_trade = dict(valid_long_candidate, strategy="NO_TRADE", display_signal="WAIT")
        res = engine.select([no_trade], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "STRATEGY_NO_TRADE"

    def test_gate5_invalid_geometry_long_rejected(self, valid_long_candidate: dict, as_of_ts: str) -> None:
        engine = TopIntradaySelectionEngine()
        # Invalid long: stop > entry
        bad_geo = dict(valid_long_candidate, entry_reference=2490.0, stop_reference=2510.0, target_reference=2550.0)
        res = engine.select([bad_geo], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "INVALID_LONG_GEOMETRY"

    def test_gate5_insufficient_risk_reward_rejected(self, valid_long_candidate: dict, as_of_ts: str) -> None:
        engine = TopIntradaySelectionEngine()
        # Entry 2490, Stop 2470 (risk 20), Target 2505 (reward 15) -> RR 0.75 < 1.00
        low_rr = dict(valid_long_candidate, entry_reference=2490.0, stop_reference=2470.0, target_reference=2505.0)
        res = engine.select([low_rr], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "INSUFFICIENT_RISK_REWARD"

    def test_gate6_risk_check_failed_rejected(self, valid_long_candidate: dict, as_of_ts: str) -> None:
        engine = TopIntradaySelectionEngine()
        risk_blocked = dict(valid_long_candidate, risk_status="REJECTED", risk_reason="Daily drawdown limit reached")
        res = engine.select([risk_blocked], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "RISK_CHECK_FAILED"
        assert "Daily drawdown limit reached" in res.rejections[0].reason_description

    def test_gate7_insufficient_predictive_edge_rejected(self, valid_long_candidate: dict, as_of_ts: str) -> None:
        engine = TopIntradaySelectionEngine()
        # long_success 0.45 < 0.50 threshold
        weak_prob = dict(valid_long_candidate, long_success=0.45, no_edge=0.35, short_success=0.20)
        res = engine.select([weak_prob], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert len(res.rejections) == 1
        assert res.rejections[0].reason_code == "INSUFFICIENT_PREDICTIVE_EDGE"


class TestSelectionRulesAndRanking:
    """Validate ranking, tie-breaking, non-forcing selection, and rank caps."""

    @pytest.fixture
    def as_of_ts(self) -> str:
        return "2026-10-28T04:30:00+00:00"

    def test_quality_over_quantity_zero_candidates(self, as_of_ts: str) -> None:
        observations = [
            {"symbol": "ITC", "timestamp": as_of_ts, "price": 450.0, "strategy": "NO_TRADE"},
            {"symbol": "HDFCBANK", "timestamp": as_of_ts, "price": 1650.0, "strategy": "NO_TRADE"},
        ]
        result = select_top_intraday_candidates(observations, as_of=as_of_ts)
        assert result.status == "NO_QUALIFIED_OPPORTUNITY"
        assert result.qualified_count == 0
        assert len(result.candidates) == 0
        assert len(result.rejections) == 2

    def test_quality_over_quantity_two_candidates_never_forces_three(self, as_of_ts: str) -> None:
        c1 = {
            "symbol": "RELIANCE",
            "timestamp": as_of_ts,
            "price": 2500.0,
            "strategy": "LONG",
            "risk_status": "APPROVED",
            "entry_reference": 2490.0,
            "stop_reference": 2470.0,
            "target_reference": 2540.0,
            "long_success": 0.70,
            "short_success": 0.10,
            "no_edge": 0.20,
        }
        c2 = {
            "symbol": "TCS",
            "timestamp": as_of_ts,
            "price": 3800.0,
            "strategy": "SHORT",
            "risk_status": "APPROVED",
            "entry_reference": 3810.0,
            "stop_reference": 3840.0,
            "target_reference": 3720.0,  # risk 30, reward 90 -> RR 3.00
            "long_success": 0.15,
            "short_success": 0.65,
            "no_edge": 0.20,
        }
        c3_unqualified = {
            "symbol": "ITC",
            "timestamp": as_of_ts,
            "price": 450.0,
            "strategy": "NO_TRADE",
        }
        result = select_top_intraday_candidates([c1, c2, c3_unqualified], as_of=as_of_ts)
        assert result.status == "QUALIFIED_PICKS_FOUND"
        assert result.qualified_count == 2
        assert len(result.candidates) == 2  # Exactly 2, never forced to 3!
        assert len(result.rejections) == 1
        assert result.rejections[0].symbol == "ITC"

    def test_ranking_cap_and_exclusion_tracking(self, as_of_ts: str) -> None:
        # Create 5 qualified candidates
        candidates = []
        for i, sym in enumerate(["RELIANCE", "TCS", "INFY", "BHARTIARTL", "LT"]):
            prob = 0.55 + (i * 0.05)  # INFY prob 0.65, BHARTIARTL 0.70, LT 0.75
            candidates.append({
                "symbol": sym,
                "timestamp": as_of_ts,
                "price": 1000.0 * (i + 1),
                "strategy": "LONG",
                "risk_status": "APPROVED",
                "entry_reference": 1000.0 * (i + 1),
                "stop_reference": 980.0 * (i + 1),
                "target_reference": 1050.0 * (i + 1),
                "long_success": prob,
                "short_success": 0.10,
                "no_edge": 0.20,
            })

        result = select_top_intraday_candidates(candidates, as_of=as_of_ts, max_candidates=3)
        assert result.qualified_count == 5
        assert len(result.candidates) == 3
        assert [c.rank for c in result.candidates] == [1, 2, 3]

        # Candidates 4 and 5 must be in rejections with RANK_CAP_EXCEEDED
        rank_capped = [r for r in result.rejections if r.reason_code == "RANK_CAP_EXCEEDED"]
        assert len(rank_capped) == 2
        for r in rank_capped:
            assert "only top 3 selections displayed" in r.reason_description

    def test_all_13_required_candidate_fields_present(self, as_of_ts: str) -> None:
        cand_dict = {
            "symbol": "RELIANCE",
            "timestamp": as_of_ts,
            "price": 2500.0,
            "strategy": "LONG",
            "risk_status": "APPROVED",
            "entry_reference": 2490.0,
            "stop_reference": 2470.0,
            "target_reference": 2540.0,
            "long_success": 0.68,
            "short_success": 0.12,
            "no_edge": 0.20,
            "confidence": 0.85,
            "prediction_model_version": "phase9-logistic-v1",
            "calibration_version": "cal-isotonic-v1",
        }
        res = select_top_intraday_candidates([cand_dict], as_of=as_of_ts)
        c = res.candidates[0]
        c_dict = c.as_dict()

        # Check all 13 required fields:
        assert c_dict["rank"] == 1
        assert c_dict["symbol"] == "RELIANCE"
        assert c_dict["company_name"] == "Reliance Industries Ltd"
        assert c_dict["direction"] == "LONG"
        assert "ranking_score" in c_dict and isinstance(c_dict["ranking_score"], float)
        assert "score_meaning" in c_dict and len(c_dict["score_meaning"]) > 10
        assert c_dict["probabilities"]["LONG_SUCCESS"] == 0.68
        assert c_dict["model_version"] == "phase9-logistic-v1"
        assert "selection_rationale" in c_dict and len(c_dict["selection_rationale"]) > 10
        assert c_dict["current_price"] == 2500.0
        assert c_dict["timestamp"] == as_of_ts
        assert c_dict["entry_price"] == 2490.0
        assert c_dict["stop_loss"] == 2470.0
        assert c_dict["target_price"] == 2540.0
        assert c_dict["risk_reward"] == 2.50
        assert c_dict["data_freshness"] == "LIVE_FRESH"
        assert c_dict["strategy_status"] == "BUY_SETUP"
        assert c_dict["risk_status"] == "APPROVED"

    def test_safety_observation_authority_preserved(self, as_of_ts: str) -> None:
        res = select_top_intraday_candidates([], as_of=as_of_ts)
        assert res.authority == "OBSERVATION_ONLY"


class TestQuantitativeScoringAndBoundaries:
    """Validate score boundaries, mathematical limits, and reproducibility."""

    @pytest.fixture
    def as_of_ts(self) -> str:
        return "2026-10-28T04:30:00+00:00"

    def test_score_strictly_bounded_in_unit_interval(self, as_of_ts: str) -> None:
        # Extreme max setup: P=1.0, RR=10.0, conf=1.0, regime=UP
        max_candidate = {
            "symbol": "RELIANCE",
            "timestamp": as_of_ts,
            "price": 2500.0,
            "strategy": "LONG",
            "risk_status": "APPROVED",
            "entry_reference": 2500.0,
            "stop_reference": 2400.0,
            "target_reference": 3500.0,  # 10R
            "long_success": 1.0,
            "short_success": 0.0,
            "no_edge": 0.0,
            "confidence": 1.0,
            "regime": "UPTREND",
        }
        res = select_top_intraday_candidates([max_candidate], as_of=as_of_ts)
        score = res.candidates[0].ranking_score
        assert 0.0 <= score <= 1.0
        assert score == 1.0  # All sub-scores saturate at 1.0, composite = 1.0

    def test_extreme_risk_reward_capped_at_one(self, as_of_ts: str) -> None:
        # Check that 10R and 3R produce identical S_rr sub-scores (capped at 1.0)
        c_3r = {
            "symbol": "RELIANCE",
            "timestamp": as_of_ts,
            "price": 2500.0,
            "strategy": "LONG",
            "risk_status": "APPROVED",
            "entry_reference": 2500.0,
            "stop_reference": 2400.0,
            "target_reference": 2800.0,  # 3.0R
            "long_success": 0.70,
            "short_success": 0.10,
            "no_edge": 0.20,
        }
        c_10r = dict(c_3r, target_reference=3500.0)  # 10.0R
        res_3r = select_top_intraday_candidates([c_3r], as_of=as_of_ts)
        res_10r = select_top_intraday_candidates([c_10r], as_of=as_of_ts)
        # Ranking score must be identical because S_rr is capped at 1.0 for RR >= 3.0R
        assert math.isclose(res_3r.candidates[0].ranking_score, res_10r.candidates[0].ranking_score, rel_tol=1e-5)

    def test_deterministic_reproducibility_under_permutation(self, as_of_ts: str) -> None:
        import random
        c1 = {
            "symbol": "RELIANCE",
            "timestamp": as_of_ts,
            "price": 2500.0,
            "strategy": "LONG",
            "risk_status": "APPROVED",
            "entry_reference": 2500.0,
            "stop_reference": 2480.0,
            "target_reference": 2550.0,
            "long_success": 0.75,
            "short_success": 0.10,
            "no_edge": 0.15,
        }
        c2 = {
            "symbol": "TCS",
            "timestamp": as_of_ts,
            "price": 3800.0,
            "strategy": "SHORT",
            "risk_status": "APPROVED",
            "entry_reference": 3800.0,
            "stop_reference": 3830.0,
            "target_reference": 3710.0,
            "long_success": 0.10,
            "short_success": 0.70,
            "no_edge": 0.20,
        }
        c3 = {
            "symbol": "INFY",
            "timestamp": as_of_ts,
            "price": 1800.0,
            "strategy": "LONG",
            "risk_status": "APPROVED",
            "entry_reference": 1800.0,
            "stop_reference": 1785.0,
            "target_reference": 1835.0,
            "long_success": 0.60,
            "short_success": 0.20,
            "no_edge": 0.20,
        }
        base_order = [c1, c2, c3]
        baseline = select_top_intraday_candidates(base_order, as_of=as_of_ts)
        expected_syms = [c.symbol for c in baseline.candidates]
        expected_scores = [c.ranking_score for c in baseline.candidates]

        # Run 10 permutations
        for seed in range(10):
            shuffled = list(base_order)
            random.Random(seed).shuffle(shuffled)
            res = select_top_intraday_candidates(shuffled, as_of=as_of_ts)
            assert [c.symbol for c in res.candidates] == expected_syms
            assert [c.ranking_score for c in res.candidates] == expected_scores

    def test_probability_mapping_long_vs_short(self, as_of_ts: str) -> None:
        # Verify SHORT uses short_success and LONG uses long_success
        short_setup = {
            "symbol": "TCS",
            "timestamp": as_of_ts,
            "price": 3800.0,
            "strategy": "SHORT",
            "risk_status": "APPROVED",
            "entry_reference": 3800.0,
            "stop_reference": 3820.0,
            "target_reference": 3740.0,  # 3.0R
            "long_success": 0.15,
            "short_success": 0.72,
            "no_edge": 0.13,
        }
        res = select_top_intraday_candidates([short_setup], as_of=as_of_ts)
        c = res.candidates[0]
        assert c.direction == "SHORT"
        assert c.probabilities["SHORT_SUCCESS"] == 0.72
        # Edge = 0.72 - 0.13 = 0.59
        assert "SHORT" in c.selection_rationale


class TestShortGeometryAndGateEdges:
    """Validate edge conditions for short geometry and gate rejections."""

    @pytest.fixture
    def as_of_ts(self) -> str:
        return "2026-10-28T04:30:00+00:00"

    def test_gate5_short_invalid_geometry_rejected(self, as_of_ts: str) -> None:
        # Invalid short: target > entry
        bad_short = {
            "symbol": "TCS",
            "timestamp": as_of_ts,
            "price": 3800.0,
            "strategy": "SHORT",
            "risk_status": "APPROVED",
            "entry_reference": 3800.0,
            "stop_reference": 3830.0,
            "target_reference": 3850.0,  # target above entry is invalid for short
            "long_success": 0.10,
            "short_success": 0.70,
            "no_edge": 0.20,
        }
        res = select_top_intraday_candidates([bad_short], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert res.rejections[0].reason_code == "INVALID_SHORT_GEOMETRY"

    def test_gate5_zero_risk_distance_rejected(self, as_of_ts: str) -> None:
        # stop == entry -> zero risk distance
        zero_risk = {
            "symbol": "RELIANCE",
            "timestamp": as_of_ts,
            "price": 2500.0,
            "strategy": "LONG",
            "risk_status": "APPROVED",
            "entry_reference": 2500.0,
            "stop_reference": 2500.0,  # same as entry
            "target_reference": 2550.0,
            "long_success": 0.70,
            "short_success": 0.10,
            "no_edge": 0.20,
        }
        res = select_top_intraday_candidates([zero_risk], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert res.rejections[0].reason_code == "INVALID_LONG_GEOMETRY"

    def test_gate6_risk_wait_status_rejected(self, as_of_ts: str) -> None:
        wait_risk = {
            "symbol": "RELIANCE",
            "timestamp": as_of_ts,
            "price": 2500.0,
            "strategy": "LONG",
            "risk_status": "WAIT",
            "risk_reason": "Waiting for morning volatility contraction",
            "entry_reference": 2500.0,
            "stop_reference": 2480.0,
            "target_reference": 2550.0,
            "long_success": 0.70,
            "short_success": 0.10,
            "no_edge": 0.20,
        }
        res = select_top_intraday_candidates([wait_risk], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert res.rejections[0].reason_code == "RISK_CHECK_FAILED"
        assert "WAIT" in res.rejections[0].reason_description

    def test_gate7_exact_neutral_equality_rejected(self, as_of_ts: str) -> None:
        # long_success == 0.50 and no_edge == 0.50 -> must be strictly greater than no_edge
        equal_edge = {
            "symbol": "RELIANCE",
            "timestamp": as_of_ts,
            "price": 2500.0,
            "strategy": "LONG",
            "risk_status": "APPROVED",
            "entry_reference": 2500.0,
            "stop_reference": 2480.0,
            "target_reference": 2550.0,
            "long_success": 0.50,
            "short_success": 0.00,
            "no_edge": 0.50,
        }
        res = select_top_intraday_candidates([equal_edge], as_of=as_of_ts)
        assert len(res.candidates) == 0
        assert res.rejections[0].reason_code == "INSUFFICIENT_PREDICTIVE_EDGE"


class TestDynamicRankingEvolution:
    """Validate how candidate ranking responds to dynamic market updates over time."""

    def test_candidate_overtake_ranking_change(self) -> None:
        t1 = "2026-10-28T04:30:00+00:00"
        t2 = "2026-10-28T04:35:00+00:00"

        # At t1: RELIANCE has 0.75 prob, TCS has 0.60 prob -> RELIANCE is rank 1
        obs_t1 = [
            {
                "symbol": "RELIANCE",
                "timestamp": t1,
                "price": 2500.0,
                "strategy": "LONG",
                "risk_status": "APPROVED",
                "entry_reference": 2500.0,
                "stop_reference": 2480.0,
                "target_reference": 2540.0,
                "long_success": 0.75,
                "short_success": 0.10,
                "no_edge": 0.15,
            },
            {
                "symbol": "TCS",
                "timestamp": t1,
                "price": 3800.0,
                "strategy": "SHORT",
                "risk_status": "APPROVED",
                "entry_reference": 3800.0,
                "stop_reference": 3820.0,
                "target_reference": 3750.0,
                "long_success": 0.15,
                "short_success": 0.60,
                "no_edge": 0.25,
            },
        ]
        res1 = select_top_intraday_candidates(obs_t1, as_of=t1)
        assert res1.candidates[0].symbol == "RELIANCE"
        assert res1.candidates[1].symbol == "TCS"

        # At t2: TCS probability surges to 0.85 with 3R target, RELIANCE probability drops to 0.55
        obs_t2 = [
            {
                "symbol": "RELIANCE",
                "timestamp": t2,
                "price": 2505.0,
                "strategy": "LONG",
                "risk_status": "APPROVED",
                "entry_reference": 2500.0,
                "stop_reference": 2480.0,
                "target_reference": 2540.0,
                "long_success": 0.55,
                "short_success": 0.20,
                "no_edge": 0.25,
            },
            {
                "symbol": "TCS",
                "timestamp": t2,
                "price": 3790.0,
                "strategy": "SHORT",
                "risk_status": "APPROVED",
                "entry_reference": 3790.0,
                "stop_reference": 3810.0,
                "target_reference": 3730.0,  # 3.0R
                "long_success": 0.05,
                "short_success": 0.85,
                "no_edge": 0.10,
            },
        ]
        res2 = select_top_intraday_candidates(obs_t2, as_of=t2)
        assert res2.candidates[0].symbol == "TCS"
        assert res2.candidates[1].symbol == "RELIANCE"
        assert res2.candidates[0].rank == 1
        assert res2.candidates[1].rank == 2


class TestGovernanceAndHoldoutProtection:
    """Verify that the engine adheres to all safety locks and holdout isolation."""

    def test_p4_holdout_guard_enforced(self) -> None:
        from candidate_improvement.holdout_guard import (
            HoldoutGuard,
            HoldoutViolationError,
            ResearchWorkflowMode,
            SEALED_HOLDOUT_PARTITION_ID,
            SEALED_HOLDOUT_START,
            SEALED_HOLDOUT_END,
        )
        meta = HoldoutGuard.get_holdout_seal_metadata()
        assert meta["status"] == "SEALED_PRISTINE"
        assert meta["sealed_partition_id"] == "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT"
        assert meta["enforcement_active"] is True

        # Any attempt to access P4 in optimization/discovery mode must raise HoldoutViolationError
        with pytest.raises(HoldoutViolationError, match="strictly prohibited"):
            HoldoutGuard.check_access(
                start=SEALED_HOLDOUT_START,
                end=SEALED_HOLDOUT_END,
                workflow_mode=ResearchWorkflowMode.OPTIMIZATION,
            )

    def test_broker_execution_locked(self) -> None:
        import os
        from trading.risk.engine import RiskConfig
        # Check environment variable and risk config invariants
        live_enabled = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
        assert live_enabled is False
        risk_cfg = RiskConfig(allow_resize=False)
        assert risk_cfg.allow_resize is False

