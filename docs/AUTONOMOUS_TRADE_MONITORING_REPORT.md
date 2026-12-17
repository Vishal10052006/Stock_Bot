# STOCK_BOT Autonomous Trade Monitoring & Post-Trade Intelligence Report

**Status:** IMPLEMENTED AND TESTED  
**Date:** November 2, 2026  
**Module:** `trading/autonomous/monitoring.py`  
**Subsystem:** Continuous Real-Time Surveillance & Exit Execution

---

## 1. Overview

The **Autonomous Trade Monitoring Engine** provides continuous, causal post-trade surveillance of active simulated paper positions. As market ticks and 5-minute candles arrive, each open position is re-evaluated against mark prices, target progress, stop-loss distance, news risk developments, and regime shifts.

Crucially, the engine **never silently modifies** a position's risk limits or stop-loss geometry. Every state transition, alert, and exit trigger is audited and notified deterministically.

---

## 2. Monitoring Assessment Classifications

The engine evaluates positions into four deterministic operational states:

| Status | Trigger Condition | System Action | Operator Notification |
|---|---|---|---|
| **`HOLD`** | Position healthy, progressing within risk boundaries | Maintain surveillance; update MAE/MFE | Periodic log |
| **`EXIT`** | Stop-loss breached, Target hit, or session cutoff (15:15 IST) reached | Execute simulated square-off | `EXIT TRIGGER HIT` + `PAPER TRADE CLOSED` |
| **`RISK_WARNING`** | M3 News shock warning, volatility expansion, or regime disruption | Flag position for heightened surveillance | `RISK WARNING: [REASON]` |
| **`THESIS_INVALIDATED`** | Strategy directional momentum divergence or fundamental breakdown | Recommend early square-off | `THESIS INVALIDATED` alert |

---

## 3. Real-Time Analytics & Distance Metrics

For an active position, the monitor continuously calculates:

1. **Mark-to-Market Unrealized P&L:**
   $$\text{Unrealized P\&L}_{\text{LONG}} = (\text{Mark Price} - \text{Fill Price}) \times \text{Quantity}$$
   $$\text{Unrealized P\&L}_{\text{SHORT}} = (\text{Fill Price} - \text{Mark Price}) \times \text{Quantity}$$

2. **Stop-Loss Distance:**
   $$\text{Distance}_{\text{LONG}} = \text{Mark Price} - \text{Stop Price}$$
   $$\text{Distance}_{\text{SHORT}} = \text{Stop Price} - \text{Mark Price}$$

3. **Target Progress Percentage:**
   $$\text{Progress \%} = \max\left(0, \frac{\text{Current Move}}{\text{Target Distance}} \times 100\right)$$

4. **Adverse Excursion Tracking:**
   - **MAE (Maximum Adverse Excursion):** Deepest drawdown experienced during position holding.
   - **MFE (Maximum Favorable Excursion):** Peak favorable price extension achieved before exit.

---

## 4. Multi-Engine Surveillance & Invalidation Detection

- **M3 News Risk Gate Watchdog:** If an active position encounters a sudden `BLOCK` or `COMMODITY_PRICE_SHOCK_WARN` from the news risk gate, status immediately escalates to `RISK_WARNING` with the reason `"M3 News Risk Gate escalated"`.
- **Regime Shift Detection:** A transition from `TRENDING` to `HIGH_VOLATILITY` triggers `"Regime transitioned from TRENDING to HIGH_VOLATILITY; reduce exposure"`.
- **Session Cutoff Enforcement:** At NSE 15:15 IST cutoff, the engine triggers `SQUARE_OFF_SESSION_CLOSE`, guaranteeing zero overnight equity risk for intraday setups.

---

## 5. Exit Execution and Reconciliation Linkage

When an exit condition (`TARGET`, `STOP_LOSS`, `SESSION_CLOSE`) is detected:
1. The engine triggers simulated exit execution in `PaperExitEngine`.
2. Execution slippage (2.0 bps) and statutory charges (5.0 bps) are deducted.
3. Final realized net P&L is calculated.
4. `PersistentNotificationStore` receives durable notifications for:
   - `EXIT_TRIGGER_HIT`
   - `PAPER_TRADE_CLOSED` (with net P&L, fees, duration, and profit/loss designation).
5. Open position is closed and archived to `trade_journal.jsonl` and `paper_trade_outcomes.json`.
