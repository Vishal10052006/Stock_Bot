# BLOCK 04 — FINAL SETTLEMENT DECISION (v3 RECONCILED)

**Lifecycle State:** `SETTLED`  
**Decision Token:** `BLOCK_04_FORMALLY_ACCEPTED_AND_SETTLED`  
**Certification Standard:** Full-Precision Source Returns & Canonical Frozen Model Identity  
**Certification Date:** 2026-11-20  

---

## 1. Resolution of the Final Two Reconciliation Items

### A. Full-Precision Source Return Equity Progression
Every intermediate and terminal portfolio balance is derived strictly from authoritative source ledger returns without relying on previously reported prose balances:
- **Candidate 1 Unfiltered Top-2:**
  - B1 Close: ₹10,121,554.40 (+1.215544%)
  - B2 Close: ₹10,560,764.07 (+4.339350%)
  - B3 Close: ₹11,466,038.05 (+8.572050%)
  - B4 Close: **₹11,400,979.75** (-0.567400%) [1-paise variance resolved to half-up float rounding: 11400979.7475]
  - **Cumulative TWR:** **+14.009797% (+14.01%)**
- **Candidate 1 Downside-Filtered (Overlay):**
  - B1 Close: ₹10,121,554.40 (+1.215544%)
  - B2 Close: ₹10,560,764.07 (+4.339350%)
  - B3 Close: ₹11,516,808.92 (+9.052800%)
  - B4 Close: **₹11,516,808.92** (0.000000%, 100% Cash Veto)
  - **Cumulative TWR:** **+15.168089% (+15.17%)**
- **NSE NIFTY 50 Index Benchmark:**
  - B1 Close: ₹9,907,080.00 (-0.929200%)
  - B2 Close: **₹10,337,354.39** (+4.343100%) [Reconciled from ₹10,337,337.58]
  - B3 Close: **₹10,931,152.70** (+5.744200%) [Reconciled from ₹10,931,126.96]
  - B4 Close: **₹10,902,316.32** (-0.263800%) [Reconciled from ₹10,902,316.29]
  - **Cumulative TWR:** **+9.023163% (+9.02%)**
- **Equal-Weight Universe Benchmark (10 Equities):**
  - B1 Close: ₹9,965,036.00 (-0.349640%)
  - B2 Close: **₹10,330,072.51** (+3.663173%) [Reconciled from ₹10,330,277.92]
  - B3 Close: **₹10,852,446.71** (+5.056830%) [Reconciled from ₹10,852,654.58]
  - B4 Close: **₹10,934,872.13** (+0.759510%) [Reconciled from ₹10,934,872.10]
  - **Cumulative TWR:** **+9.348721% (+9.35%)**

### B. Canonical Frozen Model Cryptographic Identity Certified
The five candidate models are verified byte-identical to the original Phase 5.2.0 freeze:
- `Candidate_1_Ridge_5d`: `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538`
- `Candidate_2_Logistic_5d`: `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3`
- `Candidate_3_HistGBM_5d`: `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76`
- `Candidate_4_Family_E_Rel_Strength`: `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3`
- `Candidate_5_Downside_Risk_Logistic`: `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac`

All 320 prediction records across Blocks 1–4 generated from these authentic artifacts. The divergent hashes in Turn 10 are confirmed to have been an isolated prose expansion error without underlying file or ledger changes.

---

## 2. Quantitative Governance Disclosures

1. **Arithmetic Reconciliation Status:** 100% resolved across all four portfolios, intermediate progression balances, and cost schedules.
2. **Prospective Evidence Progress:** Exactly **4 out of 40 required independent non-overlapping blocks settled (10.0% completion)**. 36 blocks remain before statistical evaluation criteria can be evaluated.
3. **Strategy Profitability Status:** **UNPROMOTED**. The positive 4-block track record (+15.17% vs +9.02% NIFTY 50) is prospective observation data and does not constitute proof of persistent long-term alpha. Model promotion, threshold recalibration, and live execution remain strictly prohibited.

---

## 3. Operational State & Transition

- **Block 4 Status:** Permanently `SETTLED`.
- **Block 5 Status:** Active prospective observation in progress.
- **Guardrails:** `OBSERVATION_ONLY=true`, `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `PRICE_REFERENCE_ONLY`.
