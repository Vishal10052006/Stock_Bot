# PHASE 5.2.15: TRANSACTION COST & FRICTION RECONCILIATION

## 1. Executive Summary

A critical requirement of quantitative validation is ensuring that simulated strategy returns do not vanish under real-world transaction costs. 

In this audit, we reconcile the exact component breakdown of:
1. **Delivery Round-Trip Friction:** $39.0\text{ bps}$ ($0.00390$) applied to long-only positions held over 5 sessions.
2. **Long/Short Equity Friction:** $86.0\text{ bps}$ ($0.00860$) applied to 5-session market-neutral portfolios involving delivery and Securities Lending and Borrowing Mechanism (SLBM) fees.
3. **Double-Counting Audit:** Verification that friction is accounted for strictly once across ledgers and analytical scripts.

---

## 2. Long-Only Delivery Friction Decomposition (39.0 bps)

Under the regulatory regime governing the National Stock Exchange of India (NSE) for delivery-based equity trades, round-trip friction comprises statutory taxes, exchange fees, clearing charges, and execution slippage:

| Cost Component | Regulatory / Market Basis | Buy Side (bps) | Sell Side (bps) | Round-Trip Total (bps) |
|:---|:---|:---:|:---:|:---:|
| **Securities Transaction Tax (STT)** | Statutory (CBDT / Finance Act) | $10.0\text{ bps}$ ($0.10\%$) | $10.0\text{ bps}$ ($0.10\%$) | **$20.0\text{ bps}$** |
| **Exchange Transaction Fee (NSE)** | NSE Cash Market Schedule | $3.0\text{ bps}$ ($0.0297\%$) | $3.0\text{ bps}$ ($0.0297\%$) | **$6.0\text{ bps}$** |
| **SEBI Turnover Fee** | Regulatory (₹10 per crore) | $0.1\text{ bps}$ | $0.1\text{ bps}$ | **$0.2\text{ bps}$** |
| **Stamp Duty** | Indian Stamp Act (Buy side only) | $1.5\text{ bps}$ ($0.015\%$) | $0.0\text{ bps}$ | **$1.5\text{ bps}$** |
| **Goods & Services Tax (GST)** | $18\%$ on (Brokerage + Exchange fees) | $0.6\text{ bps}$ | $0.6\text{ bps}$ | **$1.2\text{ bps}$** |
| **Slippage & Bid-Ask Half-Spread** | NIFTY 10 Liquid Large-Caps | $4.85\text{ bps}$ | $4.85\text{ bps}$ | **$9.7\text{ bps}$** |
| **Depository Participant (DP) Charges** | Central Depository (₹13.50 + GST) | $0.0\text{ bps}$ | $0.4\text{ bps}$ | **$0.4\text{ bps}$** |
| **Total Round-Trip Delivery Cost** | | **$20.05\text{ bps}$** | **$18.95\text{ bps}$** | **$39.0\text{ bps}$** ($0.00390$) |

### Liquidity & Slippage Justification
The Stock Bot prospective universe consists exclusively of top mega-cap NIFTY constituents (`HDFCBANK`, `RELIANCE`, `ICICIBANK`, `INFY`, `TCS`, `LT`, `SBIN`, `KOTAKBANK`, `AXISBANK`, `ITC`). In normal market hours, the quoted bid-ask spread on these symbols is between $1.0$ and $2.5\text{ bps}$. An execution buffer of $4.85\text{ bps}$ per leg ($9.7\text{ bps}$ round-trip) provides ample margin for market impact and timing slippage.

---

## 3. Long/Short Strategy Friction Decomposition (86.0 bps)

In the Indian equity market, naked short positions in the cash market cannot be carried overnight. Carrying a short position over a 5-day horizon requires either:
1. Shorting single-stock futures contracts in the F&O segment, or
2. Borrowing shares via the formal exchange-cleared **Securities Lending and Borrowing Mechanism (SLBM)**.

To model the physical cash market faithfully, Phase 5.2.15 establishes the delivery SLBM cost schedule:

| Friction Component | Rate / Basis | Cost Impact (bps) |
|:---|:---|:---:|
| **Long Leg Delivery Friction** | Full buy & sell round-trip | **$39.0\text{ bps}$** |
| **Short Leg Delivery Friction** | Full sell & buy round-trip (STT, exchange, slippage) | **$39.0\text{ bps}$** |
| **SLBM Securities Borrowing Fee** | $6.0\%$ p.a. over 5 calendar days ($\frac{5}{365} \times 6.0\% \approx 0.082\%$) | **$8.0\text{ bps}$** |
| **Total Long/Short Round-Trip Cost** | Complete market-neutral execution | **$86.0\text{ bps}$** ($0.00860$) |

### Economic Impact on Candidate 1 Long/Short
* **Gross Return:** $+1.82\%$ ($+0.0182$)
* **Less Delivery & SLBM Cost:** $-0.86\%$ ($-0.00860$)
* **Net Realized Return:** $+0.96\%$ ($+0.0096$)
* Over 6 cohorts, transaction friction consumed **$47.3\%$ of the gross long/short spread**, demonstrating why accurate friction modeling is paramount.

---

## 4. Double-Counting Audit & Ledger Verification

An audit was performed across all data ingestion and analytical scripts to ensure friction is not subtracted multiple times:

1. **Outcome Ledger (`data/outcome_ledger.jsonl`):**
   * Stores `gross_return = (exit_price / entry_price) - 1.0`.
   * Stores `net_return = gross_return - 0.00390`.
   * Confirmed: Exactly $39.0\text{ bps}$ subtracted per position.
2. **Strategy Builder Script (`scripts/build_phase5_2_15_economic_artifacts.py`):**
   * When aggregating long portfolios, the script computes net portfolio return directly from trade net returns, or subtracts $0.00390$ from portfolio gross return.
   * For the Long/Short portfolio, the script starts from **raw gross prices**:
     $$R_{\text{gross}}^{\text{LS}} = \frac{1}{2}(R_{\text{gross}}^{(1)} + R_{\text{gross}}^{(2)}) - \frac{1}{2}(R_{\text{gross}}^{(9)} + R_{\text{gross}}^{(10)})$$
     and explicitly applies the $86.0\text{ bps}$ friction once:
     $$R_{\text{net}}^{\text{LS}} = R_{\text{gross}}^{\text{LS}} - 0.00860$$
   * Zero double-counting was detected.
3. **Trade-Level Ledger (`docs/PHASE5_2_15_TRADE_LEVEL_LEDGER.csv`):**
   * All 98 trade records record `cost_bps = 39.0` for long trades and `cost_bps = 43.0` per leg for long-short trades.

---

## 5. Audit Conclusion

The cost parameters $39.0\text{ bps}$ (delivery long) and $86.0\text{ bps}$ (delivery long-short) are realistic, conservative, and fully compliant with Indian exchange regulations. No double-counting or hidden friction leakage exists in the Phase 5.2.15 pipeline.
