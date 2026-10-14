# STOCK_BOT V1 — Alignment & Acceptance Status

## Source of truth

The uploaded **STOCK_BOT V1 Final Trading Decision & Dashboard Roadmap** is the authoritative target. V1 is a recommendation-only trading desk: whole NSE universe → complete decision chain → one best valid setup or WAIT → dashboard → Vishal ACCEPT/REJECT → manual trade. Broker automation remains disabled. filecite not available in repository documentation; see project roadmap provided with this audit.

## Alignment audit

| V1 phase | Current implementation | Status |
|---|---|---|
| V1.1 Canonical Signal | `v1_signal/contracts.py` provides typed, immutable `V1SignalContract` with BUY/SELL/WAIT actions, directional levels, R:R validation, prediction evidence, strict validity bounds (`valid_until > ts`), explicit `wait_reasons`, `rejected_candidates`, `unavailable_evidence`, full subsystem provenance, and locked broker invariants | COMPLETED & VERIFIED |
| V1.2 Evidence Aggregation | Canonical adapter publishes research, technical, fundamental, market/sector and prediction evidence with explicit UNAVAILABLE states | ALIGNED |
| V1.3 Entry / SL / Target | RiskAssessment levels are propagated to the V1 contract; actionable signals enforce directional geometry and deterministic R:R | ALIGNED |
| V1.4 Final Ranking | Final candidate layer applies the explicit V1 hard-gate chain before ranking and ranks using scanner, prediction, market/sector, evidence, liquidity, R:R and normalized risk quality | ALIGNED |
| V1.5 Context Integration | Live decision retains Research, Fundamental, Market and Sector context; missing fundamental/sector data remains explicit | ALIGNED |
| V1.6 Full Chain | Whole-NSE candidates feed canonical Market → Analysis → Prediction → Strategy → Risk → Final Candidate | ALIGNED |
| V1.7 Dashboard | Dashboard exposes ranked setups, final candidate, canonical V1 signal and human review controls | ALIGNED |
| V1.8 5-minute Refresh | Live runtimes aggregate completed 5-minute candles and publish decision timestamp/valid-until | ALIGNED |
| V1.9 Validation | Explicit hard-gate, ranking, context-causality, and full repository regression completed (3,211 passed, 0 failed) | COMPLETED & VERIFIED |
| V1.10 Real-Market Acceptance | Offline acceptance validator (`scripts/accept_v1_real_market.py`) verified against captured real-market operator snapshots | COMPLETED & VERIFIED |
| V1.11 Production Freeze | Recommendation contract frozen, operating procedure published, broker locked | COMPLETED & FROZEN |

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

## Production Freeze Sign-Off (V1.11)

V1 is formally frozen as a recommendation-only trading desk under commit `af89378bdd7b9901c8b6165abb020315ee6b805d`.
- **Full Repository Test Suite**: 3,211 passed, 0 failed, 2 deselected.
- **Offline Snapshot Validation**: `scripts/accept_v1_real_market.py` verified PASS on captured operator snapshots.
- **Operating Procedure**: Documented in `docs/V1_PRODUCTION_OPERATING_PROCEDURE.md`.
- **Freeze Checklist**: Signed off in `docs/V1.11_PRODUCTION_FREEZE_CHECKLIST.md`.
- **Safety**: `BrokerLockGuard.assert_live_broker_locked()` actively enforced. Automated live broker execution is strictly prohibited in V1. Post-V1 autonomous trading (V1.2+) remains blocked until authorized.
