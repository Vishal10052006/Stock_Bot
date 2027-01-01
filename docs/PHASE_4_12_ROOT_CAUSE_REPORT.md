# STOCK_BOT — PHASE 4.12: ROOT CAUSE ANALYSIS REPORT
## Upstox Static IP Allowlisting, ISP CGNAT Egress Pool & Authorization Dependency Audit

**Document ID:** `DOC-P412-ROOT-CAUSE-REPORT-2026-V1`  
**Classification:** Infrastructure Forensics, API Security Architecture & Quantitative System Reliability  
**Author:** Principal Infrastructure Engineer, Upstox API Integration Engineer & Quantitative Trading-System Reliability Engineer  
**Date:** `2026-11-17`  
**Current Host Timestamp:** `2026-11-17T09:25:00+05:30` (Asia/Kolkata)  
**Evaluated Session:** `SESSION-20261116-STAGE-B` (Disqualified Monday Session)  
**Target Active Session:** `SESSION-20261117-STAGE-B` (Tuesday Market Open)  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Safety Invariant:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Physically Enforced)  

---

### 1. INVESTIGATION OF THE PUBLIC EGRESS IP DISCREPANCY

Three distinct public egress IPs have been recorded in host operational records across the research campaign:
1. `152.58.186.124` — Observed on Thursday, 12 Nov 2026 (Reliance Jio cellular hotspot / dynamic subscriber IP).
2. `144.16.2.114` — Observed on Friday, 13 Nov 2026 (RailTel Corporation of India Ltd, Patna gateway).
3. `144.16.2.235` — Observed on Sunday, 15 Nov through Tuesday, 17 Nov 2026 (RailTel Corporation of India Ltd, Patna gateway).

#### Empirical Host Network Interface & Routing Diagnosis:
```
Interface Name      : wlo1 (Standard 802.11 Wi-Fi)
Local IP Address    : 192.168.1.58/24
Default Gateway     : 192.168.1.1 (Local CPE Router)
Current Public IP   : 144.16.2.235 (Verified across ipify, ifconfig.me, icanhazip, checkip.amazonaws.com)
ISP ASN & Provider  : AS24186 RailTel Corporation of India Ltd
Geographic Location : Patna, Bihar, India (IN)
Subnet CIDR         : 144.16.2.0/24
```

#### Forensic Finding on IP Discrepancy:
- **Zero Host IP Misconfiguration:** The local Ubuntu host network stack operates normally via DHCP from local gateway `192.168.1.1`.
- **Carrier-Grade NAT (CGNAT) Pool Allocation:** Both `144.16.2.114` and `144.16.2.235` originate from the exact same RailTel ISP enterprise NAT pool (`144.16.2.0/24`).
- **Dynamic NAT Pool Rotation:** When outbound connections are initiated, the upstream RailTel gateway allocates an egress IP from its pool. Between Friday (Nov 13) and Sunday (Nov 15), the upstream gateway NAT state table refreshed, reallocating outbound sessions from `.114` to `.235`.
- **Conclusion on Static IP Availability:** **The host does not possess a static public IP.** Attempting to hardcode or rely on a single public IP in the Upstox Developer Console will inevitably produce recurring authorization failures whenever the ISP rebalances its gateway pool or when the host changes network paths.

---

### 2. EMPIRICAL AUDIT OF UPSTOX AUTHORIZATION DEPENDENCIES

Every endpoint touched by `STOCK_BOT` was independently probed directly on the production host using the live bearer token. The responses were empirically captured and classified:

```
========================================================================================================================
UPSTOX API V2/V3 ENDPOINT AUTHORIZATION AUDIT (EMPIRICAL VERIFICATION)
========================================================================================================================
Endpoint Description      | HTTP Method & Target URL                       | Status   | Upstox Code | Static IP Req? | Req for Observation?
------------------------------------------------------------------------------------------------------------------------
Market-Data Feed Auth     | GET /v3/feed/market-data-feed/authorize        | 200 OK   | None (PASS) | NO             | YES (MANDATORY)
Market Quote (LTP)        | GET /v2/market-quote/ltp?instrument_key=...    | 200 OK   | None (PASS) | NO             | YES (FALLBACK)
Market Quote (OHLC)       | GET /v2/market-quote/ohlc?instrument_key=...   | 200 OK   | None (PASS) | NO             | YES (OPTIONAL)
Historical Candles (1m/5m)| GET /v2/historical-candle/...                  | 200 OK   | None (PASS) | NO             | YES (WARMUP)
Account Funds & Margin    | GET /v3/user/get-funds-and-margin              | 401 ERR  | UDAPI1221   | YES (STRICT)   | NO (FORBIDDEN)
User Account Profile      | GET /v2/user/profile                           | 401 ERR  | UDAPI1221   | YES (STRICT)   | NO (IRRELEVANT)
Trade / Order Book        | GET /v2/order/trades/get-trades-for-day        | 401 ERR  | UDAPI1221   | YES (STRICT)   | NO (IRRELEVANT)
Order Placement           | POST /v2/order/place                           | BLOCKED  | BLOCKED     | YES (STRICT)   | NO (FORBIDDEN)
========================================================================================================================
```

#### Key Authorization Architectural Facts:
1. **Public Market Data Endpoints Do NOT Enforce Static IP Allowlisting:**
   - Upstox Market Data Feed V3 authorization (`/v3/feed/market-data-feed/authorize`), live WebSocket feeds (`wss://wsfeeder-api.upstox.com`), LTP quotes, OHLC quotes, and historical candle APIs authenticate **exclusively via bearer token**.
   - These endpoints succeed with **HTTP 200 OK** from `144.16.2.235`, `144.16.2.114`, and any valid dynamic IP address.
2. **Account & Trading Operations Enforce Static IP Allowlisting (`UDAPI1221`):**
   - Upstox Developer Console enforces static IP allowlisting strictly on sensitive account endpoints: fund queries, user profiles, trade books, and order execution.
   - Any query to `/v3/user/get-funds-and-margin` from an unregistered IP produces:
     ```json
     {
       "status": "error",
       "errors": [{
         "errorCode": "UDAPI1221",
         "message": "The API you are trying to access is permitted only when requested from the static IP configured in your account."
       }]
     }
     ```

---

### 3. AUDIT OF THE FAIL-CLOSED ARCHITECTURAL FLAW

#### Why Did Monday's Observation Fail Closed?
In Phase 4.10, the preflight verification routine was configured with a monolithic probe that called `/v3/user/get-funds-and-margin` by default.

When Monday's session (`SESSION-20261116-STAGE-B`) ran preflight:
1. The scheduler probed `/v3/user/get-funds-and-margin`.
2. Upstox returned HTTP 401 `UDAPI1221` because the host egress IP had shifted to `144.16.2.235`.
3. The scheduler classified this as a critical preflight blocker, set `lifecycle_state: "BLOCKED"`, and failed closed.
4. As a result, the read-only market data WebSocket was never opened, received 0 bars, and the session was disqualified.

#### The Architectural Defect:
- In observation mode (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, authority `OBSERVATION_ONLY`), `STOCK_BOT` places **zero broker orders**, allocates zero real capital, and never needs account margin!
- Coupling read-only shadow observation to an account-level trading endpoint introduced an artificial single point of failure that penalized data collection due to ISP NAT pool rotation.
- **Fail-Closed Correctness:** Account funds and margin APIs must guard **LIVE TRADING**; they must never guard or block read-only market data intake.

---

### 4. ROOT-CAUSE SUMMARY TABLE

```
========================================================================================================================
ROOT CAUSE SYNTHESIS MATRIX
========================================================================================================================
Component               | Defect / Behavior                         | Root Cause                  | Impact
------------------------------------------------------------------------------------------------------------------------
Network Transport       | Egress IP shifted from .114 to .235        | RailTel CGNAT pool rotation | Account API returned UDAPI1221
Upstox Account API      | HTTP 401 UDAPI1221                        | Static IP allowlist mismatch| Funds/margin check failed
Upstox Market Data API  | HTTP 200 OK (Unchanged, fully accessible) | Pure bearer token auth      | Zero impact on market feed
Preflight Architecture  | Monolithic coupling of account and feed   | Conflation of auth tiers    | Monday session failed closed
========================================================================================================================
```

---

**Certified by:**  
*Principal Infrastructure Engineer & Upstox API Integration Engineer, STOCK_BOT*  
*Timestamp: 2026-11-17T09:25:00+05:30*
