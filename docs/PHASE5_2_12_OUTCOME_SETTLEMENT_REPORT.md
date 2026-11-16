# STOCK_BOT — PHASE 5.2.12 OUTCOME SETTLEMENT REPORT

## 1. Executive Summary

This report provides the formal settlement accounting audit of STOCK_BOT's outcome ledger (`data/evaluation/phase5_2_outcome_ledger.parquet` and `.jsonl`).

As of the conclusion of Session 2026-10-27, the outcome ledger contains **exactly 50 settled outcome records**, corresponding to the complete, verified settlement of the **2026-10-19** prospective observation cohort.

All pending cohorts (Sessions 2026-10-21 through 2026-10-27) and the quarantined cohort (2026-10-16) have zero settled outcomes, confirming strict compliance with the **zero premature settlement** guarantee.

---

## 2. Settlement Status Across All Prospective Cohorts

| Cohort Date | Emission Date | Holding Horizon Start | Holding Horizon End ($H=5$) | Completed Sessions Observed | Settlement Eligibility Status | Outcomes Settled | Outcomes Pending | Outcomes Quarantined |
| :--- | :---: | :---: | :---: | :---: | :--- | :---: | :---: | :---: |
| **Cohort 0** | 2026-10-16 | 2026-10-19 | 2026-10-23 | 5 Sessions | `BARRED_QUARANTINE` | **0** | 0 | 20 |
| **Cohort 1** | 2026-10-19 | 2026-10-21 | 2026-10-27 | 5 Sessions | `SETTLED_MATURED` | **50** | 0 | 0 |
| **Cohort 2** | 2026-10-21 | 2026-10-22 | 2026-10-28 | 4 Sessions | `PENDING_MATURITY` | **0** | 50 | 0 |
| **Cohort 3** | 2026-10-22 | 2026-10-23 | 2026-10-29 | 3 Sessions | `PENDING_MATURITY` | **0** | 50 | 0 |
| **Cohort 4** | 2026-10-23 | 2026-10-26 | 2026-10-30 | 2 Sessions | `PENDING_MATURITY` | **0** | 50 | 0 |
| **Cohort 5** | 2026-10-26 | 2026-10-27 | 2026-11-02 | 1 Session | `PENDING_MATURITY` | **0** | 50 | 0 |
| **Cohort 6** | 2026-10-27 | 2026-10-28 | 2026-11-03 | 0 Sessions | `PENDING_MATURITY` | **0** | 50 | 0 |
| **Total** | — | — | — | — | — | **50** | **250** | **20** |

---

## 3. Settled Cohort Realized Trajectory (Cohort 1: 2026-10-19)

The 50 settled records represent 10 equities evaluated across 5 frozen candidates over their full 5-session holding horizon:

| Symbol | Sector | Entry Price ($P_0$, Oct 19) | Exit Price ($P_5$, Oct 27) | Realized Gross Return ($R_{5d}$) | Round-Trip Friction ($39\text{ bps}$) | Realized Net Return ($R_{\text{net}}$) | Window Minimum Low | Realized $\text{MAE}_{5d}$ | Downside Event ($1 \iff \text{MAE} < -1.5\%$) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **BHARTIARTL** | Telecom | 1875.20 | 1978.80 | **+5.5247%** | -0.3900% | **+5.1347%** | 1860.70 | -0.7733% | 0 (No Drawdown) |
| **INFY** | IT | 1130.70 | 1163.00 | **+2.8566%** | -0.3900% | **+2.4666%** | 1038.05 | -8.1940% | 1 (Drawdown) |
| **TCS** | IT | 2460.90 | 2496.90 | **+1.4629%** | -0.3900% | **+1.0729%** | 2465.40 | +0.1829% | 0 (No Drawdown) |
| **ICICIBANK** | Banking | 1381.00 | 1386.90 | **+0.4272%** | -0.3900% | **+0.0372%** | 1375.10 | -0.4272% | 0 (No Drawdown) |
| **LT** | Industrials | 3661.90 | 3665.10 | **+0.0874%** | -0.3900% | **-0.3026%** | 3595.00 | -1.8269% | 1 (Drawdown) |
| **ITC** | FMCG | 260.80 | 260.00 | **-0.3067%** | -0.3900% | **-0.6967%** | 254.30 | -2.4923% | 1 (Drawdown) |
| **RELIANCE** | Energy | 1202.00 | 1196.20 | **-0.4825%** | -0.3900% | **-0.8725%** | 1163.10 | -3.2363% | 1 (Drawdown) |
| **AXISBANK** | Banking | 1236.00 | 1205.70 | **-2.4515%** | -0.3900% | **-2.8415%** | 1196.90 | -3.1634% | 1 (Drawdown) |
| **SBIN** | Banking | 973.70 | 945.10 | **-2.9372%** | -0.3900% | **-3.3272%** | 943.40 | -3.1118% | 1 (Drawdown) |
| **HDFCBANK** | Banking | 712.00 | 680.20 | **-4.4663%** | -0.3900% | **-4.8563%** | 678.65 | -4.6840% | 1 (Drawdown) |

---

## 4. Referential & Idempotency Auditing

1. **Foreign Key Integrity**: All 50 outcome rows map strictly to `prediction_id` values in `phase5_2_prediction_ledger.parquet` ($100\%$ relational validity).
2. **Replay Idempotency**: Re-running the settlement engine across all completed sessions adds 0 duplicate rows and alters 0 existing values.
3. **Quarantine Gate Enforcement**: The 20 predictions from 2026-10-16 have zero records in the outcome ledger, guaranteeing uncompromised evaluation datasets.
