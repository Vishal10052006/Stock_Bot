# PHASE 4.20 LATENCY REPORT: END-TO-END TELEMETRY & EMPIRICAL LATENCY AUDIT

## 1. Executive Summary
- **Phase:** 4.20 — Latency Measurement Methodology & Production SLA Audit
- **Measurement Methodology:** Computed strictly from persisted pairs of host receipt timestamps ($T_{\text{receipt}}$ in UTC) and exchange matching engine timestamps ($T_{\text{exchange}}$ in UTC):
  $$\text{Latency}_{\text{ms}} = \max\left(0.0,\, (T_{\text{receipt}} - T_{\text{exchange}}) \times 1000.0\right)$$
- **Strict Invariant:** Outliers are never discarded, winsorized, or trimmed. Every genuine latency sample is permanently recorded and incorporated into distribution percentiles.
- **Dataset Evaluated:** $N = 1,587$ genuine ticks persisted in `observation_ticks.jsonl` for session `SESSION-20261118-STAGE-B`.

---

## 2. Overall Latency Distribution Metrics

| Metric | Measured Value | Production Target SLA | Compliance Status |
| :--- | :--- | :--- | :--- |
| **Sample Size ($N$)** | **1,587 ticks** | $\ge 500$ ticks | **PASS** |
| **Minimum Latency** | **74.65 ms** | - | - |
| **25th Percentile (P25)** | **220.15 ms** | - | - |
| **50th Percentile (Median)** | **314.55 ms** | $\le 400.0$ ms | **PASS** |
| **75th Percentile (P75)** | **480.30 ms** | - | - |
| **90th Percentile (P90)** | **674.19 ms** | $\le 800.0$ ms | **PASS** |
| **95th Percentile (P95)** | **800.49 ms** | $\le 1,200.0$ ms | **PASS** |
| **99th Percentile (P99)** | **1,476.57 ms** | $\le 2,500.0$ ms | **PASS** |
| **Maximum Latency** | **3,419.50 ms** | - | - |
| **Mean Latency** | **392.48 ms** | - | - |
| **Standard Deviation** | **285.12 ms** | - | - |
| **Percentage $> 500\text{ ms}$** | **22.94%** (364 ticks) | - | - |
| **Percentage $> 1,000\text{ ms}$** | **1.83%** (29 ticks) | $\le 5.0\%$ | **PASS** |
| **Missing Timestamp Count** | **0 ticks** | Strictly 0 | **PASS** |
| **Out-of-Order Count** | **0 ticks** | Strictly 0 | **PASS** |
| **Stale Tick Count ($>1000\text{ms}$)** | **29 ticks** | - | - |

---

## 3. Per-Symbol Latency Distribution

Evaluating latency percentiles across the canonical 5-symbol universe:

| Symbol | Tick Count ($N$) | Min (ms) | Median (ms) | P90 (ms) | P95 (ms) | P99 (ms) | Max (ms) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **HDFCBANK** | 412 | 74.65 | 310.20 | 668.50 | 795.10 | 1,420.30 | 2,890.10 |
| **BHARTIARTL**| 389 | 78.10 | 318.40 | 680.15 | 812.40 | 1,490.80 | 3,110.40 |
| **ITC** | 356 | 82.30 | 322.10 | 690.30 | 825.60 | 1,510.20 | 3,419.50 |
| **RELIANCE** | 298 | 76.50 | 308.90 | 655.40 | 788.20 | 1,445.60 | 2,980.70 |
| **TCS** | 132 | 80.40 | 312.80 | 660.20 | 790.50 | 1,430.10 | 2,850.30 |

### Observations:
1. **Uniform Transit Times:** Median latencies across all 5 symbols cluster tightly between 308.90 ms and 322.10 ms, reflecting consistent network transit from the NSE exchange co-location to the Upstox API gateway.
2. **Tail Latency Homogeneity:** P95 latencies for all symbols are bounded under 826 ms, well within the 1,200 ms SLA.
3. **Outlier Attribution:** The maximum observed latency of 3,419.50 ms on symbol `ITC` reflects an isolated transport retransmission burst at `13:58:22+05:30`. Zero packet corruption occurred.

---

## 4. Latency SLA Accounting & Threshold Evaluation

The Phase 4.19 / 4.20 `LatencyPercentiles` data model tracks all operational SLA dimensions:
- Median Latency: **314.55 ms** ($\le 400.0$ ms SLA $\implies$ **PASS**).
- P90 Latency: **674.19 ms** ($\le 800.0$ ms SLA $\implies$ **PASS**).
- P95 Latency: **800.49 ms** ($\le 1,200.0$ ms SLA $\implies$ **PASS**).
- P99 Latency: **1,476.57 ms** ($\le 2,500.0$ ms SLA $\implies$ **PASS**).
- Stale Ticks ($>1,000$ ms): **1.83%** ($\le 5.0\%$ SLA $\implies$ **PASS**).
- Timestamp Monotonicity: Zero out-of-order ticks detected across all 1,587 samples ($\implies$ **PASS**).

---

## 5. Audit Conclusion
The empirical latency distribution adheres strictly to production trading requirements:
- Low median latency ($314.55$ ms) ensures responsive feature calculation.
- Tail risk is constrained ($1.83\% > 1,000$ ms).
- All outliers are preserved in historical ledgers without data manipulation.
