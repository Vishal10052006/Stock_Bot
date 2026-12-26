# BLOCK5_PROSPECTIVE_MONITORING_STATUS.md
# STOCK_BOT — BLOCK 5 PROSPECTIVE OBSERVATION & HOLDING PERIOD STATUS

**Monitoring Lead:** Senior Quantitative Research Engineer & Model Governance Lead  
**Active Block:** `BLOCK_05` (Prospective Evaluation Cohort 5)  
**Prediction Cutoff:** `2026-11-18 15:30:00 IST` (Official Close of Session Pre-Holding)  
**Prediction Ledger:** `docs/BLOCK_05_PREDICTION_LEDGER.csv`  
**Ledger Checksum:** `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230` (`VERIFIED_IMMUTABLE`)  
**Operating Mode:** Observation-Only (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, Real Orders = 0)  
**Settlement Status:** `NON_SETTLED` (Fail-Closed Maturity Gate Enforced)  
**Current System Date:** Saturday, November 21, 2026 (`2026-11-21T08:54:23+05:30`)  

---

### 1. Block 5 Five-Session Trading Calendar & Progress

The holding period covers five regular NSE trading sessions. Today is a non-trading weekend:

| Session ID | Scheduled Date | Session Description | Exchange Status | Data Coverage / Ingestion Status | Qualification State |
| :--- | :---: | :--- | :---: | :---: | :---: |
| `SESSION-20261119-STAGE-B` | 2026-11-19 | Session 1 (Modeled Next-Open Entry) | Market Closed | 75 / 375 bars (20.00% completeness) | `INCOMPLETE` (Transport issues) |
| `SESSION-20261120-STAGE-B` | 2026-11-20 | Session 2 (Intraday Holding) | Market Closed | 145 / 375 bars (38.67% completeness) | `INCOMPLETE / BLOCKED` |
| `WEEKEND_NON_TRADING_1` | 2026-11-21 | Saturday (Current System Date) | Exchange Closed | Zero Market Activity | `EXCLUDED_WEEKEND` |
| `WEEKEND_NON_TRADING_2` | 2026-11-22 | Sunday | Exchange Closed | Zero Market Activity | `EXCLUDED_WEEKEND` |
| `SESSION-20261123-STAGE-B` | 2026-11-23 | Session 3 (Holding Session) | Scheduled | Upcoming Session | `UNELAPSED` |
| `SESSION-20261124-HOLIDAY` | 2026-11-24 | Gurunanak Jayanti | Exchange Holiday | Official NSE Holiday (0 bars expected) | `EXCLUDED_HOLIDAY` |
| `SESSION-20261125-STAGE-B` | 2026-11-25 | Session 4 (Holding Session) | Scheduled | Upcoming Session | `UNELAPSED` |
| `SESSION-20261126-STAGE-B` | 2026-11-26 | Session 5 (Scheduled Exit Close) | Scheduled | Exit Auction at 15:30:00 IST | `UNELAPSED_MATURITY_SESSION` |

**Holding Period Completion:** **2.0 of 5.0 sessions (40.0% calendar elapsed; 3 active trading sessions remaining)**.

---

### 2. Market-Data Availability & Integrity Ledger

* **Data Provenance Invariant:** Data interruptions are strictly classified as **infrastructure/transport failures**, never as model prediction failures or market anomalies.
* **Missing Prices Policy:** The system **never manufactures, interpolates, or infers missing candles**. Missing bars are recorded as `INCOMPLETE` in `paper/sessions/scheduler_state.json`.
* **Transport Issues Logged:**
  - Session 1 (2026-11-19): Upstox WebSocket transport disconnect resulted in 75/375 1-minute bars recorded. Core symbol daily reference prices preserved.
  - Session 2 (2026-11-20): Partial intraday streaming recorded 145/375 bars before transport block.
  - Sessions 3, 4, 5: Awaiting market open.

---

### 3. Frozen Candidate Portfolios & Interim Strategy Status

| Candidate Model | Model Architecture | Top-2 Selections (50% / 50%) | Predicted 5-Day Return | C5 Downside Risk Assessment | Filtered Action & Portfolio State | Interim MTM Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: |
| **Candidate 1 (Ridge)** | Sklearn Ridge (24 feats) | **INFY (+1.73%), RELIANCE (+1.18%)** | Top-2 Long Momentum | INFY: 0.5058, REL: 0.5479 ($> 0.50$) | Vetoed by C5 Filter | Active Unsettled Holding |
| **Candidate 2 (Logistic)** | Sklearn Logistic (24 feats) | **INFY (+0.59%), LT (+0.51%)** | Directional Up | LT: 0.4588 ($< 0.50$, Safe) | Unfiltered Baseline Allocation | Active Unsettled Holding |
| **Candidate 3 (HistGBM)** | HistGBM Regressor (24 feats) | **INFY (+1.16%), AXISBANK (+1.13%)** | Shadow Evaluation | AXIS: 0.5355 ($> 0.50$) | Shadow Model Only | Active Unsettled Holding |
| **Candidate 4 (Family E)** | Relative Strength Momentum | **SBIN (+3.03%), ICICIBANK (+2.41%)** | Shadow Evaluation | SBIN: 0.5284, ICICI: 0.5190 | Shadow Model Only | Active Unsettled Holding |
| **Candidate 5 (Downside Gate)** | Logistic (MAE < -1.5%) | **LT (0.4588), TCS (0.4832)** | Lowest Adverse Risk | Flags elevated risk on INFY & REL | Defensive Risk Filter Engine | Active Defensive Monitor |
| **C1+C5 Filtered Strategy** | Linear Momentum + Risk Gate | **100% CASH BALANCE** | Capital Protection | Both C1 picks breached 0.50 gate | **100% Cash Allocation (0.00% Return, 0.00 bps Cost)** | **Protected Cash Reserve** |

---

### 4. Fail-Closed Settlement Gate Enforcement

The automated settlement barrier `BlockSettlementGate` was evaluated on Saturday, November 21, 2026:
* `GATE_1_PREDICTION_LEDGER_HASH`: **PASSED** (SHA-256 matches `384862c8b31c785c...`).
* `GATE_2_MODEL_HASHES`: **PASSED** (All 5 joblib hashes intact).
* `GATE_3_MATURITY_CLOCK_LOCKED`: **FAILED (BLOCKING)** — System date `2026-11-21` is before maturity date `2026-11-26 15:30:00 IST`.
* `GATE_4_SESSION_SCHEDULE_INCOMPLETE`: **FAILED (BLOCKING)** — Only 2 of 5 official sessions elapsed.
* `GATE_5_DATA_COVERAGE_INCOMPLETE`: **FAILED (BLOCKING)** — Sessions 3, 4, 5 market data pending.

**Gate Verdict:** **`can_settle = False`** | **Settlement Status:** **`NON_SETTLED (LOCKED)`**.
