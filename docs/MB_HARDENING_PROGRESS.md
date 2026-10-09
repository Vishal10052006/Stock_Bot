# Market Bot Hardening Progress

Updated: 2026-10-09
Branch: `feat/u09-whole-nse-v1-dashboard`

## Scope and status

This work follows the MB-01–MB-23 source audit and implements the five recommended hardening tasks in order. The Market Bot remains descriptive-only and grants no trade or execution authority.

| Task | Work completed in source | Verification status |
|---|---|---|
| MB-H01 — Evaluation and causal validation | Added explicit per-feature availability timestamp audit; clarified that timestamp ordering alone is not a leakage proof; added adversarial tests | Files committed and fetched back from GitHub. Tests not executed in this environment |
| MB-H02 — Readiness evidence | Added explicit operational evidence for freshness, coverage, monitoring, maximum age, and validation artifact identity; readiness fails closed when evidence is absent | Files committed. Tests not executed |
| MB-H03 — Observability | Added component availability and source input counts to Market Bot telemetry; propagated these to central health metadata; partial/unavailable context maps to degraded/unhealthy health | Files committed. Tests not executed |
| MB-H04 — Point-in-time membership | Added schema, timestamp, symbol/sector, and duplicate-key checks before the causal cutoff | Files committed. Tests not executed |
| MB-H05 — Reproducibility | Added versioned SHA-256 source and run fingerprints; attached them to MarketContext provenance | Files committed. Tests not executed |

## New/updated test coverage

- `tests/market_bot/test_evaluation_causality.py`
- `tests/market_bot/test_readiness_evidence.py`
- `tests/market_bot/test_sector_membership_validation.py`
- `tests/market_bot/test_fingerprints.py`
- Updated readiness and monitoring assertions in `tests/market_bot/test_market_bot.py`

## Important limitations

1. GitHub source inspection and successful commits are not equivalent to executing tests. No pytest result is claimed.
2. Availability audit trusts the supplied feature-availability timestamps; upstream truthfulness and feature-generation causality still require provenance and perturbation tests.
3. Readiness flags are evidence declarations, not independently verified facts. A passing report is review readiness only, never a release approval or trade authorization.
4. Membership validation confirms structural integrity, not historical truth. The upstream provider must supply authentic effective-time point-in-time membership.
5. Fingerprints identify the normalized source tables, versions, and selected configuration. They do not prove source correctness and should be treated as schema-versioned forensic identifiers.

## Required verification before declaring hardening complete

Run in a checked-out repository with project dependencies:

```bash
python -m pytest tests/market_bot/test_evaluation_causality.py tests/market_bot/test_readiness_evidence.py tests/market_bot/test_sector_membership_validation.py tests/market_bot/test_fingerprints.py tests/market_bot/test_market_bot.py tests/market_bot/test_mb00_mb23.py -q
python -m pytest -q
```

The `.github/workflows/market-bot.yml` workflow now includes `feat/u09-whole-nse-v1-dashboard` in its push branch filter, so the dedicated Market Bot suite, Phase 9 contract validation, and full regression should run for subsequent pushes on this branch. At the time of this update, GitHub status/workflow-run APIs returned no check results for the latest commit; treat CI as pending/unverified, not passed.

A draft PR was briefly opened to trigger review checks, then closed without merging after compare inspection showed the feature branch is 164 commits ahead and 46 behind `main`, with unrelated changes in the aggregate diff. Do not merge that broad PR. Create an isolated branch based on an appropriate current base before proposing a reviewable PR.
