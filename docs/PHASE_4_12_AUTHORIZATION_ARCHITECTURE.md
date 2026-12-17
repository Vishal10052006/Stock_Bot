# STOCK_BOT — PHASE 4.12: AUTHORIZATION ARCHITECTURE SPECIFICATION
## Decoupled Dual-Tier Authorization, Fail-Closed Security & Read-Only Observation Governance

**Document ID:** `DOC-P412-AUTH-ARCHITECTURE-2026-V1`  
**Classification:** API Security Architecture, Quantitative Systems Engineering & Production Invariants  
**Author:** Principal Infrastructure Engineer, Upstox API Integration Engineer & Quantitative Trading-System Reliability Engineer  
**Date:** `2026-11-17`  
**Current Host Timestamp:** `2026-11-17T09:26:00+05:30` (Asia/Kolkata)  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Safety Invariant:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Physically Enforced)  

---

### 1. DUAL-TIER AUTHORIZATION ARCHITECTURAL DESIGN

To resolve the artificial coupling between dynamic ISP CGNAT egress IPs and read-only market data collection without compromising trading security, `STOCK_BOT` implements a rigorous **Dual-Tier Authorization Model**:

```
+---------------------------------------------------------------------------------------------------+
|                                  UPSTOX API AUTHORIZATION BOUNDARY                                 |
+---------------------------------------------------------------------------------------------------+
                                                  |
                        +-------------------------+-------------------------+
                        |                                                   |
                        v                                                   v
     [ TIER 1: MARKET DATA AUTHORIZATION ]               [ TIER 2: ACCOUNT API AUTHORIZATION ]
     • Endpoint: /v3/feed/market-data-feed/authorize     • Endpoint: /v3/user/get-funds-and-margin
     • Live WebSocket: wss://wsfeeder-api...             • Scope: Margin, Funds, Portfolio, Orders
     • Scope: Read-Only Public Ticks & Candles           • Security Gate: Strict Static IP Allowlist
     • Security Gate: Bearer Token JWT Validation        • Sensitivity: HIGH (Guards Capital & Execution)
     • Sensitivity: LOW (Zero Broker Execution)          • Requirement: MANDATORY FOR LIVE TRADING ONLY
     • Requirement: MANDATORY FOR OBSERVATION            • State: ACCOUNT_API_READY (True / False)
     • State: MARKET_DATA_READY (True / False)                              |
                        |                                                   |
                        +-------------------------+-------------------------+
                                                  |
                                                  v
                              [ EVALUATION & ACCESS CONTROL GATEWAY ]
```

---

### 2. FORMAL LOGICAL SPECIFICATION

Let:
- $T_{\text{token}} \in \{0, 1\}$ represent the existence and syntactic validity of `UPSTOX_ACCESS_TOKEN`.
- $M \in \{0, 1\}$ represent the outcome of the Market Data Feed V3 authorization probe (`/v3/feed/market-data-feed/authorize`).
- $A \in \{0, 1\}$ represent the outcome of the Account Funds/Margin API probe (`/v3/user/get-funds-and-margin`).
- $B_{\text{live}} \in \{0, 1\}$ represent the environment variable `STOCK_BOT_LIVE_BROKER_ENABLED == "true"`.

#### Operational Readiness States:
$$\text{MARKET\_DATA\_READY} \iff T_{\text{token}} \land M$$
$$\text{ACCOUNT\_API\_READY} \iff T_{\text{token}} \land A$$

#### Authorization Eligibility Predicates:
1. **Observation Eligibility ($\mathcal{E}_{\text{obs}}$):**
   $$\mathcal{E}_{\text{obs}} \iff \text{MARKET\_DATA\_READY}$$
   *Proof of Safety:* Prospective shadow observation records market ticks and candidate decisions in append-only storage. No funds are touched, no orders are routed, and no broker state is modified. Market data access requires only bearer authentication.

2. **Live Trading Eligibility ($\mathcal{E}_{\text{trade}}$):**
   $$\mathcal{E}_{\text{trade}} \iff B_{\text{live}} \land \text{MARKET\_DATA\_READY} \land \text{ACCOUNT\_API\_READY}$$
   *Proof of Safety:* If live broker execution is requested ($B_{\text{live}} = 1$), the system **fails closed** unless both market data AND account-level static IP authorization are fully verified ($A = 1$). If $A = 0$ (e.g. `UDAPI1221`), live execution is strictly blocked.

3. **Current Operating Invariant:**
   $$B_{\text{live}} \equiv 0 \implies \mathcal{E}_{\text{trade}} \equiv 0$$
   Under `STOCK_BOT_LIVE_BROKER_ENABLED=false`, live trading eligibility is mathematically zero at all times, physically enforced at the root orchestrator.

---

### 3. IMMUTABLE SAFETY & SECURITY INVARIANTS

```
========================================================================================================================
SECURITY INVARIANT SPECIFICATION & DEFENSE-IN-DEPTH GATES
========================================================================================================================
Invariant Identifier    | Target Dimension            | Invariant Rule & Enforcement Mechanism
------------------------------------------------------------------------------------------------------------------------
INV-SEC-01              | Live Broker Order Lock      | STOCK_BOT_LIVE_BROKER_ENABLED=false physically enforced.
                        |                             | assert_live_broker_locked() raises FatalSafetyViolation on breach.
------------------------------------------------------------------------------------------------------------------------
INV-SEC-02              | Zero Token Exposure         | Access tokens are parsed in memory only; all diagnostic logs
                        |                             | redact credentials (prefix/suffix length display only).
------------------------------------------------------------------------------------------------------------------------
INV-SEC-03              | Fail-Closed Trading         | If STOCK_BOT_LIVE_BROKER_ENABLED=true, failure of ACCOUNT_API_READY
                        |                             | halts the process with code 1.
------------------------------------------------------------------------------------------------------------------------
INV-SEC-04              | Feed Integrity & Freshness  | Observation sessions must satisfy >= 95% candle completeness
                        |                             | and <= 30.0s tick staleness. Stale or synthetic feeds are rejected.
------------------------------------------------------------------------------------------------------------------------
INV-SEC-05              | Audit Transparency          | Whenever ACCOUNT_API_READY fails due to dynamic CGNAT IP shifts,
                        |                             | an audit WARNING is recorded in the preflight ledger for operator review.
========================================================================================================================
```

---

### 4. REPOSITORY IMPLEMENTATION EVIDENCE

The dual-tier architecture is natively implemented in two core files:

1. **`trading/live/upstox_risk_context.py`:**
   - Defines `UpstoxAuthorizationTier`: `MARKET_DATA_READY`, `ACCOUNT_API_READY`, `ALL_AUTHORIZATIONS_READY`, `FAILED`.
   - Defines `DualTierUpstoxReport` dataclass capturing discrete status objects for both endpoints.
   - Implements `probe_upstox_dual_tier_connectivity(access_token, outbound_ip=...)`.

2. **`trading/observation/daily_scheduler.py`:**
   - In `DailyObservationScheduler.run_preflight()`:
     - Discovers dynamic host egress IP (`144.16.2.235`).
     - Probes `/v3/feed/market-data-feed/authorize` to evaluate `MARKET_DATA_READY`.
     - Probes `/v3/user/get-funds-and-margin` only if live trading is requested; otherwise records an audit warning.
     - Unblocks genuine prospective shadow observation while keeping broker order routing locked.

---

**Certified by:**  
*Principal Infrastructure Engineer & Upstox API Integration Engineer, STOCK_BOT*  
*Timestamp: 2026-11-17T09:26:00+05:30*
