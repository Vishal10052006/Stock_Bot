# STOCK_BOT — BLOCK 5 OPERATIONAL READINESS & DATA AUDIT

**Target:** Block 5 Causal Lineage, Market Data Ingestion & Scheduler Resilience  
**Status:** `INITIALIZED_AWAITING_HOLDING_PERIOD` (`can_settle=false`)  
**Holding Horizon:** 2026-11-19 09:15:00 IST to 2026-11-26 15:30:00 IST  

---

## 1. INDEPENDENT CAUSAL LINEAGE VERIFICATION (PHASE 5.2.46)

The audit independently verified the end-to-end timeline for Block 5's prediction cohort generated on 2026-11-18:

| Timestamp (IST) | Event Name | Source System / Ledger | Causal Validity Audit |
|---|---|---|---|
| **15:30:00** | Market Close Reference ($T_1$) | NSE Cash Segment Closing Bell | 5-minute bar 75 completes. Cutoff timestamp. |
| **15:30–15:40** | Raw Data Settlement ($T_2$) | Upstox Market Data Feed | Official closing prices published by exchange. |
| **15:45:00** | Feature Computation ($T_3$) | Technical Indicator Engine | 24 features computed strictly on candles $\le$ 15:30:00. |
| **15:50:00** | Feature Snapshot Sealing | Feature Store Cache | Cryptographic input vector sealed. |
| **16:00:00** | Batch Model Inference ($T_4$) | Frozen Model Evaluators | 50 predictions generated. |

### Causal Inequality Audit
$$\mathbf{feature\_available\_at \le inference\_timestamp}$$
- Actual feature availability: `2026-11-18T15:45:00+05:30`
- Actual inference timestamp: `2026-11-18T16:00:00+05:30`
- Result: **Strictly Causal ($15:45:00 \le 16:00:00$)**. No lookahead leakage occurred.

### Determination on Nominal 15:30:00 Timestamp
- The recorded string `2026-11-18T15:30:00+05:30` in `docs/BLOCK_05_PREDICTION_LEDGER.csv` reflects the **market signal cutoff date**, not the inference wall-clock time.
- All 24 technical factors were derived solely from historical bars up to 15:30:00.
- The decision token `TIMESTAMP_LABELING_ERROR_CONFIRMED` is substantiated by `PHASE5_2_46_BLOCK5_TIMESTAMP_CORRECTION_REGISTER.csv` (50 rows mapping nominal cutoff to actual availability and batch inference).
- **Audit Conclusion:** The prediction ledger is preserved byte-exact (`384862c8b31c...`), with causal integrity formally confirmed.

---

## 2. MARKET DATA COVERAGE VERIFICATION (ALL 11 INSTRUMENTS)

The audit verified all 11 evaluation instruments across the ingestion stack:

| Symbol | Upstox V3 Instrument Key | Segment | Expected Bars / Session | 5-Session Block Total |
|---|---|---|---:|---:|
| **AXISBANK** | `NSE_EQ\|INE238A01034` | NSE Cash Equity | 75 | 375 |
| **BHARTIARTL** | `NSE_EQ\|INE397D01024` | NSE Cash Equity | 75 | 375 |
| **HDFCBANK** | `NSE_EQ\|INE040A01034` | NSE Cash Equity | 75 | 375 |
| **ICICIBANK** | `NSE_EQ\|INE090A01021` | NSE Cash Equity | 75 | 375 |
| **INFY** | `NSE_EQ\|INE009A01021` | NSE Cash Equity | 75 | 375 |
| **ITC** | `NSE_EQ\|INE154A01025` | NSE Cash Equity | 75 | 375 |
| **LT** | `NSE_EQ\|INE018A01030` | NSE Cash Equity | 75 | 375 |
| **RELIANCE** | `NSE_EQ\|INE002A01018` | NSE Cash Equity | 75 | 375 |
| **SBIN** | `NSE_EQ\|INE062A01020` | NSE Cash Equity | 75 | 375 |
| **TCS** | `NSE_EQ\|INE467B01029` | NSE Cash Equity | 75 | 375 |
| **NIFTY 50** | `NSE_INDEX\|Nifty 50` | NSE Index Benchmark | 75 | 375 |
| **TOTAL UNIVERSE** | **11 Instruments** | **Multi-Asset** | **825** | **4,125** |

### Ingestion Remediation (Phase 5.2.47)
- Updated `trading/observation/authoritative_pipeline.py` to dynamically construct reverse key mappings from `FULL_INSTRUMENT_MAP`.
- Updated `trading/observation/daily_scheduler.py` to pass the extended active instrument map and dynamically compute configuration hashes.
- Verified in `tests/trading/test_full_11_instruments_coverage.py`: Ticks for all 11 instruments are accepted without `REJECTED_UNSUBSCRIBED` errors.

---

## 3. UNATTENDED OPERATION & SCHEDULER RESILIENCE

The production scheduler runtime was evaluated against failure and unattended operation scenarios:
1. **Systemd Unit & Process Supervision:** Evaluated unit configuration and supervisor backoff logic (`tests/trading/test_phase4_19_scheduler_recovery_and_resilience.py`).
2. **Restart Recovery & State Persistence:** Scheduler reloads `paper/sessions/scheduler_state.json` without duplicate candle accumulation.
3. **Holiday Handling:** Tuesday, 2026-11-24 is officially recognized as Gurunanak Jayanti (`ALL_NSE_HOLIDAYS`), automatically excluding it from the 5 regular holding sessions.
4. **Maturity Gate Lockout:** `BlockSettlementGate` (`trading/monitoring/block_settlement_gate.py`) raises `BlockSettlementBlockedError` if settlement is attempted before Session 5 close on **2026-11-26 15:30:00 IST**.
