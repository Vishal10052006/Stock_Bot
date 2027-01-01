# STOCK_BOT Live Trade Recommendation Engine Architecture & Operational Specification

**Status:** IMPLEMENTED AND TESTED  
**Date:** November 2, 2026  
**Module:** `trading/autonomous/recommendation.py`  
**Safety Classification:** Level 1 Mission-Critical Autonomous Subsystem (Operator Advisory Only)

---

## 1. Objective and Operational Boundary

The **Live Trade Recommendation Engine** generates structured live-market trade suggestions for human operator discretionary review and execution outside STOCK_BOT.

### Operational Boundaries:
1. **Human Advisory Only:** Clearly and permanently labeled:
   $$\text{HUMAN REVIEW REQUIRED — NOT EXECUTED}$$
2. **Zero Automated Broker Dispatches:** `STOCK_BOT` does not connect to live order gateways or submit real-money orders. All real-money decisions remain exclusively in human operator discretion outside the bot.
3. **Price Independence:** Recommendations do not copy simulated paper fill prices or virtual artifacts. Suggested entries are computed from current validated exchange quotes with realistic liquidity bands.
4. **Data Freshness Guard:** Stale, delayed, disconnected or unverified feed states immediately abort actionable recommendation generation.

---

## 2. Recommendation Data Contract

Every generated live trade recommendation adheres to the `LiveTradeRecommendation` dataclass:

| Field | Type | Description |
|---|---|---|
| `recommendation_id` | `str` | Unique deterministic identifier (`REC-{symbol}-{timestamp}-{hash}`) |
| `opportunity_id` | `str` | Link to originating autonomous candidate setup |
| `symbol` | `str` | NSE traded symbol (`ITC`, `RELIANCE`, etc.) |
| `exchange` | `str` | `"NSE"` |
| `direction` | `str` | `"LONG"` or `"SHORT"` |
| `suggested_entry` | `float` | Authoritative reference price from current live quote |
| `entry_range_low` | `float` | Lower tolerance boundary (10 bps band) |
| `entry_range_high` | `float` | Upper tolerance boundary (10 bps band) |
| `stop_loss` | `float` | Validated strategy stop level |
| `target_1` | `float` | 1.0R primary target |
| `target_2` | `float` | 2.0R secondary target |
| `risk_reward` | `float` | Target reward divided by stop distance |
| `suggested_quantity`| `float` | Sized to 1% risk budget of reference capital |
| `reference_capital` | `float` | Operator configured baseline capital (default ₹100,000) |
| `estimated_capital` | `float` | Required capital ($\text{Qty} \times \text{Entry}$) |
| `estimated_max_loss`| `float` | Maximum financial risk at stop-loss hit |
| `estimated_charges` | `float` | Statutory brokerage, STT, GST, and turnover fees |
| `signal_confidence` | `float` | Multi-engine consensus confidence score |
| `news_risk_status`  | `str` | M3 News Risk Gate classification |
| `market_regime`     | `str` | Market regime (`TRENDING`, `RANGE_BOUND`, etc.) |
| `data_freshness`    | `str` | Verified provenance (`LIVE_VERIFIED`) |
| `valid_until`       | `str` | Expiration cutoff timestamp (15:15 IST) |
| `label`             | `str` | Mandatory: `HUMAN REVIEW REQUIRED — NOT EXECUTED` |
| `human_action`      | `str` | `PENDING_REVIEW`, `ACKNOWLEDGED`, `DISMISSED` |

---

## 3. Independent Pricing & Sizing Calculation

### 3.1 Entry Price & Range
Unlike paper trades that record a simulated fill incorporating modeled execution slippage, the live recommendation references genuine market quotes:
$$\text{Suggested Entry} = \text{LTP}_{\text{live}}$$
$$\text{Entry Range} = \left[ \text{Suggested Entry} \times 0.9995, \; \text{Suggested Entry} \times 1.0005 \right]$$

### 3.2 Sizing Policy
$$\text{Risk Budget} = \text{Reference Capital} \times \text{Risk Per Trade} \quad (\text{e.g., } ₹100,000 \times 0.01 = ₹1,000)$$
$$\text{Suggested Quantity} = \min\left( \left\lfloor \frac{\text{Risk Budget}}{|\text{Suggested Entry} - \text{Stop Loss}|} \right\rfloor, \; \left\lfloor \frac{\text{Max Gross Exposure}}{\text{Suggested Entry}} \right\rfloor \right)$$

---

## 4. Invalidation Conditions

A live recommendation is automatically marked invalidated if:
1. Current market price violates the stop-loss level before entry execution.
2. Market price drifts beyond the suggested entry range $[ \text{Low}, \text{High} ]$.
3. M3 News Risk Gate status escalates to `BLOCKED`.
4. Intraday session cutoff (15:15 IST) is reached.
5. Signal directional thesis is invalidated by market regime transition.

---

## 5. Human Operator Lifecycle & REST API

Operators review live recommendations on the desktop workspace:
1. **Review:** Operator inspects geometry, risk, and supporting evidence.
2. **Acknowledge:** Operator clicks `Acknowledge Suggestion ✓`, calling:
   ```http
   POST /api/recommendations/acknowledge
   Content-Type: application/json

   {
     "recommendation_id": "REC-ITC-20261102100000-abcd",
     "acknowledged_by": "human_operator"
   }
   ```
3. **Execution Decision:** Operator manually executes or stands aside on their external broker platform. STOCK_BOT dispatches zero orders.
