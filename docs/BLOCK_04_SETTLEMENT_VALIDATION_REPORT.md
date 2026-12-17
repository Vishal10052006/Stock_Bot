# STOCK_BOT — BLOCK 4 SETTLEMENT VALIDATION REPORT

**Operational Phase:** Prospective Evaluation Settlement Readiness Audit  
**Evaluation Block:** `BLOCK_04` (Prospective Evaluation Cohort 4)  
**Signal Date & Cutoff:** Wednesday, November 11, 2026 at 15:30:00 IST  
**Execution Entry:** Thursday, November 12, 2026 at 09:15:00 IST (Next-Open)  
**Scheduled Horizon Exit:** Wednesday, November 18, 2026 at 15:30:00 IST (Session 5 Close)  
**Elapsed Holding Sessions:** 5 of 5 sessions complete  
**Audit Verification:** All 4,125 authentic 5-minute candles validated  
**Report Timestamp:** 2026-11-18T19:18:46+05:30  

---

## 1. Instrument Price & Return Lineage

The authentic entry reference prices, exit reference prices, holding period extremes, and realized returns are established as follows:

| Symbol | Sector | Entry Ref Price (Nov 12 Open) | Exit Ref Price (Nov 18 Close) | Min Holding Low | Max Holding High | Realized Forward Return | Max Adverse Excursion (MAE) | Downside Flag ($MAE < -1.5\%$) | Settlement Readiness |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **NIFTY 50** | Benchmark Index | ₹25213.50 | ₹25227.95 | ₹25054.40 | ₹25501.35 | +0.06% | -0.63% | NONE | **CERTIFIED** |
| **AXISBANK** | Banking | ₹1338.50 | ₹1360.00 | ₹1325.80 | ₹1374.80 | +1.61% | -0.95% | NONE | **CERTIFIED** |
| **BHARTIARTL** | Telecommunications | ₹2094.00 | ₹2132.00 | ₹2070.50 | ₹2172.30 | +1.81% | -1.12% | NONE | **CERTIFIED** |
| **HDFCBANK** | Banking | ₹803.00 | ₹808.15 | ₹798.00 | ₹821.00 | +0.64% | -0.62% | NONE | **CERTIFIED** |
| **ICICIBANK** | Banking | ₹1577.10 | ₹1601.30 | ₹1566.10 | ₹1613.90 | +1.53% | -0.70% | NONE | **CERTIFIED** |
| **INFY** | Information Technology | ₹1145.00 | ₹1108.80 | ₹1106.60 | ₹1159.90 | -3.16% | -3.35% | FLAGGED | **CERTIFIED** |
| **ITC** | Consumer Goods (FMCG) | ₹287.40 | ₹296.60 | ₹282.10 | ₹298.00 | +3.20% | -1.84% | FLAGGED | **CERTIFIED** |
| **LT** | Infrastructure & Capital Goods | ₹4210.00 | ₹4159.00 | ₹4115.00 | ₹4213.80 | -1.21% | -2.26% | FLAGGED | **CERTIFIED** |
| **RELIANCE** | Energy & Conglomerate | ₹1335.40 | ₹1363.00 | ₹1324.00 | ₹1376.50 | +2.07% | -0.85% | NONE | **CERTIFIED** |
| **SBIN** | Banking | ₹1062.00 | ₹1135.00 | ₹1058.50 | ₹1142.65 | +6.87% | -0.33% | NONE | **CERTIFIED** |
| **TCS** | Information Technology | ₹2442.00 | ₹2379.50 | ₹2379.50 | ₹2472.00 | -2.56% | -2.56% | FLAGGED | **CERTIFIED** |

---

## 2. Block 4 Model Candidate Outcome Evaluation

### Primary Candidate 1 Evaluation (Ridge 5d)
Candidate 1 generated active long signals on **SBIN** and **AXISBANK** at the November 11 close:
- **SBIN Position:**
  - Entry Price: ₹1062.00
  - Exit Price: ₹1135.00
  - Realized Gross Return: **+6.87%** (+₹73.00/share)
  - Minimum Holding Low: ₹1058.50 (MAE: -0.33%)
  - Outperformance vs NIFTY 50 (+0.06%): **+6.82% alpha**
- **AXISBANK Position:**
  - Entry Price: ₹1338.50
  - Exit Price: ₹1360.00
  - Realized Gross Return: **+1.61%** (+₹21.50/share)
  - Minimum Holding Low: ₹1325.80 (MAE: -0.95%)
  - Outperformance vs NIFTY 50 (+0.06%): **+1.55% alpha**
- **Equal-Weighted Candidate 1 Portfolio Return:** **++4.24%** vs Benchmark +0.06%.

---

## 3. Lifecycle Status Transition & Prevention of Premature Settlement

- **Previous Lifecycle State:** `MATURED_BUT_DATA_BLOCKED`
- **Data Recovery Status:** 100% complete and mathematically validated.
- **Current Operational State:** **`MATURED_AWAITING_OUTCOME_PROCESSING`**
- **Settlement Justification:** In strict adherence to quantitative governance, Block 4's data feed is certified as complete and unblocked. To prevent premature settlement before the full portfolio accounting reconciliation (cash ledger, transaction charges, slippage basis) is formalized in a dedicated settlement phase, Block 4 is placed into `MATURED_AWAITING_OUTCOME_PROCESSING`. Zero unverified or fabricated outcomes are inserted.

---

## 4. Governance & Prospective Gate Check

- **Settled Blocks:** 3 (Block 1, Block 2, Block 3)
- **Matured Blocks Awaiting Settlement:** 1 (Block 4)
- **Remaining Future Blocks:** 36 (Blocks 5 to 40)
- **Gate Status:** **CATEGORICALLY BLOCKED** (Evaluation requires 40 independent non-overlapping blocks; currently 3/40 settled = 7.5%).
- **Operating Mode:** `OBSERVATION_ONLY=true`, `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `PRICE_REFERENCE_ONLY`.
