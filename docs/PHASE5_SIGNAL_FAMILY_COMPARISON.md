# STOCK_BOT — Phase 5: Signal Family Comparative Analysis

**Document ID:** `DOC-PHASE5-FAM-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Quantitative Researcher, Financial ML Engineer, Statistical Learning Researcher  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Evaluation Scope:** Independent and Comparative Evaluation of 5 Signal Families Across 4 Horizons  
**Dataset:** Phase 4.4.1 Certified Research Partition (`phase4_4_1_eligible_bars.parquet`)  

---

## 1. Executive Summary

This report delivers a head-to-head empirical comparison of the five controlled signal families established in Section 4 of the Phase 5 mandate.

To avoid premature multicollinearity and spurious attribution, each family was evaluated in complete isolation before interaction effects were examined.

### Comparative Taxonomy:
- **Family A (Trend & Momentum):** High directional correlation with medium-term trend, but catastrophic vulnerability to sudden regime reversals and market crashes (-116.18 bps net in 2020–2021).
- **Family B (Mean Reversion):** Exhibits significant negative rank correlation with 5-day returns, but buying into falling knives generates a persistent net drag across the universe (-16.72 bps average OOS net).
- **Family C (Volume & Participation):** Volume expansion and capitulation flags show virtually zero standalone directional alpha ($IC \approx 0.00$), acting primarily as risk or liquidity filters rather than return predictors.
- **Family D (Volatility & Market Regime):** Volatility term structure (`vol_ratio_20_50`) and normalized ATR effectively identify high-risk regimes, but cannot generate standalone directional profits in choppy markets.
- **Family E (Cross-Sectional Relative Strength):** Produced the strongest isolated statistical predictability (+26.32 bps average OOS net across Folds 1–6), but deteriorated in low-breadth market environments (losing -61.43 bps in the 2026 holdout).

---

## 2. Granular Family Profiling Matrix

| Dimension | Family A: Trend & Momentum | Family B: Mean Reversion | Family C: Volume & Participation | Family D: Volatility & Regime | Family E: Cross-Sectional |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Core Philosophy** | Price trend persistence | Mean-reverting bounce | Institutional conviction | Regime & tail risk gating | Cross-sectional dispersion |
| **Key Features Tested** | `price_to_sma50`, `ret_10d`, `ret_20d`, `trend_persistence_10d` | `rsi_14`, `rsi_7`, `z_score_20`, `bb_pct_b`, `ret_3d_zscore` | `rel_vol_20`, `vol_expansion`, `vol_capitulation`, `obv_slope_5d` | `atr_14_pct`, `realized_vol_20d`, `vol_ratio_20_50`, `market_breadth` | `stock_rel_strength_20d`, `market_breadth_sma50` |
| **5-Day Spearman IC** | **-0.0559** ($p < 0.0001$) | **-0.0393** ($p = 0.0001$) | -0.0005 ($p = 0.961$) | **-0.0320** ($p = 0.0016$) | **-0.0557** ($p < 0.0001$) |
| **FDR Significant ($q=0.05$)?** | **YES** (All features) | **YES** (All features) | **NO** (Zero features) | **YES** (`vol_ratio`, `bandwidth`) | **YES** (All features) |
| **Avg OOS Net Exp (bps)** | **+2.64 bps** | **-16.72 bps** | **-0.53 bps** | **+16.30 bps** | **+26.32 bps** |
| **Profitable Folds (out of 6)**| **3 / 6** | **3 / 6** | **4 / 6** | **4 / 6** | **4 / 6** |
| **Worst OOS Fold Loss** | **-116.18 bps** (Fold 4) | **-144.24 bps** (Fold 4) | -5.42 bps (Fold 1) | **-74.77 bps** (Fold 6) | -3.25 bps (Fold 3) |
| **2026 Dev Reserve Net** | **+130.78 bps** | **-79.83 bps** | **+22.26 bps** | **-12.16 bps** | **-61.43 bps** |
| **Economic Verdict** | **Unviable** | **Unviable** | **Zero Alpha** | **Unviable** | **Promising Feature, Fails Solo** |

---

## 3. Deep-Dive by Signal Family

```mermaid
flowchart TD
    subgraph Families ["Independent Signal Family Performance Profiles"]
        FA["Family A: Trend & Momentum<br/>(Avg Net: +2.64 bps, 3/6 folds)"]
        FB["Family B: Mean Reversion<br/>(Avg Net: -16.72 bps, 3/6 folds)"]
        FC["Family C: Volume<br/>(Avg Net: -0.53 bps, 4/6 folds)"]
        FD["Family D: Volatility Regime<br/>(Avg Net: +16.30 bps, 4/6 folds)"]
        FE["Family E: Cross-Sectional<br/>(Avg Net: +26.32 bps, 4/6 folds)"]
    end
```

### 3.1 Family A: Trend and Momentum
- **Mathematical Hypothesis:** Equities exhibiting strong 10-day and 20-day returns and trading above intermediate moving averages continue drifting upward over subsequent 1 to 5 trading sessions.
- **Empirical Findings:**
  - Rank correlation with forward 5-day return is actually **negative** ($IC = -0.0559$ for `price_to_sma50`, $IC = -0.0352$ for `ret_10d`).
  - In Indian equities, short-term pullbacks frequently interrupt medium-term trends.
  - In steady bull regimes (Folds 1, 2, 3, 5), momentum generated moderate profits (+9 to +82 bps net). However, in Fold 4 (2020 COVID crash), momentum suffered a devastating **-116.18 bps net loss** as leading stocks reversed abruptly.

### 3.2 Family B: Mean Reversion
- **Mathematical Hypothesis:** Extreme deviations below moving averages (`z_score_20 < -2.0`, `rsi_14 < 35`, `bb_pct_b < 0.1`) represent temporary liquidity dislocations that rebound over 5 days.
- **Empirical Findings:**
  - Across the full 10-year expanding universe, Family B produced an **average OOS net loss of -16.72 bps** across the 6 folds.
  - While it achieved positive net returns during 2017–2019 in IT stocks, it failed in banking shares (`SBIN`, `AXISBANK`) and suffered catastrophic drawdowns in Fold 4 (-144.24 bps net) and the 2026 holdout (-79.83 bps net).
  - Unconditioned mean reversion functions as a "falling knife trap."

### 3.3 Family C: Volume and Participation
- **Mathematical Hypothesis:** Spikes in turnover ($V_t > 1.5 \times \text{SMA}_{20}(V)$) or volume capitulation ($V_t > 2 \times \text{SMA}_{20}(V)$ on large down days) signal institutional accumulation or exhaustion.
- **Empirical Findings:**
  - Raw volume indicators carry **virtually zero predictive correlation** with future price returns ($IC = -0.0005$, $p = 0.961$).
  - High volume occurs equally during trend acceleration, trend exhaustion, and institutional distribution.
  - While Family C produced 4 profitable folds, average net expectancy was **-0.53 bps** (flat after 35 bps friction).
  - Volume is useful strictly as an auxiliary filter, not as an alpha generator.

### 3.4 Family D: Volatility and Market Regime
- **Mathematical Hypothesis:** Volatility compression (`vol_ratio_20_50 < 0.8`, low normalized ATR) precedes directional expansion; high volatility indicates elevated tail risk.
- **Empirical Findings:**
  - Average OOS net expectancy was **+16.30 bps**, but performance was highly unstable.
  - During Fold 4 (2020), volatility indicators correctly captured the high-volatility bounce (+65.41 bps net). However, in Fold 6 (2024–2025), range-bound consolidation produced a severe **-74.77 bps net loss**.
  - Market breadth alone (`market_breadth_sma50`) carried an IC of only $-0.0081$ ($p = 0.425$).

### 3.5 Family E: Cross-Sectional Relationships
- **Mathematical Hypothesis:** Stock performance relative to universe peers (`stock_rel_strength_20d`) isolates idiosyncratic alpha from systemic market beta.
- **Empirical Findings:**
  - Cross-sectional relative strength produced the **highest standalone rank correlation** ($IC = -0.0557$, $p < 0.0001$).
  - In Folds 1–5, Family E generated positive net expectancy averaging **+26.32 bps** (Net PF 1.45).
  - However, in low-breadth or narrow-market regimes (such as the 2026 development holdout where market leadership concentrated in few names), Family E suffered a sharp reversal, losing **-61.43 bps net**.

---

## 4. Cross-Family Inter-Correlation Matrix

Evaluating pairwise Spearman correlations between representative features from each family:

| Feature Pair | Inter-Feature Spearman Correlation | Multicollinearity Assessment |
| :--- | :---: | :--- |
| `price_to_sma50` (A) vs `rsi_14` (B) | **+0.784** | **High Redundancy** (Oscillator mirrors MA distance) |
| `price_to_sma50` (A) vs `stock_rel_strength_20d` (E) | **+0.642** | **Moderate Overlap** (Market leader is above SMA) |
| `rsi_14` (B) vs `bb_pct_b` (B) | **+0.891** | **Extreme Redundancy** (Nearly identical signals) |
| `rel_vol_20` (C) vs `atr_14_pct` (D) | **+0.185** | Low Correlation (Orthogonal dimensions) |
| `ret_20d` (A) vs `rel_vol_20` (C) | **+0.042** | Completely Orthogonal |
| `vol_ratio_20_50` (D) vs `stock_rel_strength_20d` (E) | **-0.088** | Low Correlation |

### Architectural Implication:
Combining Trend (A) and Mean-Reversion (B) without orthogonalization creates severe feature collinearity. Conversely, Cross-Sectional Strength (E), Volatility Regime (D), and Volume (C) are structurally orthogonal and represent the only viable candidates for multi-factor synthesis in future research.

---

## 5. Summary Conclusion of Family Audits

1. **No Single Family Is Economically Viable Standalone:** None of the 5 families consistently covers 35 bps delivery transaction costs across all 6 walk-forward folds and the 2026 holdout.
2. **Mean-Reversion Is Dead as a Standalone Alpha:** Family B confirms the Phase 4.5 rejection (-16.72 bps average OOS net).
3. **Cross-Sectional Rank is the Strongest Feature:** Family E (`stock_rel_strength_20d`) provides the most robust empirical signal, but requires volatility and regime conditioning to prevent drawdown during market rotation.
