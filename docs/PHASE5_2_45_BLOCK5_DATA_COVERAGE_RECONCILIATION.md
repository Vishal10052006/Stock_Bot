# PHASE 5.2.45 — BLOCK 5 DATA-COVERAGE RECONCILIATION

**Audit Subject:** Reconcile Denominator Calculations, Per-Instrument Coverage & Session Completeness  
**Audit Status:** RECONCILED WITH ACTIVE DATA BLOCKERS  
**Date:** Saturday, November 21, 2026 (Local Time: `2026-11-21T08:10:05+05:30`)  
**Decision Token:** `BLOCK_05_OBSERVATION_CONTINUES_WITH_DATA_BLOCKERS`  
**Register:** [PHASE5_2_45_BLOCK5_PER_INSTRUMENT_COVERAGE.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_45_BLOCK5_PER_INSTRUMENT_COVERAGE.csv)  

---

## 1. Executive Root-Cause Audit: Origin of the "375 Expected Bars" Denominator

A line-by-line inspection of the observation codebase (`trading/observation/session_ledger.py` line 189, `trading/observation/daily_scheduler.py`, and `paper/sessions/session_evidence_ledger.jsonl`) reveals the exact derivation of the 375 expected bars figure:

```python
# From trading/observation/session_ledger.py line 189:
expected_bars = 375  # 75 bars * 5 symbols
```

### Forensic Finding:
1. **The 375 Denominator Derived from a 5-Symbol Pilot Monitor:**
   - In standard NSE equity trading hours (09:15:00 to 15:30:00 IST), there are 375 minutes of continuous trading.
   - At a 5-minute sampling interval, exactly **75 bars** occur per instrument per session.
   - In Stage B real-time paper monitoring, the live ingestion feed was configured with a subscription manifest of **5 pilot equities**:
     `subscription_manifest = ['HDFCBANK', 'BHARTIARTL', 'ITC', 'RELIANCE', 'TCS']`.
   - The scheduler set:
     $$\text{expected\_bars} = 75\text{ bars/instrument} \times 5\text{ subscribed symbols} = \mathbf{375\text{ bars/session}}$$

2. **Why Six Instruments Were Unobserved in Session 1:**
   - The prospective evaluation universe for Block 5 consists of **10 equities** (`AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`) plus the **NIFTY 50 benchmark index** (11 instruments total).
   - The 6 instruments (`AXISBANK`, `ICICIBANK`, `INFY`, `LT`, `SBIN`, and `NIFTY 50`) were **omitted from the real-time websocket subscription list** of the Stage B live feed collector.
   - Hence, they received 0 bars in Session 1 and Session 2.

3. **Why Session 1 Received 75 Observed Bars:**
   - The 75 observed bars were **not** 75 bars for one stock, nor full session coverage for any stock.
   - Each of the 5 subscribed symbols received exactly **15 bars** ($15 \times 5 = 75$ bars) between 11:05:00 and 12:15:00 IST before the feed stopped due to Upstox DNS transport failure (`[Errno -3] Temporary failure in name resolution`).
   - 60 bars were missing for each of the 5 subscribed symbols ($15 / 75 = 20.00\%$), and 75 bars were missing for each of the 6 unsubscribed instruments ($0 / 75 = 0.00\%$).

---

## 2. Verified Completeness Metrics Across Denominators

To maintain complete transparency and prevent silent denominator shifting, completeness percentages are formally reported across all three relevant scopes:

### Summary Completeness Comparison Table

| Metric Scope | Denominator Basis | Expected Bars / Session | Session 1 Observed (Nov 19) | Session 1 Completeness (%) | Session 2 Observed (Nov 20) | Session 2 Completeness (%) | Sessions 1 & 2 Combined (%) | Overall 5-Session Block 5 (%) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Legacy Stage B Live Monitor** | 5 Subscribed Symbols $\times$ 75 bars | **375** | 75 (15 $\times$ 5) | **20.00%** | 145 (29 $\times$ 5) | **38.67%** | **29.33%** (220 / 750) | **11.73%** (220 / 1,875) |
| **Full 10-Equity Evaluation Universe** | 10 Equities $\times$ 75 bars | **750** | 75 (15 $\times$ 5) | **10.00%** | 145 (29 $\times$ 5) | **19.33%** | **14.67%** (220 / 1,500) | **5.87%** (220 / 3,750) |
| **Complete 11-Instrument Universe** | 10 Equities + NIFTY 50 $\times$ 75 bars | **825** | 75 (15 $\times$ 5) | **9.09%** | 145 (29 $\times$ 5) | **17.58%** | **13.33%** (220 / 1,650) | **5.33%** (220 / 4,125) |

### Formal Dimension Distinctions:
- **Instrument Coverage:** $5 / 11 = \mathbf{45.45\%}$ (5 symbols observed, 6 instruments unobserved).
- **Candle Coverage (Subscribed Cohort):** $220 / 750 = \mathbf{29.33\%}$ across Sessions 1 & 2.
- **Session Completeness:** Session 1 is classified as `INCOMPLETE` (20.0% of 375), and Session 2 is classified as `INCOMPLETE / BLOCKED` (38.7% of 375).
- **Overall Block 5 Completeness:** Currently **5.33%** of the 4,125 total required bars across the 5 sessions.

---

## 3. Data Integrity & Candle Audit Findings

1. **Duplicate Bars:** **0 duplicate candles** detected across all persisted JSONL files.
2. **Invalid Bars:** **0 geometrically invalid candles** ($Low \le Open, Close \le High$ and all prices/volumes $> 0$ strictly hold).
3. **Transport/API Failures:**
   - Session 1: Feed severed at 12:15 IST by DNS transport resolution failure (`[Errno -3]`).
   - Session 2: Feed interrupted at 11:45 IST by Upstox HTTP 401 error (`[UDAPI1221]: Static IP allowlist restriction`).
4. **Resolution Requirement for Block 5 Settlement:**
   - Exactly as required in Block 4 (where missing `chunk_18` market data was recovered from official Upstox API historical records after Session 5 close), **Block 5 will require an authentic multi-session data recovery chunk (`chunk_19`)** post-maturity before any settlement calculations can begin.
