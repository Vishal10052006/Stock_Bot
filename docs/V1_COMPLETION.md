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
| V1.9 Validation | Explicit hard-gate, ranking, context-causality and dashboard-gate diagnostics are now wired; full local regression is still required | PENDING FULL LOCAL REGRESSION |
| V1.10 Real-Market Acceptance | Direct IPv4 Upstox Funds V3 endpoint is verified HTTP 200; end-to-end validator still needs a fresh local rerun and complete whole-NSE acceptance evidence | PENDING |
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

The manual IPv4 Funds V3 check is now verified HTTP 200. The remaining blocker is therefore **end-to-end runtime acceptance evidence**, not the funds endpoint itself. The local live-review validator and then the whole-NSE V1.10 path must be rerun against the current code before V1.10 can be marked PASS.

## Alignment corrections added by this audit

- Added an explicit immutable V1 hard-gate report covering Tradable, Data Fresh, Causal, Research Valid, Analysis Valid, Prediction Valid, Strategy Approved, Risk Approved, Portfolio Approved, Entry/SL/Target Valid and R:R Valid.
- Routed the NSE final handoff through that gate report; any failed critical gate remains WAIT.
- Persisted the gate report in the canonical V1 signal and final-candidate dashboard payload.
- Validated all final-ranking weights, including Market/Sector, and made ranking context fail-closed rather than silently scoring unavailable inputs.
- Replaced constant Risk quality scoring with a deterministic approved/resized quality signal.
- Anchored sector scanning to an explicit decision-time date parameter.
- Added a static V1 alignment diagnostic at `scripts/audit_v1_alignment.py`.
- Marked legacy `trading/decision_chain.py` / paper paths as non-V1 authorities; V1 real-money flow uses the canonical live Risk path.
- Dashboard now exposes explicit hard-gate status and decision/valid-until timestamps.
- Static alignment diagnostic now recognizes the explicit V1 hard-gate contract and the fail-closed final ranking boundary.

## Next required engineering validation

Run the focused V1 tests, then the full repository regression suite, then the real-market V1.10 acceptance test. Do not mark V1.11 frozen until those gates are green.
