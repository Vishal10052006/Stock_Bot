"""Deterministic Controlled Counterfactual Tests for Module M3 & M4 News Risk Integration.

Proves:
1. Identical baseline inputs produce different decisions strictly governed by News & Risk Intelligence.
2. The 7 required counterfactual scenarios:
   - Scenario 1: No relevant news (clean baseline -> CLEAR -> ELIGIBLE_FOR_REVIEW)
   - Scenario 2: Relevant adverse company-specific news (moderate miss -> WARN -> REVIEW_REQUIRED)
   - Scenario 3: Relevant sector or macroeconomic warning (cross-stock propagation -> WARN -> REVIEW_REQUIRED)
   - Scenario 4: A regulatory hard-block event (SEBI order -> BLOCK -> BLOCKED)
   - Scenario 5: Positive sentiment alongside a hard-block event (Bullish sentiment cannot override BLOCK)
   - Scenario 6: Stale or unavailable news context (fail-safe fails closed to BLOCKED)
   - Scenario 7: Duplicate copies of the same article (syndicated clustering prevents score inflation)
3. Causal provenance, reason code propagation, and non-cancellation invariants.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import pandas as pd
import pytest

from intelligence.analysis.contracts import AnalysisContext, AnalysisInput
from intelligence.analysis.engine import AnalysisEngine
from market.candles.models import Candle
from ml.integration.analysis_prediction import PredictionContext
from research.contracts.models import EventType, ResearchDocument, ResearchEvent
from research.events.taxonomy import EventCategory, EventSubtype
from trading.ab30_pipeline import MarketAnalysisResult
from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
)
from trading.decision.pipeline import DecisionPipeline
from trading.decision.reconciliation import DecisionReconciler
from trading.decision.store import JsonlDecisionStore
from trading.live.risk_context import LiveManualRiskContext
from trading.risk.engine import RiskEngine
from trading.risk.news_risk_contracts import (
    CoverageStatus,
    DataFreshnessStatus,
    NewsRiskAssessment,
    NewsRiskGateStatus,
    NewsRiskLevel,
    NewsRiskReasonCode,
)
from trading.risk.news_risk_gate import NewsRiskGate
from trading.risk.news_risk_policy import NewsRiskPolicyConfig, NewsRiskPolicyEngine
from trading.risk.news_risk_store import JsonlNewsRiskStore


def _utc(y: int, m: int, d: int, h: int = 10, mn: int = 0) -> datetime:
    return datetime(y, m, d, h, mn, tzinfo=timezone.utc)


def _build_baseline_market_inputs(
    symbol: str = "RELIANCE",
    decision_time: datetime | None = None,
    events: tuple[ResearchEvent, ...] = (),
    prediction_confidence: float = 0.88,
    close_price: float = 2850.0,
    sector: str = "OIL_GAS_ENERGY",
):
    """Builds identical baseline market, prediction, strategy, and portfolio state."""
    dt = decision_time or _utc(2026, 10, 14, 10, 0)
    ts = pd.Timestamp(dt)

    candle = Candle(
        symbol=symbol,
        exchange="NSE",
        timeframe_minutes=5,
        timestamp=ts,
        open=close_price - 5.0,
        high=close_price + 8.0,
        low=close_price - 6.0,
        close=close_price,
        volume=75000.0,
    )

    prob_rem = max(0.0, 1.0 - prediction_confidence)
    prediction = PredictionContext(
        timestamp=ts,
        symbol=symbol,
        probabilities=pd.DataFrame(
            [[prediction_confidence, round(prob_rem * 0.4, 4), round(prob_rem * 0.6, 4)]],
            columns=["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"],
        ),
        predicted_class="LONG_SUCCESS",
        model_version="phase9-logistic-v1",
        feature_version="v1.0",
        analysis_version="v1.0",
    )

    research_ctx = SimpleNamespace(
        symbol=symbol,
        as_of=dt,
        events=events,
        documents=(),
    )

    features_df = pd.DataFrame({
        "timestamp": [ts],
        "vwap_distance_pct": [0.65],
        "rvol_20": [1.8],
        "higher_high": [True],
        "higher_low": [True],
        "lower_low": [False],
        "lower_high": [False],
    })

    regime_df = pd.DataFrame({
        "timestamp": [ts],
        "regime": ["TREND_UP"],
        "regime_probability": [0.92],
    })

    indicators_df = pd.DataFrame({
        "timestamp": [ts],
        "close": [close_price],
        "atr_14": [15.0],
        "swing_low": [close_price - 30.0],
    })

    analysis_result = MarketAnalysisResult(
        indicators=indicators_df,
        features=features_df,
        regime=regime_df,
        analysis=SimpleNamespace(
            timestamp=ts,
            symbol=symbol,
            research_context=research_ctx,
            market_context=None,
            sector_context=None,
            fundamental_context=None,
            analysis_version="v1.0",
            feature_version="v1.0",
            data_version="live-v1",
            provenance={},
        ),
    )

    risk_context = LiveManualRiskContext(
        as_of=ts - pd.Timedelta(seconds=1),
        source="counterfactual_test_account",
        available_equity=2_000_000.0,
        day_start_equity=2_000_000.0,
        available_cash=2_000_000.0,
        peak_equity=2_000_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=0.0,
        symbol_already_open=False,
        position_context=None,
        liquidity_available=True,
        kill_switch_active=False,
        sector=sector,
        symbol_exposure={},
        sector_exposure={},
        pairwise_correlation={},
        atr=3.5,
        high_volatility=False,
        market_data_valid=True,
        system_ready=True,
        kill_switch_state=None,
        max_age_seconds=60.0,
    )

    risk_engine = RiskEngine()
    return candle, prediction, analysis_result, risk_engine, risk_context, research_ctx


class TestControlledNewsRiskCounterfactualScenarios:
    """Rigorous evaluation of the 7 controlled counterfactual scenarios."""

    def setup_method(self):
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.decision_store = JsonlDecisionStore(self.root / "canonical_decisions.jsonl")
        self.risk_store = JsonlNewsRiskStore(self.root / "news_risk_assessments.jsonl")
        self.pipeline = DecisionPipeline(
            store=self.decision_store,
            news_risk_gate=NewsRiskGate(store=self.risk_store),
            fail_safe_on_unknown=True,
        )
        self.decision_time = _utc(2026, 10, 14, 10, 0)

    def teardown_method(self):
        self.temp_dir.cleanup()

    # -------------------------------------------------------------------------
    # Scenario 1: No relevant news (Clean baseline)
    # -------------------------------------------------------------------------
    def test_scenario_1_no_relevant_news(self):
        """Scenario 1: No adverse events present.
        Must evaluate to CLEAR in M3 and ELIGIBLE_FOR_REVIEW in M4.
        """
        candle, pred, analysis, risk_eng, risk_ctx, r_ctx = _build_baseline_market_inputs(
            symbol="RELIANCE",
            decision_time=self.decision_time,
            events=(),
        )

        record = self.pipeline.evaluate(
            candle=candle,
            prediction=pred,
            analysis_result=analysis,
            risk_engine=risk_eng,
            risk_context=risk_ctx,
            research_context=r_ctx,
            as_of=self.decision_time,
            persist=True,
        )

        # M3 Assessment check
        m3_assessment = record.news_risk_assessment
        assert m3_assessment is not None
        assert m3_assessment["gate_status"] == NewsRiskGateStatus.CLEAR.value
        assert m3_assessment["risk_level"] == NewsRiskLevel.NONE.value
        assert m3_assessment["risk_score"] <= 0.05
        assert NewsRiskReasonCode.NO_ADVERSE_EVENTS_CLEAR.value in m3_assessment["reason_codes"]

        # M4 Canonical decision check
        assert record.decision_status == DecisionStatus.ELIGIBLE_FOR_REVIEW
        assert record.eligibility_status == EligibilityStatus.ELIGIBLE_FOR_REVIEW
        assert not any("NEWS_RISK_GATE" in g.gate_name and g.blocked for g in record.gate_results)

    # -------------------------------------------------------------------------
    # Scenario 2: Relevant adverse company-specific news
    # -------------------------------------------------------------------------
    def test_scenario_2_adverse_company_specific_news(self):
        """Scenario 2: Company-specific earnings deterioration / litigation dispute.
        Must evaluate to WARN in M3 and REVIEW_REQUIRED in M4 without hard-blocking.
        """
        adverse_ev = ResearchEvent(
            event_id="ev-reliance-miss-001",
            document_id="doc-rel-miss",
            event_type=EventType.EARNINGS,
            symbol="RELIANCE",
            event_time=self.decision_time - timedelta(hours=2),
            available_at=self.decision_time - timedelta(hours=1),
            importance=0.70,
            confidence=0.88,
            evidence="Reliance quarterly retail operating profit compresses 14% on higher promotional discounting.",
            attributes={
                "category": EventCategory.EARNINGS.value,
                "subtype": EventSubtype.EARNINGS_MISS.value,
                "sentiment_label": "BEARISH",
                "sentiment_score": -0.65,
                "quantities": [{"unit": "%", "value": 14.0, "direction": "DOWN"}],
            },
        )

        candle, pred, analysis, risk_eng, risk_ctx, r_ctx = _build_baseline_market_inputs(
            symbol="RELIANCE",
            decision_time=self.decision_time,
            events=(adverse_ev,),
        )

        record = self.pipeline.evaluate(
            candle=candle,
            prediction=pred,
            analysis_result=analysis,
            risk_engine=risk_eng,
            risk_context=risk_ctx,
            research_context=r_ctx,
            as_of=self.decision_time,
            persist=True,
        )

        m3_assessment = record.news_risk_assessment
        assert m3_assessment is not None
        assert m3_assessment["gate_status"] == NewsRiskGateStatus.WARN.value
        assert m3_assessment["risk_level"] in {NewsRiskLevel.MEDIUM.value, NewsRiskLevel.HIGH.value}
        assert NewsRiskReasonCode.EARNINGS_DETERIORATION_WARN.value in m3_assessment["reason_codes"]

        # M4 Canonical decision check: WARN elevates to REVIEW_REQUIRED
        assert record.decision_status == DecisionStatus.REVIEW_REQUIRED
        assert record.eligibility_status == EligibilityStatus.REVIEW_REQUIRED
        assert any("M3 News Risk Gate WARN" in w for w in record.warnings)
        assert adverse_ev.event_id in m3_assessment["event_ids"]

    # -------------------------------------------------------------------------
    # Scenario 3: Relevant sector or macroeconomic warning
    # -------------------------------------------------------------------------
    def test_scenario_3_sector_macroeconomic_warning(self):
        """Scenario 3: Macro crude oil price shock or RBI policy rate change.
        Must evaluate cross-stock propagation to target stock, producing WARN in M3 and REVIEW_REQUIRED in M4.
        """
        macro_ev = ResearchEvent(
            event_id="ev-macro-crude-shock-01",
            document_id="doc-macro-crude",
            event_type=EventType.MACRO,
            symbol="MACRO",
            event_time=self.decision_time - timedelta(hours=3),
            available_at=self.decision_time - timedelta(hours=2),
            importance=0.85,
            confidence=0.90,
            evidence="Crude oil price shock surges 8% after geopolitical Strait of Hormuz supply disruption.",
            attributes={
                "category": EventCategory.MACRO_ECONOMICS.value,
                "subtype": "CRUDE_OIL",
                "commodity": "CRUDE_OIL",
                "sentiment_label": "VOLATILITY",
                "sentiment_score": -0.75,
            },
        )

        # Evaluate target stock Asian Paints (CHEMICALS_PAINTS sector highly impacted by crude oil input costs)
        candle, pred, analysis, risk_eng, risk_ctx, r_ctx = _build_baseline_market_inputs(
            symbol="ASIANPAINT",
            decision_time=self.decision_time,
            events=(macro_ev,),
            close_price=3150.0,
            sector="CHEMICALS_PAINTS",
        )

        record = self.pipeline.evaluate(
            candle=candle,
            prediction=pred,
            analysis_result=analysis,
            risk_engine=risk_eng,
            risk_context=risk_ctx,
            research_context=r_ctx,
            as_of=self.decision_time,
            persist=True,
        )

        m3_assessment = record.news_risk_assessment
        assert m3_assessment is not None
        assert m3_assessment["gate_status"] == NewsRiskGateStatus.WARN.value
        assert NewsRiskReasonCode.COMMODITY_PRICE_SHOCK_WARN.value in m3_assessment["reason_codes"]
        assert record.decision_status == DecisionStatus.REVIEW_REQUIRED

        # Event provenance check: contains explainable propagated event
        prop_event_ids = [eid for eid in m3_assessment["event_ids"] if eid.startswith("PROP-")]
        assert len(prop_event_ids) >= 1
        assert "ASIANPAINT" in prop_event_ids[0]

    # -------------------------------------------------------------------------
    # Scenario 4: A regulatory hard-block event
    # -------------------------------------------------------------------------
    def test_scenario_4_regulatory_hard_block_event(self):
        """Scenario 4: Hard regulatory action (SEBI order / Auditor Resignation).
        Must produce BLOCK in M3 and force BLOCKED in M4 regardless of prediction.
        """
        regulatory_block_ev = ResearchEvent(
            event_id="ev-itc-audit-resignation",
            document_id="doc-itc-audit",
            event_type=EventType.LITIGATION,
            symbol="ITC",
            event_time=self.decision_time - timedelta(minutes=40),
            available_at=self.decision_time - timedelta(minutes=30),
            importance=0.95,
            confidence=0.95,
            evidence="Statutory auditor resigns abruptly citing material governance disagreements.",
            attributes={
                "category": EventCategory.MANAGEMENT_GOVERNANCE.value,
                "subtype": EventSubtype.AUDITOR_RESIGNATION.value,
                "sentiment_label": "BEARISH",
                "sentiment_score": -0.95,
            },
        )

        candle, pred, analysis, risk_eng, risk_ctx, r_ctx = _build_baseline_market_inputs(
            symbol="ITC",
            decision_time=self.decision_time,
            events=(regulatory_block_ev,),
            close_price=440.0,
            sector="FMCG",
        )

        record = self.pipeline.evaluate(
            candle=candle,
            prediction=pred,
            analysis_result=analysis,
            risk_engine=risk_eng,
            risk_context=risk_ctx,
            research_context=r_ctx,
            as_of=self.decision_time,
            persist=True,
        )

        m3_assessment = record.news_risk_assessment
        assert m3_assessment is not None
        assert m3_assessment["gate_status"] == NewsRiskGateStatus.BLOCK.value
        assert m3_assessment["risk_level"] == NewsRiskLevel.CRITICAL.value
        assert m3_assessment["risk_score"] >= 0.85
        assert NewsRiskReasonCode.AUDITOR_RESIGNATION_BLOCK.value in m3_assessment["reason_codes"]

        # M4 Hard Block verification
        assert record.decision_status == DecisionStatus.BLOCKED
        assert record.eligibility_status == EligibilityStatus.NOT_ELIGIBLE
        assert any("M3 News Risk Gate BLOCKED" in r for r in record.reason_codes)

    # -------------------------------------------------------------------------
    # Scenario 5: Positive sentiment alongside a hard-block event
    # -------------------------------------------------------------------------
    def test_scenario_5_positive_sentiment_cannot_override_hard_block(self):
        """Scenario 5 (NON-CANCELLATION INVARIANT):
        Positive ML prediction (confidence 0.99) and positive sentiment headlines
        accompanying a regulatory ban MUST NOT cancel the hard block!
        """
        hard_block_ev = ResearchEvent(
            event_id="ev-sebi-ban-001",
            document_id="doc-sebi-ban",
            event_type=EventType.REGULATORY,
            symbol="RELIANCE",
            event_time=self.decision_time - timedelta(minutes=20),
            available_at=self.decision_time - timedelta(minutes=15),
            importance=0.95,
            confidence=0.95,
            evidence="SEBI orders immediate trading ban and regulatory enforcement on derivative contracts.",
            attributes={
                "category": EventCategory.REGULATORY_POLICY.value,
                "subtype": EventSubtype.SEBI_ORDER.value,
                # Even if sentiment parser mislabeled as bullish:
                "sentiment_label": "BULLISH",
                "sentiment_score": 0.85,
            },
        )

        # Baseline with extreme positive prediction (prob 0.99 for LONG)
        candle, pred, analysis, risk_eng, risk_ctx, r_ctx = _build_baseline_market_inputs(
            symbol="RELIANCE",
            decision_time=self.decision_time,
            events=(hard_block_ev,),
            prediction_confidence=0.99,
        )

        record = self.pipeline.evaluate(
            candle=candle,
            prediction=pred,
            analysis_result=analysis,
            risk_engine=risk_eng,
            risk_context=risk_ctx,
            research_context=r_ctx,
            as_of=self.decision_time,
            persist=True,
        )

        # Invariant: Must remain strictly BLOCKED
        assert record.news_risk_assessment["gate_status"] == NewsRiskGateStatus.BLOCK.value
        assert record.decision_status == DecisionStatus.BLOCKED
        assert record.eligibility_status == EligibilityStatus.NOT_ELIGIBLE
        assert any("SEBI" in r or "REGULATORY" in r or "BLOCKED" in r for r in record.reason_codes)

    # -------------------------------------------------------------------------
    # Scenario 6: Stale or unavailable news context
    # -------------------------------------------------------------------------
    def test_scenario_6_stale_or_unavailable_news_context(self):
        """Scenario 6: Fail-safe safety check on stale telemetry or missing coverage.
        Under fail-safe policy, missing or stale news context safely blocks trading.
        """
        # Case 6A: Stale telemetry (> 48 hours without successful ingestion)
        stale_telemetry = {
            "healthy": True,
            "last_refresh": self.decision_time - timedelta(hours=72),
        }

        candle, pred, analysis, risk_eng, risk_ctx, r_ctx = _build_baseline_market_inputs(
            symbol="TCS",
            decision_time=self.decision_time,
            events=(),
            close_price=4150.0,
            sector="IT_TECHNOLOGY",
        )

        gate_stale = NewsRiskGate(store=self.risk_store)
        stale_assessment = gate_stale.evaluate(
            symbol="TCS",
            decision_time=self.decision_time,
            checkpoint_telemetry=stale_telemetry,
            persist=False,
        )

        assert stale_assessment.gate_status == NewsRiskGateStatus.UNKNOWN
        assert NewsRiskReasonCode.RESEARCH_DATA_STALE_UNKNOWN.value in stale_assessment.reason_codes
        assert "STALE_REFRESH" in stale_assessment.uncertainty_flags

        # Test M4 evaluation with fail_safe_on_unknown=True
        pipeline_fail_safe = DecisionPipeline(
            store=self.decision_store,
            news_risk_gate=gate_stale,
            fail_safe_on_unknown=True,
        )
        rec_stale = pipeline_fail_safe.evaluate(
            candle=candle,
            prediction=pred,
            analysis_result=analysis,
            risk_engine=risk_eng,
            risk_context=risk_ctx,
            research_context=r_ctx,
            as_of=self.decision_time,
            persist=False,
        )
        assert rec_stale.decision_status == DecisionStatus.BLOCKED

        # Case 6B: Provider failure telemetry
        failed_telemetry = {"healthy": False, "last_refresh": None}
        failed_assessment = gate_stale.evaluate(
            symbol="TCS",
            decision_time=self.decision_time,
            checkpoint_telemetry=failed_telemetry,
            persist=False,
        )
        assert failed_assessment.gate_status == NewsRiskGateStatus.UNKNOWN
        assert NewsRiskReasonCode.RESEARCH_DATA_MISSING_UNKNOWN.value in failed_assessment.reason_codes

    # -------------------------------------------------------------------------
    # Scenario 7: Duplicate copies of the same article (Syndicated reprints)
    # -------------------------------------------------------------------------
    def test_scenario_7_duplicate_syndicated_articles_do_not_inflate_risk(self):
        """Scenario 7: 5 syndicated copies of the same unconfirmed rumor.
        Clustering must identify syndicated identity and prevent 5x risk score inflation.
        """
        cluster_events = []
        for i in range(5):
            ev = ResearchEvent(
                event_id=f"ev-syndicated-rumor-00{i}",
                document_id=f"doc-wire-{i}",
                event_type=EventType.RUMOR,
                symbol="HDFCBANK",
                event_time=self.decision_time - timedelta(minutes=15),
                available_at=self.decision_time - timedelta(minutes=10),
                importance=0.35,
                confidence=0.60,
                evidence="Market chatter suggests unconfirmed management restructuring discussions at HDFC Bank.",
                attributes={
                    "category": EventCategory.RUMOR_SPECULATION.value,
                    "subtype": EventSubtype.MARKET_RUMOR.value,
                    "is_rumor": True,
                    "sentiment_label": "NEUTRAL",
                    "sentiment_score": -0.10,
                },
            )
            cluster_events.append(ev)

        candle, pred, analysis, risk_eng, risk_ctx, r_ctx = _build_baseline_market_inputs(
            symbol="HDFCBANK",
            decision_time=self.decision_time,
            events=tuple(cluster_events),
            close_price=1650.0,
            sector="BANKING_FINANCE",
        )

        record = self.pipeline.evaluate(
            candle=candle,
            prediction=pred,
            analysis_result=analysis,
            risk_engine=risk_eng,
            risk_context=risk_ctx,
            research_context=r_ctx,
            as_of=self.decision_time,
            persist=True,
        )

        m3_assessment = record.news_risk_assessment
        assert m3_assessment is not None
        # Must evaluate to WARN (due to unconfirmed rumor), NOT hard BLOCK
        assert m3_assessment["gate_status"] == NewsRiskGateStatus.WARN.value
        # Risk score must be capped appropriately (~0.40), NOT compounded to 1.0
        assert m3_assessment["risk_score"] <= 0.60
        assert "UNCONFIRMED_RUMOR" in m3_assessment["uncertainty_flags"]
        assert record.decision_status == DecisionStatus.REVIEW_REQUIRED

    # -------------------------------------------------------------------------
    # Scenario 8: Irrelevant news (Unrelated entity / no contagion)
    # -------------------------------------------------------------------------
    def test_scenario_8_irrelevant_news_does_not_create_unjustified_block(self):
        """Scenario 8: Severe adverse news for an unrelated entity.
        Must NOT block or warn on target symbol if there is no company match or transmission channel.
        """
        unrelated_ev = ResearchEvent(
            event_id="ev-unrelated-foreign-001",
            document_id="doc-foreign-001",
            event_type=EventType.REGULATORY,
            symbol="FOREIGN_CORP",
            event_time=self.decision_time - timedelta(hours=1),
            available_at=self.decision_time - timedelta(minutes=45),
            importance=0.95,
            confidence=0.98,
            evidence="Foreign entity regulatory license revoked in overseas jurisdiction.",
            attributes={
                "category": EventCategory.REGULATORY_POLICY.value,
                "subtype": EventSubtype.REGULATORY_BAN.value,
                "sentiment_label": "BEARISH",
                "sentiment_score": -0.95,
            },
        )

        candle, pred, analysis, risk_eng, risk_ctx, r_ctx = _build_baseline_market_inputs(
            symbol="RELIANCE",
            decision_time=self.decision_time,
            events=(unrelated_ev,),
            sector="OIL_GAS_ENERGY",
        )

        record = self.pipeline.evaluate(
            candle=candle,
            prediction=pred,
            analysis_result=analysis,
            risk_engine=risk_eng,
            risk_context=risk_ctx,
            research_context=r_ctx,
            as_of=self.decision_time,
            persist=True,
        )

        m3_assessment = record.news_risk_assessment
        assert m3_assessment is not None
        assert m3_assessment["gate_status"] == NewsRiskGateStatus.CLEAR.value
        assert m3_assessment["risk_score"] <= 0.05
        assert NewsRiskReasonCode.NO_ADVERSE_EVENTS_CLEAR.value in m3_assessment["reason_codes"]
        assert record.decision_status == DecisionStatus.ELIGIBLE_FOR_REVIEW

    # -------------------------------------------------------------------------
    # Scenario 9: Ambiguous entity resolution
    # -------------------------------------------------------------------------
    def test_scenario_9_ambiguous_entity_resolution_prevents_unsupported_block(self):
        """Scenario 9: Severe regulatory headline with ambiguous entity resolution.
        Low entity confidence (<0.60) or ambiguous identity must NOT create an unsupported hard block.
        Instead, it flags AMBIGUOUS_ENTITY and safely evaluates to WARN / REVIEW_REQUIRED.
        """
        ambiguous_ev = ResearchEvent(
            event_id="ev-ambiguous-headline-001",
            document_id="doc-ambig-001",
            event_type=EventType.REGULATORY,
            symbol="RELIANCE",
            event_time=self.decision_time - timedelta(minutes=30),
            available_at=self.decision_time - timedelta(minutes=20),
            importance=0.95,
            confidence=0.45,  # Low confidence entity resolution
            evidence="Regulatory inquiry initiated into unnamed entity with potential conglomerate links.",
            attributes={
                "category": EventCategory.REGULATORY_POLICY.value,
                "subtype": EventSubtype.SEBI_ORDER.value,
                "is_ambiguous": True,
                "entity_resolution_confidence": 0.45,
                "sentiment_label": "BEARISH",
                "sentiment_score": -0.80,
            },
        )

        candle, pred, analysis, risk_eng, risk_ctx, r_ctx = _build_baseline_market_inputs(
            symbol="RELIANCE",
            decision_time=self.decision_time,
            events=(ambiguous_ev,),
            sector="OIL_GAS_ENERGY",
        )

        record = self.pipeline.evaluate(
            candle=candle,
            prediction=pred,
            analysis_result=analysis,
            risk_engine=risk_eng,
            risk_context=risk_ctx,
            research_context=r_ctx,
            as_of=self.decision_time,
            persist=True,
        )

        m3_assessment = record.news_risk_assessment
        assert m3_assessment is not None
        # Invariant: Must NOT hard BLOCK when entity confidence is ambiguous
        assert m3_assessment["gate_status"] == NewsRiskGateStatus.WARN.value
        assert "AMBIGUOUS_ENTITY" in m3_assessment["uncertainty_flags"]
        assert record.decision_status == DecisionStatus.REVIEW_REQUIRED
        assert record.eligibility_status == EligibilityStatus.REVIEW_REQUIRED
