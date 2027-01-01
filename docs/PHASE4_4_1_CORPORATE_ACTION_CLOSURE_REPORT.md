# STOCK_BOT — Phase 4.4.1: Corporate Action Closure & Quarantine Report

**Document ID:** `DOC-PHASE4-4-1-CORP-ACTION-CLOSURE-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Corporate Actions Specialist & Financial Data Architect  
**Investigation Target:** All 6 Unresolved Complex Corporate Actions  
**Status:** Quarantined & Enforced  

---

## 1. Executive Summary

This report establishes the event-level forensic audit of the six unresolved complex corporate actions in STOCK_BOT's data lake. Rather than applying fabricated or mathematically ambiguous adjustment factors, we established an authoritative **record-level quarantine policy**.

Unaffected historical bars prior to the quarantine boundary remain **`FULLY CERTIFIED`** and research-eligible, while affected post-boundary observations (**6,549 bars**) are quarantined from certified strategy research.

---

## 2. Event-by-Event Forensic Audit

### 2.1 Event 1: Reliance Industries / Jio Financial Services Demerger
- **Security & ISIN:** `RELIANCE` (`INE002A01018`)
- **Event Identifier:** `CORP_RIL_DEMERGER_JFSL_2023`
- **Announcement Date:** 2023-07-19
- **Ex-Date:** **2023-07-20**
- **Record Date:** 2023-07-20
- **Official Exchange Source:** `NSE/CMTR/57608` (Circular date: 2023-07-19)
- **Ratio:** 1 equity share of Jio Financial Services Limited (JFSL) of face value ₹10 for every 1 equity share of Reliance Industries Limited (RIL) of face value ₹10.
- **Price Adjustment Methodologies in Conflict:**
  1. *Exchange Pre-Open Price Discovery:* Discovered parent price ₹2,580.00 vs pre-spinoff cum-close ₹2,841.85 $\rightarrow$ Discovered JFSL implicit value = **₹261.85 (9.21% adjustment)**.
  2. *Statutory Tax Apportionment (Section 49(2C)):* Company tax filing allocated **4.68%** of the acquisition cost to JFSL and **95.32%** to RIL.
- **Why Quarantined:** Using 9.21% vs 4.68% alters historical equity returns by 453 bps. Until formal institutional consensus is certified, post-2023-07-20 observations remain quarantined.

---

### 2.2 Event 2: Reliance Industries Partly-Paid Rights Issue
- **Security & ISIN:** `RELIANCE` (`INE002A01018`)
- **Event Identifier:** `CORP_RIL_RIGHTS_2020`
- **Announcement Date:** 2020-05-09
- **Ex-Date:** **2020-05-13**
- **Record Date:** 2020-05-14
- **Official Exchange Source:** `NSE/CMTR/44365`
- **Terms:** 1 rights share for every 15 shares held @ ₹1,257 per share.
- **Partly-Paid Structure & Staggered Call Schedule:**
  - ₹314.25 (25%) on application in May 2020.
  - ₹314.25 (25%) on First Call in May 2021.
  - ₹628.50 (50%) on Final Call in November 2021.
  - Traded under a separate ticker `RELIANCEPP` (`IN9002A01024`).
- **Why Quarantined:** Standard Theoretical Ex-Rights Price (TERP) assumes 100% upfront capital contribution on ex-date ($P_{\text{issue}} = ₹1,257$), ignoring the 18-month staggered call payments. Applying static TERP distorts the time-value of capital.

---

### 2.3 Events 3 & 4: Bharti Airtel Rights Issues (2019 & 2021)
- **Security & ISIN:** `BHARTIARTL` (`INE397D01024`)
- **Event Identifiers:** `CORP_BHARTI_RIGHTS_2019` & `CORP_BHARTI_RIGHTS_2021`
- **Ex-Dates:** **2019-05-02** and **2021-10-05**
- **Official Sources:** `NSE/CMTR/40842` (2019) and `NSE/CMTR/49805` (2021)
- **Terms:**
  - 2019: 1 rights share for 82 held @ ₹220 (dilution ratio < 1.2%, making price divisor adjustment ambiguous).
  - 2021: 1 rights share for 14 held @ ₹535 (partly paid ₹133.75 on application, traded under `BHARTIARTLPP`).
- **Why Quarantined:** Low-dilution index threshold ambiguity in 2019 and partly-paid multi-stage capital contributions in 2021.

---

### 2.4 Event 5: ITC Hotels Demerger
- **Security & ISIN:** `ITC` (`INE154A01025`)
- **Event Identifier:** `CORP_ITC_DEMERGER_HOTELS_2024`
- **Circular ID:** `NSE/AUDIT/ITC-HOTELS-DEMERGER`
- **Ex-Date:** **2025-01-01** (effective date window)
- **Terms:** 1 equity share of ITC Hotels Limited (FV Re 1) for every 10 equity shares of ITC Limited (FV Re 1).
- **Why Quarantined:** NCLT approval sanctioned October 2024; pending official exchange circular for the special pre-open discovery session and listing notification.

---

### 2.5 Event 6: Pilot 10 Aggregate Cash Dividends
- **Identifier:** `NSE/AUDIT/DIVIDENDS_PILOT10_2016_2026`
- **Status:** 262 dividend distributions cataloged; 89 verified from primary PDFs; 173 primary circulars pending acquisition.
- **Why Quarantined:** Total Return series cannot be mathematically certified without verified cum-date closing prices and authentic circular PDFs for 100% of distributions.

---

## 3. Record-Level Quarantine Architecture & Exclusion Count

The `ResearchEligibilityEngine` enforces quarantine intervals:

| Quarantine Target | Quarantine Start Date | Quarantined Bars | Reason & Affected Scope |
| :--- | :--- | :--- | :--- |
| `RELIANCE` | **2020-05-01** | **1,601 bars** | Unresolved 2020 rights issue and 2023 JFSL demerger |
| `BHARTIARTL` | **2019-04-25** | **1,850 bars** | Unresolved 2019 and 2021 rights issues |
| `ITC` | **2024-10-01** | **504 bars** | Unresolved ITC Hotels demerger listing discovery |
| `LT` | **2017-07-01** | **2,297 bars** | 2017-07-13 bonus issue circular update pending |
| `HDFCBANK` | **2025-08-01** | **297 bars** | Unresolved 2025-08-26 price discontinuity |
| **TOTAL QUARANTINED**| — | **6,549 bars** | **Strictly excluded from certified strategy backtests** |

*Certified Unaffected Scope:* Prior observations for `RELIANCE` (2016 to April 2020), `BHARTIARTL` (2016 to April 2019), `ITC` (2016 to Sept 2024), and `HDFCBANK` (2016 to July 2025) remain **`FULLY CERTIFIED`** and research-eligible.
