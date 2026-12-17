# STOCK_BOT — CANDIDATE DATA PARITY REPORT
## Input Equality, Non-Mutation & Point-in-Time Integrity Certification

**Document ID:** `DOC-SHADOW-PARITY-AUDIT-2026-V1`  
**Classification:** Model Risk Governance & Quantitative Parity Verification  
**Author:** Principal Quantitative Researcher, CTO & Senior Algorithmic Trading Systems Engineer  
**Scope:** Dual Leaders Universe (`HDFCBANK`, `BHARTIARTL`) across C5, C6, and C9  

---

## 1. PARITY AUDIT SUMMARY

```
========================================================================================
Audit Metric                                 | Verified Value
----------------------------------------------------------------------------------------
Total Evaluated Decision Points              | 62
Decisions with 100% Cryptographic Parity     | 62
Parity Violations Detected                   | 0
Parity Compliance Rate                       | 100.00%
Point-in-Time Classifier Version             | PointInTimeRegimeClassifier-v1.0
Non-Mutation Verification                    | 100% PASS (Zero mutation of source snapshot)
========================================================================================
```

---

## 2. CROSS-CANDIDATE DECISION COMPARISON

```
========================================================================================
Candidate Model               | Total Decisions | Eligible Trades | Rejected Setups
----------------------------------------------------------------------------------------
Candidate C5 (Benchmark)      |              62 |              62 |               0
Candidate C6 (Primary Chall)  |              62 |              41 |              21
Candidate C9 (Experimental)   |              62 |              13 |              49
========================================================================================
```

### Parity Invariant Confirmed:
Every candidate was provided with an exact identical market data snapshot (verified via SHA-256 digest matching `market_snapshot_hash`). Differences in trade eligibility stem purely from authorized candidate logic (e.g. C6 regime gate rejecting choppy/counter-trend regimes, and C9 applying obstacle clearance and restrictive time windows).
