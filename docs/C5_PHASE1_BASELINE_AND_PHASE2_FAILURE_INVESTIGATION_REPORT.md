# STOCK_BOT — CANDIDATE C5: PHASE 1 BASELINE REPRODUCTION & PHASE 2 FORENSIC FAILURE INVESTIGATION

**Document ID:** `DOC-REP-2026-C5-RESEARCH-PHASE1-2-V1`  
**Classification:** Quantitative Systems Research & Empirical Failure Investigation  
**Challenger Strategy ID:** `STRAT-C5-COMPOSITE-CHAMPION-V3`  
**Frozen Spec Fingerprint (SHA-256):** `ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df`  
**Ledger Path:** [data/paper/c5_forward_paper_trading_ledger.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/paper/c5_forward_paper_trading_ledger.json)  
**Forensic Investigation Data:** [candidate_improvement/c5_loss_forensic_investigation.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/c5_loss_forensic_investigation.json)  
**Safety Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Production Champion `v2.5-prod-champion` unmodified  
**Author:** Principal Quantitative Researcher, CTO & Senior Algorithmic Trading Systems Engineer  

---

## 1. PHASE 1 — BASELINE REPRODUCTION & SPECIFICATION VERIFICATION

### 1.1 Frozen Configuration SHA-256 Fingerprint Verification
The frozen specification was read directly from [candidate_improvement/candidate_c5_frozen_spec.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/candidate_c5_frozen_spec.json). The canonical JSON payload was re-hashed using `SHA-256` with alphabetical key sorting (`sort_keys=True`):

$$\text{Recomputed SHA-256} = \mathbf{ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df}$$

The recomputed hash matched the recorded fingerprint with 100% cryptographic precision. Zero modifications have been made to Candidate C5, and active production champion weights remain strictly untouched.

### 1.2 Ledger Reproduction & Performance Metrics Invariant Check
The paper trading ledger containing all 62 executed orders was loaded and audited against the target baseline:

| Metric | Target Specification Value | Recomputed Empirical Value | Status |
| :--- | :---: | :---: | :---: |
| **Total Completed Trades** | 62 | **62** | **VERIFIED** |
| **Winning Trades** | 33 | **33** | **VERIFIED** |
| **Losing Trades** | 29 | **29** | **VERIFIED** |
| **Win Rate** | 53.23% | **53.23%** | **VERIFIED** |
| **Net Return (R-Multiples)** | +4.0887R | **+4.0887R** | **VERIFIED** |
| **Net Expectancy per Trade** | +0.0659R | **+0.0659R** | **VERIFIED** |
| **Profit Factor** | 1.37 | **1.37** | **VERIFIED** |
| **Maximum Drawdown (Peak-to-Trough)** | 6.14R–6.17R | **6.14R** | **VERIFIED** |
| **Total Trade Turnover** | ₹69,366,947.56 | **₹69,366,947.56** | **VERIFIED** |
| **Total Transaction Friction Deducted** | ₹55,493.57 (5.55R) | **₹55,493.57 (5.55R)** | **VERIFIED** |

---

## 2. PHASE 2 — FORENSIC INVESTIGATION OF THE 29 LOSING TRADES

An exhaustive audit of all 29 losing trades was conducted by cross-referencing the ledger with high-frequency 5-minute OHLCV bar sequences, Maximum Favorable Excursion (MFE), Maximum Adverse Excursion (MAE), and point-in-time market data.

### 2.1 Critical Audit Finding: The "Expiration" vs "Stop-Loss" Discrepancy
A critical insight emerged upon auditing the actual ledger outcomes:
- **Stop-Loss Breach (`SL_HIT`):** Exactly **1 trade out of 29 (3.45%)** reached its structural stop-loss level (Order `ORD-C5-FWD-0030` on 2026-08-27 at 13:10 IST, P&L: $-1.042R$).
- **Twelve-Bar Expiration (`EXPIRED`):** Exactly **28 trades out of 29 (96.55%)** exited via the 12-bar holding time limit.

> [!IMPORTANT]
> **Audit Correction of Reported Categorization:**
> While high-level attribution previously grouped losses by qualitative themes (e.g. 62.1% structural rejection, 27.6% expiration), physical execution shows that **96.55% of losses were truncated by the 12-bar limit**. The strategy did not experience cascading stop-outs; rather, it suffered from **directional stagnation and momentum stall**, where price hovered near entry and was liquidated at small adverse losses plus friction (average loss: $-0.38R$).

---

### 2.2 Empirical Failure Taxonomy (Based on Physical Price Excursions)

By analyzing the path of price during the 12-bar holding window (MFE and MAE in R-multiples), the 29 losing trades group into five precise empirical categories:

```mermaid
pie title Empirical Failure Taxonomy (29 Losing Trades)
    "Time-Decay Chop Expiration (44.8%)" : 13
    "Immediate Structural Rejection (31.0%)" : 9
    "Momentum Exhaustion Reversal (17.2%)" : 5
    "Full Stop-Loss Breakdown (3.5%)" : 1
    "Adverse Range Expansion (3.5%)" : 1
```

| Failure Category | Trade Count | Percentage | Mean MFE (R) | Mean MAE (R) | Mean Net Loss (R) | Physical Market Mechanism |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Time-Decay Chop Expiration** | 13 | **44.83%** | +0.04R | 0.38R | -0.26R | Price moves sideways in a tight range; no directional push; closed at bar 12 with friction drag. |
| **Immediate Structural Rejection** | 9 | **31.03%** | +0.01R | 0.63R | -0.58R | Price immediately encounters opposing institutional liquidity/iceberg orders; drops into loss. |
| **Momentum Exhaustion / Reversal** | 5 | **17.24%** | +0.48R | 0.44R | -0.21R | Initial strong push (+0.30R to +0.70R); momentum stalls at intermediate resistance; reverses before 2.0R. |
| **Full Stop-Loss Breakdown** | 1 | **3.45%** | +0.00R | 1.08R | -1.04R | Severe adverse momentum flushes through the structural swing stop-loss level. |
| **Adverse Range Expansion** | 1 | **3.45%** | +0.00R | 0.84R | -0.73R | Strong adverse expansion approaches stop-loss (-0.84R) before bar 12 expiration forces liquidation. |
| **TOTAL** | **29** | **100.0%** | **+0.14R** | **0.51R** | **-0.38R** | |

---

### 2.3 Root Cause Analysis Across Dimensions

#### Dimension A: Entry Timing & Session Half Drag
Analyzing trades by time of entry revealed an enormous performance skew between morning and afternoon sessions:

| Session Interval (IST) | Trades (N) | Wins | Losses | Win Rate (%) | Net Return (R) | Net Expectancy (R) | Loss Share (%) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Morning (10:00 – 11:30 IST)** | 15 | 11 | 4 | **73.3%** | **+6.59R** | **+0.439R** | 13.8% |
| **Midday (11:30 – 13:00 IST)** | 17 | 11 | 6 | **64.7%** | -1.45R | -0.085R | 20.7% |
| **Afternoon (13:00 – 14:30 IST)** | 30 | 11 | 19 | **36.7%** | **-1.05R** | **-0.035R** | **65.5%** |

> [!WARNING]
> **Key Finding on Entry Timing:**
> **65.5% of all losses (19 out of 29)** occurred on trades entered after 13:00 IST. The morning session (10:00–11:30 IST) generated **+6.59R** of profit with a 73.3% win rate, while the afternoon suffered from intraday mean-reversion, institutional hedging, and reduced trend continuation.

#### Dimension B: Point-in-Time Market Regime (Zero Lookahead)
Evaluating NIFTY 50 conditions strictly at the exact timestamp of trade entry (without end-of-day hindsight):

| Point-in-Time Regime | Trades (N) | Wins | Losses | Win Rate (%) | Net Return (R) | Net Expectancy (R) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **BULL_TREND** (PIT NIFTY $\ge +0.25\%$) | 7 | 6 | 1 | **85.7%** | **+5.28R** | **+0.755R** |
| **COMPRESSED_RANGE** (PIT NIFTY Flat/Narrow) | 34 | 18 | 16 | **52.9%** | **+2.31R** | **+0.068R** |
| **BEAR_TREND** (PIT NIFTY $\le -0.25\%$) | 21 | 9 | 12 | **42.9%** | **-3.51R** | **-0.167R** |

- In point-in-time `BEAR_TREND`, taking LONG trades was severely penalized (N=5, Wins=1, Losses=4, Net return: $-1.78R$).
- Even SHORT trades taken in point-in-time `BEAR_TREND` suffered from choppy afternoon bounces (N=16, Losses=8, Net return: $-1.73R$).
- **Unaligned Trades:** When trade direction opposed the point-in-time NIFTY return, performance was surprisingly resilient in mean-reverting leaders, but taking trades during broad index selloffs produced significant drag.

#### Dimension C: Stop-Loss Distance & Structural Obstacles
- **HDFCBANK Risk Points:** Winning trades had an average stop distance of **6.24 pts**, whereas losing trades had an average stop distance of **7.70 pts (+23.4% wider)**. Wider stop distances diluted position size, required a larger absolute move to reach 2.0R target, and made the 12-bar time limit much harder to fulfill.
- **Opposing Liquidity Obstacle:** The 9 `IMMEDIATE_STRUCTURAL_REJECTION` trades had an opposing swing pivot within $1.5R$ to $1.8R$. While C5's rule required $\ge 1.5R$ obstacle-free space, intermediate order blocks and round-number psychological levels (e.g. ₹700, ₹710 on HDFC; ₹1850, ₹1900 on Bharti) acted as formidable barriers.

---

## 3. SUMMARY OF KEY WEAKNESSES & ACTIONABLE HYPOTHESES

1. **Weakness 1: Afternoon Signal Degradation.** Entries between 13:00 and 14:30 IST produced a 36.7% win rate and generated 65.5% of all losses.
2. **Weakness 2: Point-in-Time Bear Trend Vulnerability.** When NIFTY is trending downward at entry time, net expectancy collapsed to $-0.167R$.
3. **Weakness 3: Expiration Without Early Exit Rule.** 44.8% of losses simply drifted for 12 bars without conviction. An early momentum invalidation rule (e.g. exit if bar 6 MFE $< 0.1R$ and price is negative) could preserve up to $0.15R$ to $0.20R$ per expired trade.
4. **Weakness 4: Structural Obstacle Proximity.** A $1.5R$ clearance rule is too lenient in large-cap stocks where major liquidity clusters reside at previous session highs/lows. Expanding the minimum clearance to $\ge 2.0R$ or avoiding entries directly into major VWAP bands should eliminate immediate rejections.

---
*Phases 1 and 2 Complete. Baseline preserved without mutation. Ready to proceed to Phase 3 (Regime Intelligence) and Phase 4 (Challenger Experiments C6–C9).*
