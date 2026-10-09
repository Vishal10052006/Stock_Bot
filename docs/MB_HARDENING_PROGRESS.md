# STOCK_BOT — Market Bot Hardening and Final Readiness Progress

Updated: 2026-10-09
Canonical repository: `Vishal10052006/Stock_Bot`
Default branch: `main`
Market Bot hardening PR: https://github.com/Vishal10052006/Stock_Bot/pull/184
Merge commit: `c58901294f29c51697669eaed831daeda479ad09`

## Current disposition

Market Bot hardening PR #184 is MERGED into `main`. The earlier statements in this document saying that the PR is draft/unmerged are obsolete. The merge itself does not establish final STOCK_BOT/V1 readiness, profitability, or permission to trade.

The project is in final integration and operational-evidence review, not a green-light for live broker execution.

## Market Bot hardening delivered

| Task | Delivered | Known limitation |
|---|---|---|
| MB-H01 — Evaluation / causal validation | Per-feature availability timestamp audit; adversarial tests; clarified leakage-check scope | Audit trusts supplied availability timestamps; it is not a complete feature-generation leakage proof |
| MB-H02 — Readiness evidence | Freshness, coverage, monitoring, max-age and artifact identity fields; reject UNAVAILABLE contexts | Evidence flags are declarations and must be supported by real artifacts |
| MB-H03 — Observability | Component availability and source input counts propagated to health metadata | Verify telemetry is emitted by a live composed runtime |
| MB-H04 — PIT membership | Structural, timestamp, blank-field and duplicate-key validation | Does not prove the upstream historical membership source is authentic |
| MB-H05 — Reproducibility | Versioned SHA-256 source/run fingerprints in context provenance | Fingerprints identify normalized inputs/config, not source truth |

## Historical CI evidence (not post-merge verification)

For code/test commit `f6a033d64d9a1ba273e6bfbddffce6dedc0f2009`, recorded GitHub Actions results were:
- Market Bot workflow: PASS (Market Bot tests, Phase 9 contract validation, full repository regression).
- Backtesting Validation: PASS.
- Prediction Bot tests: PASS.
- Automation Control Plane: PASS.
- Execution Engine Production Validation: PASS.
- STOCK_BOT V1 Validation: FAIL before tests because `scripts/audit_v1_completion.py` was missing in that tested tree; the focused and full tests were skipped.

These results predate merge commit `c58901294f29c51697669eaed831daeda479ad09`. Do not represent them as a fresh post-merge full-suite result. A later change `9a6a40f3d05c333c14903084537e532ab6bb71d2` scopes V1 validation to actual V1 implementation changes, and `ba16d7804a8a1aeee69c2bc5d41c9ad71c22b812` further avoids running the V1 audit for generic monitoring changes. Their current run results still need verification.

## Final acceptance priorities

### P0 — repository and integration
1. Verify current `main` head and all post-merge GitHub Actions.
2. Run the full pytest suite on the exact current `main` SHA; record skipped tests and warnings.
3. Verify the V1 validation scope detector: generic monitoring-only changes should skip V1 audit; V1 code changes must fail clearly if required audit scripts/contracts are missing.
4. Run Market Bot tests and Phase 9 contract validation.
5. Run Prediction, Strategy, Risk, Execution, and Monitoring integration/readiness validators against current code and real evidence artifacts.
6. Exercise the full V1 chain: NSE universe → data quality → Research/Analysis/Market → Prediction → Strategy → Risk → final BUY/SELL/WAIT contract → dashboard/manual review.
7. Verify expiry, freshness, provenance, contradictory evidence, unavailable inputs, risk vetoes, and WAIT behavior.

### P0 — read-only live-market shadow acceptance
1. Configure the Upstox credential in the operator's local environment only; never commit, print, or paste it.
2. Verify market feed/session status, NSE universe coverage, completed candle timestamps, freshness, missing symbols, duplicates, provider errors, and rate-limit handling.
3. Run scanner and recommendation pipeline in read-only shadow/paper mode and save timestamped inputs, decisions, provenance and logs.
4. Verify a decision refresh does not treat an incomplete candle as final and each signal expires correctly.
5. Do not send live broker orders as part of acceptance.

The last supplied local run (2026-10-08) reported `READY: False`, `LIVE_LOCKED`, and 17 failed readiness gates. It also failed the NSE scan because `UPSTOX_ACCESS_TOKEN` was absent in that environment, and manual review because `--model-artifact` and `--model-sha256` were not provided. These are historical blockers and must be rechecked, not assumed current.

### P0 — Risk and Execution
- Verify the frozen policy is unchanged: 0.5% risk/trade, 1.5% daily loss, max 5 entries/day, max 3 simultaneous positions, 75% max gross exposure, min target 1.5R; resizing disabled by default.
- Exercise kill switch, risk rejection, invalid/stale authorization, duplicate submissions, partial fills, ambiguous timeouts, recovery and reconciliation.
- Confirm position state is derived from confirmed fills, and unknown broker state is reconciled before retry.
- Keep live execution fail-closed and disabled.

### P1 — empirical validation and learning governance
- Verify causal feature/label construction, leakage audits, chronological splits, OOS and walk-forward artifacts.
- Verify realistic costs/slippage, paper evidence and calibration semantics; do not describe rule confidence as calibrated probability.
- Run the Monitoring M-20..M-24 validator against the authoritative empirical paper artifact.
- Confirm learning candidates cannot self-promote or bypass human review.

## Monitoring empirical gate

Run in the repository environment:
```bash
PYTHONPATH="$PWD" python3 scripts/trading/validate_monitoring_completion.py
```
Default input: `data/paper/empirical_paper_report_v3.json`.

The gate must return PASS on a current, authentic empirical artifact before claiming M-24 empirical completion. A pass does not establish profitability or live-trading readiness.

## Safety and architecture invariants

- Pipeline: DATA → RESEARCH → ANALYSIS → MARKET UNDERSTANDING → PREDICTION → STRATEGY → RISK → EXECUTION → MONITORING → LEARNING.
- Market Bot remains descriptive-only; it does not decide trades, size positions, set stops/targets, approve risk or execute.
- Model ≠ Strategy ≠ Risk ≠ Execution.
- Missing/stale/future critical data fails closed; missing evidence is not fabricated.
- V1 is a recommendation and manual-review system. The human reviews ACCEPT/REJECT and executes manually.
- Live broker execution remains locked until all independently evidenced release gates are satisfied.

## Status language

Use separate statuses:
- IMPLEMENTED: source exists.
- TESTED: the specified test passed on an identified commit.
- OPERATIONALLY VERIFIED: real runtime evidence/artifacts demonstrate the behavior.
- RELEASE-READY: all defined acceptance gates pass and a human approves the release.

Do not promote one status to another without evidence. The final project target remains unverified until current post-merge regression, V1 integration, live-market shadow acceptance, empirical monitoring, and readiness gates have recorded results.
