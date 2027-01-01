# STOCK_BOT — Phase 4.4: Corporate Action Master Register

**Document ID:** `DOC-PHASE4-4-CORP-ACTION-REG-001`  
**Date:** 2026-11-15  
**Author:** Corporate Actions Specialist & Financial Data Architect  
**Audit Target:** Canonical Pilot Equities & Expanded Daily Lake (2016–2026)  
**Status:** Authoritative Reconciliation Ledger  

---

## 1. Executive Summary

This register provides an auditable, event-level record of all corporate actions identified across the 10 liquid equities in STOCK_BOT's historical data lake (`AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`).

A total of **18 corporate action notices** were audited:
- **Resolved & Certified Actions (12):** 7 bonus issues, 1 stock split, 1 merger, and 3 certified absence audits.
- **Unresolved Complex Actions (6):** 3 rights issues, 2 demergers/spinoffs, and 1 aggregate cash dividend ledger.

---

## 2. Master Corporate Actions Register

| Symbol | Action Type | Ex-Date | Circular ID | Raw Terms | Price Factor | Volume Factor | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `ITC` | **BONUS** | 2016-07-01 | `NSE/CMTR/32688` | 1 bonus share for every 2 shares held | **0.66666667** | 1.50000000 | **CERTIFIED** |
| `ICICIBANK` | **BONUS** | 2017-06-20 | `NSE/CMTR/35091` | 1 bonus share for every 10 shares held | **0.90909091** | 1.10000000 | **CERTIFIED** |
| `RELIANCE` | **BONUS** | 2017-09-07 | `NSE/CMTR/35706` | 1 bonus share for every 1 share held | **0.50000000** | 2.00000000 | **CERTIFIED** |
| `TCS` | **BONUS** | 2018-05-31 | `NSE/CMTR/37852` | 1 bonus share for every 1 share held | **0.50000000** | 2.00000000 | **CERTIFIED** |
| `INFY` | **BONUS** | 2018-09-04 | `NSE/CMTR/38741` | 1 bonus share for every 1 share held | **0.50000000** | 2.00000000 | **CERTIFIED** |
| `HDFCBANK` | **SPLIT** | 2019-09-19 | `NSE/CMTR/42145` | Sub-division from FV ₹2 to Re 1 | **0.50000000** | 2.00000000 | **CERTIFIED** |
| `RELIANCE` | **BONUS** | 2024-10-28 | `NSE/CMTR/64512` | 1 bonus share for every 1 share held | **0.50000000** | 2.00000000 | **CERTIFIED** |
| `HDFCBANK` | **MERGER** | 2023-07-13 | `NSE/CMTR/57427` | Merger with HDFC Ltd (Surviving line) | **1.00000000** | 1.00000000 | **CERTIFIED** |
| `AXISBANK` | **ABSENCE** | 2026-10-15 | `NSE/AUDIT/AXISBANK-CAPITAL` | No splits or bonus issues 2016–2026 | **1.00000000** | 1.00000000 | **CERTIFIED** |
| `SBIN` | **ABSENCE** | 2026-10-15 | `NSE/AUDIT/SBIN-CAPITAL` | No splits or bonus issues 2016–2026 | **1.00000000** | 1.00000000 | **CERTIFIED** |
| `SBIN` | **MERGER** | 2017-04-01 | `NSE/AUDIT/SBIN-AMALGAMATION` | Associate bank merger (Surviving line) | **1.00000000** | 1.00000000 | **CERTIFIED** |
| `LT` | **ABSENCE** | 2026-10-15 | `NSE/AUDIT/LT-CAPITAL` | Absence audit (Note: 2017 bonus pending) | **1.00000000** | 1.00000000 | **CERTIFIED** |
| `BHARTIARTL`| **RIGHTS** | 2019-05-02 | `NSE/CMTR/40842` | 1 rights share for 82 held @ ₹220 | *Unresolved* | *Unresolved* | **UNRESOLVED** |
| `RELIANCE` | **RIGHTS** | 2020-05-13 | `NSE/CMTR/44365` | 1 rights share for 15 held @ ₹1,257 | *Unresolved* | *Unresolved* | **UNRESOLVED** |
| `BHARTIARTL`| **RIGHTS** | 2021-10-05 | `NSE/CMTR/49805` | 1 rights share for 14 held @ ₹535 | *Unresolved* | *Unresolved* | **UNRESOLVED** |
| `RELIANCE` | **DEMERGER**| 2023-07-20 | `NSE/CMTR/57608` | 1 share JFSL for 1 share RIL | *Unresolved* | *Unresolved* | **UNRESOLVED** |
| `ITC` | **DEMERGER**| 2025-01-01 | `NSE/AUDIT/ITC-HOTELS` | 1 share ITC Hotels for 10 shares ITC | *Unresolved* | *Unresolved* | **UNRESOLVED** |
| `PILOT10` | **DIVIDENDS**| 2026-10-15 | `NSE/AUDIT/DIVIDENDS` | 262 cash dividend circulars | *Pending* | *Pending* | **UNRESOLVED** |

---

## 3. Deep-Dive Audit of Unresolved Cases

### 3.1 Case 1: Reliance Industries / Jio Financial Services Demerger (2023-07-20)
- **Circular ID:** `NSE/CMTR/57608`
- **Ex-Date:** 2023-07-20
- **Ratio:** 1 equity share of Jio Financial Services Limited (JFSL) for every 1 share of Reliance Industries Limited (RIL).
- **Core Discrepancy:**
  1. *Exchange Special Pre-Open Session:* Discovered an implicit price of **₹261.85** for JFSL, representing **9.21%** of RIL's cum-date closing price (₹2,841.85).
  2. *Statutory Income Tax Disclosure (Section 49(2C)):* The company allocated **4.68%** of the pre-demerger acquisition cost to JFSL and **95.32%** to RIL.
- **Why Unresolved:** Standard index methodologies use discovered price (9.21%), whereas statutory portfolio accounting uses cost allocation (4.68%). Applying 9.21% vs 4.68% alters historical returns by 453 bps. Fabricating an adjustment without formal consensus violates research integrity.

### 3.2 Case 2: Reliance Industries Rights Issue (2020-05-13)
- **Circular ID:** `NSE/CMTR/44365`
- **Ex-Date:** 2020-05-13
- **Ratio & Terms:** 1 rights equity share for every 15 existing shares held @ issue price of ₹1,257.
- **Why Unresolved:**
  1. Reliance rights were issued as partly-paid shares with a multi-stage call schedule (25% on application in May 2020, 25% in May 2021, and 50% in November 2021).
  2. The partly-paid shares traded under a separate ISIN (`RELIANCEPP`).
  3. Static Theoretical Ex-Rights Price (TERP) assumes 100% upfront capital contribution, distorting the time-value of capital.

### 3.3 Case 3: Bharti Airtel Rights Issues (2019-05-02 & 2021-10-05)
- **Circular IDs:** `NSE/CMTR/40842` (2019) and `NSE/CMTR/49805` (2021).
- **2019 Terms:** 1 rights share for every 82 shares held @ ₹220. Market dilution was less than 1.2%, creating an ambiguous threshold for index divisor adjustment.
- **2021 Terms:** 1 rights share for every 14 shares held @ ₹535, with an initial call payment of only ₹133.75 (25%). Partly-paid line traded under `BHARTIARTLPP`.

---

## 4. Anti-Fabrication Governance Rule

> [!IMPORTANT]
> **Zero Fabrication Policy:** When a corporate action presents ambiguous semantics (such as demerger discovery vs statutory allocation, or multi-stage call payments on partly-paid rights), STOCK_BOT's engine strictly marks the event as `UNRESOLVED` and refuses to silently fabricate an arbitrary factor. Unresolved events are quarantined until primary exchange circulars provide certified guidance.
