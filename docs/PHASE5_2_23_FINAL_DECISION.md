# STOCK_BOT — PHASE 5.2.23: FINAL AUDIT DECISION
## Independent Historical Market Data Recovery & Block 3 Settlement Verdict

**Auditor Authority:** Senior Market-Data Engineer, Quantitative Strategist & Systems Validation Auditor  
**Date of Verdict:** November 16, 2026  
**Operating Mode:** `OBSERVATION_ONLY`  
**Broker Connectivity:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Simulated Paper Trading Only)  
**Capital Allocated:** ₹0.00 (Zero Real Capital)  
**Model Promotion Status:** **LOCKED** (Requires $\ge 40$ Non-Overlapping Settled Blocks)

---

## 1. Authoritative Decision Token

```
BLOCK3_DATA_RECOVERED_AND_SETTLED
```

---

## 2. Decision Justification & Evidentiary Findings

1. **Authentic Market Data Recovery:**
   - 4,279 continuous 5-minute candles successfully recovered from the authorized Upstox API v3 endpoint for all 10 certified equity universe stocks plus the benchmark `NIFTY 50` across November 4–11, 2026.
   - All 11 raw chunk files are saved in `paper/sessions/H16_DATA/raw_chunks/` and cryptographically registered with SHA-256 hashes.
   - Zero missing sessions, zero missing candles, zero duplicate timestamps, and zero synthetic interpolation.

2. **Calendar Reconciliation:**
   - NSE calendar ground truth verified: Nov 04 was a regular trading session (75 bars), Nov 08 was Diwali Laxmi Pujan Muhurat Trading (14 bars), Nov 10 was the official Diwali Balipratipada exchange holiday (0 bars), and Nov 11 was a regular trading session (75 bars).
   - Exactly 5 full regular sessions plus 1 special Muhurat session elapsed between Entry Close (2026-11-03 15:30) and Exit Close (2026-11-11 15:30).

3. **Block 3 Outcome Settlement:**
   - All 50 predictions (5 candidate models across 10 equities) generated as of 2026-11-03 close were fully settled against verified 2026-11-11 exit prices.
   - Exact entry, exit, minimum holding low, and MAE prices are documented in [`docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv).

4. **Candidate Performance Highlights:**
   - **Candidate 1 (Ridge 5d):** Top-2 selection (`SBIN` +9.37%, `AXISBANK` +8.41%) generated **+8.8932% Gross TWR (+8.5721% Net TWR)**, outperforming the universe by **+351.52 bps** and NIFTY 50 by **+282.78 bps**.
   - **Candidate 1 Top-2 C5 Filtered:** Defensive filter correctly identified `AXISBANK`'s downside risk probability (0.5529) and concentrated 100% in `SBIN`, yielding **+9.3739% Gross TWR (+9.0528% Net TWR)** with **+399.60 bps** alpha vs Universe and **+330.86 bps** alpha vs NIFTY 50.
   - **Candidate 5 (Downside Risk Logistic):** Achieved **100.0% Recall** and **0.9375 ROC-AUC** in classifying adverse excursions, correctly identifying the only two downside breaches (`INFY` -3.05% and `TCS` -3.17%).
   - **Candidates 3 & 4:** Retained as `PERMANENTLY_REJECTED` per governance immutability.

5. **Evidence Gate Progress:**
   - Settled Blocks: **3 / 40 blocks (7.5%)** (`BLOCK_01`, `BLOCK_02`, `BLOCK_03`).
   - All 3 blocks are non-overlapping, calendar-independent, and fully settled against authentic market data.
   - Model promotion remains strictly locked until all 40 independent blocks mature.

---

## 3. Governance Locks & System Invariants

- `OBSERVATION_ONLY`: **MAINTAINED**
- `STOCK_BOT_LIVE_BROKER_ENABLED`: **LOCKED FALSE**
- Real Capital: **₹0.00**
- Model Retraining / Recalibration: **PROHIBITED**
- Model Promotion: **LOCKED (3/40 Blocks)**
- Ledger Immutability: **STRICTLY PRESERVED**

---

## 4. Deliverables Index

1. [`docs/PHASE5_2_23_DATA_RECOVERY_REPORT.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_DATA_RECOVERY_REPORT.md)
2. [`docs/PHASE5_2_23_RAW_DATA_MANIFEST.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_RAW_DATA_MANIFEST.csv)
3. [`docs/PHASE5_2_23_DATA_INTEGRITY_REPORT.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_DATA_INTEGRITY_REPORT.md)
4. [`docs/PHASE5_2_23_MISSING_DATA_REGISTER.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_MISSING_DATA_REGISTER.csv)
5. [`docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv)
6. [`docs/PHASE5_2_23_BLOCK3_PERFORMANCE.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_BLOCK3_PERFORMANCE.csv)
7. [`docs/PHASE5_2_23_CANDIDATE_METRICS.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_CANDIDATE_METRICS.csv)
8. [`docs/PHASE5_2_23_BENCHMARK_COMPARISON.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_BENCHMARK_COMPARISON.csv)
9. [`docs/PHASE5_2_23_TEST_REPORT.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_TEST_REPORT.md)
10. [`docs/PHASE5_2_23_FINAL_DECISION.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_FINAL_DECISION.md)
11. [`docs/PHASE5_2_23_BLOCK_CALENDAR.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_BLOCK_CALENDAR.csv)
