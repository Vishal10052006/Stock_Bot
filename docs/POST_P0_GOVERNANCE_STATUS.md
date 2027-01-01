# POST_P0_GOVERNANCE_STATUS.md
# STOCK_BOT — POST-P0 GOVERNANCE LOCK & PROJECT OPERATIONAL STATUS

**Authority:** Senior Quantitative Research Engineer, Independent Model Validation Lead & CTO  
**Project Milestone:** Formal Closure of P0 Audit Track & Return to Prospective Validation  
**Operating Mode:** Observation-Only Simulation (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Evaluation Roadmap:** 4 / 40 Settled Independent Blocks (10.0% Roadmap Completion)  
**Active Cohort:** Block 5 (`BLOCK_05`, Frozen, Non-Settled, Mid-Horizon Holding)  
**Effective Date:** Saturday, November 21, 2026 (`2026-11-21T08:54:23+05:30`)  

---

### 1. Permanent Closure of the P0 Forensic Audit Track

The P0 evidence verification and forensic re-audit track is **permanently closed and accepted with conditions**. All five foundational verification deliverables are preserved without modification:
1. `P0_FINAL_DP_SOURCE_VERIFICATION.md` — Authoritative source provenance and CDSL circular reconciliation.
2. `P0_FINAL_TEST_MANIFEST_VERIFICATION.md` — 675-nodeID test manifest and progression audit.
3. `P0_FINAL_MATRIX_EVIDENCE_VERIFICATION.md` — 36-row portfolio cost matrix cell-by-cell verification.
4. `P0_FINAL_PRIMARY_SOURCE_REGISTER.csv` — Primary statutory, broker, and unverified circular register.
5. `P0_FINAL_INDEPENDENT_EVIDENCE_DECISION.md` — Formal CTO evidence acceptance memorandum.

#### Non-Reopening Directive:
Resolved P0 discrepancies (DISC-P0-001 through DISC-P0-013) **shall not be reopened** unless new, contradictory primary physical evidence emerges. Engineering focus is strictly redirected to prospective prediction quality and statistical validation.

---

### 2. Codified Audit Limitations & Invariant Assumptions

The authoritative system state incorporates the following explicit accounting determinations:
1. **CDSL Circular Classification:** CDSL policy circular numbers 436, 225, 491, and 499 are formally classified as **`SOURCE_UNVERIFIED_PENDING_EXTERNAL_REGULATORY_INSPECTION`** because physical PDF copies are not stored within this sandboxed local filesystem.
2. **Upstox Broker Tariff Invariant:** The broker-specific customer tariff of **₹13.50 flat fee + 18% GST (₹2.43) = ₹15.93 per ISIN debited per trading day** is verified from the Upstox Schedule of Demat Charges and is the active tariff for the paper execution harness. It is not generalized as a universal depository fee.
3. **Turnover Formula Correction:** The non-DP statutory forward cost model is strictly evaluated on component-wise actual turnover ($T_{\text{buy}}, T_{\text{sell}}$), eliminating the earlier $2\times$ turnover double-counting bug. A 100% invested ₹100,000 portfolio produces **$22.2245\text{ bps}$**, not $44.4490\text{ bps}$.
4. **Historical Settlement Preservation:** The historical flat 32.11 bps deduction in Blocks 1–4 is preserved as an immutable reporting convention.
5. **Universe EW Undercoverage Warning:** The 10-stock Universe Equal-Weight benchmark has a statutory delivery floor of **$38.1545\text{ bps}$**. The historical deduction of 32.11 bps reflects a **$-6.0445\text{ bps}$ undercoverage** (`HISTORICAL_COST_UNDERCOVERAGE`).
6. **Top-2 Candidate Buffer:** Active 2-stock candidate portfolios have a statutory delivery floor of **$25.4105\text{ bps}$**. The historical 32.11 bps deduction provided an execution friction buffer of **$+6.6995\text{ bps}$** (`ADEQUATE_STATUTORY_COVERAGE`).

---

### 3. Absolute Governance Invariants (Frozen Evaluation Design)

The following governance invariants remain strictly enforced across all modules:

```
+---------------------------------------------------------------------------------------+
|                             SYSTEM GOVERNANCE INVARIANTS                              |
+---------------------------------------------------------------------------------------+
| 1. LIVE BROKER HARD-LOCK  : STOCK_BOT_LIVE_BROKER_ENABLED=false (Zero live orders)    |
| 2. HISTORICAL IMMUTABILITY: Blocks 1–4 settled ledgers and chunk files are UNTOUCHED  |
| 3. BLOCK 5 FROZEN STATE   : SHA-256 (384862c8b31c785c00bd01b1d5626d3d56bc9fac...)     |
|                             remains in INITIALIZED_AWAITING_HOLDING_PERIOD            |
| 4. NO PREMATURE SETTLEMENT: Block 5 settlement blocked until Nov 26 15:30:00 IST      |
| 5. PROMOTION GATE LOCKED  : Requires 40 settled blocks; currently 4 / 40 = 10.0%      |
| 6. CANDIDATE ARTIFACTS    : Frozen joblib binaries unmodified; retraining BARRED      |
| 7. EVALUATION TRACKS      : 5-session cross-sectional track kept strictly separate    |
|                             from separate Phase G intraday validation track           |
| 8. ZERO BLOCK 6           : Initiating Block 6 prior to Block 5 settlement is BARRED   |
+---------------------------------------------------------------------------------------+
```

---

### 4. Roadmap & Statistical Validation Target

* **Current Progress:** 4 settled independent blocks completed.
* **Governance Standard:** 40 settled independent blocks required before candidate model promotion can be evaluated.
* **Promotion Threshold:** $p < 0.01$ under session-clustered block-level bootstrap testing against both NIFTY 50 and Universe Equal-Weight benchmarks.
* **Independent Evaluation Unit:** Individual blocks (5 sessions of held positions), **NOT** individual trade rows or model predictions.
