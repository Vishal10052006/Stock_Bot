# STOCK_BOT — P0 DEFINITION A/B REPORTING CONTROLS
## CANONICAL FILTERED STRATEGY SPECIFICATION & CALCULATION VARIANT GOVERNANCE

**Authority:** Senior Quantitative Auditor, Financial Controls Engineer, and Independent CTO Reviewer  
**Audit Date:** Saturday, November 21, 2026 (System Local Time: `2026-11-21T08:10:00+05:30`)  
**Scope:** Governance Rules Separating Definition A (Canonical) from Definition B (Alternative)  

---

### 1. Specification of the Two Definitions

`Filtered Strategy A` and `Filtered Strategy B` refer to the **same underlying trading model** (`Candidate 1 with Candidate 5 Downside Overlay`), but reflect two alternative historical calculation definitions regarding Block 2:

1. **Definition A (Canonical Benchmark Definition):**
   - Source Ledger: `docs/BLOCK_04_BENCHMARK_COMPARISON.csv`
   - Mechanism: In Block 2, Candidate 1's Rank 2 pick (SBIN) was replaced by a defensive cash allocation or defensive buffer, yielding net return **+3.6670%**.
   - Returns across 4 blocks: Block 1 = +1.2155%, Block 2 = **+3.6670%**, Block 3 = +9.0528%, Block 4 = **0.0000%** (100% Cash Veto).
   - Compounded 4-Block TWR: **+14.4259%** ($pprox \mathbf{+14.43\%}$).
   - Status: **CANONICAL_PRIMARY_STRATEGY_DEFINITION**.

2. **Definition B (Alternative Pass-Through Calculation Variant):**
   - Source Ledger: `docs/BLOCK_04_CUMULATIVE_TWR_EXACT_REPRODUCTION.csv`
   - Mechanism: In Block 2, both of Candidate 1's top picks (`HDFCBANK` downside prob 0.0415, `SBIN` downside prob 0.1235) passed strictly below the 0.50 threshold, so no cash veto occurred, and Block 2 return remained unfiltered at **+4.3394%**.
   - Returns across 4 blocks: Block 1 = +1.2155%, Block 2 = **+4.3394%**, Block 3 = +9.0528%, Block 4 = **0.0000%** (100% Cash Veto).
   - Compounded 4-Block TWR: **+15.1681%** ($pprox \mathbf{+15.17\%}$).
   - Status: **ALTERNATIVE_CALCULATION_DEFINITION**.

---

### 2. Strict Reporting Controls

1. **Canonical Reporting Rule:** All primary executive dashboards, canonical benchmark comparison tables, and formal evaluation registers must use **Definition A (+14.43%)**.
2. **Explicit Labeling in Expanded Reports:** When Definition B (+15.17%) is displayed, it must be explicitly labeled as `Strategy Variant B (Alternative Pass-Through Definition)` alongside Definition A.
3. **Alpha Metric Traceability:** Every alpha calculation must specify whether it evaluates Definition A (Arithmetic Alpha vs NIFTY = **+504.10 bps**) or Definition B (Arithmetic Alpha vs NIFTY = **+571.34 bps**).
4. **No Candidate Proliferation:** Definition B must **never** be registered as an independent candidate model in `scheduler_state.json` or model governance registers. It is an accounting variant, not a separate model.
