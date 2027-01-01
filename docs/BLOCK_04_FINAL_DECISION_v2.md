# BLOCK 04 — FINAL SETTLEMENT DECISION (v2 ERRATUM CERTIFIED)

**Lifecycle State:** `SETTLED`  
**Decision Token:** `BLOCK_04_FORMALLY_ACCEPTED_AND_SETTLED`  
**Erratum Status:** FULLY RECONCILED (v2 Equity Progression Corrected)  
**Certification Date:** 2026-11-20  
**Audit Standard:** Strict Full-Precision Sequential Compounding  

---

## 1. Resolution of Errata & Numerical Consistency

All previous prose discrepancies have been reconciled against the physical ledger records:
1. **Scenario A Friction:** 32.1100 bps baseline preserved as historical proxy; strict exchange GST reconciled to 0.1314 bps; +0.0486 bps residual transparently classified as DP fee buffer.
2. **Candidate 5 Semantics:** Confirmed that -0.48% gross / -0.80% net is a hypothetical least-risk ranking benchmark; production strategy executed 100% Cash (0.00% return) via defensive risk veto; classifier accuracy confirmed at 40.0% with 100.0% sensitivity.
3. **Equity Progression Arithmetic:** All intermediate equity balances and terminal values now strictly match sequential multiplication $E_b = E_{b-1} \times (1 + r_b)$:
   - Candidate 1 Unfiltered Block 2: **₹10,560,764.07**
   - Candidate 1 Filtered Block 3: **₹11,516,808.92**
   - Candidate 1 Filtered Cumulative TWR: **+15.168089% (+15.17%)**

---

## 2. Distinction Between Arithmetic, Evidence, and Strategy Profitability

As mandated by quantitative audit governance, the bot enforces three distinct categories:
- **Arithmetic Reconciliation (ACCEPTED):** All accounting ledgers, cost deductions, and compounded equity curves are mathematically reconciled and free from discrepancies.
- **Prospective Evidence Progress (ACTIVE - 10.0% COMPLETE):** 4 of 40 required independent non-overlapping blocks are settled. 36 blocks remain before statistical evaluation criteria can be evaluated.
- **Strategy Profitability Status (UNPROMOTED):** Positive performance over 4 blocks (+15.17% vs +9.02% NIFTY 50) is valid prospective observation evidence, but does **not** constitute proof of long-term alpha or strategy profitability. Model promotion remains strictly prohibited until all 40 blocks are settled.

---

## 3. Formal Settlement Closure & Transition to Block 5

- **Block 4 Status:** Formally `SETTLED` and permanently closed.
- **Block 5 Status:** Active observation lifecycle in progress under `OBSERVATION_ONLY=true`.
- **Broker Status:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Live execution strictly locked).
