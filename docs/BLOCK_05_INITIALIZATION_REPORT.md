# STOCK_BOT — BLOCK 5 PROSPECTIVE INITIALIZATION REPORT
## FORMAL EVALUATION COHORT 5 INITIALIZATION, PREDICTION FREEZING & LINEAGE CERTIFICATION

**Authority:** Principal Quantitative Research Engineer & Lead Systems Auditor  
**Date of Initialization:** November 20, 2026 (Signal Cutoff: 2026-11-18 15:30:00 IST)  
**Evaluation Cohort:** Block 5 (Prospective Evaluation Cohort 5)  
**Signal Date:** Wednesday, November 18, 2026 at 15:30:00 IST  
**Modeled Entry Reference:** Thursday, November 19, 2026 at 09:15:00 IST (Next-Open Execution)  
**Five Scheduled Sessions:** Nov 19, Nov 20, Nov 23, Nov 25, Nov 26, 2026  
**Scheduled Exit Reference:** Thursday, November 26, 2026 at 15:30:00 IST (Session 5 Close)  
**Lifecycle State:** **`INITIALIZED_AWAITING_HOLDING_PERIOD`**  
**Settlement Status:** **`NON_SETTLED` (Awaiting Future Market Evidence)**  
**Operating Mode:** **`OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)**

---

## 1. EXECUTIVE SUMMARY

In strict accordance with the 40-block prospective governance protocol, Evaluation Block 5 is formally initialized following the successful settlement of Block 4.

### Core Governance Highlights:
1. **Zero Lookahead Prediction Generation:**
   - Exactly 50 candidate predictions (10 universe equities $\times$ 5 frozen candidate models) were generated strictly from authentic market data available at the November 18, 2026 closing auction (15:30:00 IST).
   - No prices or data from subsequent sessions were accessed or utilized.
2. **Cryptographic Prediction Freezing:**
   - All 50 predictions have been persisted into [BLOCK_05_PREDICTION_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_05_PREDICTION_LEDGER.csv).
   - The file has been cryptographically sealed with physical SHA-256 hash:
     ```
     384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230
     ```
3. **Model Hash Immutability Verified:**
   - 100% byte-for-byte SHA-256 match against the frozen model artifacts in `data/models/phase5_frozen/manifest.json`. Zero model retraining or hyperparameter re-tuning.
4. **Model Promotion Gate:**
   - **STRICTLY BLOCKED**. Settling 4 of 40 blocks represents **10.0% protocol completion**. Promotion requires 40 settled independent blocks with statistically defensible alpha ($p < 0.01$). 36 blocks remain to be observed.

---

## 2. BLOCK 5 CANDIDATE MODEL SELECTIONS & ALLOCATIONS

At the November 18, 2026 close (15:30:00 IST), each frozen model generated point-in-time predictions for the 10 liquid universe equities:

### Candidate Portfolio Allocations (Block 5)

| Candidate ID | Model Architecture | Governance Status | Rank #1 Pick | Predicted Return | Rank #2 Pick | Predicted Return | Strategy Allocation |
| :--- | :--- | :---: | :--- | :---: | :--- | :---: | :--- |
| **Candidate 1** | Ridge Regression 5d | ACTIVE | **INFY** | +1.73% | **RELIANCE** | +1.18% | 50% INFY / 50% RELIANCE |
| **Candidate 2** | Logistic Classifier 5d | ACTIVE | **INFY** | +0.59% | **LT** | +0.51% | 50% INFY / 50% LT |
| **Candidate 3** | HistGBM Classifier 5d | REJECTED | **INFY** | +1.16% | **AXISBANK** | +1.13% | 50% INFY / 50% AXISBANK |
| **Candidate 4** | Family E Rel. Strength | REJECTED | **SBIN** | +3.03% | **ICICIBANK** | +2.41% | 50% SBIN / 50% ICICIBANK |
| **Candidate 5** | Downside Risk Logistic | ACTIVE | **LT** | 0.4588* | **TCS** | 0.4832* | Lowest Downside Probability* |
| **C1 C5-Filtered** | Ridge + Downside Gate | ACTIVE | **CASH** | 0.00% | **CASH** | 0.00% | **100% Cash (Emergency Risk Halt)** |

*\*Note for Candidate 5: Ranked by lowest predicted downside probability. For Candidate 1's top picks, INFY exhibits 0.5058 downside probability and RELIANCE exhibits 0.5479 (both exceeding the 0.50 risk threshold). Consequently, Candidate 1 C5-Filtered activates emergency risk capital preservation in 100% Cash.*

---

## 3. COMPLETE BLOCK 5 PREDICTION MATRIX

All 50 predictions recorded in [BLOCK_05_PREDICTION_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_05_PREDICTION_LEDGER.csv):

| Symbol | Sector | Candidate 1 (Ridge) | Candidate 2 (Logistic) | Candidate 3 (HistGBM) | Candidate 4 (Family E) | Candidate 5 (Downside Prob) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | Banking | +0.59% | +0.39% | +1.13% | -3.51% | 0.5355 |
| **BHARTIARTL** | Telecommunications | +0.17% | +0.22% | +0.55% | +0.15% | 0.5004 |
| **HDFCBANK** | Banking | +0.51% | +0.38% | +0.70% | -0.04% | 0.5940 |
| **ICICIBANK** | Banking | -0.02% | +0.24% | +0.06% | **+2.41%** | 0.5881 |
| **INFY** | Information Technology | **+1.73%** | **+0.59%** | **+1.16%** | -15.48% | 0.5058 |
| **ITC** | Consumer Goods (FMCG) | -0.10% | +0.08% | +0.42% | +0.19% | 0.6199 |
| **LT** | Infrastructure | +0.89% | **+0.51%** | +0.79% | +0.04% | **0.4588** |
| **RELIANCE** | Energy & Conglomerate | **+1.18%** | +0.49% | +0.40% | -0.15% | 0.5479 |
| **SBIN** | Banking | -0.62% | -0.20% | +0.61% | **+3.03%** | 0.7356 |
| **TCS** | Information Technology | +1.09% | +0.47% | +0.96% | -16.85% | **0.4832** |

---

## 4. SCHEDULED TIMELINE & INDEPENDENCE VERIFICATION

Block 5 enforces strict temporal independence from Blocks 1–4:

```mermaid
flowchart LR
    B1["Block 1 (Oct 19–27) - Settled"] --> B2["Block 2 (Oct 28–Nov 03) - Settled"]
    B2 --> B3["Block 3 (Nov 04–Nov 11) - Settled"]
    B3 --> B4["Block 4 (Nov 12–Nov 18) - Settled"]
    B4 --> B5["Block 5 (Nov 19–Nov 26) - INITIALIZED"]
```

- **Signal Generation:** 2026-11-18 15:30:00 IST (Post-Close of Block 4).
- **Session 1:** Thursday, Nov 19, 2026 (09:15 Next-Open Entry).
- **Session 2:** Friday, Nov 20, 2026 (Active Intraday).
- **Session 3:** Monday, Nov 23, 2026.
- **Holiday:** Tuesday, Nov 24, 2026 (Gurunanak Jayanti — Exchange Closed).
- **Session 4:** Wednesday, Nov 25, 2026.
- **Session 5 (Prescribed Exit):** Thursday, Nov 26, 2026 (15:30 Close).
- **Zero Shared Sessions:** Block 5 shares zero trading sessions with Blocks 1–4 or future blocks.

---

## 5. INVIOLABLE GOVERNANCE CONTROLS

1. **Broker Execution Disabled:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains strictly enforced. No orders dispatched to Upstox.
2. **Fail-Closed Settlement Lock:** Outcome calculations and settlement cannot occur until all 375 bars across all 5 regular trading sessions have elapsed and been validated.
3. **Model Promotion Frozen:** Model promotion remains categorically locked until the 40-block milestone is achieved.

---
*Report certified by Principal Quantitative Research Engineer & Lead Systems Auditor.*
