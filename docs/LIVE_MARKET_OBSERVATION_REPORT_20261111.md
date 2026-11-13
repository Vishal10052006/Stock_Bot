# STOCK_BOT Live Market Observation & Prediction Validation Report
**Session ID:** `OBS-20261111-152311`  
**Start:** `2026-11-11T15:23:11.811936+00:00` | **End:** `2026-11-11T15:23:12.474608+00:00` (0.0 minutes)  
**Safety Invariant:** `live_broker_locked=True` | `broker_orders_dispatched=0` (OBSERVATION ONLY)

---

## 1. Executive Summary
- **Symbols Observed (12):** RELIANCE, TCS, HDFCBANK, INFY, ICICIBANK, ITC, SBIN, BHARTIARTL, LT, EICHERMOT, AXISBANK, KOTAKBANK
- **Total Opportunities Evaluated:** 12
  - **BUY / LONG:** 7
  - **SHORT:** 0
  - **NO_TRADE Decisions:** 5
  - **Data Integrity / Freshness Rejections:** 0
- **Forward Trajectory Execution:**
  - **Entry Reached:** 7 / 7 actionable recommendations
  - **Target 1 Hits:** 0
  - **Target 2 Hits:** 0
  - **Target 3 Hits:** 0
  - **Stop Loss Hits:** 7
  - **Same-Candle Dual-Touch Ambiguities:** 0
  - **Expired / Cutoff:** 5

---

## 2. Directional Performance & Expectancy
| Category | Filled Trades | Wins | Losses | Win Rate |
|---|---|---|---|---|
| **LONG / BUY** | 7 | 0 | 7 | 0.0% |
| **SHORT** | 0 | 0 | 0 | 0.0% |
| **OVERALL** | **7** | **0** | **7** | **0.0%** |

### Financial & Risk Characteristics (Simulated Net after 14 bps Costs + 2 bps Slippage)
- **Net Simulated Expectancy per Trade:** -0.68%
- **Profit Factor:** 0.00
- **Maximum Drawdown:** 4.66%
- **Average Planned Reward-to-Risk:** 1.50

---

## 3. Market Regime Performance
| Market Regime | Trades | Wins | Losses | Win Rate | Avg Net PnL |
|---|---|---|---|---|---|
| `TRENDING_BULLISH` | 7 | 0 | 7 | 0.0% | -0.68% |

---

## 4. Probability Calibration Assessment
| Predicted Probability Range | Sample Size | Observed Win Rate |
|---|---|---|
| `0.50-0.60` | 0 | 0.0% |
| `0.60-0.70` | 7 | 0.0% |
| `0.70-0.80` | 0 | 0.0% |
| `0.80-1.00` | 0 | 0.0% |

---

## 5. Technical Integrity & Dual-Touch Disambiguation
- **Same-Candle Dual-Touch Accounting:** 0 events detected where candle High exceeded target and candle Low breached Stop-Loss in the same bar. Without sub-minute tick precision, intra-candle priority cannot be fabricated; these events were conservatively evaluated with capital protection priority.
- **Fail-Closed Freshness:** Stale market data (>300 seconds) and news risk spikes cleanly returned NO_TRADE without raising unhandled exceptions.
- **Zero Automated Order Execution:** Invariant confirmed. No broker order API was initialized or called.

---
*Report generated automatically by RecommendationForwardObserver.*
