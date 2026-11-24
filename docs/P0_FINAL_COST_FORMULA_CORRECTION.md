# P0_FINAL_COST_FORMULA_CORRECTION.md
# STOCK_BOT — MATHEMATICAL CORRECTION OF FORWARD TRANSACTION COST SPECIFICATION

**Auditor:** Independent Senior Quantitative Auditor & Financial Controls Lead  
**Governance Status:** Authoritative Architectural Formulation  
**Audit Finding:** Resolution of non-DP double-counting bug in preliminary specification  

---

### 1. Executive Summary & Anomaly Identification

In the preliminary draft specification `P0_FORWARD_COST_MODEL_SPECIFICATION.md`, the non-DP statutory transaction cost term was written as:

$$\text{Term}_{	ext{erroneous}} = \sum_{i \in \mathcal{P}} \left( 0.00222245 \cdot 2 \cdot w_i \cdot C \right)$$

#### The Double-Counting Error:
The coefficient $0.00222245$ ($22.2245\text{ bps}$) is **already the round-trip statutory cost** (inclusive of both buy and sell legs: 20 bps round-trip STT, 1.5 bps buy stamp duty, 0.594 bps round-trip NSE fee, 0.02 bps round-trip SEBI fee, and 0.11052 bps GST).

Multiplying an already round-trip rate by $2 \cdot w_i \cdot C$ resulted in an effective non-DP charge of:
$$2 \times 22.2245\text{ bps} = \mathbf{44.4490\text{ bps}}$$
This erroneously doubled the statutory non-DP cost on equity delivery positions.

---

### 2. Component-Wise Transaction Cost Reconstruction

To guarantee absolute mathematical fidelity and prevent double-counting across arbitrary portfolio weights, uneven rebalancing, and partial cash allocations, the forward cost model must evaluate each statutory component directly from actual buy turnover ($T_{i,\text{buy}}$) and sell turnover ($T_{i,\text{sell}}$).

#### A. Statutory Component Rates:
1. **Securities Transaction Tax (STT):**
   - Statutory Basis: Finance Act 2004, Chapter VII, Section 98 (Sixth Schedule).
   - Delivery Buy Leg: $0.10\% = 0.00100$
   - Delivery Sell Leg: $0.10\% = 0.00100$
   $$\text{STT}_i = 0.001000 \cdot T_{i,\text{buy}} + 0.001000 \cdot T_{i,\text{sell}}$$

2. **Stamp Duty:**
   - Statutory Basis: Indian Stamp Act 1899 (Article 56A), Finance Act 2019 amendment.
   - Delivery Buy Leg ONLY: $0.015\% = 0.000150$
   - Delivery Sell Leg: $0.000\%$ (exempt)
   $$\text{StampDuty}_i = 0.000150 \cdot T_{i,\text{buy}}$$

3. **Exchange Transaction Charges (NSE Cash Market):**
   - Statutory Basis: NSE Circular NSE/MEM/65590.
   - Rate: $0.00297\% = 0.00002970$ on buy and sell turnover.
   $$\text{NSE}_i = 0.00002970 \cdot (T_{i,\text{buy}} + T_{i,\text{sell}})$$

4. **SEBI Turnover Fee:**
   - Statutory Basis: SEBI (Stock Brokers) Regulations, Schedule III.
   - Rate: ₹10 per Crore $= 0.00010\% = 0.00000100$ on buy and sell turnover.
   $$\text{SEBI}_i = 0.00000100 \cdot (T_{i,\text{buy}} + T_{i,\text{sell}})$$

5. **Goods and Services Tax (GST):**
   - Statutory Basis: CGST / IGST Act (SAC 997152).
   - Taxable Service Base: Brokerage + Exchange Transaction Charges + SEBI Turnover Fee.
   - Under ₹0 delivery brokerage: $\text{Taxable Base} = \text{NSE}_i + \text{SEBI}_i$.
   - GST Rate: $18.0\% = 0.1800$.
   $$\text{GST}_i = 0.1800 \cdot (\text{NSE}_i + \text{SEBI}_i) = 0.1800 \cdot (0.00003070 \cdot (T_{i,\text{buy}} + T_{i,\text{sell}})) = 0.0000055260 \cdot (T_{i,\text{buy}} + T_{i,\text{sell}})$$

6. **Depository Participant (DP) Charges:**
   - Tariff Basis: Upstox / CDSL Retail Schedule (₹13.50 + 18% GST = ₹15.93 per ISIN debited per trading day).
   - Chargeable Unit: Debit event from Demat account upon sell execution.
   $$\text{DP}_i = \begin{cases} ₹15.93, & \text{if } T_{i,\text{sell}} > 0 \text{ (delivery debit occurs)} \\ ₹0.00, & \text{if } T_{i,\text{sell}} = 0 \end{cases}$$

7. **Brokerage:**
   - Tariff Basis: Upstox Equity Delivery Tariff = ₹0.00.
   $$\text{Brokerage}_i = ₹0.00$$

8. **Execution Friction & Slippage:**
   - Market Model: $\text{Slippage}_i = s_i \cdot (T_{i,\text{buy}} + T_{i,\text{sell}})$ where $s_i$ is calibrated to half-spread and market impact.

---

### 3. The Corrected Universal Forward Cost Formulation

For any portfolio $\mathcal{P}$ with allocated capital $C$, weights $w_i$, and cash weight $w_{\text{cash}} = 1 - \sum w_i$:

$$\mathbf{C_{\text{total}}(\mathcal{P}, C) = \sum_{i \in \mathcal{P}} \Big[ \text{STT}_i + \text{StampDuty}_i + 1.18 \cdot (\text{NSE}_i + \text{SEBI}_i) + \text{DP}_i + \text{Slippage}_i \Big]}$$

#### Component Expansion:
$$\mathbf{C_{\text{statutory, non-DP}}(\mathcal{P})} = \sum_{i \in \mathcal{P}} \Big[ 0.001150 \cdot T_{i,\text{buy}} + 0.001000 \cdot T_{i,\text{sell}} + 0.000036226 \cdot (T_{i,\text{buy}} + T_{i,\text{sell}}) \Big]$$

Where:
$$1.18 \times (0.00002970 + 0.00000100) = 1.18 \times 0.00003070 = 0.000036226$$

---

### 4. Mathematical Validation: The ₹100,000 Symmetric Portfolio Example

Consider a portfolio with initial capital $C = ₹100,000$, 100% equity invested, where all positions enter and exit fully ($T_{i,\text{buy}} = w_i C$, $T_{i,\text{sell}} = w_i C$):

$$\sum_{i \in \mathcal{P}} T_{i,\text{buy}} = ₹100,000, \quad \sum_{i \in \mathcal{P}} T_{i,\text{sell}} = ₹100,000, \quad \text{Total Turnover} = ₹200,000$$

1. **STT:**
   $$0.001000 \cdot 100,000 + 0.001000 \cdot 100,000 = ₹100.00 + ₹100.00 = \mathbf{₹200.00} \quad (20.0000\text{ bps})$$
2. **Stamp Duty:**
   $$0.000150 \cdot 100,000 = \mathbf{₹15.00} \quad (1.5000\text{ bps})$$
3. **NSE Exchange Fee:**
   $$0.00002970 \cdot 200,000 = \mathbf{₹5.94} \quad (0.5940\text{ bps})$$
4. **SEBI Turnover Fee:**
   $$0.00000100 \cdot 200,000 = \mathbf{₹0.20} \quad (0.0200\text{ bps})$$
5. **GST on NSE + SEBI:**
   $$0.18 \cdot (₹5.94 + ₹0.20) = 0.18 \cdot ₹6.14 = \mathbf{₹1.1052} \quad (0.11052\text{ bps})$$

#### Total Non-DP Statutory Cost:
$$\text{Subtotal} = 200.00 + 15.00 + 5.94 + 0.20 + 1.1052 = \mathbf{₹222.2452} \quad (\mathbf{22.22452\text{ bps of } C})$$

$$\text{Effective Basis Points} = \frac{₹222.2452}{₹100,000} \times 10,000 = \mathbf{22.2245\text{ bps}} \quad (\mathbf{\text{NOT } 44.4490\text{ bps}})$$

---

### 5. Multi-Portfolio Validation Table

| Portfolio Configuration | Number of Scrips | Active Equity Weight | Cash Weight | Buy Turnover | Sell Turnover | Non-DP Statutory (₹) | Non-DP Rate (bps) | DP Debits | DP Charge (₹) | Total Statutory Floor (bps) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **100% Cash Portfolio** | 0 | 0.0% | 100.0% | ₹0 | ₹0 | ₹0.00 | **0.0000 bps** | 0 | ₹0.00 | **0.0000 bps** |
| **1-Stock Equal Allocation** | 1 | 100.0% | 0.0% | ₹100,000 | ₹100,000 | ₹222.25 | **22.2245 bps** | 1 | ₹15.93 | **23.8175 bps** |
| **2-Stock Equal Allocation** | 2 | 100.0% | 0.0% | ₹100,000 | ₹100,000 | ₹222.25 | **22.2245 bps** | 2 | ₹31.86 | **25.4105 bps** |
| **2-Stock Unequal (70/30)** | 2 | 100.0% | 0.0% | ₹100,000 | ₹100,000 | ₹222.25 | **22.2245 bps** | 2 | ₹31.86 | **25.4105 bps** |
| **5-Stock Equal Allocation** | 5 | 100.0% | 0.0% | ₹100,000 | ₹100,000 | ₹222.25 | **22.2245 bps** | 5 | ₹79.65 | **30.1895 bps** |
| **10-Stock Equal Allocation** | 10 | 100.0% | 0.0% | ₹100,000 | ₹100,000 | ₹222.25 | **22.2245 bps** | 10 | ₹159.30 | **38.1545 bps** |
| **2-Stock with 40% Cash** | 2 | 60.0% | 40.0% | ₹60,000 | ₹60,000 | ₹133.35 | **13.3347 bps** | 2 | ₹31.86 | **16.5207 bps** |

---

### 6. Architectural Directive
1. The forward engine must never apply $22.2245\text{ bps}$ as a hardcoded static multiplier to arbitrary turnover.
2. The forward engine must accumulate individual component charges from physical order fill records ($T_{i,\text{buy}}, T_{i,\text{sell}}$).
3. The double-counting error in `P0_FORWARD_COST_MODEL_SPECIFICATION.md` is officially superseded by this document.
