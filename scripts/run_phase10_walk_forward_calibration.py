"""Master runner for Phase 10: Multi-Period Walk-Forward Validation & Model Calibration.

Executes:
1. Dataset quality and leakage audit.
2. Multi-period rolling walk-forward validation across chronological Indian market sessions.
3. Multiclass calibration evaluation (Brier score, Log Loss, ECE, Reliability bins).
4. Out-of-sample M5 historical replay with realistic transaction costs and NewsRiskGate ablation.
5. Model Promotion Gate classification with strict human-in-the-loop governance.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from market.features.builder import FEATURE_COLUMNS
from ml.evaluation.promotion_gate import ModelPromotionGate, PromotionCriteria
from ml.evaluation.walk_forward import MultiPeriodWalkForwardValidator
from ml.integration.analysis_prediction import PredictionContext
from trading.replay import (
    HistoricalReplayDataLoader,
    HistoricalReplayEngine,
    ReplayConfig,
)


def _safe_float(val: Any) -> float:
    try:
        f = float(val)
        return 0.0 if not np.isfinite(f) else f
    except Exception:
        return 0.0


def main() -> int:
    dataset_path = Path("data/research/phase9_dataset_20260930T040535Z.parquet")
    candles_path = Path("data/research_archive/research_ohlcv_validation.parquet")

    if not dataset_path.exists():
        raise FileNotFoundError(f"Dataset missing: {dataset_path}")

    print("=" * 80)
    print("STOCK_BOT — PHASE 10: MULTI-PERIOD WALK-FORWARD VALIDATION & CALIBRATION")
    print("=" * 80)

    # -------------------------------------------------------------------------
    # 1. Dataset Quality & Leakage Audit
    # -------------------------------------------------------------------------
    print("\n--- 1. AUDITING DATASET QUALITY & LEAKAGE ---")
    df = pd.read_parquet(dataset_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    total_rows = len(df)
    unique_symbols = sorted(df["symbol"].astype(str).str.upper().unique())
    sessions = sorted(df["timestamp"].dt.date.unique())

    dup_count = int(df.duplicated(subset=["symbol", "timestamp"]).sum())
    missing_by_feature = {c: int(df[c].isna().sum()) for c in FEATURE_COLUMNS if df[c].isna().sum() > 0}
    label_dist = df["label"].value_counts().to_dict()

    print(f"Total Rows: {total_rows}")
    print(f"Unique Symbols ({len(unique_symbols)}): {unique_symbols[:10]}...")
    print(f"Independent Sessions ({len(sessions)}): {[str(s) for s in sessions]}")
    print(f"Duplicate (symbol, timestamp) count: {dup_count}")
    print(f"Label Distribution: {label_dist}")
    print(f"Features with missing values: {missing_by_feature}")

    # -------------------------------------------------------------------------
    # 2. Multi-Period Walk-Forward Validation & Calibration
    # -------------------------------------------------------------------------
    print("\n--- 2. RUNNING MULTI-PERIOD WALK-FORWARD VALIDATION ---")
    validator = MultiPeriodWalkForwardValidator(calibration_ratio=0.20, embargo_minutes=60)
    validation_report = validator.run_validation(str(dataset_path))

    print(f"\nGenerated {len(validation_report.splits)} Chronological Rolling Folds:")
    for s in validation_report.splits:
        print(f"  Fold {s.fold_index}: Train {[str(d) for d in s.train_dates]} ({s.train_rows}r) -> Val {s.val_date} ({s.val_rows}r) -> Test {s.test_date} ({s.test_rows}r)")

    print("\n--- Model Calibration & Performance Across Out-Of-Sample Folds ---")
    for m_name, metrics in validation_report.aggregate_summary.items():
        print(f"\nModel: {m_name}")
        print(f"  Weighted Brier Score: {metrics['weighted_brier_score']:.4f}")
        print(f"  Weighted Log Loss:    {metrics['weighted_log_loss']:.4f}")
        print(f"  Weighted ECE:         {metrics['weighted_ece']:.4f}")
        print(f"  Weighted Macro F1:    {metrics['weighted_macro_f1']:.4f}")
        print(f"  Abstention Rate:      {metrics['weighted_abstention_rate']:.4f}")

    # -------------------------------------------------------------------------
    # 3. Out-Of-Sample M5 Replay Simulation with Realistic Cost Modeling
    # -------------------------------------------------------------------------
    print("\n--- 3. EXECUTING M5 HISTORICAL REPLAY ON OUT-OF-SAMPLE TEST PERIOD ---")
    loader = HistoricalReplayDataLoader()
    replay_symbols = ("TCS", "HDFCBANK", "RELIANCE", "ITC")
    candles_by_symbol = loader.load_candles_from_parquet(candles_path, symbols=replay_symbols)

    replay_results: dict[str, Any] = {}
    if candles_by_symbol:
        # Replay Fold 3 test window: 2026-09-11
        # Convert local session start/end to UTC (09:15 to 15:30 IST is 03:45 to 10:00 UTC)
        r_start = datetime(2026, 9, 11, 3, 45, tzinfo=timezone.utc)
        r_end = datetime(2026, 9, 11, 9, 55, tzinfo=timezone.utc)

        # Build prediction map for out-of-sample test
        test_pred_map: dict[tuple[str, Any], PredictionContext] = {}
        fold_3_evals, fold_3_preds = validator.evaluate_fold(df, validation_report.splits[-1])
        for (sym, ts), p_df in fold_3_preds.items():
            pred_ctx = PredictionContext(
                timestamp=ts,
                symbol=sym,
                probabilities=p_df,
                predicted_class=str(p_df.iloc[0].idxmax()),
                model_version="phase9-logistic-v1",
                feature_version="v1.0",
                analysis_version="M5-v1.0",
            )
            test_pred_map[(sym, ts)] = pred_ctx

        # A. Replay with NewsRiskGate ENABLED
        cfg_news_on = ReplayConfig(
            replay_id="PHASE10_REPLAY_NEWS_ON",
            start_time=r_start,
            end_time=r_end,
            symbols=replay_symbols,
            initial_capital=500_000.0,
            slippage_bps=5.0,
            fee_bps=2.0,
            news_risk_enabled=True,
            fail_safe_on_unknown=True,
        )
        engine_news_on = HistoricalReplayEngine(
            config=cfg_news_on,
            candles_by_symbol=candles_by_symbol,
            predictions_by_symbol_and_time=test_pred_map,
        )
        res_news_on = engine_news_on.run()

        # B. Replay with NewsRiskGate DISABLED (Ablation)
        cfg_news_off = ReplayConfig(
            replay_id="PHASE10_REPLAY_NEWS_OFF",
            start_time=r_start,
            end_time=r_end,
            symbols=replay_symbols,
            initial_capital=500_000.0,
            slippage_bps=5.0,
            fee_bps=2.0,
            news_risk_enabled=False,
            fail_safe_on_unknown=True,
        )
        engine_news_off = HistoricalReplayEngine(
            config=cfg_news_off,
            candles_by_symbol=candles_by_symbol,
            predictions_by_symbol_and_time=test_pred_map,
        )
        res_news_off = engine_news_off.run()

        replay_results["news_risk_enabled"] = res_news_on.metrics.to_dict()
        replay_results["news_risk_disabled"] = res_news_off.metrics.to_dict()

        print("\nM5 Replay (News Risk Gate ON):")
        print(f"  Decisions Evaluated: {res_news_on.metrics.total_candidates_evaluated}")
        print(f"  Trades Executed:     {res_news_on.metrics.total_trades_count}")
        print(f"  Net PnL:             ₹{res_news_on.metrics.total_net_pnl:.2f}")
        print(f"  Win Rate:            {res_news_on.metrics.win_rate:.1f}%")
        print(f"  Max Drawdown:        {res_news_on.metrics.max_drawdown_pct:.2f}%")
        print(f"  Total Fees/Taxes:    ₹{res_news_on.metrics.total_fees:.2f}")
        print(f"  Total Slippage:      ₹{res_news_on.metrics.total_slippage:.2f}")

        print("\nM5 Replay (News Risk Gate OFF — Ablation):")
        print(f"  Decisions Evaluated: {res_news_off.metrics.total_candidates_evaluated}")
        print(f"  Trades Executed:     {res_news_off.metrics.total_trades_count}")
        print(f"  Net PnL:             ₹{res_news_off.metrics.total_net_pnl:.2f}")
        print(f"  Max Drawdown:        {res_news_off.metrics.max_drawdown_pct:.2f}%")
    else:
        print("Candle archive unavailable for M5 replay.")
        res_news_on = None

    # -------------------------------------------------------------------------
    # 4. Model Promotion Gate Evaluation
    # -------------------------------------------------------------------------
    print("\n--- 4. EVALUATING MODEL PROMOTION GATE ---")
    gate = ModelPromotionGate(PromotionCriteria(min_total_test_samples=1000, min_evaluation_periods=3))
    promotion_report = gate.evaluate(
        validation_report,
        candidate_model_key="random_forest_calibrated",
        baseline_model_key="phase9_logistic_calibrated",
        replay_result=res_news_on,
    )

    print(f"Candidate Model:    {promotion_report.candidate_version}")
    print(f"Baseline Model:     {promotion_report.baseline_version}")
    print(f"Promotion Status:   {promotion_report.status.value}")
    print(f"Passed Checks ({len(promotion_report.passed_checks)}):")
    for pc in promotion_report.passed_checks:
        print(f"  ✅ {pc}")
    print(f"Failed Checks ({len(promotion_report.failed_checks)}):")
    for fc in promotion_report.failed_checks:
        print(f"  ❌ {fc}")
    print(f"Operator Directive: {promotion_report.operator_action_required}")

    # -------------------------------------------------------------------------
    # 5. Persist Phase 10 Artifact
    # -------------------------------------------------------------------------
    output_path = Path("data/research/phase10_walk_forward_validation_report.json")
    final_output = {
        "metadata": {
            "title": "Phase 10: Multi-Period Walk-Forward Validation & Model Calibration",
            "executed_at_utc": datetime.now(timezone.utc).isoformat(),
            "production_champion": "phase9-logistic-v1",
            "production_artifact": "data/models/phase9/phase9_logistic_v1.pkl",
            "live_locked": True,
            "authority_mode": "MANUAL_REAL_MONEY_REVIEW",
        },
        "dataset_audit": {
            "total_rows": total_rows,
            "unique_symbols": unique_symbols,
            "sessions": [str(s) for s in sessions],
            "duplicates": dup_count,
            "label_distribution": label_dist,
            "missing_values": missing_by_feature,
        },
        "walk_forward_validation": validation_report.to_dict(),
        "replay_simulation": replay_results,
        "promotion_gate": promotion_report.to_dict(),
    }

    output_path.write_text(json.dumps(final_output, indent=2, default=str), encoding="utf-8")
    print(f"\nPhase 10 report persisted to: {output_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
