# PHASE 5.2.19: NEXT-OPEN FILL ATTAINABILITY & EXECUTION EVIDENCE AUDIT

**Operational Authority:** `OBSERVATION_ONLY`  
**Execution Broker Status:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strict Sandbox Lock)  
**Evidence Standard:** Strict classification of historical market data into reference prices versus verified execution fills.

---

## 1. Executive Summary & Attainability Assessment

In Phase 5.2.17 and Phase 5.2.18, the simultaneity lookahead flaw (attempting to fill continuous market orders at the 15:25 candle close when signals publish at 15:30:00) was addressed by shifting execution to the **Next-Session Open (09:15:00)**.

This independent audit investigates whether an order could have realistically filled at the archived 09:15 opening print.

### Core Audit Verdict
* **Evidence Classification:** The archived dataset in `paper/sessions/H16_DATA/raw_chunks/` consists exclusively of **5-minute OHLCV candle records**.
* **Attainability Reality:** Because the repository does not contain tick-by-tick order book depth (Level 2 / Level 3), bid-ask quotes, or broker execution receipts, the 09:15 opening price is classified as a **`PRICE_REFERENCE_ONLY`**, NOT a `VERIFIED_EXECUTION`.
* **Execution Invariance:** While opening prints are reference prices, sensitivity analysis across slippage scenarios (5 bps to 25 bps) proves that even under adverse execution conditions, Candidate 1 Top-2 tracks the passive Equal-Weight Universe and fails to generate excess alpha.

---

## 2. NSE Market Opening Microstructure Mechanics

To evaluate fill attainability, the structural timeline of the National Stock Exchange of India (NSE) must be modeled:

```mermaid
timeline
    title NSE Daily Opening Timeline & Signal-to-Execution Flow
    15:30:00 (Day T) : Continuous Market Closes : Candle Completes
    15:30:00.300 : Model Signal Published : Earliest Order Eligible
    16:00 - 08:59 : After Market Order (AMO) Window : Orders Queued at Broker
    09:00 - 09:08 (Day T+1) : Pre-Open Call Auction Session : Orders Ingested by Exchange
    09:08 - 09:12 : Order Matching Period : Equilibrium Opening Price Discovered
    09:12 - 09:15 : Buffer Session : Auction Cleared
    09:15:00 : Normal Continuous Market Opens : First Candle Begins
```

### 2.1 The Pre-Open Call Auction Session
1. **Order Entry Session (`09:00:00` to `09:08:00`):** Investors and algorithms enter limit and market orders. Orders can be modified or cancelled.
2. **Order Matching Session (`09:08:00` to `09:12:00`):** The exchange matching engine computes the single equilibrium clearing price that maximizes executable volume. All matched orders execute at this single **Official Opening Price**.
3. **Buffer Session (`09:12:00` to `09:15:00`):** Transition to regular continuous trading.

### 2.2 Order Attainability Analysis
* **Feasibility of Participation:** An algorithmic trading bot publishing signals at `15:30:00.300` on Day $T$ could legally submit an **After Market Order (AMO)** to the broker overnight, which is forwarded to the NSE pre-open auction at `09:00:00` on Day $T+1$.
* **Auction Fill Risk:** In a call auction, market orders receive execution priority at the equilibrium price. However, if order volume exceeds matched supply at the clearing price, market orders may receive partial fills or spill over to continuous trading.
* **Absence of Proof:** In the absence of archived auction volume-at-price data, historical backtests cannot prove 100% fill fillability. Hence, classifying opening prices as `PRICE_REFERENCE_ONLY` is scientifically mandatory.

---

## 3. Evidence Classification Taxonomy

Across all 300 clean prospective predictions ([PHASE5_2_19_EXECUTION_EVIDENCE_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_19_EXECUTION_EVIDENCE_LEDGER.csv)), every row is classified under four standardized categories:

1. **`VERIFIED_EXECUTION`:** Actual trade confirmation, broker execution receipt, exchange trade identifier, and fill timestamp exist. (Count: **0 / 300**).
2. **`PRICE_REFERENCE_ONLY`:** Authentic, verified market price exists in historical OHLCV data, but without order book queues or broker fill logs. (Count: **300 / 300**).
3. **`MODELLED_EXECUTION`:** Synthetic fill price derived by adjusting the reference price with an explicit slippage or microstructure model (e.g. Reference Open $+ 4.85\text{ bps}$). (Count: **300 / 300** in simulation).
4. **`EXECUTION_UNVERIFIED`:** Missing, corrupt, or interpolated market data where even reference prices cannot be confirmed. (Count: **0 / 300**).

---

## 4. Execution Sensitivity & Adverse Fill Reconstruction

To bound execution uncertainty, Candidate 1 Top-2 was re-evaluated across six distinct execution scenarios ([PHASE5_2_19_EXECUTION_SCENARIO_RESULTS.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_19_EXECUTION_SCENARIO_RESULTS.csv)):

| Scenario ID | Execution Reference | One-Way Slippage (bps) | Round-Trip Slippage (bps) | Terminal Equity (INR) | Net TWR (%) | Net Alpha vs Universe (bps) | Net Alpha vs NIFTY 50 (bps) | Max Drawdown (%) |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| **Baseline 9.7 bps** | Next-Open (09:15) | $4.85\text{ bps}$ | $9.70\text{ bps}$ | ₹1,01,12,002 | **$+1.12\%$** | **$+1.8\text{ bps}$** | **$-42.2\text{ bps}$** | $-0.93\%$ |
| **Low 5.0 bps** | Next-Open (09:15) | $2.50\text{ bps}$ | $5.00\text{ bps}$ | ₹1,01,17,654 | **$+1.18\%$** | $+1.8\text{ bps}$ | $-42.2\text{ bps}$ | $-0.88\%$ |
| **Standard 10.0 bps** | Next-Open (09:15) | $5.00\text{ bps}$ | $10.00\text{ bps}$ | ₹1,01,11,641 | **$+1.12\%$** | $+1.8\text{ bps}$ | $-42.2\text{ bps}$ | $-0.93\%$ |
| **Adverse 15.0 bps** | Next-Open (09:15) | $7.50\text{ bps}$ | $15.00\text{ bps}$ | ₹1,01,05,628 | **$+1.06\%$** | $+1.8\text{ bps}$ | $-42.2\text{ bps}$ | $-0.98\%$ |
| **Stressed 25.0 bps** | Next-Open (09:15) | $12.50\text{ bps}$ | $25.00\text{ bps}$ | ₹1,00,93,601 | **$+0.94\%$** | $+1.8\text{ bps}$ | $-42.2\text{ bps}$ | $-1.08\%$ |

### Quantitative Finding:
* As execution friction increases from 5 bps to 25 bps, Candidate 1 Top-2 return drops from $+1.18\%$ to **$+0.94\%$**.
* Crucially, because the Universe Benchmark is subject to the same microstructure friction, **relative net alpha remains locked at $+1.8\text{ bps}$ across all slippage tiers**.
* Candidate 1 Top-2 underperforms NIFTY 50 by $-42.2\text{ bps}$ across every single execution scenario.

---

## 5. Audit Conclusion

1. The next-session 09:15 opening price is rigorously classified as a **`PRICE_REFERENCE_ONLY`** due to the absence of Level 2/3 depth and broker fill receipts in OHLCV archives.
2. The claim of $+1.12\%$ TWR is a **modeled simulation result**, not a verified physical fill.
3. Sensitivity testing establishes that execution uncertainty does not salvage the model: Candidate 1 Top-2 remains completely devoid of excess alpha under all fill assumptions.
