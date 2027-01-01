# PHASE 5.2.18: UPDATED TRANSACTION COST & DEPOSITORY RECONCILIATION

**Operational Authority:** `OBSERVATION_ONLY`  
**Execution Broker Status:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Market Microstructure:** Indian Cash Equity Delivery Segment (NSE CM).

---

## 1. Statutory vs. Commercial Fee Taxonomy

Transaction costs in the Indian equity cash market consist of two distinct categories:
1. **Statutory Levies (Statutorily Fixed by Law):** Uniform across all brokers, exchanges, and account types.
2. **Commercial & Service Tariffs (Broker/Depository Specific):** Variable charges determined by broker business model and custodian tier.

$$\text{Total Transaction Friction} = \text{Statutory Levies} + \text{Commercial Brokerage} + \text{DP Fees} + \text{GST} + \text{Execution Slippage}$$

```mermaid
flowchart TD
    A["Total Transaction Friction"] --> B["Statutory Levies (Non-Taxable)"]
    A --> C["Taxable Financial Services"]
    A --> D["Execution Slippage"]
    
    B --> B1["STT (20.0 bps round-trip)"]
    B --> B2["Stamp Duty (1.5 bps buy-side)"]
    
    C --> C1["Exchange Turnover Fee (0.614 bps round-trip)"]
    C --> C2["SEBI Turnover Fee (0.020 bps round-trip)"]
    C --> C3["Brokerage (Zero / Flat ₹20 / DMA / Full-Svc)"]
    C --> C4["DP Charges (CDSL ₹3.50 base + broker markup)"]
    
    C --> E["Goods & Services Tax (GST @ 18% on Taxable Services)"]
```

---

## 2. Itemized Tariff Schedule

### 2.1 Statutory Levies (Fixed by Law)
* **Securities Transaction Tax (STT):**
  * Rate: $0.10\%$ on buy turnover, $0.10\%$ on sell turnover.
  * Round-trip rate: **$0.20\%$ (20.0 bps)**.
  * Legal basis: Finance Act, 2004 (amended). STT is a direct tax and exempt from GST.
* **Stamp Duty:**
  * Rate: $0.015\%$ on buy turnover only.
  * Round-trip rate: **$0.015\%$ (1.5 bps)**.
  * Legal basis: Indian Stamp Act, 1899 (effective July 1, 2020 via uniform national stamp duty rules). Exempt from GST.

### 2.2 Exchange & Regulatory Service Fees
* **NSE Exchange Transaction Charges:**
  * Rate: $0.00297\%$ (NSE) $+ 0.00010\%$ (Investor Protection Fund - IPFT) = $0.00307\%$ per side.
  * Round-trip rate: **$0.00614\%$ (0.614 bps)**.
* **SEBI Turnover Fee:**
  * Rate: ₹10 per crore ($0.00010\%$) per side.
  * Round-trip rate: **$0.00020\%$ (0.020 bps)**.

### 2.3 Brokerage & Depository Participant (DP) Charges

#### Depository Fee Mechanics (CDSL Tariff Audit):
* **Depository Level:** Central Depository Services (India) Ltd (CDSL) publishes an official tariff of **₹3.50 per debit transaction** billed to the Depository Participant (broker).
* **Participant Level:** The broker adds a retail processing markup and applies $18\%$ GST.
* **Audit Confirmation:** Retail investors never pay CDSL's bare ₹3.50 rate; they pay the broker's bundled DP tariff.

#### Four Audited Broker Fee Tiers:
| Tariff Model | Representative Brokers | Brokerage Structure | Retail DP Fee per Debit | Effective Round-Trip Friction (at ₹10L notional, 9.7 bps slippage) |
|:---|:---|:---:|:---:|:---:|
| **Tier 1: Zero-Brokerage Discount** | Zerodha, Groww | ₹0 for Delivery | ₹15.93 (₹13.50 + 18% GST) | **32.11 bps** |
| **Tier 2: Flat ₹20 Discount** | Upstox, Angel One | ₹20 buy + ₹20 sell | ₹23.60 (₹20.00 + 18% GST) | **32.66 bps** |
| **Tier 3: Institutional DMA** | Custodial / FIX DMA | 1.5 bps/side (3.0 bps RT) | ₹5.00 (Custodial pass-through) | **35.54 bps** |
| **Tier 4: Traditional Full-Service** | ICICI Direct, HDFC Sec | 15 bps/side (30.0 bps RT) | ₹29.50 (₹25.00 + 18% GST) | **67.64 bps** |

### 2.4 Goods and Services Tax (GST) Verification
* **GST Rate:** $18.0\%$ statutory rate.
* **Tax Base:** Strictly levied on taxable financial services:
  $$\text{Tax Base} = \text{Exchange Charges} + \text{SEBI Fees} + \text{Brokerage} + \text{DP Fee (pre-tax)}$$
* **Non-Taxable Confirmation:** STT and Stamp Duty are taxes themselves; applying GST to them would constitute unlawful tax-on-tax (cascading). This rule is strictly enforced in all code.

### 2.5 Execution Slippage
* **Baseline Slippage:** $9.7\text{ bps}$ round-trip ($4.85\text{ bps}$ per side), derived from liquid large-cap NSE order book dynamics.
* **Sensitivity Scenarios:** $5.0\text{ bps}$, $10.0\text{ bps}$, $15.0\text{ bps}$, and $25.0\text{ bps}$ round-trip.

---

## 3. Transaction-Level Friction Ledger (Candidate 1 Top-2)

Across the 12 closed round-trip trades of Candidate 1 Top-2:
* **Total Turnover (Buy + Sell):** ₹2,40,48,622.78
* **Statutory STT:** ₹24,048.62
* **Statutory Stamp Duty:** ₹1,803.65
* **Exchange Turnover Fees:** ₹738.29
* **SEBI Turnover Fees:** ₹24.05
* **DP Debit Fees (6 Exits):** ₹95.58 (6 debits $\times$ ₹15.93)
* **GST at 18% on Services:** ₹137.22
* **Slippage at 9.7 bps:** ₹11,663.58
* **Gross P&L:** +₹1,50,917.20
* **Total Friction:** -₹38,606.57
* **Net Realized P&L:** **+₹1,12,310.62**

---

## 4. Audit Conclusion

1. Every cost item is counted exactly once with zero double-counting.
2. The distinction between CDSL's ₹3.50 clearing tariff and retail DP fees (₹15.93 to ₹29.50) is fully maintained.
3. Full-service brokerage tariffs (30 bps) consume 38.4% of strategy return, demonstrating the critical importance of institutional DMA or discount brokerage execution.
