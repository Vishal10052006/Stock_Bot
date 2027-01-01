# STOCK_BOT — BLOCK 5 FINAL SETTLEMENT & PERFORMANCE REPORT

**Settlement Status:** `SETTLED` (`N = 5` Settled Blocks)  
**Maturity Timestamp:** 2026-11-26 15:30:00 IST  
**Settlement Timestamp:** `2026-11-30T17:22:10.084243+05:30`  
**Interlock Verdict:** `can_settle = true` (All 7 `BlockSettlementGate` Checks Passed)  
**Authoritative Horizon:** 2026-11-19 09:15:00 IST to 2026-11-26 15:30:00 IST  
**Governance Flags:** `OBSERVATION_ONLY=true`, `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `PRICE_REFERENCE_ONLY=true`

---

## 1. IMMUTABLE GOVERNANCE & GATE VERIFICATION

`BlockSettlementGate.evaluate_settlement_readiness()` passed all 7 mandatory fail-closed checks with zero blockers:

| Gate # | Gate Name | Verification Result | Status |
|---|---|---|---|
| 1 | `GATE_1_PREDICTION_LEDGER_IMMUTABILITY` | `docs/BLOCK_05_PREDICTION_LEDGER.csv` SHA-256 == `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230` | **PASS** |
| 2 | `GATE_2_FROZEN_MODEL_IMMUTABILITY` | All 5 canonical models in `data/models/phase5_frozen/` byte-verified | **PASS** |
| 3 | `GATE_3_MATURITY_CLOCK_PASSED` | Evaluation time `2026-11-30T17:22:09.160533+05:30` >= `2026-11-26T15:30:00+05:30` | **PASS** |
| 4 | `GATE_4_SESSION_SCHEDULE_PASSED` | Exact 5 NSE sessions (`2026-11-19`, `20`, `23`, `25`, `26`); holiday `2026-11-24` excluded | **PASS** |
| 5 | `GATE_5_DATA_COVERAGE_PASSED` | 11 / 11 instruments x 375 bars = **4,125 authentic Upstox 5-min bars** (`chunk_19`) | **PASS** |
| 6 | `GATE_6_BROKER_SAFETY_LOCKED` | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | **PASS** |
| 7 | `GATE_7_PROMOTION_GATE_CORRECTLY_LOCKED` | Settled blocks incremented `N=4 -> N=5` (40 required for promotion) | **PASS** |

---

## 2. AUTHORITATIVE INSTRUMENT PRICES & GROSS RETURNS (NOV 19 OPEN -> NOV 26 CLOSE)

| Symbol | Entry (Nov 19 09:15 Open) | Exit (Nov 26 15:30 Close) | 5-Session Min Low | Gross Return | Realized MAE | C5 P(Downside) |
|---|---:|---:|---:|---:|---:|---:|
| **AXISBANK** | ₹1,366.00 | ₹1,408.00 | ₹1,357.00 | +3.0747% | -0.66% | 0.535549 |
| **BHARTIARTL** | ₹2,145.50 | ₹2,102.50 | ₹2,097.10 | -2.0042% | -2.26% | 0.500353 |
| **HDFCBANK** | ₹807.20 | ₹862.00 | ₹804.20 | +6.7889% | -0.37% | 0.593969 |
| **ICICIBANK** | ₹1,601.00 | ₹1,611.00 | ₹1,585.50 | +0.6246% | -0.97% | 0.588118 |
| **INFY** | ₹1,096.30 | ₹1,183.00 | ₹1,072.60 | +7.9084% | -2.16% | 0.505773 |
| **ITC** | ₹296.80 | ₹307.00 | ₹294.30 | +3.4367% | -0.84% | 0.619866 |
| **LT** | ₹4,158.00 | ₹4,132.10 | ₹4,099.90 | -0.6229% | -1.40% | 0.458825 |
| **RELIANCE** | ₹1,361.90 | ₹1,396.20 | ₹1,346.90 | +2.5185% | -1.10% | 0.547912 |
| **SBIN** | ₹1,148.00 | ₹1,136.65 | ₹1,127.90 | -0.9887% | -1.75% | 0.735627 |
| **TCS** | ₹2,367.00 | ₹2,640.30 | ₹2,317.00 | +11.5463% | -2.11% | 0.483215 |
| **NIFTY 50** | 25,186.80 | 25,884.50 | — | +2.7701% | — | — |

---

## 3. PORTFOLIO NET RETURNS & EQUITY PROGRESSION (SCENARIO A: 32.11 BPS)

Scenario A statutory transaction costs (STT 20.00 bps on sells, Stamp Duty 1.50 bps on buys, Exchange/SEBI turnover fees, 18% GST on exchange/SEBI/brokerage, total frozen baseline **32.11 bps** = `0.003211`) applied to all active equity deployments; 100% Cash allocations incur `0.00 bps`.

| Portfolio | Block 5 Allocation | Gross Return | Scenario A Cost | Net Return | Opening Equity (Post-B4) | Closing Equity (Post-B5) | Cumulative TWR (vs ₹10M) |
|---|---|---:|---:|---:|---:|---:|---:|
| **Candidate_1_Ridge_Top2_Unfiltered** | INFY + RELIANCE (50% / 50%) | +5.2135% | 32.11 bps | **+4.8924%** | ₹11,400,979.75 | **₹11,958,758.97** | **+19.5876%** |
| **Candidate_1_Downside_Filtered** | 100% Cash (C5 Veto) | +0.0000% | 0.00 bps | **+0.0000%** | ₹11,516,808.92 | **₹11,516,808.92** | **+15.1681%** |
| **Benchmark_EqualWeight_Universe** | 10 Pilot Equities (10% each) | +3.2282% | 32.11 bps | **+2.9071%** | ₹10,934,872.13 | **₹11,252,762.99** | **+12.5276%** |
| **Benchmark_NIFTY_50** | NIFTY 50 Index | +2.7701% | 32.11 bps | **+2.4490%** | ₹10,902,316.32 | **₹11,169,314.24** | **+11.6931%** |

### Key Observations
- **Candidate 1 Unfiltered Top-2 (`INFY` + `RELIANCE`):** Delivered **+5.2135%** gross (**+4.8924%** net after 32.11 bps), outperforming `NIFTY 50` (**+2.4490%** net) by **+2.4434%** (+244.3 bps) and `Equal-Weight Cash Benchmark` (**+2.9071%** net).
- **Candidate 1 Downside-Filtered Top-2:** Both `INFY` (`P(downside) = 0.505773 >= 0.50`) and `RELIANCE` (`P(downside) = 0.547912 >= 0.50`) triggered the Candidate 5 defensive risk veto, resulting in **100% Cash** (`0.0000%` net).
- **Settled Block Counter:** Incremented from **N = 4** to **N = 5** (35 additional blocks required before promotion gate eligibility at N = 40).

---

## 4. ARTIFACTS & LINEAGE
- Outcome Ledger: [BLOCK_05_OUTCOME_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_05_OUTCOME_LEDGER.csv)
- Prediction Ledger (Immutable): [BLOCK_05_PREDICTION_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_05_PREDICTION_LEDGER.csv) (`384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230`)
- Market Data Chunk 19: `paper/sessions/H16_DATA/raw_chunks/*_chunk_19_2026-11-19_2026-11-26.json`
