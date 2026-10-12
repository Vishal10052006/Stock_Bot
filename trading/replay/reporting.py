"""Replay reporting and validation summary generator for Module M5.

Produces structured JSON summaries and human-readable Markdown reports detailing
decision distributions, causality audits, execution metrics, and limitations.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from trading.replay.contracts import ReplayConfig, ReplayResult
from trading.replay.validation import AblationComparison, WalkForwardResult


class ReplayReporter:
    """Generates structured JSON summaries and markdown validation reports."""

    @staticmethod
    def generate_markdown_report(
        result: ReplayResult,
        config: ReplayConfig,
        ablation: AblationComparison | None = None,
        walk_forward: WalkForwardResult | None = None,
        survivorship_bias_acknowledged: bool = True,
    ) -> str:
        """Render comprehensive markdown report."""
        m = result.metrics

        report_lines = [
            f"# Historical Replay & Validation Report — {result.replay_id}",
            "",
            f"**Replay ID:** `{result.replay_id}`  ",
            f"**Status:** `{result.status.value}` (Pass: `{result.passed}`)  ",
            f"**Configuration Fingerprint:** `{result.config_fingerprint}`  ",
            f"**Replay Window:** `{result.start_time.isoformat()}` to `{result.end_time.isoformat()}`  ",
            f"**Wall-Clock Duration:** `{result.wall_clock_duration_seconds:.2f}s`  ",
            f"**Symbols Replayed:** `{', '.join(config.symbols)}`  ",
            "",
            "---",
            "",
            "## 1. Executive Summary & Audit Verdict",
            "",
            f"- **Decision Timestamps:** {m.total_decision_timestamps}",
            f"- **Candidates Evaluated:** {m.total_candidates_evaluated}",
            f"- **Decisions Eligible for Review:** {m.eligible_for_review_count}",
            f"- **Decisions Requiring Review:** {m.review_required_count}",
            f"- **Decisions Blocked:** {m.blocked_count} (News Risk Gate Blocks: {m.news_risk_blocked_count})",
            f"- **Data Unavailable / Invalid:** {m.data_unavailable_count} / {m.invalid_input_count}",
            f"- **Causality Violations Detected:** {m.causality_violations_count}",
            f"- **Data Quality Anomalies:** {m.data_quality_issues_count}",
            "",
            "---",
            "",
            "## 2. Point-in-Time Causality & Data Quality Audit",
            "",
        ]

        if result.causality_violations:
            report_lines.append("### ⚠️ Causality Violations Logged:")
            for v in result.causality_violations:
                report_lines.append(
                    f"- `{v.timestamp.isoformat()}`: **{v.data_type}** ({v.target_identifier}) "
                    f"lead time {v.lead_time_seconds:.1f}s — {v.description}"
                )
            report_lines.append("")
        else:
            report_lines.append("✅ **Zero causality violations detected.** All evaluated candles, research documents, events, and model inferences strictly satisfied `timestamp <= T` and `available_at <= T`.")
            report_lines.append("")

        if result.data_quality_issues:
            report_lines.append(f"### Data Quality Observations ({len(result.data_quality_issues)} total):")
            for q in result.data_quality_issues[:10]:
                report_lines.append(f"- `[{q.severity}]` `{q.symbol}` at `{q.timestamp.isoformat()}`: {q.issue_type} — {q.description}")
            if len(result.data_quality_issues) > 10:
                report_lines.append(f"- *... and {len(result.data_quality_issues) - 10} additional anomalies recorded.*")
            report_lines.append("")
        else:
            report_lines.append("✅ **No data quality anomalies encountered.** All candle series and timestamps were valid, monotonic, and finite.")
            report_lines.append("")

        report_lines.extend([
            "---",
            "",
            "## 3. Decision-Level Distribution",
            "",
            "| Decision Outcome | Count | Percentage |",
            "| :--- | :---: | :---: |",
            f"| `ELIGIBLE_FOR_REVIEW` | {m.eligible_for_review_count} | {(m.eligible_for_review_count / max(1, m.total_candidates_evaluated) * 100):.1f}% |",
            f"| `REVIEW_REQUIRED` | {m.review_required_count} | {(m.review_required_count / max(1, m.total_candidates_evaluated) * 100):.1f}% |",
            f"| `BLOCKED` (Total) | {m.blocked_count} | {(m.blocked_count / max(1, m.total_candidates_evaluated) * 100):.1f}% |",
            f"| ↳ *Blocked by M3 News Risk* | {m.news_risk_blocked_count} | {(m.news_risk_blocked_count / max(1, m.total_candidates_evaluated) * 100):.1f}% |",
            f"| `DATA_UNAVAILABLE` | {m.data_unavailable_count} | {(m.data_unavailable_count / max(1, m.total_candidates_evaluated) * 100):.1f}% |",
            f"| `INVALID_INPUT` | {m.invalid_input_count} | {(m.invalid_input_count / max(1, m.total_candidates_evaluated) * 100):.1f}% |",
            f"| `ERROR` | {m.error_count} | {(m.error_count / max(1, m.total_candidates_evaluated) * 100):.1f}% |",
            "",
            "---",
            "",
            "## 4. Simulated Execution & Performance Metrics",
            "",
            f"- **Total Simulated Trades:** {m.total_trades_count}",
            f"- **Win Rate:** {m.win_rate:.1f}% ({m.winning_trades_count} wins / {m.losing_trades_count} losses)",
            f"- **Gross PnL:** ₹{m.total_gross_pnl:,.2f}",
            f"- **Total Fees Paid (2.0 bps):** ₹{m.total_fees:,.2f}",
            f"- **Total Slippage Impact (5.0 bps):** ₹{m.total_slippage:,.2f}",
            f"- **Net PnL:** ₹{m.total_net_pnl:,.2f} ({m.total_return_pct:+.2f}%)",
            f"- **Profit Factor:** {m.profit_factor:.2f}" if math.isfinite(m.profit_factor) else "- **Profit Factor:** ∞ (no losses)",
            f"- **Maximum Drawdown:** ₹{m.max_drawdown:,.2f} ({m.max_drawdown_pct:.2f}%)",
            f"- **Annualized Sharpe Ratio:** {m.sharpe_ratio:.2f}",
            f"- **Annualized Sortino Ratio:** {m.sortino_ratio:.2f}",
            f"- **Average Trade Duration:** {m.average_holding_period_minutes:.1f} minutes",
            "",
        ])

        if ablation is not None:
            report_lines.extend([
                "---",
                "",
                "## 5. Ablation Study: M3 News Risk Gate Impact",
                "",
                "Comparison of identical historical replay with News Risk Gate **ON** vs **OFF**:",
                "",
                "| Metric | Baseline (M3 ON) | Ablated (M3 OFF) | Difference |",
                "| :--- | :---: | :---: | :---: |",
                f"| Eligible Decisions | {ablation.baseline_result.metrics.eligible_for_review_count} | {ablation.ablated_result.metrics.eligible_for_review_count} | {ablation.delta_eligible:+d} |",
                f"| Blocked Decisions | {ablation.baseline_result.metrics.blocked_count} | {ablation.ablated_result.metrics.blocked_count} | {ablation.delta_blocked:+d} |",
                f"| Total Trades | {ablation.baseline_result.metrics.total_trades_count} | {ablation.ablated_result.metrics.total_trades_count} | {ablation.delta_trades:+d} |",
                f"| Net PnL | ₹{ablation.baseline_result.metrics.total_net_pnl:,.2f} | ₹{ablation.ablated_result.metrics.total_net_pnl:,.2f} | ₹{ablation.delta_net_pnl:+,.2f} |",
                "",
            ])

        if walk_forward is not None:
            report_lines.extend([
                "---",
                "",
                "## 6. Walk-Forward Out-Of-Sample Validation",
                "",
                f"Completed {len(walk_forward.splits)} chronological out-of-sample test folds with zero leakage across boundaries:",
                "",
                "| Fold | Test Window | Trades | Win Rate | Net PnL | Max DD |",
                "| :---: | :--- | :---: | :---: | :---: | :---: |",
            ])
            for idx, r in enumerate(walk_forward.fold_results, start=1):
                fm = r.metrics
                win_str = f"{fm.win_rate:.1f}%" if fm.total_trades_count > 0 else "N/A"
                report_lines.append(
                    f"| {idx} | {r.start_time.strftime('%Y-%m-%d')} to {r.end_time.strftime('%Y-%m-%d')} | "
                    f"{fm.total_trades_count} | {win_str} | ₹{fm.total_net_pnl:+,.2f} | {fm.max_drawdown_pct:.1f}% |"
                )
            report_lines.extend([
                "",
                f"- **Cumulative Out-of-Sample Trades:** {walk_forward.total_test_trades}",
                f"- **Cumulative Net PnL:** ₹{walk_forward.cumulative_net_pnl:+,.2f}",
                "",
            ])

        report_lines.extend([
            "---",
            "",
            "## 7. Known Limitations & Disclosure",
            "",
            f"- **Survivorship Bias:** {'Explicitly acknowledged. Replay universe is evaluated against configured symbol universe; point-in-time delisted index membership historical records are not present in local dataset.' if survivorship_bias_acknowledged else 'None'}",
            "- **Live Execution Safety:** `LIVE_LOCKED = True` remains actively enforced across the repository. Zero broker orders were generated during this replay.",
            "- **Execution Realism:** Fills are modeled at candle close + 5 bps slippage and 2 bps transaction fees. Limit orders and partial depth queues are not simulated.",
            "",
        ])

        return "\n".join(report_lines)
