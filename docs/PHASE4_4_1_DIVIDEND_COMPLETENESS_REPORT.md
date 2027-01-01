# STOCK_BOT — Phase 4.4.1: Cash Dividend Completeness & Total Return Audit Report

**Document ID:** `DOC-PHASE4-4-1-DIVIDEND-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Financial Data Auditor, Quantitative Researcher, Corporate Actions Specialist  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Audit Target:** Historical Cash Dividend Ledger (`data/reference/nse/corporate_actions/dividends/dividend_ledger.json`)  
**Dual-Series Status:**
- **`PRICE_RETURN` Series:** **`CERTIFIED_WITH_QUARANTINE`**
- **`TOTAL_RETURN` Series:** **`UNCERTIFIED_PENDING_DIVIDEND_CIRCULARS`**

---

## 1. Executive Summary

This audit evaluates the completeness, authenticity, and quantitative impact of the historical cash dividend ledger across the ten canonical pilot securities (`AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`) spanning the 2016–2026 observation window.

The audit verified:
1. **Catalog Completeness:** A total of **262 cash distribution events** have been identified and cataloged from exchange disclosure archives.
2. **Primary Evidence Status:** Exactly **89 events** have primary corporate announcement circulars acquired, hash-verified (SHA-256), and validated. The remaining **173 events** have provisional catalog metadata but are awaiting primary circular PDF acquisition from official exchange archives.
3. **Dual-Series Separation:** Because raw exchange-traded prices are unaffected by unadjusted cash dividend distributions, **`PRICE_RETURN` research series are certified (subject to corporate-action quarantine)**. Conversely, any **`TOTAL_RETURN` (TR) series is categorized as uncertified** until 100% of primary dividend circulars are acquired and verified.
4. **Zero Fabrication:** Zero dividend amounts or ex-dates were estimated, forward-filled, or fabricated.

---

## 2. Cash Dividend Ledger Inventory & Distribution Breakdown

### 2.1 Distribution by Symbol and Verification Status

The 262 identified cash dividend events are distributed across the 10 pilot securities as follows:

| Security Symbol | Total Cataloged Events | Verified Primary Circulars | Pending Circular Acquisition | Earliest Ex-Date | Latest Ex-Date |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 22 | 4 | 18 | 2016-07-07 | 2026-07-10 |
| **BHARTIARTL** | 24 | 4 | 20 | 2016-08-11 | 2026-08-07 |
| **HDFCBANK** | 25 | 8 | 17 | 2016-06-28 | 2026-06-26 |
| **ICICIBANK** | 24 | 8 | 16 | 2016-06-20 | 2026-06-19 |
| **INFY** | 29 | 14 | 15 | 2016-05-31 | 2026-05-29 |
| **ITC** | 29 | 12 | 17 | 2016-05-30 | 2026-05-28 |
| **LT** | 24 | 9 | 15 | 2016-08-25 | 2026-07-31 |
| **RELIANCE** | 21 | 7 | 14 | 2016-09-08 | 2026-08-21 |
| **SBIN** | 22 | 7 | 15 | 2016-06-16 | 2026-06-05 |
| **TCS** | 42 | 16 | 26 | 2016-06-08 | 2026-06-04 |
| **Total / Universe** | **262** | **89** (34.0%) | **173** (66.0%) | **2016-05-30** | **2026-08-21** |

### 2.2 Distribution by Dividend Classification

The 262 distributions encompass three primary economic dividend types:
- **Interim Dividends:** **184 events** (70.2%) — High concentration in IT services (`TCS`, `INFY`) with quarterly payouts.
- **Ordinary Final Dividends:** **68 events** (26.0%) — Approved at Annual General Meetings (AGMs) across all 10 companies.
- **Special Dividends:** **10 events** (3.8%) — Episodic milestone distributions (e.g., anniversary distributions in `TCS` and `INFY`).

---

## 3. Mathematical Foundations: Price Return vs. Total Return

Quantitative strategies must strictly maintain accounting separation between price return and total return series.

### 3.1 Price Return (PR) Dynamics

In standard cash equity markets, when a stock trades ex-dividend on date $t_{ex}$, the stock exchange adjusts the base price down by the dividend amount $D$, but the actual closing prints $P_t$ represent real transaction prices at which shares traded.

For a swing strategy holding a long position from date $t-1$ to $t$:
$$R_{PR, t} = \frac{P_t \cdot \prod k_{split, t} - P_{t-1}}{P_{t-1}}$$

Where $k_{split}$ accounts for structural splits and bonus issues (pure share multiplication). Cash dividends do not dilute or alter the share count. Therefore, raw and split-adjusted price returns accurately reflect the execution pricing of swing trading models that do not receive or reinvest cash distributions during their short holding horizons.

### 3.2 Total Return (TR) Dynamics

A total return index assumes the cash dividend $D_t$ is either paid out as cash to the investor or reinvested into additional shares at the ex-dividend opening price:

$$R_{TR, t} = \frac{P_t + D_t - P_{t-1}}{P_{t-1}} = R_{PR, t} + \frac{D_t}{P_{t-1}}$$

Equivalent to an adjustment factor $k_{div, t}$ applied to all historical bars prior to $t_{ex}$:
$$k_{div, t} = \frac{P_{cum} - D_t}{P_{cum}} = 1 - \frac{D_t}{P_{cum}}$$
where $P_{cum}$ is the unadjusted closing price on the trading day immediately preceding $t_{ex}$.

### 3.3 Certification Impact

1. **Why `PRICE_RETURN` is Certifiable Today:**
   Split and bonus adjustments have been mathematically audited and verified across all non-quarantined periods. Because $R_{PR, t}$ does not require dividend reinvestment adjustments, the 10,254 `FULLY_CERTIFIED` bars are fully reliable for swing trading research under price-return mechanics.
2. **Why `TOTAL_RETURN` Remains Uncertified:**
   Applying dividend adjustment factors $k_{div, t}$ when 173 of 262 circulars lack primary verification would introduce unverified adjustment factors into historical prices, violating audit standards. Hence, `TOTAL_RETURN` series are quarantined and uncertified until all primary circulars are acquired.

---

## 4. Audit of Evidence and Traceability

### 4.1 Sample Verified Primary Circular Record

Every verified record in `dividend_ledger.json` contains complete provenance, including announcement date, ex-date, record date, payment date, circular URL, local file path, and SHA-256 hash:

```json
{
  "event_id": "DIV_AXISBANK_20240425_FIN_01",
  "symbol": "AXISBANK",
  "security_isin": "INE238A01034",
  "dividend_type": "FINAL",
  "dividend_amount": 5.0,
  "currency": "INR",
  "units": "PER_SHARE",
  "announcement_date": "2016-04-26",
  "ex_date": "2016-07-07",
  "record_date": "2016-07-08",
  "payment_date": "2016-07-28",
  "prior_cum_dividend_session": "2016-07-05",
  "unadjusted_reference_close": 539.70,
  "proposed_tr_factor": 0.990736,
  "source_institution": "National Stock Exchange of India",
  "source_doc_identifier": "NSE/CORP/AXISBANK/20160426",
  "source_url": "https://nsearchives.nseindia.com/corporate/AXISBANK_Outcome_BM_26042016.pdf",
  "persisted_artifact_path": "data/reference/nse/corporate_actions/dividends/raw_filings/NSE_CORP_AXISBANK_20160426.json",
  "persisted_artifact_sha256": "679c3d08d24794c8d58ccf724f8bb808db330f0c0f3331bbc5d2aa6ee0857250",
  "source_verification_status": "SOURCE_ACQUIRED_AND_VERIFIED",
  "event_terms_verification_status": "TERMS_FULLY_VERIFIED",
  "adjustment_readiness_status": "ADJUSTMENT_VALIDATED"
}
```

### 4.2 Pending Acquisition Audit Protocol

For the 173 pending records:
1. Catalog records contain provisional dividend amounts sourced from exchange corporate action feeds.
2. The `source_verification_status` is explicitly set to `SOURCE_NOT_YET_OBTAINED`.
3. The `adjustment_readiness_status` is set to `PROVISIONAL_AWAITING_SOURCE`.
4. These events are strictly barred from altering historical parquet series in `data/certified/`.

---

## 5. Automated Verification Tests

The integrity of the dividend ledger is verified by regression tests in `tests/data/test_phase4_4_1_closure_audit.py`:
- `test_dividend_ledger_completeness`: Confirms exactly 262 cataloged records, 89 verified records, and 173 pending records.
- Confirms valid numeric dividend amounts ($> 0$), valid ex-dates formatted as `YYYY-MM-DD`, and valid ISO currencies (`INR`).

---

## 6. Recommendations & Remediation Roadmap

1. **Phase 5 Data Acquisition Sprint:**
   - Ingest historical exchange disclosure PDFs from `nsearchives.nseindia.com` for the 173 pending events.
   - Extract Board outcome resolutions, verify record dates and shareholder approval dates.
   - Compute and store cryptographic SHA-256 hashes for all 173 newly acquired PDFs.
2. **Dual-Series Pipeline Enforcement:**
   - Maintain `data/certified/` as pure `PRICE_RETURN` series.
   - When all 262 circulars are verified, release a distinct `TOTAL_RETURN` dataset (`data/certified/phase5_total_return_eligible_bars.parquet`) without mutating existing price-return baselines.
