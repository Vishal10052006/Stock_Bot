# STOCK_BOT — UNIFIED TRANSACTION-COST ACCOUNTING SPECIFICATION
## STATUTORY RULES, DENOMINATOR STANDARDS, EXECUTION FRICTION & EMPIRICAL CLASSIFICATION

**Authority:** Independent Head of Quantitative Validation & Financial Data Auditor  
**Effective Date:** Friday, November 20, 2026 (System Local Time: `2026-11-20T19:15:00+05:30`)  
**Scope:** Authoritative Accounting Specification for Prospective Evaluation Blocks (Blocks 1–40)  
**Standard Status:** **CANONICAL REFERENCE STANDARD**

---

### 1. Overview & Principle of Governance

To permanently prevent confusion between intraday trading and multi-day delivery swing trading, this specification establishes an explicit separation between:
1. **Statutory Non-Execution Taxes & Levies:** Mandatory fees fixed by Indian statutory authorities (Finance Act, SEBI circulars, Stamp Act, GST Council).
2. **Market Microstructure Execution Friction:** Dynamic bid-ask spread crossing costs and queue slippage.
3. **Calculation Denominators:** Explicit distinction between entry capital $C$ ($₹100,000$) and notional turnover $2C$.

---

### 2. Statutory Fee Matrix: Delivery Swing vs Intraday Trading

| Fee Component | Legal & Regulatory Basis | Applicable Transaction Leg | Turnaround Turnover Basis | Intraday Rate (bps on Capital $C=₹100k$) | Delivery Swing Rate (bps on Capital $C=₹100k$) | Primary Evidence Source |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **Brokerage** | Broker Contract (Discount Cap) | Entry + Exit | Two orders $\times$ ₹20 | **4.000 bps** (₹40/₹1L) | **0.000 bps** (Zero Delivery) | Upstox Pricing Tariff |
| **STT (Securities Tax)** | Finance Act 2004 / 2024 | Sell Leg (Intra) / Both (Delivery) | Sell Notional / Round-Trip Turnover | **2.500 bps** (0.025% on Sell) | **20.000 bps** (0.10% on Both) | Ministry of Finance |
| **Exchange Txn Charge** | NSE Cash Market Tariff | Round-Trip | Round-Trip Turnover ($2C$) | **0.594 bps** (0.00297% $\times 2$) | **0.710 bps** (0.00355% $\times 2$) | NSE Circular Ref |
| **SEBI Turnover Fee** | SEBI Circular (₹10/crore) | Round-Trip | Round-Trip Turnover ($2C$) | **0.020 bps** (0.0001% $\times 2$) | **0.020 bps** (0.0001% $\times 2$) | SEBI Master Circular |
| **Stamp Duty** | Indian Stamp Act 2020 | Buy Leg Only | Buy Turnover ($C$) | **0.300 bps** (0.003% on Buy) | **1.500 bps** (0.015% on Buy) | Dept of Revenue, MoF |
| **DP Charges** | Depository Debit Tariff | Sell Leg (Demat Debit) | Per ISIN debit (₹13.50 + GST) | **0.000 bps** (No Demat Debit) | **0.270 bps** (₹27/₹1L for 2 ISINs) | CDSL / NSDL Circular |
| **GST** | 18% on Services | Entry + Exit | 18% of (Brokerage + Exch + SEBI + DP) | **0.831 bps** (18% of ₹46.14) | **0.177 bps** (18% of ₹9.80) | GST Council Schedule |
| **Statutory Floor** | **Mandatory Non-Execution Minimum** | **Round-Trip** | **Capital $C$** | **8.245 bps** | **22.677 bps** | **Strict Legal Minimum** |

---

### 3. Execution Friction: Spread & Slippage Taxonomy

| Component | Intraday Base Scenario | Intraday Stress Scenario | Historical Swing Rate (Blocks 1–5) | Classification | Empirical Verification Status |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Bid-Ask Spread** | 4.000 bps | 10.000 bps | **11.933 bps** | **ASSUMPTION** | **UNVERIFIED (No order book depth in 5m bars)** |
| **Slippage & Impact** | 4.000 bps | 14.000 bps | **11.933 bps** | **ASSUMPTION** | **UNVERIFIED (No tick order queue in 5m bars)** |
| **Total Round-Trip Friction** | **16.25 bps** | **32.25 bps** | **32.11 bps** | **FIXED PLUG-IN** | **TOP-DOWN ARITHMETIC SPLIT** |

> [!IMPORTANT]
> The 11.933 bps spread and 11.933 bps slippage figures used in the Block 4/5 narrative bridge were **NOT derived from empirical market depth**. They represent an engineered arithmetic split of the residual between 32.11 bps and the 8.245 bps statutory subtotal:
> $$\frac{32.11 - 8.245}{2} = 11.9325 \approx 11.933\text{ bps}$$
> Historical settled ledgers retain 32.11 bps to protect hash-chain immutability. For Block 6 onward, execution friction must be explicitly labeled as an assumption unless empirical order book depth is captured.

---

### 4. Canonical Return Denominator & Netting Specification

In prospective evaluations, portfolio return is evaluated on a fixed tranche capital $C$ ($₹100,000$ per candidate):

1. **Gross Portfolio Return:**
   $$R_{\text{gross}} = \sum_{i=1}^K w_i \left( \frac{P_{\text{exit}, i} - P_{\text{entry}, i}}{P_{\text{entry}, i}} \right)$$
   where $w_i = 0.50$ for Top-2 equal weighting.

2. **Net Return Subtraction Standard:**
   $$R_{\text{net}} = R_{\text{gross}} - \text{FrictionRate}$$
   where $\text{FrictionRate} = 0.003211$ ($32.11\text{ bps}$).

3. **Compounded Time-Weighted Return (TWR) across $B$ Blocks:**
   $$\text{TWR}_B = \left[ \prod_{b=1}^B (1 + R_{\text{net}, b}) \right] - 1$$

4. **Arithmetic Relative Spread vs Benchmark:**
   $$\alpha_{\text{arith}} = \text{TWR}_B^{\text{candidate}} - \text{TWR}_B^{\text{benchmark}}$$

5. **Geometric Relative Return vs Benchmark:**
   $$\alpha_{\text{geom}} = \frac{1 + \text{TWR}_B^{\text{candidate}}}{1 + \text{TWR}_B^{\text{benchmark}}} - 1$$
