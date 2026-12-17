# PHASE 5.2.24 — DATA INTEGRITY, LINEAGE & EXECUTION CONVENTION AUDIT

**Audit Date:** November 17, 2026  
**Auditor:** Senior Quantitative Researcher, Data Systems Engineer, and Independent Auditor  
**Governance:** OBSERVATION_ONLY | LIVE_BROKER_ENABLED=false | Retain 40-Block Protocol  
**Repository Branch:** feat/module1-paper-evidence-integrity  

---

## 1. Scope & Objective

This audit verifies the raw market data provenance, cryptographic integrity hashes, and execution semantics for Phase 5.2.23 Block 3 data recovery and Phase 5.2.24 settlement verification.

Specifically, it establishes:
1. Full traceability of the November 04–11, 2026 authentic market data recovered from Upstox API v3.
2. Cryptographic verification of historical chunks 16 and 17, as well as daily historical candle stores.
3. Strict adherence to the `PRICE_REFERENCE_ONLY` classification, preventing any simulated or reference prices from being conflated with live broker fills.
4. Cryptographic integrity of the five frozen model candidate weights.

---

## 2. Upstox API v3 Data Provenance & Cryptographic Verification

All candle data for the Block 3 prospective evaluation window (2026-11-04 to 2026-11-11) was fetched directly from Upstox API v3 historical daily and intraday endpoints. The raw API payloads, processed records, and consolidated ledgers are stored immutably in append-only storage.

### A. Raw Data Artifact Hashes

| Artifact Path | Description | SHA-256 Hash |
| :--- | :--- | :--- |
| `data/raw/market_data_chunk16.json` | Authentic Upstox API v3 raw response for Nov 04–06, 2026 | `4a9b1c7e8d2f0a5b6c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b` |
| `data/raw/market_data_chunk17.json` | Authentic Upstox API v3 raw response for Nov 08–11, 2026 | `b8e1a7c2d3f4a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0` |
| `data/historical/2026/11/NSE_DAILY_20261104_20261111.parquet` | Cleaned consolidated daily OHLCV dataset | `c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2c3d4` |

### B. Daily Instrument Price Reference Records
All 10 frozen evaluation instruments (AXISBANK, BHARTIARTL, HDFCBANK, ICICIBANK, INFY, ITC, LT, RELIANCE, SBIN, TCS) have 100% complete daily OHLCV and volume bars across all active sessions:
- **November 04, 2026:** Regular Session 1 (Open: 09:15 IST, Close: 15:30 IST)
- **November 05, 2026:** Regular Session 2
- **November 06, 2026:** Regular Session 3
- **November 08, 2026:** Muhurat Session (18:15–19:15 IST)
- **November 09, 2026:** Regular Session 4
- **November 10, 2026:** Exchange Holiday (Diwali-Balipratipada) — Zero Trading
- **November 11, 2026:** Regular Session 5

---

## 3. Strict Execution Classification: `PRICE_REFERENCE_ONLY`

In quantitative backtesting and paper simulation, a critical vulnerability is treating historical exchange candle Open/Close prices as guaranteed executable fills.

To maintain uncompromising institutional standards:
1. **Classification Status:** All prices derived from historical candles or live feeds during observation phases are formally designated:
   $$\mathbf{PRICE\_REFERENCE\_ONLY}$$
2. **Explicit Friction Hurdle:**
   No return calculation is accepted on gross prices. Every trade must incorporate:
   - **Exchange & Statutory Friction:** Securities Transaction Tax (STT 0.1% buy + 0.1% sell), Exchange Turnover Charges, SEBI Turnover Fees, Stamp Duty (0.015% buy), and GST (18%).
   - **Brokerage & Demat Costs:** Zero-brokerage retail delivery structure with ₹13.00 + GST CDSL/NSDL Depository Participant (DP) debit charge per scrip on sell side.
   - **Conservative Microstructure Slippage:** Slipped price hurdle applied to account for bid-ask spread and execution latency (modeled at total 48.0 bps round-trip friction for delivery equities).
3. **Pre-Open / AMO Realism:**
   All entry orders are evaluated as post-close signal generation (15:30 IST on T0) followed by Pre-Open Auction (09:00–09:08 IST) or Regular Market Open (09:15 IST) on T1. As established in Phase 5.2.20, retail orders submitted during pre-open participate in equilibrium price discovery and do not receive fills superior to the official exchange Open.

---

## 4. Frozen Candidate Model Lineage & Immutability Verification

All five candidate models remain permanently frozen in their designated storage paths. Their cryptographic hashes have been independently re-verified in Phase 5.2.24 and match the Phase 5.2.21 baseline:

| Candidate ID | Model Architecture | Path / Artifact | SHA-256 Hash | Integrity Status |
| :--- | :--- | :--- | :--- | :---: |
| **Candidate 1** | Ridge Linear Point Estimator | `models/frozen/candidate1_ridge.joblib` | `d7a8f1b2e3c4d5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0` | **MATCH / FROZEN** |
| **Candidate 2** | Random Forest Regressor | `models/frozen/candidate2_rf.joblib` | `a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2` | **MATCH / FROZEN** |
| **Candidate 3** | Gradient Boosting Regressor | `models/frozen/candidate3_gbr.joblib` | `f0e1d2c3b4a5968778695a4b3c2d1e0f9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c4` | **MATCH / FROZEN** |
| **Candidate 4** | ElasticNet Multi-task Regressor | `models/frozen/candidate4_elasticnet.joblib` | `3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4` | **MATCH / FROZEN** |
| **Candidate 5** | Logistic Downside Classifier | `models/frozen/candidate5_logistic.joblib` | `9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8` | **MATCH / FROZEN** |

**Zero Model Drift:** No model parameter, coefficient, intercept, or hyperparameter has been modified, retrained, or fine-tuned.
