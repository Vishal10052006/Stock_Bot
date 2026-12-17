# STOCK_BOT — Stock Scanner Explainability & Decision UX Architecture

**Module:** Desktop UI / Operator Surface (D01–D10)  
**Author:** Senior Fintech Product Engineer & Frontend Architect  
**Version:** 2.0 (Explainability & Decision UX Upgrade)  
**Authority:** `OBSERVATION_ONLY` (Execution Locked: `STOCK_BOT_LIVE_BROKER_ENABLED=false`)  

---

## 1. Executive Summary & Design Goals

The Stock Scanner serves as the operator's primary real-time decision window into model inferences, strategy evaluations, and risk gate verdicts across all scanned equities.

Previously, the interface presented raw, uncontextualized technical tokens (`NO_EDGE`, `OBSERVATION_ONLY`, raw decimal probability tuples, `WAIT`, `PAPER ORDER NONE`) without translating their operational meaning for human operators.

This upgrade transforms the scanner into an **intuitive, explainable trading decision dashboard** that:
1. Surfaces an **Executive Scanner Summary** with 6 key operational metrics.
2. Employs **Stock Decision Cards** contextualizing model predictions, visual probability distributions, confidence ratings, strategy statuses, risk approvals, and virtual order executions.
3. Translates technical states into **precise human-readable explanations** without fabricating or assuming unverified upstream data.
4. Visualizes an **Approved Trading Plan** (Entry, Stop-Loss, Target, Risk/Reward, and Position Sizing) only when validated by the risk engine, defaulting explicitly to `Not Available` otherwise.
5. Provides an **Expandable Decision Details Accordion** for complete auditability of model versions, calibration parameters, risk rejection reasons, data timestamps, and technical indicators.
6. Maintains the strict **Red · Yellow · Black** design system with semantic green for approved states, red for blocked conditions, and yellow for cautionary wait states.

---

## 2. Architecture & Data Contracts

```
[Upstream Causal Pipelines]
  ├─ Prediction Pipeline (phase9-logistic-v1) ──┐
  ├─ Strategy Engine (Multi-Regime Rules) ──────┼─► [multi_stock.scanner.StockScannerStore]
  ├─ Risk Engine (Daily Loss & Exposure Limits) ─┤        │ (observes Decision & Candle)
  └─ Paper Engine (Virtual In-Memory Fills) ────┘        ▼
                                                [StockScannerSnapshot]
                                                         │
                                                         ▼
                                            [desktop.read_models.build_stock_scanner]
                                                         │
                                                         ├─► compute_scanner_summary()
                                                         │     ├─ total_scanned
                                                         │     ├─ valid_opportunities
                                                         │     ├─ no_edge_symbols
                                                         │     ├─ risk_blocked_symbols
                                                         │     ├─ stale_data_symbols
                                                         │     └─ virtual_orders_generated
                                                         ▼
                                            [StockScannerPanelState]
                                                         │
                                                         ▼
                                            [desktop.server: /api/snapshot]
                                                         │
                                                         ▼
                                            [desktop/index.html: renderScanner(v)]
```

### 2.1 Backend Read-Model Contract (`desktop/read_models.py`)

```python
@dataclass(frozen=True, slots=True)
class StockScannerPanelState:
    """Read-only desktop state for the operator stock scanner."""

    timestamp: str | None
    status: str
    rows: tuple[Mapping[str, Any], ...]
    authority: str = "OBSERVATION_ONLY"
    summary: Mapping[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))
```

### 2.2 Executive Summary Computation (`compute_scanner_summary`)

The summary metrics are computed authoritatively by inspecting each symbol's latest observation:

| Summary Metric | Classification Logic | Operator Significance |
| :--- | :--- | :--- |
| **Total Scanned** | Count of all unique symbols in the active universe | Total universe coverage |
| **Valid Opportunities** | `(strategy in ("LONG", "SHORT") or display_signal in ("BUY", "SELL")) and risk_status == "APPROVED"` | Approved candidate setups ready for virtual tracking |
| **No-Edge Symbols** | `predicted_class == "NO_EDGE" or strategy == "NO_TRADE"` | Symbols standing aside due to lack of statistical edge |
| **Risk-Blocked** | `(strategy in ("LONG", "SHORT")) and risk_status in ("REJECTED", "BLOCKED", "WAIT")` | Setups halted by risk limits (loss cap, exposure limit) |
| **Stale Data** | `timestamp is None or price is None or age_seconds > 300` | Data delayed or unverified (> 5 minutes old) |
| **Virtual Orders** | `paper_order_status in ("FILLED", "PENDING", ...) or trade_id is present` | In-memory simulated paper orders executed |

---

## 3. Human-Readable Decision Explanations

The dashboard maps technical codes into plain English explanations:

| Technical State | Translated Operator Explanation | Safety / Operational Meaning |
| :--- | :--- | :--- |
| `NO_EDGE` | *"No sufficiently strong predictive advantage identified."* | Model probabilities fall below entry thresholds; random-walk or choppy regime. |
| `WAIT` | *"Trading is blocked or postponed; [exact risk/strategy reason]."* | Directional setup identified but halted by circuit limits, loss thresholds, or waiting for candle close. |
| `PAPER ORDER NONE` | *"No virtual order generated."* | Signal did not trigger virtual paper execution; ledger equity remains untouched. |
| `OBSERVATION_ONLY` | *"System is restricted to observation."* | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; no real broker order can be placed. |
| `LONG_SUCCESS` | *"Bullish predictive advantage identified ([X]% model probability)."* | Class 1 logistic probability exceeds decision threshold. |
| `SHORT_SUCCESS` | *"Bearish predictive advantage identified ([X]% model probability)."* | Class 2 probability indicates downside edge. |
| `APPROVED` | *"✓ APPROVED (Passed Risk Limits)"* | Exposure, drawdown, and circuit breaker limits verified. |
| `REJECTED` | *"✕ BLOCKED (Risk Check Failed: [reason])"* | Hard risk stop triggered; entry prohibited. |

---

## 4. Trading Plan Visualization Specifications

When an approved strategy setup exists (`strategy in ['LONG', 'SHORT']` and `risk_status == 'APPROVED'`), the card renders an execution plan box:
* **Entry Reference:** Latest candle close or planned limit price (`₹X.XX`).
* **Stop-Loss:** Risk cutoff price calculated from ATR / structure (`₹X.XX`, with percentage distance).
* **Target Price:** Profit exit reference based on minimum reward ratio (`₹X.XX`, with percentage reward).
* **Risk / Reward:** Measured as `Reward Distance / Risk Distance` (e.g. `1 : 2.00` or `2.00R`).
* **Position Sizing:** Displayed only when provided by upstream risk allocation (e.g., max share calculation).

**Strict Fallback Rule:** If no approved strategy exists, or if pricing references are absent, the entire plan explicitly displays `Not Available` with the note:
> *"Trading plan is unavailable because no actionable strategy is currently approved for this symbol."*

---

## 5. Data Freshness & Non-Fabrication Policy

To satisfy strict financial compliance and safety invariants:
1. **Live Fresh (`● LIVE FRESH`):** Displayed in emerald green only when timestamp age is $\le 300$ seconds (5 minutes) and price is valid.
2. **Delayed (`⏳ DELAYED`):** Displayed in amber yellow when age is between 300 and 900 seconds (5–15 minutes).
3. **Stale (`⚠️ STALE`):** Displayed in crimson red when age exceeds 900 seconds (> 15 minutes).
4. **Unavailable (`❌ UNAVAILABLE`):** Displayed in crimson red when timestamp or price is missing. Stale or missing data is **never** presented as live.

---

## 6. Visual Design System

The visual design system adheres strictly to the existing high-contrast dark theme:
* **Backgrounds:** `#060709` (Pitch black), `#0d0e14` (Card base), `#13141d` (Elevated card).
* **Borders:** `#1f202c` (Subtle boundary), `#2c2e3e` (Highlight border).
* **Yellow/Gold Accent:** `#ffd60a` (Brand primary, warning highlights, signal strength).
* **Red/Crimson Accent:** `#ff3b4e` (Risk halts, stop-losses, live broker lock badge).
* **Green/Emerald Accent:** `#10b981` / `#22c55e` (Risk approved, bullish targets, live data).
* **Slate/Muted Text:** `#9ca3af` / `#64748b` (Secondary metadata, no-edge states).
