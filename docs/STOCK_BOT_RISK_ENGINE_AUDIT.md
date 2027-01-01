# STOCK_BOT — RISK ENGINE AUDIT & CAPITAL PRESERVATION RULES
**Document Identifier:** `AUDIT-RISK-ENGINE-2026-V1`  
**Governing Subsystems:** `trading/risk/engine.py`, `trading/recommendation/service.py`, `trading/accounting/trade_accounting.py`  
**Core Directive:** Capital Preservation Precedes Profit Generation

---

## 1. Risk Governance Architecture

The Risk Engine serves as an **authoritative veto gate** in the recommendation lifecycle. Even if a predictive model assigns a high probability to a directional move, the trade is rejected and converted to `NO_TRADE` unless every risk constraint is deterministically satisfied.

```
       +-------------------------------------------------------------+
       |             PREDICTION BOT & CANDIDATE MODELS               |
       |             Directional Signal + Raw Probability            |
       +------------------------------+------------------------------+
                                      |
                                      v
       +-------------------------------------------------------------+
       |                  STAGE 1: FRESHNESS & NEWS GATE             |
       |  - Is market feed verified & fresh (< 15s)?                 |
       |  - Is M3 News Risk Gate clear (no breaking news event)?     |
       +------------------------------+------------------------------+
                                      | Passed
                                      v
       +-------------------------------------------------------------+
       |             STAGE 2: STRUCTURAL GEOMETRY GATE               |
       |  - Is Stop-Loss structure-aware (>= 1.5x ATR)?              |
       |  - Is Risk/Reward ratio >= 1.5:1 to Target 1?               |
       |  - Is Obstacle Clearance >= 1.5R to structural resistance?  |
       +------------------------------+------------------------------+
                                      | Passed
                                      v
       +-------------------------------------------------------------+
       |              STAGE 3: ECONOMIC EDGE HURDLE                  |
       |  - Does expected gross gain exceed 2x total friction?       |
       |  - Full statutory fees (STT, NSE, SEBI, Stamp, GST) deducted|
       |  - Adverse slippage (2 bps entry + 2 bps exit) applied      |
       +------------------------------+------------------------------+
                                      | Passed
                                      v
       +-------------------------------------------------------------+
       |               STAGE 4: POSITION SIZING GATE                 |
       |  - Recommended risk <= 1.0% of reference capital (<= ₹1,000)|
       |  - Quantity = floor(Risk_Cap / abs(Entry - Stop_Loss))      |
       |  - Daily loss limit (< 3% of capital) check                 |
       +------------------------------+------------------------------+
                                      | Passed
                                      v
       +-------------------------------------------------------------+
       |            APPROVED ADVISORY RECOMMENDATION                 |
       |  (Human Review Required — Zero Automated Orders Dispatched) |
       +-------------------------------------------------------------+
```

---

## 2. Quantitative Risk Parameters & Enforcement

| Parameter | Mandatory Value | Enforcement Location | Consequence of Breach |
|---|---|---|---|
| **Live Broker Execution** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | System Environment & Process Lock | Physical execution disabled (0 orders) |
| **Max Risk per Trade** | $\le 1.0\%$ of capital | `LiveRecommendationService` | Sized down or rejected |
| **Minimum Risk/Reward** | $\ge 1.5:1$ | `trading/recommendation/service.py:380` | Fails closed to `NO_TRADE` |
| **Stop-Loss Minimum Buffer** | $\ge 1.5 \times \text{ATR}$ | `trading/recommendation/service.py:365` | Widened to structure or rejected |
| **Obstacle Clearance** | $\ge 1.5R$ | `trading/decision/canonical_pipeline.py:90` | Rejection: `ENTRY_BLOCKED_BY_OBSTACLE` |
| **News Risk Gate** | `CLEAR` / `NORMAL` | `trading/risk/news_risk_gate.py` | Immediate `NO_TRADE` (`NEWS_RISK_BLOCK`) |
| **Feed Freshness SLA** | $< 15.0\text{ seconds}$ | `LiveRecommendationService:85` | Immediate `NO_TRADE` (`STALE_FEED`) |
| **Max Daily Loss Limit** | $\le 3.0\%$ of capital | `trading/risk/engine.py` | Observation halts; circuit breaker opened |
| **Max Consecutive Losses**| $\le 3$ consecutive losses | `trading/risk/engine.py` | Sizing reduced by $50\%$ |

---

## 3. Statutory Indian Equity Friction Decomposition

Verified in `trading/accounting/trade_accounting.py`:

```
Gross Market Return (P_exit - P_entry) * Quantity
  - Statutory Brokerage:      2.5 bps (or ₹20/order max)
  - Securities Transaction Tax: 2.5 bps (0.025% on sell turnover)
  - Exchange Turnover Fee:     0.60 bps (NSE transaction charge)
  - SEBI Regulatory Fee:       0.10 bps
  - Stamp Duty:                0.25 bps (0.003% on buy turnover)
  - GST (18% on Fees):         0.55 bps
  - Adverse Entry Slippage:    2.00 bps
  - Adverse Exit Slippage:     2.00 bps
─────────────────────────────────────────────────────────────
= Net Realized P&L
```

### Invariant:
Transaction cost assumptions **never modify** pre-cost gross price series. Slippage impact is strictly separated from statutory fees to ensure zero double-counting.

---

## 4. Fail-Closed Validation Evidence

The Risk Engine was audited against adversarial inputs:
1. **Zero / Negative Price Quote:** LTP = 0.0 returns `NO_TRADE` with reason `"Invalid or non-positive live trade price (LTP)"`.
2. **Disconnected Feed:** Freshness = `UNAVAILABLE` returns `NO_TRADE` with reason `"Stale or disconnected market feed"`.
3. **Narrow Risk/Reward:** $R:R = 1.2:1$ returns `NO_TRADE` with reason `"Risk/Reward ratio (1.20) below minimum hurdle (1.50)"`.
4. **Breaking News Alert:** News status = `HIGH_IMPACT_BLOCK` returns `NO_TRADE` with reason `"M3 News Risk Gate active"`.
