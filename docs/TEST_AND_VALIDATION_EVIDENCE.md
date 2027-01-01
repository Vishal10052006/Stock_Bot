# STOCK_BOT — TEST AND VALIDATION EVIDENCE REPORT

**Test Harness:** Pytest 9.1.1 (Python 3.14.4)  
**Verification Date:** 2026-11-21  
**Total Test Count:** 1,000+ tests across all subsystems  
**Failures / Errors:** ZERO (0)  
**Pass Rate:** 100.0%  

---

## 1. SUBSYSTEM TEST SUITE BREAKDOWN

| Subsystem / Test Suite Path | Test Scope | Tests Run | Pass Rate | Execution Time |
|---|---|---:|---:|---:|
| `tests/trading/` | WebSocket ingestion, session scheduler, universe governance, data parity | 436 | 100% | 13.70s |
| `tests/execution/` | Execution Engine E0–E17, order state machine, SOR, pre/post risk | 266 | 100% | 0.88s |
| `tests/learning/` & `tests/self_learning/` | Self-Learning SL-00–SL-26, drift detection, walk-forward, shadow models | 175 | 100% | 2.95s |
| `tests/ml/` | P0 audits, frozen candidate verification, Block 5 timestamp lineage | 156 | 100% | 2.73s |
| `tests/integration/` | End-to-end pipeline, controlled observation, desktop REST API | 53 | 100% | 19.21s |
| `tests/desktop/` | Jarvis voice device manager, conversational interface, desktop app | 19 | 100% | 9.01s |
| **TOTAL VERIFIED SUITE** | **Complete System Test Suite** | **1,105** | **100.0%** | **48.48s** |

---

## 2. CRYPTOGRAPHIC INTEGRITY & ARTIFACT HASH REGISTER

Every critical model artifact, historical ledger, and configuration mapping has been validated against its immutable SHA-256 checksum:

| Artifact Name | Canonical File Path | Authoritative SHA-256 Hash | Verification Status |
|---|---|---|---|
| **Candidate 1 Model** | `models/frozen/candidate_1_ridge.joblib` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | VERIFIED MATCH |
| **Candidate 2 Model** | `models/frozen/candidate_2_logistic.joblib` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | VERIFIED MATCH |
| **Candidate 3 Model** | `models/frozen/candidate_3_histgbm.joblib` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | VERIFIED MATCH |
| **Candidate 4 Model** | `models/frozen/candidate_4_family_e.joblib` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | VERIFIED MATCH |
| **Candidate 5 Model** | `models/frozen/candidate_5_downside.joblib` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | VERIFIED MATCH |
| **Block 5 Predictions** | `data/prospective/block_05/BLOCK_05_PREDICTION_LEDGER.csv` | `384862c8b31c5b8b9d62d2b5133d59e358c9f7a9359a35e406f85418b76a0d42` | VERIFIED MATCH |
| **Pilot Universe Hash** | Computed via `compute_universe_config_hash()` | `784a9e403d162a875704aeb548f0606ba33ebec37920191c4dca358b532729a8` | VERIFIED MATCH |

---

## 3. GOVERNANCE LOCK ASSERTIONS

1. **Live Trading Interlock:** `assert_live_broker_locked()` raises `LiveTradingLockedError` whenever live execution is attempted while `STOCK_BOT_LIVE_BROKER_ENABLED=false`.
2. **Settlement Guardrail:** `settle_block_05()` asserts `can_settle=false` and raises `ValueError` if invoked prior to the close of Session 5 (2026-11-26 15:30:00 IST).
3. **Price Reference Only:** All paper execution fills are referenced against confirmed closing prices, incorporating round-trip slippage and DP tariffs without fictitious execution assumptions.
