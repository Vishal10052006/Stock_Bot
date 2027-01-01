# STOCK_BOT — Phase 5: Economic Viability & Transaction Cost Audit

**Document ID:** `DOC-PHASE5-ECON-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Quantitative Risk Architect, Portfolio Manager, Execution Systems Engineer  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Audit Scope:** Economic Viability, Statutory Microstructure Costs, Capital Constraints & Drawdown  
**Dataset:** Phase 4.4.1 Certified Research Partition (`phase4_4_1_eligible_bars.parquet`)  

---

## 1. Executive Summary

This report bridges the gap between pure statistical machine learning metrics (ROC AUC, $R^2$, Spearman IC) and real-world trading profitability in the Indian equity cash delivery market.

The central conclusion of this economic audit is clear:
**The statutory cost structure of Indian cash delivery trading creates an insurmountable friction hurdle for short-horizon swing strategies ($h \le 3$ days), while 5-day strategies suffer from acute regime-driven capital drawdowns.**

---

## 2. Institutional Cash Delivery Friction Model

In Indian equity markets, taking delivery of shares overnight triggers mandatory statutory levies that cannot be avoided by retail or institutional algorithms.

### 2.1 Round-Trip Statutory & Execution Cost Schedule

| Cost Component | Regulatory / Market Authority | Buy Leg Rate | Sell Leg Rate | Total Round-Trip Impact |
| :--- | :--- | :---: | :---: | :---: |
| **Securities Transaction Tax (STT)** | Ministry of Finance (CBDT) | 0.100% (10 bps) | 0.100% (10 bps) | **20.00 bps** |
| **Stamp Duty** | State Government / Stamp Act | 0.015% (1.5 bps) | Nil | **1.50 bps** |
| **Exchange Turnover Charges** | NSE / BSE | 0.00345% (0.345 bps) | 0.00345% (0.345 bps) | **0.69 bps** |
| **SEBI Turnover Fee** | Securities and Exchange Board of India | 0.0001% (0.01 bps) | 0.0001% (0.01 bps) | **0.02 bps** |
| **Goods and Services Tax (GST)** | Ministry of Finance (CBIC) | 18% on exchange fee | 18% on exchange fee | **0.13 bps** |
| **Depository Participant (DP) Charges** | NSDL / CDSL | Nil | Flat ₹15 (~1-2 bps on ₹1L) | **1.50 bps** |
| **Institutional Execution Brokerage** | Broker-Dealer / Clearing Member | 0.010% (1.0 bps) | 0.010% (1.0 bps) | **2.00 bps** |
| **Execution Slippage (Liquidity Impact)** | Market Microstructure (Bid-Ask Spread) | 0.050% (5.0 bps) | 0.050% (5.0 bps) | **10.00 bps** |
| **Total Base Institutional Friction** | — | **17.85 bps** | **17.99 bps** | **35.84 bps (~35.0 bps)** |

### 2.2 Sensitivity Scenarios Evaluated
- **Scenario 1 (Discount Broker Zero Brokerage):** 28.0 bps (minimal statutory + 5 bps slippage).
- **Scenario 2 (Base Institutional):** 35.0 bps (standard statutory + 10 bps slippage).
- **Scenario 3 (Adverse Execution / Small-Cap):** 50.0 bps (statutory + 15 bps slippage + brokerage).

---

## 3. Horizon-by-Horizon Economic Assessment

```mermaid
flowchart LR
    A["Raw Feature Signal"] --> B["h=1d: Gross +9.5 bps -> Net -25.5 bps (Unviable)"]
    A --> C["h=2d: Gross +11.9 bps -> Net -23.1 bps (Unviable)"]
    A --> D["h=3d: Gross +24.7 bps -> Net -10.3 bps (Unviable)"]
    A --> E["h=5d: Gross +86.1 bps -> Net +51.1 bps (Unstable in Drawdowns)"]
```

### 3.1 Why Short Horizons ($h \le 3$ Days) Are Mechanically Dead
For any strategy to be profitable after friction $c$:
$$\mathbb{E}[R_{\text{gross}}] > c \implies \mathbb{E}[R_{\text{net}}] = \mathbb{E}[R_{\text{gross}}] - c > 0$$

At a holding horizon of 1 trading day:
- Average daily return volatility of large-cap Indian equities is $\approx 1.2\%$ (120 bps).
- The directional edge of the best ML classifier (AUC 0.510) shifts the expected daily gross return from the passive baseline of $+3.5\text{ bps}$ to $+9.5\text{ bps}$ — a remarkable statistical gain of $+6.0\text{ bps}$.
- However, incurring **35.0 bps** in delivery friction leaves a net expectancy of **-25.47 bps** per trade!
- Over 1,000 trades, an investor trading 1-day delivery swings loses **-25.5% in fees alone**!

At 2 and 3 days, the mathematical reality is identical:
- $h = 2\text{d}$: Gross $+11.88\text{ bps}$ vs. $35\text{ bps}$ friction $\implies$ **-23.12 bps net**.
- $h = 3\text{d}$: Gross $+24.73\text{ bps}$ vs. $35\text{ bps}$ friction $\implies$ **-10.27 bps net**.

**Conclusion:** Daily cash delivery swing trading at horizons under 5 days is an **economic impossibility** under the Indian tax and regulatory structure.

---

## 4. The 5-Day Horizon: Regime Fragility & Drawdown

At $h = 5$ trading days, gross returns are large enough to exceed 35 bps friction in selected models (e.g. Ridge Regression top-quintile achieves $+86.10\text{ bps}$ gross, resulting in $+51.10\text{ bps}$ net).

However, rigorous economic stress-testing reveals that this edge is **highly unstable and fragile across market regimes**:

| Walk-Forward Period | Market Macro Regime | Model Net Expectancy @ 35bps | Net Profit Factor | Drawdown Risk Evaluation |
| :---: | :--- | :---: | :---: | :--- |
| **Fold 1 (2017)** | Steady Bull Market | **+29.26 bps** | 1.75 | Profitable (Low volatility) |
| **Fold 2 (2018)** | Mid-Cap Correction | **+43.69 bps** | 1.64 | Profitable |
| **Fold 3 (2019)** | Pre-Pandemic Rally | **+46.67 bps** | 1.72 | Profitable |
| **Fold 4 (2020-21)** | COVID Crash & Volatility Shock | **-116.18 bps** | **0.58** | **Catastrophic Portfolio Drawdown** |
| **Fold 5 (2022-23)** | Post-COVID Rate Hike Bull Run | **+82.90 bps** | 1.84 | Profitable |
| **Fold 6 (2024-25)** | Range-Bound Choppy Rotation | **-41.57 bps** | **0.88** | **Unprofitable (Friction attrition)** |
| **2026 Dev Holdout** | Narrow Market Concentration | **-102.63 bps** | **0.44** | **Unprofitable** |

### Failure Modes:
1. **Regime Transition Shocks:** In 2020, leading stocks reversed sharply. Models trained on prior bull markets accumulated losing positions as trends broke down, losing **-116.18 bps net** across Fold 4.
2. **Choppy Attrition:** In 2024–2025, markets traded in narrow consolidation bands with rapid sector rotation. Trade turnover remained high, but gross return spreads compressed, resulting in a **-41.57 bps net loss**.
3. **2026 Dev Holdout Breakdown:** During the 2026 observation period, the model lost **-102.63 bps net** (Net PF 0.44), proving that historical in-sample sorting power fails out-of-sample without dynamic regime conditioning.

---

## 5. Capital Utilization, Portfolio Exposure & Tail Risk

1. **Portfolio Tail Risk:**
   - 1-Trade 95% Value-at-Risk (VaR): **-5.85%**
   - 1-Trade 95% Expected Shortfall (CVaR): **-9.82%**
   - Maximum Adverse Excursion (MAE): On average, positions experience a temporary intra-trade adverse dip of **-2.74%** before closing.
2. **Position Concurrency:** Top-quintile models generate multiple concurrent signals during broad market expansions (averaging 4 to 8 open positions). Under 100% cash delivery limits, position sizing must be scaled down to 12.5% per trade, diluting returns while transaction fees remain fixed in basis points.

---

## 6. Strategic Economic Recommendations

To achieve positive economic viability in future research:
1. **Intraday vs. Delivery Distinction:** Strategies with horizons under 3 days must be migrated to intraday product types (MIS / square-off) where STT is negligible (0.025% on sell only = 2.5 bps) and total round-trip friction is $\approx 5\text{ to }8\text{ bps}$.
2. **Minimum Holding Threshold:** For cash delivery equity strategies, holding horizons must be extended to at least **10 to 20 trading days** where cumulative gross expected returns ($\ge 150 - 250\text{ bps}$) substantially exceed the 35 bps statutory friction barrier.
3. **Macro Regime Filter Mandate:** Cash equity swing models must remain 100% in cash during periods when benchmark indices are below intermediate moving averages ($Close < \text{SMA}_{50}$).
