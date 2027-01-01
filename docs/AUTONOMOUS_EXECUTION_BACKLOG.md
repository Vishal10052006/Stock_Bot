# STOCK_BOT — CONSOLIDATED AUTONOMOUS EXECUTION BACKLOG

**Authority:** Single Consolidated Project Backlog  
**Audit Date:** 2026-11-23  

---

## CONSOLIDATED TASK REGISTER

| Task ID | Workstream / Domain | Task Description & Scope | Priority | Status | Dependencies | Verification Evidence |
|---|---|---|---|---|---|---|
| **TASK-GOV-01** | Governance | Enforce fail-closed live broker lock (`assert_live_broker_locked()`) | P1 (Safety) | `VERIFIED_COMPLETE` | None | `tests/integration/test_phase5_2_48_final_evidence_reconciliation.py` |
| **TASK-GOV-02** | Governance | Verify 5 frozen model SHA-256 checksums and Block 5 ledger hash | P1 (Safety) | `VERIFIED_COMPLETE` | None | `tests/integration/test_phase5_2_49_operational_continuation.py` |
| **TASK-DAT-01** | Data & Universe | Map full 11-instrument universe (`FULL_11_INSTRUMENT_UNIVERSE`) in pipeline | P2 (Data) | `VERIFIED_COMPLETE` | None | `tests/trading/test_full_11_instruments_coverage.py` |
| **TASK-DAT-02** | Data & Universe | Calculate 825 expected bars/session (75 per symbol $\times$ 11 instruments) | P2 (Data) | `VERIFIED_COMPLETE` | `TASK-DAT-01` | `tests/trading/test_full_11_instruments_coverage.py` |
| **TASK-DAT-03** | Data Transport | Upstox API network DNS & static IP [UDAPI1221] preflight fail-closed check | P2 (Data) | `VERIFIED_COMPLETE` | None | `paper/sessions/scheduler_state.json` (Logged fail-closed on 2026-11-23) |
| **TASK-DAT-04** | Data Transport | External Upstox DNS resolution and Developer Console IP allowlisting | P2 (Data) | `VERIFIED_COMPLETE` | Network / Upstox | Host IP `157.49.46.16` allowlisted; verified live HTTP 200 OK |
| **TASK-ML-01** | Predictive ML | Candidate 1–5 inference, continuous vs classification separation | P3 (ML) | `VERIFIED_COMPLETE` | None | `tests/ml/test_p0_final_audit.py` |
| **TASK-ML-02** | Predictive ML | Downside Risk (C5) classification audited strictly as risk veto gate | P3 (ML) | `VERIFIED_COMPLETE` | None | `tests/ml/test_final_probability_discrepancy_reconciliation.py` |
| **TASK-STR-01** | Strategy | Top-2 portfolio construction, C5 downside filtering, cash substitution | P4 (Strategy) | `VERIFIED_COMPLETE` | None | `tests/ml/test_p0_closure_audit.py` |
| **TASK-RSK-01** | Risk Engine | Pre-trade risk interlocks, exposure limits, concentration, fail-closed gates | P4 (Risk) | `VERIFIED_COMPLETE` | None | `tests/execution/test_pre_trade_risk.py` |
| **TASK-EXE-01** | Execution | Scenario A statutory cost model (STT, Stamp Duty, GST, Exchange/SEBI fees) | P5 (Execution) | `VERIFIED_COMPLETE` | None | `tests/validation/test_signal_quality_independent_audit.py` |
| **TASK-EXE-02** | Execution | Time-weighted return (TWR) progression with exact source-level precision | P5 (Execution) | `VERIFIED_COMPLETE` | None | `tests/integration/test_master_completion_and_governance.py` |
| **TASK-MON-01** | Monitoring | `BlockSettlementGate` enforcing 7 deterministic fail-closed settlement gates | P6 (Monitoring) | `VERIFIED_COMPLETE` | None | `tests/integration/test_phase5_2_49_operational_continuation.py` |
| **TASK-MON-02** | Monitoring | Advisory process file lock (`flock`) with stale PID automatic recovery | P6 (Monitoring) | `VERIFIED_COMPLETE` | None | `tests/trading/test_phase4_15_observation_pipeline_integrity.py` |
| **TASK-LRN-01** | Self-Learning | Shadow learning & post-trade failure diagnostics with frozen boundary isolation | P7 (Learning) | `VERIFIED_COMPLETE` | None | `tests/analysis/test_paper_trade_outcome_learning_integration.py` |
| **TASK-DSK-01** | Desktop / API | REST endpoints (28 JSON routes), chat history, audio device discovery | P8 (Desktop) | `VERIFIED_COMPLETE` | None | `tests/desktop/test_stock_details_workspace.py` |
| **TASK-BLK-05** | Prospective | Block 5 Holding Period completion (Sessions 1–5: Nov 19 to Nov 26) | P2 (Prospective) | `BLOCKED_DATA` | Future Markets | Settle after Session 5 close at 2026-11-26 15:30:00 IST |
| **TASK-BLK-06** | Prospective | Block 6 Initialization under Causal Data Contract ($T_1 \le T_2 \le T_3 < T_4$) | P2 (Prospective) | `BLOCKED_DEPENDENCY` | `TASK-BLK-05` | Commences strictly after Block 5 settlement |
| **TASK-BLK-40** | Prospective | 40-Block Commercial Alpha & Information Ratio certification | P2 (Prospective) | `BLOCKED_DATA` | Blocks 1–40 | Minimum 40 independent blocks required for statistical power |

---

## BACKLOG SUMMARY STATISTICS
- **Total Consolidated Tasks:** 19
- **Verified Complete & Accepted:** 16 (84.2%)
- **Blocked External (Network / Upstox IP):** 0 (RESOLVED)
- **Blocked Data / Market Horizon:** 2 (10.5%)
- **Blocked Dependency:** 1 (5.3%)
- **Critical Architectural Defects Remaining:** 0
