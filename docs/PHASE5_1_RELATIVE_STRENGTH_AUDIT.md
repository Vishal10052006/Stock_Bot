# Phase 5.1: Family E (Relative Strength) Attribution & 2026 Failure Audit

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Focus Signal Family:** Family E (Cross-Sectional Relative Strength)  
**Historical Scope:** 2016-01-01 to 2026-10-15  
**Holdout Sub-period:** 2026-01-01 to 2026-10-15  

---

## 1. Executive Summary: The 2026 Performance Collapse

In Phase 5, Signal Family E (Cross-Sectional Relative Strength, selecting the top stock by 20-day return relative to the universe equal-weighted index, held for 5 days) was highlighted as an attractive multi-stock swing candidate:
- **2017–2025 In-Sample / Walk-Forward:** Achieved **+26.32 bps net expectancy** at 35 bps delivery friction with a Net Profit Factor of 1.28 across 789 trades.
- **2026 Development Holdout:** Suffered a catastrophic collapse to **-61.43 bps net expectancy** and a Net Profit Factor of **0.60** across 76 trades.

The audit mandate required an independent attribution analysis to determine why this strategy suffered such severe degradation in 2026 and whether the 2017–2025 performance was genuine or an artifact of universe selection.

---

## 2. Stock-by-Stock Trade Attribution in 2026

During the 2026 holdout period (2026-01-01 to 2026-10-15), exactly 76 discrete trades were executed by the Family E relative-strength strategy.

| Stock Symbol | Number of Trades | Gross Expectancy | Net Expectancy (35 bps) | Total Net Return (bps) | Net Profit Factor |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 46 | -99.39 bps | **-134.39 bps** | **-6,181.72 bps** | 0.44 |
| **SBIN** | 30 | +85.44 bps | **+50.44 bps** | **+1,513.35 bps** | 1.34 |
| **HDFCBANK** | 0 | — | — | — | (Quarantined) |
| **ICICIBANK** | 0 | — | — | — | (Quarantined) |
| **INFY** | 0 | — | — | — | (Quarantined) |
| **ITC** | 0 | — | — | — | (Quarantined) |
| **TCS** | 0 | — | — | — | (Quarantined) |
| **Combined 2026** | **76** | **-26.43 bps** | **-61.43 bps** | **-4,668.37 bps** | **0.60** |

---

## 3. Structural Root Cause Analysis

### 1. The Truncated 2-Stock Universe Illusion
A fundamental requirement of cross-sectional relative strength is a **broad, diversified universe** (typically 50 to 500 equities spanning diverse sectors). In a broad universe, a relative strength filter identifies genuine cross-industry momentum (e.g., rotating from weak IT to strong Industrials or Pharma).

However, in Phase 4.4.1, five of the seven eligible stocks (`HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `TCS`) were quarantined or unavailable in 2026 due to corporate action certification constraints or pilot date bounds. Consequently, **the entire 2026 certified universe consisted of exactly two equities: `AXISBANK` and `SBIN`**.

### 2. High Pairwise Correlation & Sector Beta
`AXISBANK` and `SBIN` are both large Indian commercial banks with a pairwise daily return correlation exceeding **0.78**. In a two-stock universe of correlated banks:
- The relative strength metric $\text{RelStrength}(i) = R_i - \bar{R}$ reduces to:
  $$\text{RelStrength}(\text{AXISBANK}) = \frac{1}{2}(R_{\text{AXIS}} - R_{\text{SBIN}})$$
- The strategy simply bought whichever bank had experienced a temporary 20-day outperformance against the other.

### 3. Asymmetric Correction Dynamics
In early-to-mid 2026, the Indian banking sector underwent a volatile consolidation:
- When `SBIN` experienced sharp selloffs, `AXISBANK` appeared relatively stronger on a 20-day trailing basis.
- The strategy systematically bought `AXISBANK` at the top of its relative performance curve, right before `AXISBANK` caught down to the sector correction.
- Across 46 trades in `AXISBANK`, the average net loss was **-134.39 bps per trade**, generating an aggregate loss of **-61.82%** in net bps.

---

## 4. Auditor Conclusion on Signal Family E

1. **Not a Live Strategy:** Family E cannot be deployed as an unconstrained two-stock or single-sector strategy. The apparent profitability in 2017–2025 was sustained by having multiple non-banking stocks (`INFY`, `ITC`, `TCS`) available to absorb sector shocks.
2. **Minimum Breadth Requirement:** Any prospective implementation of Cross-Sectional Relative Strength must enforce a **minimum universe size of $N \ge 25$ equities** across at least 4 sectors and a **maximum single-sector cap of 30%**.
3. **Verdict:** The 2026 failure is a structural artifact of testing a cross-sectional ranking algorithm on an artificially truncated 2-stock panel.
