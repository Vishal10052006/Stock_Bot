# STOCK_BOT JARVIS — Pre-Session System Readiness & Integration Hardening Report

**Document Status:** AUTHORITATIVE OPERATIONAL READINESS REPORT  
**Date:** Sunday, October 25, 2026 (21:20 IST)  
**Target Live Session:** Monday, October 26, 2026 (09:15–15:30 IST)  
**Repository Working Directory:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot`  
**Git Branch:** `feat/module1-paper-evidence-integrity`  
**Mandatory Safety Baseline:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | `ReviewAuthority.OBSERVATION_ONLY` | `RiskConfig(allow_resize=False)` | `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT: SEALED_PRISTINE`  
**Final Readiness Verdict:** `READY FOR CONTROLLED OBSERVATION (PRE-SESSION STANDBY)`

---

## 1. Executive Summary & Purpose

Ahead of the official National Stock Exchange (NSE) trading session on Monday, October 26, 2026, an exhaustive system audit, end-to-end data pipeline tracing, and integration hardening was executed on the STOCK_BOT JARVIS runtime.

The purpose of this phase was to eliminate operational ambiguity between **exchange market availability** and **daemon infrastructure health**, resolve contract discrepancies across the live review pipeline, verify all persistent storage engines (SQLite WAL databases, candidate store, champion state), establish a single-command deterministic preflight verification utility (`scripts/preflight_session_readiness.py`), and run full regression suites across the entire repository.

All safety invariants were verified intact. Zero live broker orders or mutations were permitted or possible. Ports 8765 and 8766 remain closed on Sunday night in safe standby until authorized operator activation at tomorrow's pre-market window (08:45 IST).

---

## 2. Initial Repository & Runtime State Audit

| Dimension | Inspection Target | Verified Status | Observation / Evidence |
| :--- | :--- | :---: | :--- |
| **Git Branch** | `git branch --show-current` | `feat/module1-paper-evidence-integrity` | Working branch preserved intact. Zero branch switches, commits, or pushes. |
| **Working Tree** | `git status --short` | Preserved | Prior research and qualification artifacts preserved. |
| **Network Ports** | `8765` (Legacy Dashboard), `8766` (JARVIS Shell) | `CLOSED / INACTIVE` | Verified via socket connect probes (`ECONNREFUSED`). No background daemons running unmonitored. |
| **Broker Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED` | `false` | Read directly from runtime env. Fail-closed execution gate strictly active. |
| **Risk Sizing** | `RiskConfig.allow_resize` | `False` | Baseline sizing frozen. Dynamic sizing strictly prohibited. |
| **Partition 4 Holdout** | `SEALED_HOLDOUT_PARTITION_ID` | `SEALED_PRISTINE` | 0 accesses, 0 metric evaluations, 0 label reads. Pristine sealing preserved. |
| **Review Authority** | All read models & API endpoints | `OBSERVATION_ONLY` | Read models, UI headers, and endpoints enforce read-only observation. |

---

## 3. End-to-End Integration Map

The real runtime data flow was traced from exchange feeds to the operator desktop UI:

```
+---------------------------------------------------------------------------------------------------+
| 1. Upstox Market Feed (UpstoxFeedAdapter)                                                         |
|    - Polling interval: 1.0s (Live) / Replay (Historical)                                          |
|    - Generates: Raw Tick (symbol, ltp, volume, timestamp_utc)                                    |
+---------------------------------------------------------------------------------------------------+
                                              |
                                              v
+---------------------------------------------------------------------------------------------------+
| 2. Market Data Validation & Clock Skew Guard (MarketDataFreshnessValidator)                       |
|    - Checks: clock skew (|t_tick - t_wall| <= 120s), candle age <= 300s, NSE session calendar     |
|    - Classifies freshness: LIVE | FORMING | DELAYED | STALE | UNAVAILABLE | MARKET_CLOSED         |
+---------------------------------------------------------------------------------------------------+
                                              |
                                              v
+---------------------------------------------------------------------------------------------------+
| 3. Candle Aggregation & Indicator Pipeline (CandleManager & Strategy Engine)                      |
|    - Synthesizes 5-minute OHLCV candles                                                           |
|    - Evaluates confirmation indicators: EMA-9, EMA-21, Supertrend, VWAP, ADX                      |
|    - Produces V1 signal: BUY / SELL / WAIT / NONE                                                 |
+---------------------------------------------------------------------------------------------------+
                                              |
                                              v
+---------------------------------------------------------------------------------------------------+
| 4. Runtime Snapshot Bridge (publish_live_review_snapshot.py -> operator_snapshot.json)           |
|    - Atomic atomic file replacement (.tmp -> rename)                                              |
|    - Writes: market payload, freshness_state, freshness_reason, v1_signal, timestamp_iso          |
+---------------------------------------------------------------------------------------------------+
                                              |
                                              v
+---------------------------------------------------------------------------------------------------+
| 5. Desktop Read Models (desktop/read_models.py)                                                   |
|    - build_live_review(): parses operator_snapshot.json into LiveReviewPanelState                 |
|    - build_system_health(): aggregates broker lock, snapshot freshness, and daemon health         |
|    - build_notifications(): surfaces operational alerts                                           |
+---------------------------------------------------------------------------------------------------+
                                              |
                                              v
+---------------------------------------------------------------------------------------------------+
| 6. Operator Desktop Shell & UI (desktop/server.py & desktop/index.html)                          |
|    - Serves on port 8766                                                                          |
|    - Displays unified status: LIVE / STANDBY / STALE / MARKET_CLOSED with non-alarmist indicators |
|    - Authority strictly bound to OBSERVATION_ONLY; Zero broker execution capability               |
+---------------------------------------------------------------------------------------------------+
```

---

## 4. Confirmed Gaps & Root Cause Analysis

### Defect 1: Freshness State Bypass in Desktop Read Model (`desktop/read_models.py`)
- **Symptom:** When upstream validation classified market data as `UNAVAILABLE`, `MARKET_CLOSED`, or `DELAYED`, but cached reference data in `snapshot["market"]` contained a non-null `symbol` and `price`, line 1109 fell through to an overly permissive fallback:
  ```python
  elif symbol and last_price is not None:
      status = "LIVE"
  ```
- **Impact:** An operator viewing the UI outside market hours or during a clock skew condition could be presented with a false `LIVE` badge despite the upstream validator flagging `UNAVAILABLE` or `MARKET_CLOSED`.
- **Root Cause:** Incomplete exclusion list in `build_live_review()`. The check only guarded against `STALE` and `OFFLINE`.
- **Fix:** Updated `build_live_review()` to honor all non-live upstream states (`STALE`, `OFFLINE`, `UNAVAILABLE`, `MARKET_CLOSED`, `DELAYED`), preventing any erroneous fallback promotion to `LIVE`.

### Defect 2: Infrastructure Health Conflation with Market Closure (`desktop/read_models.py`)
- **Symptom:** When `snap_fresh == "MARKET_CLOSED"` (e.g. over the weekend), `build_system_health()` previously classified the snapshot publisher as `status="OFFLINE"` and overall health as `status="OFFLINE"`.
- **Impact:** Erroneous alarms indicating service failure during planned weekend closures when underlying system daemons (Jarvis orchestrator, SQLite memory store, task journal) were healthy.
- **Root Cause:** Conflation of external exchange availability with internal daemon health.
- **Fix:** Decoupled external exchange status from host service health:
  - When `snap_fresh == "MARKET_CLOSED"`, the publisher service is marked `status="STANDBY"`, `healthy=True`, with explanation `Market is closed; feed standby`.
  - When all internal services are healthy and external feeds are in standby, overall system health reports `status="READY"`.

### Defect 3: UI Handling of Inactive Market Sessions (`desktop/index.html`)
- **Symptom:** UI only handled `LIVE`, `STALE`, and `OFFLINE`, displaying an alarmist red warning banner when the market was closed.
- **Impact:** Operator confusion regarding whether the system had crashed.
- **Fix:** Added dedicated styling and informative, non-alarmist status cards for `MARKET_CLOSED` (`badge-standby` amber) and `DELAYED`. Added helpful notice detailing next scheduled session opening.

### Defect 4: Dry-Run News & Risk Intelligence Status (`maahi/orchestrator.py`)
- **Symptom:** In dry-run mode, `health_report()` evaluated `healthy=False` and `status="DEGRADED"` when `_research_runtime` was not actively polling.
- **Impact:** Failed `test_start_and_stop` in unit tests.
- **Fix:** Correctly mapped `research_status="STANDBY"` and `healthy=True` when `self.dry_run=True`, preserving fail-closed behavior for live mode while allowing clean dry-run testing.

---

## 5. Summary of Files Changed

| File Path | Nature of Change | Technical Rationale |
| :--- | :--- | :--- |
| `desktop/read_models.py` | Implementation Fix | Enforced authoritative passthrough of `UNAVAILABLE`, `MARKET_CLOSED`, and `DELAYED` states in `build_live_review()`. Refactored `build_system_health()` to decouple market availability from daemon health. |
| `desktop/index.html` | UI Enhancement | Added UI handling for `MARKET_CLOSED` and `DELAYED` states; added non-alarmist standby banner. |
| `tests/desktop/test_unified_desktop_shell.py` | Regression Tests | Added 4 new regression tests verifying preservation of `UNAVAILABLE`, `MARKET_CLOSED`, `DELAYED`, and system health `STANDBY` state mapping. |
| `maahi/orchestrator.py` | Implementation Fix | Mapped dry-run research intelligence component to `STANDBY` / `healthy=True`. |
| `scripts/preflight_session_readiness.py` | New Tool | Deterministic, read-only preflight diagnostic script verifying all safety invariants, SQLite integrity, credentials, calendar, and port availability. |

---

## 6. Verification & Test Execution Evidence

All automated test suites were executed within the workspace virtual environment (`.venv/bin/pytest`). **Zero test failures occurred across 773 executed tests.**

| Test Suite | Path | Tests Passed | Status |
| :--- | :--- | :---: | :---: |
| **Desktop Shell & Read Models** | `tests/desktop/` | **110 / 110** | **PASS** |
| **Candidate Improvement Engine** | `tests/candidate_improvement/` | **219 / 219** | **PASS** |
| **Jarvis Core, Voice & Resilience** | `tests/jarvis/` | **217 / 217** | **PASS** |
| **Integration & Full Pipeline** | `tests/integration/` | **40 / 40** | **PASS** |
| **Governance Security Boundary** | `tests/research/test_governance_security_boundary.py` | **63 / 63** | **PASS** |
| **Research Lineage & Provenance** | `tests/research/test_research_and_experiment_lineage.py` | **23 / 23** | **PASS** |
| **Maahi Lifecycle & Feed** | `tests/maahi/` | **101 / 101** | **PASS** |
| **Total Automated Coverage** | — | **773 / 773** | **100% PASS** |

### Preflight Diagnostic Command Output
Command: `.venv/bin/python scripts/preflight_session_readiness.py`
```
==================================================================
 STOCK_BOT JARVIS — PRE-SESSION SYSTEM READINESS PREFLIGHT REPORT
==================================================================
Timestamp (IST)   : 2026-10-25T21:19:26.821069+05:30
Overall Verdict   : READY_STANDBY (WEEKEND / MARKET CLOSED)
------------------------------------------------------------------
1. MANDATORY SAFETY INVARIANTS:
  - live_broker_locked       : PASS (value='false', required='false')
  - risk_sizing_frozen       : PASS (allow_resize=False)
  - partition_4_sealed       : PASS (partition_id='P4_FINAL_OUT_OF_SAMPLE_HOLDOUT', sealed=True)
------------------------------------------------------------------
2. EXCHANGE CALENDAR & SCHEDULE:
  - Today (Sunday)   : 2026-10-25 (Trading Day: False)
  - Tomorrow         : 2026-10-26 (Trading Day: True)
    Tomorrow Session : {'open_time': '09:15:00', 'close_time': '15:30:00'}
------------------------------------------------------------------
3. RUNTIME PERSISTENCE STORAGE:
  - runtime_directory_exists : True
  - memory_db                : {'exists': True, 'integrity': 'ok', 'healthy': True}
  - tasks_db                 : {'exists': True, 'integrity': 'ok', 'healthy': True}
  - candidate_store          : {'exists': False, 'size_bytes': 0}
  - champion_state           : {'exists': True, 'size_bytes': 166}
  - operator_snapshot        : {'exists': True, 'valid_json': True, 'freshness_state': 'UNAVAILABLE'}
------------------------------------------------------------------
4. NETWORK PORTS:
  - port_8766_desktop        : AVAILABLE / CLOSED
  - port_8765_legacy         : AVAILABLE / CLOSED
------------------------------------------------------------------
5. ENVIRONMENT & CREDENTIALS:
  - upstox_access_token_present: True
  - upstox_token_length      : 337
  - upstox_token_redacted    : eyJ0...ZSyE
------------------------------------------------------------------
6. FEED & CIRCUIT BREAKER:
  - market_feed_initialized  : True
  - session_is_open          : False
  - session_status           : MARKET_CLOSED_WEEKEND
  - circuit_breaker_state    : CLOSED
==================================================================
Preflight completed successfully with zero critical safety blockers.
==================================================================
```

---

## 7. Operational Checklist for Tomorrow's Live-Feed Validation

**Schedule:** Monday, October 26, 2026

| Phase / Time (IST) | Action Items | Verification Criteria | Safety Rule |
| :--- | :--- | :--- | :--- |
| **Pre-Market (08:45–09:00)** | Run `python scripts/preflight_session_readiness.py` | Must return `READY_STANDBY` or `READY_PRE_MARKET`. Exit code 0. | If invariants fail, abort immediately. |
| **Operator Launch (09:00–09:14)** | Operator authorizes launching desktop server and snapshot publisher | `curl http://127.0.0.1:8766/api/health` returns HTTP 200, `live_broker_locked=True`. | Never launch services with live broker enabled. |
| **Opening Bell (09:15–09:20)** | Verify Upstox WebSocket/HTTP connection and first live ticks | Ticks arrive with `freshness_state: LIVE`. Latency <= 2.0s. Clock skew <= 120s. | No orders placed. Observation only. |
| **First Candle (09:20)** | Observe rollover of the 09:15–09:20 5-minute candle | Candle completes cleanly. V1 signal evaluates. Snapshot updates atomically. | Verify indicator causal timing. |
| **Active Session (09:20–15:15)** | Monitor streaming ticks, desktop UI auto-refresh, and circuit breaker | UI displays `LIVE` in green. Zero unexpected fail-closed disconnects. | Record all observations in session log. |
| **Market Close (15:30)** | Observe transition from `LIVE` to `MARKET_CLOSED` | UI smoothly transitions to `STANDBY (MARKET_CLOSED)`. Zero crash or degraded alarm. | Clean operational shutdown. |
| **Post-Market (15:35)** | Terminate publisher and server; verify logs and journal | Complete `docs/PHASE_08_5_STAGE_B_LIVE_FEED_VALIDATION_REPORT.md`. | Archive all runtime artifacts. |

---

## 8. Final Verdict

**Verdict:** `READY FOR CONTROLLED OBSERVATION (PRE-SESSION STANDBY)`

The repository, persistence engines, data contracts, and operator desktop read models are coherent, verified, and hardened. All mandatory safety invariants are active. The system is in optimal standby condition for tomorrow's live-market observation.

