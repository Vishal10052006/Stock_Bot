# STOCK_BOT — BLOCK 6 INITIALIZATION & CAUSAL CONTRACT REPORT

**Temporal Block:** `BLOCK_06`  
**Status:** `INITIALIZED_AWAITING_HOLDING_PERIOD`  
**Holding Horizon:** `2026-11-27` to `2026-12-04`  
**Session 1 Scheduled Observation:** Friday, November 27, 2026 at 09:15:00 IST  
**Prediction Ledger:** [BLOCK_06_PREDICTION_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_06_PREDICTION_LEDGER.csv) (`50` predictions)  
**Block 6 Prediction Ledger SHA-256:** `2bef2e17cf0cb1d0a28cffb2e2f8a7d386b6e29dc917ba8c5c2765a69887f342`

---

## 1. CAUSAL DATA CONTRACT VERIFICATION (`T1 <= T2 <= T3 < T4`)

- **T1 (Feature Cutoff):** `2026-11-26T15:30:00+05:30`
- **T2 (Prediction Generation):** `2026-11-26T15:30:00+05:30`
- **T3 (Market Close Reference):** `2026-11-26T15:30:00+05:30`
- **T4 (Next-Open Entry):** `2026-11-27T09:15:00+05:30`
- **Verification:** `T1 <= T2 <= T3 < T4` strictly satisfied (`PASS`). Zero post-cutoff features or lookahead.

---

## 2. CANDIDATE 1 TOP-2 & DOWNSIDE OVERLAY PREVIEW

| Rank | Symbol | C1 Predicted Return | C5 P(Downside) | C5 Overlay Status (`< 0.50`) |
|---|---|---:|---:|---|
| 1 | **RELIANCE** | +1.2232% | 0.474902 | PASS |
| 2 | **LT** | +0.8218% | 0.390165 | PASS |
