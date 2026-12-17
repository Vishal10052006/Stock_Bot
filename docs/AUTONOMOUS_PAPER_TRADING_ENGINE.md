# STOCK_BOT Autonomous Paper Trading Engine Architecture & Operational Specification

**Status:** IMPLEMENTED AND TESTED  
**Date:** November 2, 2026  
**Module:** `trading/autonomous/engine.py`  
**Safety Classification:** Level 1 Mission-Critical Autonomous Subsystem (Virtual Simulated Execution Only)

---

## 1. Executive Summary

The **Autonomous Paper Trading Engine** extends STOCK_BOT to autonomously identify trade opportunities, evaluate candidate setups against pre-trade safety gates, execute simulated paper orders with realistic institutional friction (5.0 bps statutory fees, 2.0 bps slippage), and actively monitor positions throughout their lifecycle until reconciled exit.

Simultaneously, for every initiated paper trade, the engine emits an independent **Live Trade Recommendation** labeled `HUMAN REVIEW REQUIRED — NOT EXECUTED` for operator discretionary execution outside STOCK_BOT.

Zero live broker orders are placed (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).

---

## 2. Core Architecture & Component Linkage

```
                       [ Incoming Live Market Data ]
                                     │
                                     ▼
                ┌──────────────────────────────────────────┐
                │       Opportunity Detection Gate         │
                │  • Freshness Verification (LIVE_VERIFIED)│
                │  • Active Exchange Session Check         │
                │  • M3 News Risk Gate Evaluation          │
                │  • Kill Switch & Circuit Breakers        │
                └────────────────────┬─────────────────────┘
                                     │
                             (All Gates Pass)
                                     │
                                     ▼
                ┌──────────────────────────────────────────┐
                │          Risk & Sizing Engine            │
                │  • Risk Budget: 1% Equity Risk           │
                │  • Stop Distance: |Entry - Stop|         │
                │  • Portfolio Ceiling: Gross Exposure Cap │
                │  • Max Positions Limit: Configurable (3) │
                └────────────────────┬─────────────────────┘
                                     │
                    ┌────────────────┴────────────────┐
                    │                                 │
                    ▼                                 ▼
   ┌────────────────────────────────┐ ┌────────────────────────────────┐
   │ Autonomous Paper Trade Order   │ │ Independent Live Recommendation│
   │ • Simulated Slippage (2 bps)   │ │ • Calculated from Live Quote   │
   │ • Statutory Fees (5 bps)       │ │ • Suggested Entry & Band       │
   │ • Paper Position Opened        │ │ • HUMAN REVIEW REQUIRED Banner │
   │ • Lifecycle State Monitored    │ │ • Zero Broker Orders Placed    │
   └────────────────┬───────────────┘ └────────────────┬───────────────┘
                    │                                 │
                    └────────────────┬────────────────┘
                                     ▼
                ┌──────────────────────────────────────────┐
                │    Autonomous Notification Dispatcher    │
                │  • PAPER TRADE INITIATED Alert           │
                │  • LIVE TRADE SUGGESTION Alert           │
                │  • Persistent SQLite Store Delivery      │
                │  • Deduplication via SHA-256 Fingerprint │
                └──────────────────────────────────────────┘
```

---

## 3. Autonomous Opportunity Detection & Gate Invariants

A strategy signal alone never initiates a paper trade. An opportunity requires full multi-engine verification:

1. **Market Session State:** Must be an active trading session (`LIVE_MARKET_OPEN`, `OPEN`). `POST_MARKET_CLOSED`, `WEEKEND`, or `HOLIDAY` states fail closed.
2. **Data Freshness & Provenance:** Rejects observations with freshness states `UNAVAILABLE`, `STALE`, `DELAYED`, `DISCONNECTED`, or `UNKNOWN`.
3. **M3 News Risk Gate:** Rejects if gate status contains `BLOCK` (e.g., negative earnings shock, regulatory enforcement, commodity shock).
4. **Kill Switch:** Fails closed if the `AuthoritativeKillSwitch` is `ACTIVE`.
5. **Setup Confirmation:** Setup status must be `VALID_SETUP` or `CONFIRMED`. `WAIT`, `NO_TRADE`, `RISK_REJECTED`, or `OBSERVING` immediately abort initiation.
6. **Geometry Integrity:**
   - **LONG:** `stop_loss < entry_price < target_1 <= target_2`
   - **SHORT:** `target_2 <= target_1 < entry_price < stop_loss`
   - **Risk/Reward:** Must be $\ge 1.00$.
7. **Duplicate Protection:** Fails closed if a position is already open for the target symbol or an active unclosed opportunity exists.

---

## 4. Portfolio Risk Limits & Sizing Policy

- **Available Equity:** Sourced from `PaperReviewBridge` / `PaperExitEngine` account ledger.
- **Risk Budget:** $1.0\%$ of portfolio equity per trade ($\text{Budget} = \text{Equity} \times 0.01$).
- **Raw Quantity:** $\text{Quantity} = \lfloor \frac{\text{Budget}}{\text{Stop Distance}} \rfloor$.
- **Gross Exposure Cap:** Sizing is capped so that $\text{Projected Gross Exposure} \le \text{Max Gross Exposure}$ (default ₹100,000).
- **Max Open Positions:** Default 3 positions concurrently.
- **Max Daily Loss Limit:** Default ₹5,000 daily loss. Reaching the threshold stops initiation of any new paper positions.

---

## 5. Execution Realism & Statutory Reconciliation

Autonomous paper fills are simulated through `PaperReviewBridge` with deterministic institutional cost modeling:
- **Slippage Modeling:** 2.0 bps adverse price delta applied at order entry and exit:
  $$\text{Fill Price}_{\text{LONG}} = \text{Entry Price} \times (1 + 0.0002)$$
  $$\text{Fill Price}_{\text{SHORT}} = \text{Entry Price} \times (1 - 0.0002)$$
- **Statutory Fee Schedule:** 5.0 bps covering Brokerage (₹20 cap), STT (0.025% sell side), NSE Transaction charges, GST (18%), Stamp Duty (0.003%), and SEBI Turnover fees.
- **Cash Conservation:** All cash allocations, margins, and realized P&L maintain ₹0.0001 precision without silent accounting leaks.

---

## 6. Restart Recovery & Rehydration

State is maintained in `.stock_bot_runtime/autonomous/autonomous_state.json`:
- Sourced opportunities, live recommendations, acknowledged human decisions, and execution histories are serialized atomically.
- Upon process restart, `AutonomousTradingEngine._rehydrate()` restores active state and links with `PaperReviewBridge` position logs, guaranteeing:
  - Zero duplicate orders after crash or restart.
  - Full auditability across restarts.

---

## 7. Non-Negotiable Safety Invariants

1. `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Hardcoded assertion at initialization; raises `RuntimeError` if true).
2. `authority="OBSERVATION_ONLY"`.
3. `RiskConfig(allow_resize=False)`.
4. `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT=SEALED_PRISTINE`.
5. Zero real-money broker order dispatches.
