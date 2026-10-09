# Market Bot Hardening Progress

Updated: 2026-10-09
Branch: `fix/market-bot-hardening-isolated`
Pull request: https://github.com/Vishal10052006/Stock_Bot/pull/184

## Scope and status

This work follows the MB-01–MB-23 source audit and implements the five recommended hardening tasks in order. The Market Bot remains descriptive-only and grants no trade or execution authority. This work is isolated from the divergent feature branch and targets current `main`.

| Task | Work completed in source | Verification status |
|---|---|---|
| MB-H01 — Evaluation and causal validation | Added explicit per-feature availability timestamp audit; clarified that timestamp ordering alone is not a leakage proof; added adversarial tests | Fresh PR CI passed on readiness-fix commit `f6a033d64d9a1ba273e6bfbddffce6dedc0f2009` |
| MB-H02 — Readiness evidence | Added operational evidence for freshness, coverage, monitoring, maximum age, and validation artifact identity; readiness fails closed when evidence is absent or the context is UNAVAILABLE | Fresh CI passed, including the unavailable-context regression |
| MB-H03 — Observability | Added component availability and source input counts to Market Bot telemetry; propagated these to central health metadata; partial/unavailable context maps to degraded/unhealthy health | Fresh Market Bot and full-repository regression passed |
| MB-H04 — Point-in-time membership | Added schema, timestamp, symbol/sector, and duplicate-key checks before the causal cutoff | Fresh Market Bot and full-repository regression passed; upstream historical membership authenticity remains external |
| MB-H05 — Reproducibility | Added versioned SHA-256 source and run fingerprints; attached them to MarketContext provenance | Fresh Market Bot and full-repository regression passed; fingerprints do not prove source correctness |

## Additional review finding: readiness must reject UNAVAILABLE state

A source review found that the readiness report accepted any recognized availability label, including `UNAVAILABLE`, as sufficiently explicit. That could produce `ready_for_review=True` when all declared evidence flags were supplied even though the MarketContext itself was unavailable.

The readiness gate now distinguishes a valid availability vocabulary from usable context: `AVAILABLE` and `PARTIAL` may proceed to evidence review; `UNAVAILABLE` is rejected with an explicit reason. A regression test covers this case. This is review readiness only, never a release approval or trade authorization.

## CI evidence — latest code/test commit

GitHub Actions runs triggered for `f6a033d64d9a1ba273e6bfbddffce6dedc0f2009` completed:

- Market Bot workflow run `37878289472`: **success** — Market Bot tests, Phase 9 contract validation, and full repository regression all passed.
- Backtesting Validation run `37878289496`: **success** — Phase 12/Risk regression and full repository regression passed.
- Prediction Bot tests run `37878289522`: **success**.
- Automation Control Plane run `37878289526`: **success**.
- Execution Engine Production Validation run `37878289616`: **success** — certification matrix, Module 10 readiness audit, execution production validation, and full repository regression passed.
- STOCK_BOT V1 Validation run `37878289552`: **failure before tests**. The implementation-audit step invokes missing file `scripts/audit_v1_completion.py`; the log reports `[Errno 2] No such file or directory`. Focused and full tests were skipped by that workflow.

The V1 workflow failure is independent of the Market Bot test result and is not evidence of a Market Bot regression. It remains an outstanding repository maintenance item and should be fixed in a separate, scoped change rather than folded into this hardening PR.

## Code-scope review

Reviewed the 14 changed files in the isolated PR: evaluation, fingerprints, monitoring, orchestration, readiness, input validation, monitoring adapter, and the corresponding causal/readiness/fingerprint/membership tests, plus the two audit/progress documents. The changes remain descriptive and do not create orders, size positions, set stops/targets, approve risk, or authorize broker execution.

Review limitations retained deliberately:
- Availability auditing trusts the supplied per-feature availability timestamps; upstream truthfulness and feature-generation causality still require provenance and perturbation tests.
- Readiness flags are evidence declarations, not independently verified facts. A passing report is review readiness only, never release approval or trade authorization.
- Membership validation confirms structural integrity, not historical truth. The upstream provider must supply authentic effective-time point-in-time membership.
- Fingerprints identify normalized source tables, versions, and selected configuration. They do not prove source correctness and should be treated as schema-versioned forensic identifiers.
- CI passing verifies the committed test suite, not every real-market data or production failure mode.

## Remaining release conditions

1. Obtain human review of PR #184 and confirm the repository's required checks for the PR's current head.
2. Fix the missing V1 audit script/workflow mismatch in a separate maintenance change before describing all repository CI as green.
3. Keep this PR unmerged until review and required checks are complete.

The PR remains a draft and unmerged. No live broker execution or autonomous trade authorization is introduced.
