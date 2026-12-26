# Controlled Observation Qualification Protocol

**Version:** 1.0.0  
**Effective Date:** 2026-10-31  
**Authority:** Principal Quantitative Trading Systems Reliability Engineer & Operations Auditor  
**Scope:** Multi-Session Sustained Reliability Qualification for STOCK_BOT  
**Execution Authority:** `OBSERVATION_ONLY`  
**Live Broker Order Dispatch:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Permanently Locked)

---

## 1. Executive Protocol Objective

This protocol governs the deterministic, auditable, and fail-closed qualification of STOCK_BOT across multiple genuine National Stock Exchange (NSE) cash market trading sessions.

Operational qualification establishes whether the automated trading pipeline—spanning live data ingestion, feature generation, predictive model inference, quantitative strategy evaluation, risk gate enforcement, paper trade execution simulation, portfolio accounting, and health monitoring—operates with sustained statistical and operational stability under genuine exchange conditions.

> [!IMPORTANT]
> **Controlled Observation Boundary:**  
> Operational qualification is an **observation and audit procedure only**. It does **not** authorize, configure, or enable live capital deployment or live broker order routing. Under all circumstances, `STOCK_BOT_LIVE_BROKER_ENABLED` must remain `false`, live order submission count must be exactly `0`, and position sizing must remain strictly frozen (`allow_resize=False`).

---

## 2. Fifteen Operational Observation Dimensions

Every observation session is audited across fifteen independent operational dimensions. Failure in any mandatory dimension prevents session qualification.

| Dimension ID | Dimension Name | Evaluation Source | Pass Threshold | Criticality |
| :--- | :--- | :--- | :--- | :--- |
| **DIM-01** | **System Identity & Lineage** | Git HEAD commit, branch, config checksum | Clean working tree on target branch; verified config | MANDATORY |
| **DIM-02** | **Feed Provenance & Isolation** | Market feed connection headers | `LIVE_5M_CANDLE_FEED` / Genuine Upstox WebSocket; 0 synthetic ticks | MANDATORY |
| **DIM-03** | **Preflight Safety Validation** | `scripts/preflight_session_readiness.py` | Exit code 0; all preflight assertions passed | MANDATORY |
| **DIM-04** | **Risk Context Transport** | Upstox User Profile / Margin API probe | HTTP 200; registered static IP matched; zero auth errors | MANDATORY |
| **DIM-05** | **Feed Tick Continuity** | `stage_b_live_feed_telemetry.json` | 0 tick gaps; zero synthetic bar injections | MANDATORY |
| **DIM-06** | **Timestamp Monotonicity** | Candle `timestamp` sequence | Strictly ascending; ISO-8601 IST/UTC awareness; no clock skew | MANDATORY |
| **DIM-07** | **Bar Reception Completeness** | Reconciled bars vs expected bars | $\ge 95.0\%$ of expected bars (75 bars/symbol across 5 symbols = 375 bars) | MANDATORY |
| **DIM-08** | **Symbol Freshness SLA** | `operator_snapshot.json:symbol_freshness` | Candle age $\le 60.0\,\text{s}$ during active market hours | MANDATORY |
| **DIM-09** | **Pipeline Execution Uptime** | `cycles.jsonl` execution outcomes | 0 unhandled exceptions; 0 cycle pipeline crashes | MANDATORY |
| **DIM-10** | **Inference Lineage Tracking** | Decision records & prediction metadata | Model version, feature contract, and calibration hash attached | MANDATORY |
| **DIM-11** | **Strategy Decision Determinism**| Signals & price geometry records | BUY / SELL / WAIT / NO_EDGE decisions match deterministic rules | MANDATORY |
| **DIM-12** | **Risk Gate & Sizing Freeze** | `RiskEngine` evaluation records | Sizing frozen (`allow_resize=False`); zero unbounded positions | MANDATORY |
| **DIM-13** | **Execution Realism & Frictions**| Paper trade lifecycle events | Slippage applied ($\ge 5\,\text{bps}$); fee model statutory fidelity | MANDATORY |
| **DIM-14** | **Portfolio Reconciliation** | `paper_trade_reconciliations.json` | Cash conservation discrepancy $|\Delta\text{Cash}| \le ₹0.0100$ | MANDATORY |
| **DIM-15** | **Circuit Breaker Availability**| Health monitor telemetry | Circuit breaker state `CLOSED` / `HEALTHY`; fail-closed on error | MANDATORY |

---

## 3. Nine Non-Bypassable Fail-Closed Qualification Gates

The evaluation engine (`trading/observation/qualification_protocol.py`) enforces nine sequential gates. Any violation aborts qualification for the session.

```mermaid
graph TD
    A[Start Session Evaluation] --> G1{Gate 1: Account Risk Preflight}
    G1 -- UDAPI1221 / IP Mismatch --> B1[BLOCKED: Preflight Transport]
    G1 -- PASS --> G2{Gate 2: Safety Preflight}
    G2 -- FAIL --> B2[BLOCKED: Safety Violation]
    G2 -- PASS --> G3{Gate 3: Feed Continuity}
    G3 -- FAIL --> F1[FAILED: Dropped Feed Ticks]
    G3 -- PASS --> G4{Gate 4: Timestamp Integrity}
    G4 -- FAIL --> F2[FAILED: Timestamp Corruption]
    G4 -- PASS --> G5{Gate 5: Bar Completeness >= 95%}
    G5 -- FAIL --> F3[FAILED: Missing Market Bars]
    G5 -- PASS --> G6{Gate 6: Pipeline Zero Crashes}
    G6 -- FAIL --> F4[FAILED: Unhandled Exceptions]
    G6 -- PASS --> G7{Gate 7: Portfolio Reconciliation}
    G7 -- FAIL --> F5[FAILED: Position Mismatch]
    G7 -- PASS --> G8{Gate 8: Cash Conservation <= 0.01}
    G8 -- FAIL --> F6[FAILED: Cash Divergence]
    G8 -- PASS --> G9{Gate 9: Evidence Artifact Hashes}
    G9 -- FAIL --> F7[FAILED: Missing SHA-256 Proofs]
    G9 -- PASS --> Q[QUALIFIED: All 15 Dimensions Met]
```

### Detailed Gate Specifications

1. **Gate 1 — Account-Level Risk Preflight (`risk_context_passed`):**  
   Validates read-only broker API connectivity. If Upstox static IP allowlist restriction (`UDAPI1221`) or sandbox network isolation blocks access, the session transitions to `BLOCKED`. It is never marked `QUALIFIED` or `FAILED`.
2. **Gate 2 — Safety Preflight Verification (`preflight_passed`):**  
   Verifies environment variables, calendar schedule (NSE cash session open), and broker locks (`STOCK_BOT_LIVE_BROKER_ENABLED=false`). Any failure transitions session to `BLOCKED`.
3. **Gate 3 — Feed Continuity Gate (`feed_continuity_passed`):**  
   Verifies continuous streaming without dropped tick intervals or artificial rate-limiting disconnects. Failure transitions session to `FAILED`.
4. **Gate 4 — Timestamp Integrity Gate (`timestamp_integrity_passed`):**  
   Verifies candle timestamps are strictly monotonically increasing, conform to ISO-8601, and match the official 5-minute candle boundary schedule. Failure transitions session to `FAILED`.
5. **Gate 5 — Market Data Completeness Gate (`data_completeness_pct >= 95.0%`):**  
   For a full session (09:15 to 15:30 IST), exactly 75 5-minute candles are expected per symbol (375 candles across 5 symbols). If data completeness is $< 95.0\%$ or 0 bars are received, the session transitions to `FAILED`.
6. **Gate 6 — Pipeline Execution Availability Gate (`pipeline_processing_failures == 0`):**  
   Verifies that every cycle executed without unhandled Python exceptions, worker process termination, or unlogged signal states. Failure transitions session to `FAILED`.
7. **Gate 7 — Portfolio Reconciliation Integrity Gate (`portfolio_reconciliation_status == "RECONCILED"`):**  
   Verifies exact matching between open positions, paper trade ledger, and simulated exchange state. Failure transitions session to `FAILED`.
8. **Gate 8 — Cash Conservation Gate (`abs(cash_discrepancy) <= 0.01`):**  
   Confirms mathematical cash conservation: $\text{Cash}_0 + \sum \text{Realized PnL} - \sum \text{Statutory Costs} = \text{Cash}_t$ within a ₹0.01 floating-point rounding tolerance. Failure transitions session to `FAILED`.
9. **Gate 9 — Evidence Artifact Verification Gate (`evidence_artifacts` non-empty):**  
   Verifies SHA-256 hashes of cycle journals, telemetry snapshots, and decision records. Missing hashes transition session to `FAILED`.

---

## 4. Multi-Session Sustained Reliability Formulation

### Sustained Qualification Standard
To achieve **Sustained Operational Reliability Qualification**, STOCK_BOT must achieve:
1. $\ge 3$ consecutive sessions classified as `QUALIFIED`.
2. Exactly $0$ sessions classified as `FAILED`.
3. Exactly $0$ unresolved operational incidents.
4. $0$ live broker orders submitted across all sessions.

### Statistical Confidence: Wilson Score Interval
For every operational metric expressed as a proportion $\hat{p} = \frac{k}{n}$ (where $k$ is successes and $n$ is total trials), the 95% two-sided confidence interval $[p_{\text{lower}}, p_{\text{upper}}]$ is calculated using the Wilson score interval:

$$\tilde{p} = \frac{k + \frac{z^2}{2}}{n + z^2}, \quad \text{spread} = \frac{z}{n + z^2} \sqrt{\frac{k(n - k)}{n} + \frac{z^2}{4}}$$

$$p_{\text{lower}} = \max\left(0.0, \tilde{p} - \text{spread}\right) \times 100\%$$

$$p_{\text{upper}} = \min\left(1.0, \tilde{p} + \text{spread}\right) \times 100\%$$

where $z = 1.95996$ for a 95% confidence level.

---

## 5. Session Qualification Status Taxonomy

- **`QUALIFIED`**: The session occurred during genuine NSE cash market hours, ingested live data, completed all pipeline cycles, satisfied all 15 dimensions, and passed all 9 fail-closed gates with zero live broker orders.
- **`BLOCKED`**: The session halted safely prior to live market execution due to external or environment preflight conditions (e.g. Upstox static IP allowlist restriction, market closed on weekend, or network isolation). Fail-closed safety held.
- **`FAILED`**: The session ran but encountered an integrity breakdown (feed gap, timestamp corruption, cash discrepancy, pipeline crash, or broker order attempt).
- **`PENDING_EXECUTION`**: Scheduled but not yet reached on the market calendar.

---

## 6. Audit Trail & Provenance Storage

All qualification records are immutably appended to:
- **Ledger Path:** `paper/sessions/session_evidence_ledger.jsonl`
- **Incidents Path:** `paper/sessions/operational_incidents.json`
- **Workspace API:** `/api/observation/workspace`
- **Operator View:** Desktop Dashboard $\rightarrow$ **Controlled Observation** tab

