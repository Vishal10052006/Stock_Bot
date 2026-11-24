# STOCK_BOT — BLOCK 5 FINAL SETTLEMENT & PERFORMANCE AUDIT REPORT

**Settlement Status:** `PENDING_HOLDING_PERIOD_COMPLETION` (`NON_SETTLED`)  
**Maturity Timestamp:** 2026-11-26 15:30:00 IST  
**Current Evaluation Timestamp:** 2026-11-22 21:48:00 IST  
**Interlock Verdict:** `can_settle = false` (Strictly Blocked by BlockSettlementGate)  
**Authoritative Horizon:** 2026-11-19 09:15:00 IST to 2026-11-26 15:30:00 IST  

---

## 1. NON-SETTLEMENT DECLARATION & PROTOCOL GOVERNANCE

Under Phase 5.2 protocol rules, this report formally records that **Block 5 is currently non-settled and actively progressing through its prospective 5-session holding period**.

> [!IMPORTANT]
> In accordance with the immutable prospective evaluation mandate, settlement calculations and performance attribution can only be executed **after the completion of Session 5 at 15:30:00 IST on Thursday, November 26, 2026**. Zero synthetic fills, fabricated prices, interpolated candles, or premature equity curves are permitted.

---

## 2. BLOCK 5 HOLDING HORIZON & CALENDAR TRACKER

Block 5 spans 5 genuine NSE trading sessions across 8 calendar days:

| Session # | Calendar Date | Market Segment | Execution Role | Status |
|---|---|---|---|---|
| **Session 1** | Thursday, 2026-11-19 | Regular Cash (09:15–15:30) | Modeled Entry at 09:15:00 Open | **ELAPSED** |
| **Session 2** | Friday, 2026-11-20 | Regular Cash (09:15–15:30) | Intraday Observation Day 2 | **ELAPSED** |
| **Weekend** | Saturday, 2026-11-21 | Market Closed | Non-Trading Interlude | **ELAPSED** |
| **Weekend** | Sunday, 2026-11-22 | Market Closed | Non-Trading Interlude (Today) | **ELAPSED** |
| **Session 3** | Monday, 2026-11-23 | Regular Cash (09:15–15:30) | Intraday Observation Day 3 | **PENDING** |
| **Holiday** | Tuesday, 2026-11-24 | **GURUNANAK JAYANTI** | **OFFICIAL NSE HOLIDAY — EXCLUDED** | **EXCLUDED** |
| **Session 4** | Wednesday, 2026-11-25 | Regular Cash (09:15–15:30) | Intraday Observation Day 4 | **PENDING** |
| **Session 5** | Thursday, 2026-11-26 | Regular Cash (09:15–15:30) | Modeled Exit at 15:30:00 Close | **PENDING** |

---

## 3. SETTLEMENT INTERLOCK GATE AUDIT

The `BlockSettlementGate` evaluates 7 deterministic criteria prior to authorizing settlement:

| Gate # | Audit Gate Name | Condition Required | Current Evaluation | Gate Result |
|---|---|---|---|---|
| 1 | **Prediction Ledger Hash** | SHA-256 == `384862c8b31c...` | `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230` | **PASS** |
| 2 | **Frozen Model Hashes** | 5 canonical models unchanged | All 5 SHA-256 hashes byte-verified | **PASS** |
| 3 | **Maturity Clock Gate** | $T_{\text{now}} \ge$ `2026-11-26T15:30:00+05:30` | `2026-11-22T21:48:00+05:30` < `2026-11-26T15:30:00+05:30` | **FAIL-CLOSED (BLOCKED)** |
| 4 | **Session Schedule Gate** | Exactly 5 trading sessions | 2 completed, 3 pending | **FAIL-CLOSED (BLOCKED)** |
| 5 | **Data Coverage Gate** | Complete 5-minute bar coverage | Active prospective collection | **FAIL-CLOSED (BLOCKED)** |
| 6 | **Physical Broker Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Confirmed disabled at runtime and env | **PASS** |
| 7 | **Model Promotion Lock** | Minimum 40 settled blocks | 4 blocks settled; Block 5 in progress | **FAIL-CLOSED (BLOCKED)** |

**Deterministic Gate Conclusion:** `can_settle = false`. Any invocation of settlement routines raises `BlockSettlementBlockedError`.

---

## 4. CANONICAL MODEL & PREDICTION INTEGRITY BASELINE

All five candidate models remain permanently frozen in `data/models/phase5_frozen/`:

```
Candidate 1 (Ridge 5d):
  Path: data/models/phase5_frozen/candidate1_ridge_5d.joblib
  SHA-256: dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538

Candidate 2 (Logistic 5d):
  Path: data/models/phase5_frozen/candidate2_logistic_5d.joblib
  SHA-256: bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3

Candidate 3 (HistGBM 5d):
  Path: data/models/phase5_frozen/candidate3_histgbm_5d.joblib
  SHA-256: 2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76

Candidate 4 (Family E Relative Strength):
  Path: data/models/phase5_frozen/candidate4_family_e_rel_strength.json
  SHA-256: 5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3

Candidate 5 (Downside Risk Logistic):
  Path: data/models/phase5_frozen/candidate5_downside_risk_logistic.joblib
  SHA-256: 7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac

Block 5 Prediction Ledger:
  Path: docs/BLOCK_05_PREDICTION_LEDGER.csv
  SHA-256: 384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230
```

---

## 5. POST-SETTLEMENT PROTOCOL (SCHEDULED FOR 2026-11-26 15:30 IST)

Upon completion of Session 5, the automated reconciliation engine will execute the following verified sequence:

1. **Authoritative Exit Ingestion:** Capture official NSE 15:30:00 IST closing prices for all universe instruments.
2. **Gross Return Calculation:** Compute exact percentage change from entry price (Session 1 09:15 open) to exit price (Session 5 15:30 close).
3. **Statutory Transaction Cost Deduction (Scenario A):**
   - STT: 20.00 bps (0.200%) on sell transactions.
   - Stamp Duty: 1.50 bps (0.015%) on buy transactions.
   - Exchange Turnover Fee: 3.45 bps (0.0345%) applied dual-sided.
   - SEBI Turnover Fee: 0.10 bps (0.0010%) applied dual-sided.
   - Brokerage: Zero / ₹20 flat rate modeled.
   - GST: 18.00% applied exclusively to (Exchange Turnover Fee + SEBI Turnover Fee + Brokerage). GST is strictly not levied on STT or Stamp Duty.
4. **Portfolio Net Return Attribution:**
   - Candidate 1 Unfiltered Top-2 Portfolio.
   - Candidate 1 Downside-Filtered Top-2 Portfolio.
   - Equal-Weight Cash Benchmark.
   - Nifty 50 Index Reference.
5. **Equity Progression Update:**
   $$\text{equity}[b] = \text{equity}[b-1] \times (1 + \text{net\_return}[b])$$
   Opening capital: ₹10,000,000.
6. **Block Advancement:** Increment total settled blocks from $N=4$ to $N=5$ and unlock Block 6 observation intake.
