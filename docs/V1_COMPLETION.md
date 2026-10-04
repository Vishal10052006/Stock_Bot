# STOCK_BOT V1 — Completion Status

## Source of truth

V1 is the human-review target defined by `VERSION-1-TARGET.txt`:
Market Data -> Research/News + Analysis/Technical + Market/Sector -> Prediction
-> Strategy -> Risk Validation -> BUY/SELL/WAIT with Entry/SL/Target/R:R and
decision evidence -> Vishal review -> manual BUY/SELL.

## Software Definition of Done

| Requirement | Status |
|---|---|
| One canonical V1 signal contract | COMPLETE |
| BUY / SELL / WAIT | COMPLETE |
| Entry | COMPLETE |
| Stop Loss | COMPLETE |
| Target | COMPLETE |
| R:R | COMPLETE |
| Confidence / prediction evidence | COMPLETE |
| Valid-until timestamp | COMPLETE |
| News/research evidence | COMPLETE |
| Technical evidence | COMPLETE |
| Fundamental evidence | COMPLETE — observed when Analysis provides it; otherwise explicit UNAVAILABLE evidence |
| Market/sector evidence | COMPLETE — market and sector are represented separately; sector falls back to Market Bot sector state when available |
| Supporting factors | COMPLETE |
| Contradicting factors | COMPLETE |
| Risk conditions | COMPLETE |
| Full provenance/version lineage | COMPLETE |
| Causal timestamp validation | COMPLETE |
| Unit tests | COMPLETE |
| Integration test through existing pipeline | COMPLETE |
| Dashboard consumes the canonical contract | COMPLETE |
| No broker execution | COMPLETE |

## Manual-execution boundary

V1 is recommendation-only. The canonical contract is permanently marked
`MANUAL_REAL_MONEY_REVIEW` and `broker_execution=False`. The dashboard
supports ACCEPT/REJECT review and operator-supplied outcome evidence. It does
not submit broker orders.

## Important runtime data boundary

The V1 software contract now represents every required evidence category
without fabricating unavailable information. A production live session still
requires real point-in-time fundamental and sector sources to populate those
contexts with observed values. Missing evidence is surfaced as
`UNAVAILABLE`; it is never invented.

## Branch

Implementation branch: `feat/v1-complete-target`.

The branch contains the V1 evidence/provenance completion and regression tests.
