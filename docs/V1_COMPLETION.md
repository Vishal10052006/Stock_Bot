# STOCK_BOT V1 — Alignment & Acceptance Status

## Source of truth

The uploaded **STOCK_BOT V1 Final Trading Decision & Dashboard Roadmap** is the authoritative target. V1 is a recommendation-only trading desk: whole NSE universe → complete decision chain → one best valid setup or WAIT → dashboard → Vishal ACCEPT/REJECT → manual trade. Broker automation remains disabled. filecite not available in repository documentation; see project roadmap provided with this audit.

## Alignment audit

| V1 phase | Current implementation | Status |
|---|---|---|
| V1.1 Canonical Signal | `v1_signal/contracts.py` provides immutable BUY/SELL/WAIT, levels, R:R, confidence, valid-until, evidence and provenance | ALIGNED |
| V1.2 Evidence Aggregation | Canonical adapter publishes research, technical, fundamental, market/sector and prediction evidence with explicit UNAVAILABLE states | ALIGNED |
| V1.3 Entry / SL / Target | RiskAssessment levels are propagated to the V1 contract; actionable signals enforce directional geometry and deterministic R:R | ALIGNED |
| V1.4 Final Ranking | Final candidate layer hard-gates Strategy/Risk/Portfolio/Evidence and ranks using scanner, prediction, market/sector, evidence, liquidity, R:R and risk quality | ALIGNED |
| V1.5 Context Integration | Live decision retains Research, Fundamental, Market and Sector context; missing fundamental/sector data remains explicit | ALIGNED |
| V1.6 Full Chain | Whole-NSE candidates feed canonical Market → Analysis → Prediction → Strategy → Risk → Final Candidate | ALIGNED |
| V1.7 Dashboard | Dashboard exposes ranked setups, final candidate, canonical V1 signal and human review controls | ALIGNED |
| V1.8 5-minute Refresh | Live runtimes aggregate completed 5-minute candles and publish decision timestamp/valid-until | ALIGNED |
| V1.9 Validation | Unit/integration/regression coverage exists; this branch still requires the full local regression suite before freeze | PENDING FULL LOCAL REGRESSION |
| V1.10 Real-Market Acceptance | Upstox live market data and account endpoints are reachable, but current end-to-end validator remains BLOCKED until the local risk-context runtime consumes the same verified funds response and completes the full chain | PENDING |
| V1.11 Production Freeze | Must follow successful V1.9 + V1.10 acceptance | NOT STARTED |

## Critical conflicts corrected in this branch

1. Final candidate previously did not validate Entry/Stop/Target/R:R at the final gate. V1 hard gates now reject invalid geometry and incomplete levels.
2. Final ranking previously over-weighted constant Strategy/Risk scores. Ranking now includes liquidity and R:R while Risk approval remains a hard gate.
3. Multi-stock runtime previously treated presence of a portfolio payload as approval for every symbol. It now preserves per-symbol U07 approved/rejected status.
4. Successful live decisions previously dropped Sector/Fundamental context and risk version. They are now retained.
5. V1 contract now consumes authoritative RiskAssessment levels instead of relying only on Strategy placeholder references.
6. Dashboard review is restricted to the current final candidate; ACCEPT of WAIT is blocked.
7. Final handoff now requires observed causal risk context and exact Strategy/Prediction timestamp alignment.

## Safety boundary

- No broker order submission is introduced by these changes.
- V1 remains manual-review only.
- A critical gate failure produces WAIT / rejection.
- Missing portfolio approval is not converted into approval.
- Missing evidence is not fabricated.

## Current acceptance blocker

The latest local runtime still reports:

`Upstox read-only API HTTP 403 for /v3/user/get-funds-and-margin`

while the user's direct IPv4 curl to the same documented V3 endpoint returns HTTP 200. This is a runtime integration mismatch, not evidence that the account lacks funds. The validator must be rerun after synchronizing the local runtime environment/client behavior with the now-verified endpoint response.

## Next required engineering validation

Run the focused V1 tests, then the full repository regression suite, then the real-market V1.10 acceptance test. Do not mark V1.11 frozen until those gates are green.
