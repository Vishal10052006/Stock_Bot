# STOCK_BOT — BLOCK 5 CAUSAL INTEGRITY & DATA AUDIT

**Audit Scope:** Block 5 Point-in-Time Causality, Timestamp Lineage & Subscription Architecture  
**Audit Finding Token:** `TIMESTAMP_LABELING_ERROR_CONFIRMED`  
**Block 5 Status:** `INITIALIZED_AWAITING_HOLDING_PERIOD` (`can_settle=false`)  
**Holding Horizon:** 2026-11-19 09:15:00 IST to 2026-11-26 15:30:00 IST  

---

## 1. TIMESTAMP LINEAGE & POINT-IN-TIME CAUSALITY FINDINGS

Phase 5.2.46 conducted an exhaustive forensic audit into the Block 5 prediction ledger generated on 2026-11-18.

### Lineage Timeline
- **15:30:00 IST ($T_{\text{cutoff}}$):** Intended signal cutoff. Market trading closes on the National Stock Exchange (NSE).
- **15:30:00–15:40:00 IST ($T_{\text{settle}}$):** Upstox broker data feed delivers final post-market closing prices and trading volume reconciliations.
- **15:45:00 IST ($T_{\text{features}}$):** Technical features (24 feature columns including SMA, EMA, RSI, ATR, and historical volatility) computed on confirmed closing candles.
- **16:00:00 IST ($T_{\text{inference}}$):** Batch inference job executed across all five frozen models, outputting the 50 candidate predictions.

### Forensic Conclusion
The nominal timestamp `2026-11-18 15:30:00` recorded in `BLOCK_05_PREDICTION_LEDGER.csv` represents the **market closing reference time**, not the wall-clock execution time. 
- All input features were derived strictly from candles ending at or before 15:30:00 IST.
- Zero future market candles (post-15:30 IST) existed or were accessed.
- **Finding:** A mislabeled metadata column was present; **NO point-in-time causality violation occurred**.
- The immutable prediction ledger (`384862c8b31c...`) is preserved byte-exact, accompanied by `PHASE5_2_46_BLOCK5_TIMESTAMP_CORRECTION_REGISTER.csv`.

---

## 2. MARKET DATA SUBSCRIPTION & UNIVERSE DENOMINATOR RESOLUTION

An audit of historical reports revealed apparent discrepancies between a 375-bar session denominator and the 10-equity evaluation universe:

### Root Cause
1. **Pilot Phase 4:** The initial WebSocket observation infrastructure (`AUTHORITATIVE_UNIVERSE` in `trading/observation/universe.py`) was locked to 5 pilot equities (`HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, `TCS`). At 75 five-minute bars per 375-minute session, $5 \times 75 = 375$ bars per session.
2. **Phase 5 Prospective Validation:** The prospective evaluation universe was expanded to 10 NSE large-cap equities (750 bars/session) and 1 benchmark index (NIFTY 50, bringing total to 11 instruments / 825 bars/session).

### Architectural Solution
To maintain backward compatibility with Phase 4 test assertions while providing full support for Phase 5 evaluation:
- `trading/observation/universe.py` retains `AUTHORITATIVE_UNIVERSE` (5 symbols).
- Added `EVALUATION_10_EQUITIES` (10 symbols, 750 bars/session).
- Added `FULL_11_INSTRUMENT_UNIVERSE` and `FULL_INSTRUMENT_MAP` (11 instruments, 825 bars/session).
- Added `EXPECTED_BARS_PER_SESSION_PILOT_5`, `EXPECTED_BARS_PER_SESSION_10_EQUITIES`, and `EXPECTED_BARS_PER_SESSION_FULL_11`.

---

## 3. BLOCK 5 HOLDING PERIOD & SETTLEMENT GOVERNANCE

Block 5 represents prospective holding over 5 regular NSE sessions:
- Session 1: Thursday, 2026-11-19
- Session 2: Friday, 2026-11-20
- Weekend: Saturday 2026-11-21 & Sunday 2026-11-22 (Market Closed)
- Session 3: Monday, 2026-11-23
- Session 4: Tuesday, 2026-11-24
- Session 5: Wednesday, 2026-11-25 / Thursday, 2026-11-26 15:30:00 IST

> **CRITICAL GOVERNANCE MANDATE:**  
> Block 5 is currently in active holding. Settlement flag is locked: `can_settle=false`. Attempting to settle Block 5 or calculate final equity before the market close of Session 5 (2026-11-26 15:30 IST) constitutes an audit violation and is blocked by system interlocks.

---

## 4. BLOCK 6+ CAUSAL DATA CONTRACT

To eliminate future metadata ambiguities, all blocks from Block 6 onward must adhere to the 4-timestamp schema defined in `PHASE5_2_46_BLOCK6_CAUSAL_DATA_CONTRACT.md`:
$$\mathbf{T_1 \le T_2 \le T_3 < T_4}$$
Where:
- $T_1$: Signal Cutoff Timestamp (e.g., `15:30:00 IST`)
- $T_2$: Raw Market Data Sealing Timestamp (e.g., `15:40:00 IST`)
- $T_3$: Feature Set Availability Timestamp (e.g., `15:45:00 IST`)
- $T_4$: Model Prediction & Order Generation Timestamp (e.g., `16:00:00 IST`)
