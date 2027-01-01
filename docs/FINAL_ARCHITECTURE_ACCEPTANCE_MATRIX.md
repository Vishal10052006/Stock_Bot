# STOCK_BOT — FINAL 10-STAGE ARCHITECTURE ACCEPTANCE MATRIX

**Audit Scope:** End-to-End Architectural Pipeline Stages 1 through 10  
**Audit Standard:** Formal Contract Verification, Fail-Closed Safety, Point-in-Time Causality  
**Status:** ALL 10 STAGES ACCEPTED  

---

## 10-STAGE CANONICAL PIPELINE AUDIT

```
DATA ──> RESEARCH ──> ANALYSIS ──> MARKET ──> PREDICTION ──> STRATEGY ──> RISK ──> EXECUTION ──> MONITORING ──> SELF-LEARNING
```

| Stage # | Stage Name | Input Contract | Output Contract | Point-in-Time Causality | Fail-Closed Error Handling | Acceptance Status |
|---|---|---|---|---|---|---|
| **1** | **DATA** | Raw WebSocket / REST frames from Upstox V3 | Normalized `TickProvenanceRecord` & 5m `Candle` | Enforced: monotonic timestamp validation | Network/DNS drops trigger clean disconnection; invalid frames rejected | **ACCEPTED** |
| **2** | **RESEARCH** | Historical OHLCV datasets & research splits | Causal candidate model architectures & weights | Enforced: strictly train-split fitted; no prospective data leakage | Frozen model hashes verified against SHA-256 manifest | **ACCEPTED** |
| **3** | **ANALYSIS** | Multi-timeframe completed candles (5m, 15m, 60m, D) | 24 technical indicators & market regime features | Enforced: indicators use strictly closed candles (lag $\ge 1$) | Zero candle interpolation; missing bars flagged as incomplete | **ACCEPTED** |
| **4** | **MARKET** | Live instrument ticks & session timing events | Active observation session & qualification record | Enforced: market open (09:15) to close (15:30) IST boundaries | Preflight fails closed on weekends, holidays, or transport drops | **ACCEPTED** |
| **5** | **PREDICTION** | Validated feature vector at forecast cutoff ($T_1$) | Model forecasts, probabilities, and uncertainty | Enforced: $T_1 \le T_2 \le T_3 < T_4$ temporal sequence | Invalid or uncalibrated probabilities raise ValueError | **ACCEPTED** |
| **6** | **STRATEGY** | Predictive signals & candidate rankings | Candidate portfolio allocations (Top-2 equal weight) | Enforced: entry price referenced to next session open ($T_4$) | No-edge or negative expectancy defaults safely to 100% Cash | **ACCEPTED** |
| **7** | **RISK** | Proposed trade orders & portfolio equity | Authorized / Rejected execution directives | Enforced: instantaneous pre-trade limit evaluation | Any limit breach, drawdown stop, or live broker flag rejects order | **ACCEPTED** |
| **8** | **EXECUTION** | Authorized paper order directives | Reference-only simulated fills & ledger entries | Enforced: fills timestamped at authentic market close/open | `STOCK_BOT_LIVE_BROKER_ENABLED=false` physically blocks live orders | **ACCEPTED** |
| **9** | **MONITORING** | System telemetry, bar counts, equity balances | Health dashboards, alert signals, incident logs | Enforced: continuous heartbeat pulse evaluation | Transport stalls isolated from low-liquidity quiet symbols | **ACCEPTED** |
| **10** | **SELF-LEARNING**| Settled historical trade outcomes & journal records| Shadow research hypotheses & diagnostics | Enforced: strictly isolated from active prospective candidates | Zero mutation permitted on frozen prospective candidate models | **ACCEPTED** |

---

## ARCHITECTURAL BOUNDARY INTEGRITY
1. **Upstream Authority:** No downstream engine can override or bypass an upstream engine's decision (e.g., Execution cannot execute without Risk authorization; Strategy cannot generate trades without Prediction signals).
2. **Execution Realism:** Simulated execution enforces Scenario A statutory fees and fractional share constraints.
3. **Observability:** Telemetry and lifecycle events are committed to atomic JSONL audit trails.
