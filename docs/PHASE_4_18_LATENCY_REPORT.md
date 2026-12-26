# PHASE 4.18 LATENCY REPORT: EMPIRICAL NETWORK & INGESTION PROFILING

## 1. Executive Summary
This report analyzes the empirical latency profile of the Upstox Market Data Feed V3 during `SESSION-20261118-STAGE-B`. All metrics are derived strictly from persisted timestamp pairs:
$$\text{Latency} = T_{\text{receipt, UTC}} - T_{\text{exchange, UTC}}$$
Zero outliers were filtered, truncated, or discarded.

---

## 2. Sample Size & Measurement Parameters
- **Source Ledger:** `.stock_bot_runtime/production_observation/SESSION-20261118-STAGE-B/observation_ticks.jsonl`
- **Total Valid Timestamp Pairs ($N$):** 1,587
- **Missing Timestamp Count:** 0 (100% paired)
- **Measurement Window:** 300.7 seconds (13:56:23 to 14:01:24 IST)
- **Calculation Method:** `numpy.percentile` (Standard linear interpolation)

---

## 3. Empirical Latency Distribution

| Metric | Latency (ms) | Target / SLA | Compliance |
| :--- | :--- | :--- | :--- |
| **Minimum** | 74.65 ms | N/A | Lowest observed socket latency |
| **P50 (Median)** | 314.55 ms | $< 1,000.0\text{ ms}$ | **PASS** (Excellent) |
| **P90** | 674.19 ms | $< 2,000.0\text{ ms}$ | **PASS** |
| **P95** | 800.49 ms | $< 3,000.0\text{ ms}$ | **PASS** |
| **P99** | 1,476.57 ms | $< 5,000.0\text{ ms}$ | **PASS** |
| **Maximum** | 3,419.50 ms | Single packet outlier | Preserved |

---

## 4. Delay & Stale Tick Classification

| Latency Threshold | Sample Count | Percentage of Total ($N=1,587$) | Classification |
| :--- | :--- | :--- | :--- |
| $\le 500.0\text{ ms}$ | 1,223 | 77.06% | **Sub-500ms Optimal** |
| $> 500.0\text{ ms}$ | 364 | 22.94% | Standard Internet Transit |
| $> 1,000.0\text{ ms}$ | 29 | 1.83% | Delayed Ticks |
| $> 3,000.0\text{ ms}$ | 2 | 0.13% | Transient Queue Spikes |

### Outlier Analysis
- Exactly 29 out of 1,587 ticks (1.83%) exceeded 1,000 ms.
- Maximum observed latency was 3,419.50 ms for an initial batch frame during subscription handshake at 13:56:23 UTC.
- All subsequent median latencies remained centered at ~314 ms.
- Zero ticks exhibited negative latency (receipt preceding exchange timestamp).
