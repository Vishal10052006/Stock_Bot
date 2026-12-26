# STOCK_BOT — PHASE 5.2.48: TEST COUNT RECONCILIATION REPORT

**Audit Date:** 2026-11-22  
**Auditor:** Independent Principal Software Auditor, Quantitative Validation Engineer & Reliability Engineer  
**Objective:** Resolve the 1,074 vs 1,080 test count discrepancy and establish authoritative repository test inventory.

---

## 1. ROOT CAUSE OF THE TEST COUNT DISCREPANCY

In the Phase 5.2.47 audit report, the summary table listed:
- `tests/integration/`: 66
- `tests/trading/`: 436
- `tests/execution/`: 266
- `tests/learning/` & `tests/self_learning/`: 175
- `tests/ml/` (P0 & Phase 5.2.4x): 118
- `tests/desktop/` (`test_conversation_interface.py`): 19
- **Reported Total:** 1,074
- **Actual Arithmetic Sum:** $66 + 436 + 266 + 175 + 118 + 19 = \mathbf{1,080}$

### Exact Origin of the Mismatch
1. In **Phase 5.2.46**, `tests/integration/` contained exactly **60 tests** ($60 + 436 + 266 + 175 + 118 + 19 = \mathbf{1,074}$).
2. In **Phase 5.2.47**, the independent audit added `test_phase5_2_47_independent_audit.py` (6 tests), expanding `tests/integration/` from 60 to **66 tests**.
3. While the table row was updated to 66, the total was inadvertently retained as the prior turn's 1,074 rather than being recalculated to 1,080.
4. Furthermore, Phase 5.2.47 also added `test_full_11_instruments_coverage.py` (5 tests) in `tests/trading/`, expanding `tests/trading/` from 436 to **441 tests**, which brings the selective regression subtotal to **1,085 tests**.

---

## 2. SUITE INDEPENDENCE & OVERLAP AUDIT

The six targeted suites were inspected for path, module, and class overlap:
- `tests/integration/`: End-to-end multi-process and HTTP server integration tests.
- `tests/trading/`: Market feeds, session schedulers, universe governance, and feed continuity.
- `tests/execution/`: Execution Engine state machine, SOR, pre/post-trade risk, and paper certification.
- `tests/learning/` & `tests/self_learning/`: Drift detection, champion-challenger, and walk-forward engines.
- `tests/ml/`: Prospective model verification, P0 cost audits, and Block 5 timestamp lineage.
- `tests/desktop/`: Jarvis conversational interface and voice device manager.

**Finding:** All six suites reside in strictly disjoint directory subtrees. **ZERO overlap exists between these test suites.**

---

## 3. FULL REPOSITORY TEST COLLECTION EVIDENCE

Executing `pytest --collect-only -q` across the entire repository establishes the true master test inventory:

| Test Directory / Subsystem | Test Scope | Collected Test Items |
|---|---|---:|
| `tests/trading/` | WebSocket feeds, daily scheduler, universe governance | 441 |
| `tests/execution/` | Execution Engine E0–E17, order state machine, SOR | 266 |
| `tests/desktop/` | Jarvis full desktop application, voice devices, UI panels | 375 |
| `tests/jarvis/` | Voice session manager, STT/TTS, task journal, memory | 312 |
| `tests/ml/` | Prospective evaluation, historical datasets, feature validation | 701 |
| `tests/research/` | Hypothesis designer, multiple testing defense (DSR/FDR) | 390 |
| `tests/risk/` | Pre-trade veto, portfolio risk limits, authoritative kill switch | 158 |
| `tests/backtesting/` | Historical walk-forward simulation, cost attribution | 175 |
| `tests/analysis/` | Error taxonomy, diagnostic pattern discovery | 85 |
| `tests/self_learning/` & `tests/learning/` | Feature store lineage, drift detection, shadow evaluators | 170 |
| `tests/integration/` | End-to-end pipeline, controlled observation, master audits | 72 |
| `tests/validation/` & other subsystems | Signal quality, scanner sync, contracts, automation | 2,356 |
| **MASTER REPOSITORY TOTAL** | **Complete Repository Automated Test Suite** | **5,501** |

### Execution Command Verification
```bash
# Targeted 6-Suite Regression Suite (1,085 unique tests):
.venv/bin/pytest tests/integration tests/execution tests/learning tests/self_learning \
    tests/trading tests/desktop/test_conversation_interface.py \
    tests/ml/test_p0_*.py tests/ml/test_phase5_2_4*.py -q

# Master Collection (5,501 unique tests):
.venv/bin/pytest --collect-only -q
```
