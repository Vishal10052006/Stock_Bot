# STOCK_BOT Research Conclusion (2026-12-20)

Question: Does the Phase-8 baseline signal family (5-min NSE cash intraday, 40 causal features, regime filter) have positive net expectancy after realistic costs and manual-execution delay?

Answer: No evidence of edge. Rejected by the Edge Gate (rules v1, PROPOSED thresholds).

## Evidence
- 6,611 pre-risk OOS signals (2022-2026, 10 liquid symbols): gross forward return ~0 bps at all horizons (day-clustered |t| < 1.2).
- Manual-delay entries N=1,2,3 bars: ~0 bps gross vs ~18-30 bps modeled round-trip cost at 100k capital.
- Limit orders at signal close: adverse selection (filled trades lose, missed trades win).
- Edge Gate at N=2: 10 entries, net -114 INR/entry, null-control p = 0.52, state REJECTED.
- Ablation benchmark (~3,000 trades): gross -0.7 to -1.5 bps; placebo (100-bar shifted features) performs the same as the real model.
- Phase-9 logistic baseline: holdout log loss 1.56 vs ~1.07 for base-rate prediction; holdout is one afternoon (817 rows).

## Limitations
- 10 current large-cap symbols (survivorship).
- 5 PIT dates for the ML dataset.
- The OOS data was inspected repeatedly (not a pristine holdout).
- Slippage model parameters are uncalibrated to real fills.
- Phase-9 evaluation lacks the full metric set required by spec section 16.

## Decision
Do not trade this signal family. Keep the validation pipeline and the shadow ledger running as forward evidence. Any new hypothesis must be written down with pass/fail criteria BEFORE running, and evaluated on data not yet inspected.
