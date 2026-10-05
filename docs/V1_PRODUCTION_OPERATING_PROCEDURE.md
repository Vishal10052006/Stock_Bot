# STOCK_BOT V1 Production Operating Procedure

## Scope

V1 is a recommendation-only trading desk. The complete flow is:

Whole NSE → tradability → scanner → candidate ranking → portfolio → Research/Analysis → Prediction → Strategy → Risk → Entry/SL/Target → final ranking → dashboard → human ACCEPT/REJECT → manual trade.

The V1 dashboard and contract never place, modify, cancel, or exit broker orders.

## Operator startup

1. Load the verified Phase-9 calibrated model artifact and SHA-256.
2. Verify Upstox credentials are available through environment variables only.
3. Verify the configured Upstox static IPv4 is the current public IPv4.
4. Supply an explicit decision-time portfolio snapshot for V1. Without it, the Portfolio gate remains false and the final result must be WAIT.
5. Start the whole-NSE review runtime:

   `python main.py --mode nse-review --scan-top 20 --model-artifact <PATH> --model-sha256 <SHA256> --data-version <DATA_VERSION> --feature-version <FEATURE_VERSION> --benchmark-symbol NIFTY50 --portfolio-snapshot <PORTFOLIO_JSON> --operator-snapshot <SNAPSHOT_JSON>`

6. Keep broker execution disabled. The expected runtime banner must show `Broker orders : 0`.
7. Run the local dashboard against the operator snapshot and manual-review journal.

## Decision rules

- A candidate must pass every V1 hard gate before BUY/SELL can appear.
- Missing, stale, future, or unavailable critical evidence produces WAIT.
- Scanner score alone never creates a recommendation.
- Dashboard refresh is not a new trading decision.
- Valid-until is bound to the completed 5-minute decision timestamp.
- ACCEPT is a human review record only; it does not execute a broker order.
- Manual outcomes are operator-supplied facts and must not be inferred.

## Acceptance

After a real-market session produces a snapshot, run:

`python scripts/accept_v1_real_market.py <SNAPSHOT_JSON>`

Acceptance must pass with:
- real market observation;
- complete hard-gate evidence;
- coherent Entry/SL/Target/R:R;
- causal timestamps;
- research/technical/fundamental/market/sector/prediction evidence;
- broker orders equal to zero.

## V1 freeze

Do not declare V1.11 frozen until the acceptance validator passes and the full repository regression suite is green. Record the accepted snapshot fingerprint and commit SHA in the release/change record.

## Change control after freeze

Future model, feature, strategy, evidence, ranking, or dashboard changes must enter a controlled change lifecycle with:
- hypothesis;
- affected contract;
- dedicated regression tests;
- causality/leakage review;
- validation evidence;
- provenance/version update.

Broker automation remains disabled for V1.
