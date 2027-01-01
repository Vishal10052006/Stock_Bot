# STOCK_BOT — MASTER CHANGELOG & REMEDIATION REGISTER

**Register Scope:** Complete Record of Engineering Remediations Across Phases  
**Date:** 2026-11-23  

---

## CHRONOLOGICAL REMEDIATIONS & ENHANCEMENTS

### Phase 5.2.47
- **Rem-01 (Market Data Extended Universe):** Updated `AuthoritativeMarketDataPipeline` and `DailyObservationScheduler` to dynamically map non-pilot instruments (`AXISBANK`, `ICICIBANK`, `INFY`, `LT`, `SBIN`, `NIFTY 50`) from `FULL_INSTRUMENT_MAP`.
- **Rem-02 (Telemetry Universe Hash):** Dynamic calculation of `universe_config_hash` for extended universes.
- **Rem-03 (Desktop Tuple Unpacking):** Corrected audio device discovery tuple handling in `desktop/server.py`.
- **Rem-04 (Chat History Route):** Added missing `/api/chat/history` GET endpoint handler.

### Phase 5.2.48
- **Rem-05 (Settlement Gate Fail-Closed Interlocks):** Hardened `BlockSettlementGate` to evaluate maturity timestamp, session quota, bar completeness, and model checksums.
- **Rem-06 (Test Count Arithmetic Disambiguation):** Documented exact breakdown of 1,074 selective subtotal vs 5,501 master collection.

### Phase 5.2.49 & Final Master Directive
- **Rem-07 (Dynamic Bar Accounting):** Updated `execute_session()` and `persist_telemetry()` in `DailyObservationScheduler` to dynamically scale expected session bars based on configured universe ($75 \times N$).
- **Rem-08 (DNS / Transport Resilience):** Preflight catches DNS transport resolution errors cleanly, marking session `BLOCKED` fail-closed without crashing or fabricating candles.
- **Rem-09 (Gurunanak Jayanti Exclusion):** Verified automated scheduler advances target date past Tuesday, Nov 24 holiday to Wednesday, Nov 25.

### Final Handover & Evidence Reconciliation
- **Rem-10 (Test Count Arithmetic Reconciliation):** Disambiguated 144 unique executed tests vs 154 total executed test runs due to inclusion of standalone integration test files within `tests/integration/`.
- **Rem-11 (Predictive Acceptance Protocol Provenance):** Verified and documented that Phase 5.2.0 pre-registered criteria (Rank IC IR, Mean Net Return $> 0$, 40 blocks, downside recall) are distinct from later proposed secondary metrics (portfolio return IR $> 0.50$, $t$-test $p < 0.05$).
- **Rem-12 (Egress IP Diagnostics for UDAPI1221):** Discovered host public egress IP `157.49.46.16` and verified DNS resolution (`172.64.147.179`) on live network.
- **Rem-13 (Upstox Static IP Allowlisting & Feed Authorization Verified):** Confirmed host public IP `157.49.46.16` allowlisted in Upstox Developer Console, verified HTTP 200 OK on market data authorization and account margin endpoints, verified retrieval of authorized WebSocket URI `wss://wsfeeder-api.upstox.com/...`, and passed Preflight for Session 2026-11-25 (`SESSION-20261125-STAGE-B`).
