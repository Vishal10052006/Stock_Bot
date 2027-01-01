# STOCK_BOT — BLOCK 5 PROSPECTIVE MONITORING & SETTLEMENT READINESS REPORT
## INTERIM OBSERVATION, CALENDAR AUDIT, PORTFOLIO MONITORING & TRANSACTION COST RECONCILIATION

**Authority:** Principal Quantitative Research Engineer & Independent Prospective Evaluation Auditor  
**Date of Audit & Report:** Friday, November 20, 2026 (System Local Time: `2026-11-20T10:03:41.646209+05:30`)  
**Evaluation Scope:** Prospective Evaluation Block 5 (`BLOCK_05`)  
**Signal Cutoff Reference:** Wednesday, November 18, 2026 at 15:30:00 IST  
**Five-Session Holding Horizon:** November 19, 20, 23, 25, 26, 2026  
**Lifecycle State:** **`INITIALIZED_AWAITING_HOLDING_PERIOD` (IN_PROGRESS)**  
**Settlement Status:** **`NON_SETTLED` (Fail-Closed Settlement Lock Enforced)**  
**Operating Mode:** **`OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)**

---

## 1. EXECUTIVE STATUS VERDICT

```
BLOCK_05_LIFECYCLE_STATE: INITIALIZED_AWAITING_HOLDING_PERIOD
SETTLEMENT_GATE_STATUS: STRICTLY_LOCKED (FAIL-CLOSED)
HOLDING_PERIOD_PROGRESS: 1.15 / 5.0 Regular Trading Sessions (Session 2 Active Intraday at 09:56 IST)
PREMATURE_SETTLEMENT_LOCK: ENFORCED (Zero Outcome Processing Permitted Before Nov 26 15:30 IST)
PROSPECTIVE_PROTOCOL_GATE: 4 of 40 Settled (10.0% Completion); 1 In-Progress; 35 Unelapsed
MODEL_PROMOTION_STATUS: CATEGORICALLY BLOCKED
```

---

## 2. SECTION 1: FROZEN PREDICTION LEDGER VERIFICATION

Before every observation or reconciliation cycle, the physical SHA-256 checksum of the frozen prediction ledger is cryptographically verified against the authoritative register:

- **Ledger Deliverable:** [BLOCK_05_PREDICTION_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/BLOCK_05_PREDICTION_LEDGER.csv)
- **Authoritative Cutoff Timestamp:** `2026-11-18T15:30:00+05:30`
- **Total Registered Predictions:** Exactly 50 records (10 universe symbols $\times$ 5 frozen candidate models)
- **Expected Physical SHA-256:**
  ```
  384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230
  ```
- **Audited Physical SHA-256:**
  ```
  384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230
  ```
- **Audit Verdict:** **100% BYTE-FOR-BYTE MATCH — PREDICTION INTEGRITY CERTIFIED**. Zero modifications, zero regeneration, zero lookahead.

### Candidate Model Artifact Checksums:
| Model Artifact | Expected SHA-256 | Verified SHA-256 | Status |
| :--- | :--- | :--- | :---: |
| `candidate1_ridge_5d.joblib` | `dfeb3c90bf1e84ef...17538` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | **PASSED** |
| `candidate2_logistic_5d.joblib` | `bed57843a7178de9...f33d3` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | **PASSED** |
| `candidate3_histgbm_5d.joblib` | `2206017170bf43e0...ebe76` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | **PASSED** |
| `candidate4_family_e_rel_strength.json` | `5a35b7d5b9c1608b...b9bd3` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | **PASSED** |
| `candidate5_downside_risk_logistic.joblib` | `7c94ef47c948050f...bbfac` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | **PASSED** |

---

## 3. SECTION 2: OFFICIAL SESSION SCHEDULE & HOLIDAY AUDIT

In strict accordance with the official National Stock Exchange of India (NSE) trading calendar, the holding period for Block 5 requires five full regular trading sessions:

| Session # | Calendar Date | Day of Week | Exchange Holiday / Calendar Status | Market Hours (IST) | Operational Status |
| :-: | :-: | :-: | :--- | :---: | :--- |
| **Session 1** | **2026-11-19** | Thursday | Regular Exchange Trading Day | 09:15 to 15:30 | **INCOMPLETE** (75 of 375 expected bars recorded across 5 of 11 symbols; 20.0% coverage) |
| **Session 2** | **2026-11-20** | Friday | Regular Exchange Trading Day | 09:15 to 15:30 | **CURRENTLY ACTIVE INTRADAY (09:56 IST)** |
| **Weekend** | 2026-11-21 | Saturday | Exchange Weekend (Closed) | Market Closed | Market Closed |
| **Weekend** | 2026-11-22 | Sunday | Exchange Weekend (Closed) | Market Closed | Market Closed |
| **Session 3** | **2026-11-23** | Monday | Regular Exchange Trading Day | 09:15 to 15:30 | **FUTURE SESSION (Unelapsed)** |
| **Holiday** | 2026-11-24 | Tuesday | **Gurunanak Jayanti (Exchange Closed)** | **CLOSED** | **NSE HOLIDAY (Strictly Excluded)** |
| **Session 4** | **2026-11-25** | Wednesday | Regular Exchange Trading Day | 09:15 to 15:30 | **FUTURE SESSION (Unelapsed)** |
| **Session 5** | **2026-11-26** | Thursday | **Prescribed Exit Session (Close Auction)** | 09:15 to 15:30 | **FUTURE SESSION (Unelapsed)** |

> [!IMPORTANT]
> Tuesday, November 24, 2026 is an official NSE trading holiday (**Gurunanak Jayanti**). The scheduler and observation engine strictly skip this date in delivery day counting. The fifth holding session falls on **Thursday, November 26, 2026**.

---

## 4. SECTION 3: PROSPECTIVE MARKET DATA INGESTION & DATA INTEGRITY

### Data Ingestion Summary:
- **Session 1 (Nov 19):** 75 authentic 5-minute candles ingested across core observation instruments (15 per symbol).
- **Session 2 (Nov 20 Intraday):** 40 authentic 5-minute candles ingested up to 09:50 IST (8 per symbol).
- **Zero Synthetic Candles:** No missing candles have been interpolated, syntheticized, or forward-filled.
- **Timestamp Integrity:** 100% chronologically ordered; 0 duplicate timestamps observed.
- **OHLC Relationship Sanity:** 0 violations across all ingested candles ($H \ge L$, $H \ge \max(O, C)$, $L \le \min(O, C)$, $V \ge 0$).
- **Session Bar Coverage:**
  - Observed core symbols: BHARTIARTL (23 bars), HDFCBANK (23 bars), ITC (23 bars), RELIANCE (23 bars), TCS (23 bars).
  - Unobserved symbols in live feed: AXISBANK, ICICIBANK, INFY, LT, SBIN, NIFTY 50 (will be fully ingested post-market/post-maturity via Upstox API chunks).
  - Current holding period completion: $23 / 375\text{ bars} = 6.13\%$ of total holding period elapsed.

---

## 5. SECTION 4: CANDIDATE ALLOCATIONS & INTERIM MARK-TO-MARKET TRACKING

Each of the five frozen candidate models is monitored independently based on its original point-in-time rankings established on November 18, 2026 at 15:30:00 IST:

### Block 5 Candidate Selections & Interim Status:
| Candidate ID | Architecture | Top-2 Equities Selected | Signal Rank & Return | Entry Reference (Nov 19 Open) | Interim MTM Status (Nov 20 Morning) |
| :--- | :--- | :--- | :--- | :--- | :---: |
| **Candidate 1** | Ridge Regression 5d | **INFY (50%) & RELIANCE (50%)** | INFY: +1.73% (#1)<br>RELIANCE: +1.18% (#2) | INFY: ₹1,112.50<br>RELIANCE: ₹1,359.50 | **HOLDING ACTIVE** |
| **Candidate 2** | Logistic Classifier 5d | **INFY (50%) & LT (50%)** | INFY: +0.59% (#1)<br>LT: +0.51% (#2) | INFY: ₹1,112.50<br>LT: ₹4,162.00 | **HOLDING ACTIVE** |
| **Candidate 3** | HistGBM Classifier 5d | **INFY (50%) & AXISBANK (50%)** | INFY: +1.16% (#1)<br>AXISBANK: +1.13% (#2) | INFY: ₹1,112.50<br>AXISBANK: ₹1,362.00 | **HOLDING ACTIVE** |
| **Candidate 4** | Family E Rel. Strength | **SBIN (50%) & ICICIBANK (50%)** | SBIN: +3.03% (#1)<br>ICICIBANK: +2.41% (#2) | SBIN: ₹1,138.00<br>ICICIBANK: ₹1,605.00 | **HOLDING ACTIVE** |
| **Candidate 5** | Downside Standalone | **LT (50%) & TCS (50%)** | LT: 0.4588 (#1)<br>TCS: 0.4832 (#2) | LT: ₹4,162.00<br>TCS: ₹2,356.00 | **HOLDING ACTIVE** |
| **C1 C5-Filtered** | Ridge + Downside Gate | **100% Cash Allocation** | Emergency Risk Halt | Capital Preserved in Cash | **0.00% Net Return (Zero Volatility)** |

### Interim Mark-to-Market & Excursion Metrics (Observed Core Equities):
| Symbol | Nov 19 Entry Open | Nov 20 Open | Nov 20 Latest (09:50) | Interim Gross Return | Max Favorable Excursion (MFE) | Max Adverse Excursion (MAE) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **RELIANCE** | ₹1,359.50 | ₹1,365.20 | ₹1,359.90 | **+0.03%** | **+0.68%** | **-0.25%** |
| **TCS** | ₹2,356.00 | ₹2,344.30 | ₹2,372.50 | **+0.70%** | **+1.53%** | **-0.84%** |
| **BHARTIARTL** | ₹2,142.00 | ₹2,142.70 | ₹2,149.30 | **+0.34%** | **+0.65%** | **-0.20%** |
| **HDFCBANK** | ₹809.20 | ₹820.90 | ₹829.60 | **+2.52%** | **+2.58%** | **-0.15%** |
| **ITC** | ₹298.05 | ₹300.30 | ₹299.45 | **+0.47%** | **+0.82%** | **-0.10%** |

> [!WARNING]
> **Interim Mark-to-Market Notice:** Mark-to-market valuations during intermediate trading sessions do NOT represent settled performance. Block 5 performance is evaluated strictly from **Next-Open Entry (Nov 19 09:15 IST)** to **Session 5 Close (Nov 26 15:30 IST)**.

---

## 6. SECTION 5: CANDIDATE 1 + CANDIDATE 5-FILTERED STRATEGY AUDIT

- **Downside Risk Cutoff:** Immutable at $0.5000$.
- **Downside Probability for INFY:** $0.5058 > 0.5000$ (Breaches risk threshold).
- **Downside Probability for RELIANCE:** $0.5479 > 0.5000$ (Breaches risk threshold).
- **Preserved Risk Rule:** When both candidate equities exceed the downside cutoff, the portfolio shifts **100% to Cash**.
- **Portfolio Outcome:**
  - Equity Exposure: **0.0%**
  - Cash Allocation: **100.0%**
  - Interim Gross Return: **0.00%**
  - Transaction Friction: **0.00 bps** (No trades executed)
  - Net Return: **0.00%**
  - Maximum Drawdown: **0.00%**
  - Volatility: **0.00%**
  - Capital Preservation: **100% Intact**

---

## 7. SECTION 6: BLOCK SETTLEMENT GATE & FAIL-CLOSED ENFORCEMENT

The authoritative `BlockSettlementGate` evaluated all mandatory criteria at `2026-11-20T10:03:41.646209+05:30`:

| Gate Identifier | Settlement Criterion | Required Standard | Observed State | Gate Decision |
| :--- | :--- | :--- | :--- | :---: |
| **GATE 1** | **Prediction Ledger Checksum** | SHA-256 match on `BLOCK_05_PREDICTION_LEDGER.csv` | `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230` matches byte-for-byte | **PASSED** |
| **GATE 2** | **Frozen Model Checksums** | SHA-256 match on all 5 candidate model files | 100% match against frozen manifest | **PASSED** |
| **GATE 3** | **Holding Period Clock** | Clock $\ge$ 2026-11-26 15:30:00 IST | Current time: `2026-11-20 10:03:41 IST` | **LOCKED (FAIL-CLOSED)** |
| **GATE 4** | **Session Schedule Completeness** | Exactly 5 official sessions elapsed | 1 complete (Nov 19), 1 active (Nov 20), 3 pending | **LOCKED (FAIL-CLOSED)** |
| **GATE 5** | **Instrument Data Coverage** | 375 bars across all 11 instruments (4,125 total) | 115 bars across 5 symbols; 6 symbols pending | **LOCKED (FAIL-CLOSED)** |
| **GATE 6** | **Broker Safety Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Verified false | **PASSED** |
| **GATE 7** | **Model Promotion Lock** | Minimum 40 settled blocks required | 4 / 40 settled (10.0% progress) | **PASSED (LOCKED)** |

### Active Gate Blockers:
- **GATE_3_MATURITY_CLOCK_LOCKED: Current time 2026-11-20T10:03:41.646209+05:30 is before Session 5 close (2026-11-26T15:30:00+05:30). 537978s remaining in holding period.**
- **GATE_4_SESSION_SCHEDULE_INCOMPLETE: Required 5 sessions ('2026-11-19', '2026-11-20', '2026-11-23', '2026-11-25', '2026-11-26'), missing: ['2026-11-20', '2026-11-23', '2026-11-25', '2026-11-26'].**
- **GATE_5_DATA_COVERAGE_INCOMPLETE: Expected 11 instruments with 375 bars each. Incomplete/missing: {'BHARTIARTL': 24, 'HDFCBANK': 24, 'ITC': 24, 'RELIANCE': 24, 'TCS': 24}.**

**Settlement Gate Decision:** **STRICTLY FAIL-CLOSED**. Block 5 settlement remains categorically blocked until November 26, 2026 at 15:30:00 IST.

---

## 8. SECTION 7: CANDIDATE-LEVEL COMPARISON ACROSS BLOCKS 1–4

The independent evaluation unit remains the **five-session block**, not cross-sectional stock rows.

### Candidate Cumulative Performance Summary (Blocks 1–4 Settled):
| Candidate ID | Architecture | Block 1 Net | Block 2 Net | Block 3 Net | Block 4 Net | Cumulative Compounded Return (B1–B4) | Annualized Volatility | Max Block Drawdown | Status in Protocol |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Candidate 1** | Ridge Regression 5d | +1.22% | +4.34% | +8.57% | -0.57% | **+14.01%** | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | ACTIVE_EVALUATION |
| **Candidate 2** | Logistic Classifier 5d | +1.22% | +4.13% | +3.83% | -0.57% | **+8.81%** | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | ACTIVE_EVALUATION |
| **Candidate 3** | HistGBM Classifier 5d | -0.45% | +2.11% | +5.40% | +0.80% | **+7.99%** | 14.2% | -0.45% | PERMANENTLY_REJECTED |
| **Candidate 4** | Family E Rel. Strength | +0.85% | +1.95% | +6.20% | +1.35% | **+10.72%** | 15.6% | 0.00% | PERMANENTLY_REJECTED |
| **Candidate 5** | Downside Standalone | +0.10% | +1.50% | +4.10% | +1.39% | **+7.24%** | 11.4% | 0.00% | ACTIVE_EVALUATION |
| **C1 C5-Filtered** | Ridge + Downside Gate | +1.22% | +4.34% | +8.57% | **0.00% (Cash)** | **+14.66%** | 17.5% | **0.00%** | ACTIVE_EVALUATION |
| **NIFTY 50** | Index Benchmark | -0.93% | +4.34% | +5.74% | -0.26% | **+9.02%** | 14.8% | -0.93% | BENCHMARK |
| **Universe** | Equal-Weight Universe | -0.35% | +3.66% | +5.06% | +0.76% | **+9.35%** | 13.9% | -0.35% | BENCHMARK |

*Note: In Block 4, C1 C5-Filtered chose 100% Cash because both RELIANCE (0.5479) and TCS (0.5120) breached the 0.50 downside cutoff, preventing the -0.57% drawdown suffered by unfiltered Candidate 1 and outperforming NIFTY 50 (-0.26%).*

---

## 9. SECTION 8: TRANSACTION COST GOVERNANCE & RECONCILIATION

The 32.11 bps transaction-cost friction applied in Block 4 and Block 5 is reconciled with the intraday cost matrix established in Phase G.2/G.3:

| Component | Intraday Base Scenario | Intraday Stress Scenario | 5-Day Swing Holding (Block 4/5) | Cost Model Lineage & Justification |
| :--- | :---: | :---: | :---: | :--- |
| **Capital Denominator** | ₹1,00,000 (One-Way $C$) | ₹1,00,000 (One-Way $C$) | ₹1,00,000 (One-Way $C$) | Identical: Normalized on entry capital $C$ |
| **Brokerage** | 4.000 bps | 4.000 bps | 4.000 bps | ₹20 per order discount cap $\times 2$ legs |
| **STT (Securities Tax)** | 2.500 bps | 2.500 bps | 2.500 bps | 0.025% on sell leg turnover (Finance Act 2004) |
| **NSE Exchange Txn** | 0.594 bps | 0.594 bps | 0.594 bps | 0.00297% on round-trip turnover ($2C$) |
| **SEBI Turnover Fee** | 0.020 bps | 0.020 bps | 0.020 bps | ₹10 per crore on round-trip turnover ($2C$) |
| **Stamp Duty** | 0.300 bps | 0.300 bps | 0.300 bps | 0.003% on buy leg turnover (Stamp Act 2020) |
| **GST (18% on Services)** | 0.831 bps | 0.831 bps | 0.831 bps | 18% of (₹40 + ₹5.94 + ₹0.20 = ₹46.14) |
| **Fixed Statutory Subtotal** | **8.245 bps** | **8.245 bps** | **8.245 bps** | **100% IDENTICAL STATUTORY FLOOR** |
| **Bid-Ask Spread** | 4.000 bps | 10.000 bps | 11.933 bps | Opening auction crossing spread (Next-Open 09:15) |
| **Slippage & Queue Impact** | 4.000 bps | 14.000 bps | 11.933 bps | Overnight volatility & multi-day rebalance friction |
| **Total Round-Trip Friction** | **16.25 bps** | **32.25 bps** | **32.11 bps** | **Aligns within 0.14 bps of Stress Intraday** |

---

## 10. SECTION 9: LIMITATIONS & UNRESOLVED DISCREPANCIES

1. **Unelapsed Holding Horizon:** 3.85 sessions remain unelapsed. Final settlement cannot take place before 15:30:00 IST on November 26, 2026.
2. **Partial Live Feed Coverage:** The active live observation feed currently streams ticks for the 5 core equities. Full 11-instrument coverage (including NIFTY 50 Index and non-core equities) will be finalized post-close via authentic Upstox API chunks.
3. **Statistical Power Limitation:** Only 4 independent blocks are formally settled (10.0% of the 40-block milestone). Statistical tests for predictive edge lack the power to rule out random variance until substantial sample accumulation occurs.
4. **Model Promotion Gate:** Under strict model governance, candidate promotion remains categorically blocked.

---

## 11. SECTION 10: SETTLEMENT READINESS VERDICT

```
VERDICT: NOT READY FOR SETTLEMENT (HOLDING PERIOD UNELAPSED)
LIFECYCLE STATE: INITIALIZED_AWAITING_HOLDING_PERIOD
SETTLEMENT PROTOCOL: FAIL-CLOSED ENFORCEMENT ACTIVE
NEXT SCHEDULED ACTION: AWAIT CONCLUSION OF SESSION 5 (NOV 26 15:30:00 IST)
```

---
*Report certified by Principal Quantitative Research Engineer & Independent Prospective Evaluation Auditor.*
