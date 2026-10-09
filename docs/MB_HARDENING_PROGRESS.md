# Market Bot Hardening Progress

Updated: 2026-10-09
Branch: `fix/market-bot-hardening-isolated`
Pull request: https://github.com/Vishal10052006/Stock_Bot/pull/184

## Scope and status

This work follows the MB-01–MB-23 source audit and implements the five recommended hardening tasks in order. The Market Bot remains descriptive-only and grants no trade or execution authority. This work is isolated from the divergent feature branch and targets current `main`.

| Task | Work completed in source | Verification status |
|---|---|---|
| MB-H01 — Evaluation and causal validation | Added explicit per-feature availability timestamp audit; clarified that timestamp ordering alone is not a leakage proof; added adversarial tests | CI passed on `d16f49df1ffdf9f77348b267a007d87ac99981ca`; re-running after subsequent readiness-gate fix |
| MB-H02 — Readiness evidence | Added operational evidence for freshness, coverage, monitoring, maximum age, and validation artifact identity; readiness fails closed when evidence is absent or the context is UNAVAILABLE | Added regression test for UNAVAILABLE context; latest commit requires CI verification |
| MB-H03 — Observability | Added component availability and source input counts to Market Bot telemetry; propagated these to central health metadata; partial/unavailable context maps to degraded/unhealthy health | CI passed on the prior hardening commit |
| MB-H04 — Point-in-time membership | Added schema, timestamp, symbol/sector, and duplicate-key checks before the causal cutoff | CI passed on the prior hardening commit; upstream historical membership authenticity remains external |
| MB-H05 — Reproducibility | Added versioned SHA-256 source and run fingerprints; attached them to MarketContext provenance | CI passed on the prior hardening commit; fingerprints do not prove source correctness |

## Additional review finding: readiness must reject UNAVAILABLE state

A source review found that the readiness report accepted any recognized availability label, including `UNAVAILABLE`, as sufficiently explicit. That could produce `ready_for_review=True` when all declared evidence flags were supplied even though the MarketContext itself was unavailable.

The readiness gate now distinguishes a valid availability vocabulary from usable context: `AVAILABLE` and `PARTIAL` may proceed to evidence review; `UNAVAILABLE` is rejected with an explicit reason. A regression test covers this case. This is review readiness only, never a release approval or trade authorization.

## CI evidence

For commit `d16f49df1ffdf9f77348b267a007d87ac99981ca`, GitHub Actions run `37877832334` (`market-bot-tests`) completed successfully:

- Market Bot tests: passed
- Phase 9 contract validation: passed
- Full repository regression: passed

The malformed-timestamp fixture was made compatible with Pandas 3 by assigning the intentionally malformed value through an object-typed Series. The successful workflow verified that the previous regression failure was resolved. The additional readiness-gate change and test are committed after that run and must pass a fresh CI run before this PR can be considered verified.

Other repository workflow results must be interpreted separately. GitHub Actions run `37878103788` (`STOCK_BOT V1 Validation`) failed before running its focused or full tests because `scripts/audit_v1_completion.py` is absent from the checked-out tree. The log reports a file-not-found error; the focused and full tests were skipped. This is a separate workflow/repository mismatch, not a failure in the Market Bot workflow. It should be addressed as a separate maintenance task rather than expanding this PR's scope.

## New/updated test coverage

- `tests/market_bot/test_evaluation_causality.py`
- `tests/market_bot/test_readiness_evidence.py`
- `tests/market_bot/test_sector_membership_validation.py`
- `tests/market_bot/test_fingerprints.py`
- Updated readiness and monitoring assertions in `tests/market_bot/test_market_bot.py`

## Important limitations

1. CI passing verifies the committed test suite, not every real-market data or production failure mode.
2. Availability audit trusts the supplied feature-availability timestamps; upstream truthfulness and feature-generation causality still require provenance and perturbation tests.
3. Readiness flags are evidence declarations, not independently verified facts. A passing report is review readiness only, never a release approval or trade authorization.
4. Membership validation confirms structural integrity, not historical truth. The upstream provider must supply authentic effective-time point-in-time membership.
5. Fingerprints identify the normalized source tables, versions, and selected configuration. They do not prove source correctness and should be treated as schema-versioned forensic identifiers.

## Required verification before declaring hardening complete

- Confirm the readiness-unavailable regression test passes in the fresh Market Bot workflow and full repository regression.
- Review PR #184's complete 14-file code scope (the progress document is tracked separately as documentation) and confirm intended changes.
- Resolve or explicitly waive the unrelated V1 workflow mismatch before treating repository-wide CI as entirely green.
- Keep the PR unmerged until review and repository-required checks are complete.

The PR remains a draft and unmerged. No live broker execution or autonomous trade authorization is introduced.
