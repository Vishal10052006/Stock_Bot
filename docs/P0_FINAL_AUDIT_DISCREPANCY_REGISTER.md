# P0_FINAL_AUDIT_DISCREPANCY_REGISTER.md
# STOCK_BOT — FINAL FORENSIC DISCREPANCY REGISTER & RESOLUTION STATUS

**Auditor:** Senior Quantitative Auditor & Financial Controls Lead  
**Audit Status:** Closed & Permanently Resolved  
**Scope:** Cumulative Review of All Audit Discrepancies (DISC-P0-001 through DISC-P0-013)  

---

### Master Discrepancy Log

| Discrepancy ID | Category | Identified Defect | Preliminary / Erroneous State | Authoritative Reconciled State | Resolution Mechanism | Final Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: |
| **DISC-P0-001** | COST_DOUBLE_COUNTING | Non-DP Forward Cost Formula Doubled Turnover | Term used $0.00222245 \cdot 2 \cdot w_i C$, yielding $44.449	ext{ bps}$. | Formula restructured to component-wise turnover ($T_{	ext{buy}}, T_{	ext{sell}}$), yielding $22.2245	ext{ bps}$. | Corrected formula in `P0_FINAL_COST_FORMULA_CORRECTION.md` & unit tests. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-002** | DP_TARIFF_PROVENANCE | Conflation of CDSL and Broker DP Charges | ₹5.50 and ₹13.50 called interchangeable; ₹15.93 termed "universal". | Disentangled CDSL depository fee (₹5.50) from Upstox retail tariff (₹13.50+GST = ₹15.93). | Published `P0_DP_TARIFF_PROVENANCE_RESOLUTION.md` with primary circulars. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-003** | TEST_COUNT_AMBIGUITY | Test Identity & Execution Count Conflation | Inconsistent test counts reported (636, 644, 651, 659). | Established exact inventory: 661 ML + 8 Trading = 669 unique test identities. | Exported `P0_FINAL_UNIQUE_TEST_IDENTITY_MANIFEST.csv`. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-004** | TARGETED_TEST_DOUBLE_COUNT | 43 Targeted Tests Treated as Additive Group | 43 targeted tests added to 636 ML baseline (erroneously claiming 679). | Proved 43 targeted tests are a 100% internal subset of `tests/ml/`. | Demonstrated subset proof in `P0_FINAL_TEST_IDENTITY_RECONCILIATION.md`. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-005** | BENCHMARK_COST_CONFUSION | Deducting DP & STT from Theoretical NIFTY Index | NIFTY 50 price index subjected to 32.11 bps delivery friction deduction. | Separated theoretical index ($0	ext{ bps}$) from historical synthetic proxy (32.11 bps). | Formalized 4 layers in `P0_BENCHMARK_ACCOUNTING_SEPARATION.md`. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-006** | COST_UNDERCOVERAGE | Historical 32.11 bps Undercharges 10-Stock EW | Historical flat deduction claimed to provide execution buffer for all entities. | 10-stock Universe EW statutory floor is $38.1545	ext{ bps}$ ($-6.0445	ext{ bps}$ undercoverage). | Officially classified as `HISTORICAL_COST_UNDERCOVERAGE` in 36-row matrix. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-007** | BUFFER_QUANTIFICATION | Top-2 Candidate Cost Buffer Misstated | Vague friction buffer claims without portfolio-specific proof. | Proved 2-stock candidate floor is $25.4105	ext{ bps}$, leaving exact $+6.6995	ext{ bps}$ buffer. | Persisted in `P0_FINAL_PORTFOLIO_COST_MATRIX.csv`. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-008** | FILTERED_STRATEGY_SEMANTICS | Ambiguity Between Definition A and Definition B | Divergent compounded returns (+14.43% vs +15.17%) unexplained. | Formalized Definition A (+14.43%, B2 filtered) and Definition B (+15.17%, B2 raw). | Codified reporting protocol in `P0_DEFINITION_A_B_REPORTING_CONTROLS.md`. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-009** | CASH_POSITION_COSTING | Delivery Costs Deducted from 100% Cash | Block 4 cash filter assumed to incur transaction costs. | Verified 100% cash position incurred ₹0 turnover, 0 debits, and 0.00 bps cost. | Verified row 33 & 34 as `EXACT_ZERO_CASH_MATCH`. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-010** | STAMP_DUTY_TURNOVER_LEG | Stamp Duty Assumed on Round-Trip Turnover | 0.015% stamp duty multiplied by buy + sell turnover. | Clarified Indian Stamp Act levies 0.015% exclusively on buy-side turnover. | Reconciled in statutory evidence register and unit tests. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-011** | GST_TAXABLE_BASE | GST Applied to Statutory Taxes (STT & Stamp Duty) | 18% GST erroneously applied to entire transaction tax subtotal. | Clarified GST applies strictly to service fees (Exchange txn + SEBI fees). | Codified exact tax base in formula correction report. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-012** | MODEL_PROMOTION_GOVERNANCE | Premature Promotion Eligibility Claims | Informal references to model viability prior to 40-block roadmap. | Formally locked promotion gate: 4/40 blocks (10.0%), promotion strictly barred. | Hard-coded gate in `paper/sessions/scheduler_state.json` and unit tests. | **RESOLVED_PERMANENTLY** |
| **DISC-P0-013** | LIVE_BROKER_LOCK | Potential Live Order Routing Ambiguity | Absence of continuous hard-check on broker order execution. | Hard-coded `STOCK_BOT_LIVE_BROKER_ENABLED=false` with fail-closed assertion tests. | Verified in unit test suite and environment configuration. | **RESOLVED_PERMANENTLY** |
