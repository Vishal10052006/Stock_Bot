# STOCK_BOT — Multi-Stock Trade Decision Center
## Production-Grade Dashboard Enhancement Report

**Date:** 2026-11-12  
**Module:** Market Dashboard / Operator Workspace (`D01–D10`)  
**Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Status:** Certified & Verified  

---

## 1. Executive Summary

Previously, the **Market Dashboard** (`#market`) displayed the Trade Decision & Setup Builder for only one selected stock at a time. Monitoring multiple equities (e.g. comparing `HDFCBANK`, `RELIANCE`, and `TCS`) required the operator to manually toggle between symbol switcher pills, losing simultaneous visibility of live trading opportunities.

This production enhancement upgrades the Market Dashboard with the **MULTI-STOCK TRADE DECISION CENTER**, allowing operators to monitor all watched and pinned stocks simultaneously on a single screen without symbol flipping.

---

## 2. Key Capabilities Delivered

### A. Multi-Stock Grid & Independent Decision Isolation
* **Simultaneous Monitoring:** Multiple independent stock cards render in a responsive, unified command center grid.
* **Strict Decision Isolation:** Every stock card independently evaluates and displays its own:
  1. Symbol & Company Name
  2. Latest Verified Live Price & Movement
  3. Directional Action (`LONG`, `SHORT`, `STAND_ASIDE`)
  4. Entry Zone (e.g. `₹808.29 – ₹811.29` or conditional reference)
  5. Stop Loss (authoritative risk boundary)
  6. Target 1 (1.0R) and Target 2 (2.0R)
  7. Risk/Reward Ratio (e.g. `1:2.00`)
  8. Setup Status (`CONFIRMED`, `WAITING FOR CONFIRMATION`, `REVIEW_REQUIRED`, `NO_TRADE`)
  9. Validity Window (`Intraday Cash Session (valid until 15:15 IST)`)
  10. Strategy Rationale, Required Confirmation, and Invalidation Boundaries
  11. Data Freshness & Provider Feed Status
* **Zero Cross-Contamination:** One stock's consolidation or risk-gate state never overwrites or affects another stock's decision.

### B. Add Stock Interface (`+ ADD STOCK`)
* Prominent yellow `+ ADD STOCK` button opens an in-page modal dialog.
* Search by NSE symbol (e.g. `SBIN`, `ICICIBANK`) or company name.
* One-click "Quick Add" chips for popular index equities.
* Duplicate prevention: Already-monitored symbols display as `✓ Monitored` and cannot be re-added.
* Operates without navigating away from the Market Dashboard.

### C. Temporary vs. Pinned Watchlist Lifecycle
* **Temporary Stocks:** Stocks added during the trading day remain in session memory. Removing them or clearing the session does not affect pinned stocks.
* **Pinned Stocks (`★ Pinned (Day)`):**
  * Clicking the pin control persists the stock directly to the backend database (`.stock_bot_runtime/market/pinned_monitors.json`).
  * Survives page reloads, browser restarts, and server restarts.
  * **Daily Session Expiration:** Automatically expires when the NSE trading calendar date advances in `Asia/Kolkata` time zone, without deleting historical trade or decision logs.
  * Explicit unpin and remove buttons.

### D. Decision Status Filtering
* Dedicated quick-filter chips on the Decision Center toolbar:
  * `[ ALL (N) ]`
  * `[ ★ PINNED (N) ]`
  * `[ 🟢 LONG (N) ]`
  * `[ 🔴 SHORT (N) ]`
  * `[ 🟡 WAIT (N) ]`
  * `[ ⚪ NO TRADE (N) ]`
* Live count badges update dynamically with incoming market snapshots.

### E. Details Toggle & Primary Overview Focus
* `▼ Details` / `▲ Hide Details`: Expands or collapses the Strategy Rationale and confirmation criteria for individual cards.
* `▼ Expand All` / `▲ Collapse All`: Bulk toggle across all visible cards.
* `Focus ↗`: Switches the top 8 overview summary cards and charts to the chosen stock with zero disruption to the multi-card grid.

---

## 3. Architecture & Contracts

### Backend Storage & Service (`market/monitoring_watchlist.py`)
* Thread-safe service utilizing `RLock` and atomic file replacements (`.tmp` $\rightarrow$ `.json`).
* Exposes `get_pinned_records(session_date)`, `pin_symbol(symbol)`, `unpin_symbol(symbol)`, and `get_searchable_symbols()`.
* Archives expired daily records to `.stock_bot_runtime/market/pinned_monitors_history.jsonl`.

### Server REST APIs (`desktop/server.py`)
* `GET /api/market/pinned`: Returns active pinned stocks for today's session.
* `POST /api/market/pinned`: Body `{"symbol": "SYM", "action": "pin"|"unpin"}` to toggle pins.
* `DELETE /api/market/pinned?symbol=SYM`: Explicit HTTP DELETE route to unpin.
* `GET /api/market/symbols`: Returns searchable universe catalog.

### Read Model Extension (`desktop/read_models.py`)
* `MarketDashboardState` extended with:
  * `multi_trade_setups: Mapping[str, Mapping[str, Any]]`: Maps every monitored/universe symbol to its complete, authoritative trade setup.
  * `pinned_symbols: tuple[str, ...]`: List of actively pinned symbols for the session.

### Frontend Component (`desktop/index.html`)
* `MultiStockDecisionManager`: Centralized client-side state manager handling real-time card rendering, incremental DOM updates, search filtering, and pin persistence.

---

## 4. Verification & Test Evidence

All verification tests executed and passed cleanly:

```
============================== test session starts ==============================
tests/desktop/test_multi_stock_trade_decision_center.py .....            [100%]
============================== 5 passed in 3.02s ===============================

tests/desktop/test_stock_details_workspace.py .......................... [100%]
============================== 42 passed in 8.08s ==============================

tests/desktop/test_trade_decision_and_news_risk_remediation.py ......    [100%]
============================== 6 passed in 2.03s ===============================

tests/desktop/test_unified_desktop_shell.py ........................     [100%]
============================== 24 passed in 9.56s ==============================
```

### Verified Test Cases:
1. `test_pin_and_unpin_lifecycle`: Verified addition, duplicate rejection, and unpinning.
2. `test_daily_session_expiration`: Verified prior date records automatically expire while archiving safely into history.
3. `test_searchable_symbols`: Verified lookup catalog containing NSE equities.
4. `test_multi_trade_setups_isolation`: Verified `HDFCBANK` (BUY / LONG / Confirmed) vs `RELIANCE` (WAIT / Stand Aside) vs `ITC` (WAIT / No Trade) maintain independent setups and targets.
5. `test_pinned_endpoints_and_catalog`: Verified full HTTP lifecycle for `GET`, `POST`, and `DELETE /api/market/pinned`.
6. Node.js HTML/JS syntax parser: Verified zero syntax or runtime parse errors.

---

## 5. Safety Invariants

* **`STOCK_BOT_LIVE_BROKER_ENABLED=false`**: Physically locked; live broker execution is strictly prohibited.
* **Zero Fabricated Levels**: Missing entries or unconfirmed setups display as `CONDITIONAL REFERENCE — NOT APPROVED` and `Not Set (No Trade)`.
* **Authoritative Signals**: Setups strictly derive from completed upstream pipelines (`v1_signals` and snapshot models).
