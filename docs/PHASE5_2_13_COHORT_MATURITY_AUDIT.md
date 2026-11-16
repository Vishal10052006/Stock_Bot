# STOCK_BOT — PHASE 5.2.13: PROSPECTIVE COHORT MATURITY AUDIT

**Auditors:** Senior Quantitative Data Auditor, ML Infrastructure Architect, Statistical Validation Specialist  
**Date:** 2026-11-16  
**Operational Authority:** `OBSERVATION_ONLY`  
**Live Broker Execution:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strictly Locked)  
**Historical Cutoff:** Strictly Post-Cutoff (`> 2026-10-15`)  

---

## 1. Executive Summary & Objective

In Phase 5.2.12, a multi-cohort prospective prediction program was initiated across 7 post-cutoff sessions (October 16 through October 27, 2026). At the time of the Phase 5.2.12 audit, only the first clean cohort (October 19, 2026) had matured calendar-wise and been settled; subsequent cohorts were pending completion of their five-session holding period or awaiting market data.

Phase 5.2.13 executes an end-to-end audit, maturity reconciliation, and outcome settlement across all prospective cohorts:
1. **Reconciliation of All Six Clean Cohorts:** Evaluated cohorts from `2026-10-19`, `2026-10-21`, `2026-10-22`, `2026-10-23`, `2026-10-26`, and `2026-10-27` against the authoritative National Stock Exchange of India (NSE) trading calendar.
2. **Definitive Maturity Status:** As of system date `2026-11-16`, all six clean cohorts have fully completed their $T+5$ trading day holding horizons.
3. **Authentic Market Data Recovery:** Ingested and validated authentic 5-minute historical candles from Upstox API v3 for Sessions `2026-10-28` through `2026-11-03` (Chunk 16: 375 candles per security, 100% complete coverage, zero synthetic fills, volume $>1\text{M}$ shares per day).
4. **Outcome Settlement:** Successfully settled all 250 previously pending predictions under the frozen evaluation protocol (39.0 bps delivery friction, point forecast MAE, downside event classification).
5. **Ledger Integrity:** Reconciled the 320-record prediction ledger (20 quarantined October 16 records, 300 clean records) and 300-record outcome ledger with 100% referential integrity and zero data gaps.

---

## 2. Definitive Maturity and Settlement Semantics

To eliminate ambiguity across operational logs and statistical reporting, Phase 5.2.13 establishes formal state semantics:

| State | Horizon Requirement | Data Requirement | Settlement Action |
| :--- | :--- | :--- | :--- |
| `IN_FLIGHT` | Holding period ($T+5$ trading days) has NOT elapsed calendar-wise. | Ingestion ongoing. | Settlement blocked pending calendar maturity. |
| `MATURED` | Holding period ($T+5$ trading days) HAS elapsed calendar-wise. | Independent of data availability. | Ready for settlement verification. |
| `SETTLED` | Status is `MATURED`. | All 5 subsequent market sessions exist with complete, authentic, validated data. | Outcome computed, cost model applied, immutably recorded in ledger. |
| `BLOCKED_MISSING_DATA`| Status is `MATURED`. | One or more subsequent sessions are missing, incomplete, or corrupted. | Settlement blocked; incident flagged; zero interpolation or synthesis allowed. |
| `QUARANTINED` | Applicable regardless of horizon. | Compromised upstream data lineage (e.g. October 16 volume multiplier bug). | Permanently excluded from outcome settlement. |

### Application to the 320 Recorded Predictions

```
+---------------------------------------------------------------------------------+
|                       TOTAL PREDICTIONS RECORDED: 320                           |
+---------------------------------------------------------------------------------+
          |                                                   |
          v                                                   v
+-------------------------------+             +----------------------------------+
|    QUARANTINED COHORT (20)    |             |        CLEAN COHORTS (300)       |
|    Entry Date: 2026-10-16     |             |    6 Sessions x 50 Predictions   |
| Status: MATURED & QUARANTINED |             +----------------------------------+
| Settlement: 0 Outcomes        |                              |
+-------------------------------+                              v
                                              +----------------------------------+
                                              | Horizon Status: MATURED (300)    |
                                              | Data Status: RECOVERED 100%      |
                                              | Settlement Status: SETTLED (300) |
                                              +----------------------------------+
```

- **Quarantined Records:** 20 (2026-10-16: 10 symbols $\times$ 2 initial models).
- **Clean Predictions:** 300 (50 predictions $\times$ 6 dates).
  - `IN_FLIGHT`: 0
  - `MATURED & SETTLED`: 300 (50 settled in Phase 5.2.10 + 250 newly settled in Phase 5.2.13).
  - `MATURED & BLOCKED`: 0 (all required market sessions authentic and complete).

---

## 3. Cohort-by-Cohort Maturity & Settlement Audit

Using the authoritative `NSETradingCalendar` (accounting for the Diwali Balipratipada exchange holiday on `2026-10-20` and weekends), each cohort's 5-session holding period is verified:

| Cohort | Entry Date ($T_0$) | $T+1$ | $T+2$ | $T+3$ | $T+4$ | $T+5$ Exit Date | Horizon Status | Prior Status | Phase 5.2.13 Final Status |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Cohort 0** | 2026-10-16 | 2026-10-19 | 2026-10-21 | 2026-10-22 | 2026-10-23 | 2026-10-26 | `MATURED` | `QUARANTINED` | `QUARANTINED` (0 Outcomes) |
| **Cohort 1** | 2026-10-19 | 2026-10-21 | 2026-10-22 | 2026-10-23 | 2026-10-26 | 2026-10-27 | `MATURED` | `SETTLED` | `SETTLED` (50 Outcomes) |
| **Cohort 2** | 2026-10-21 | 2026-10-22 | 2026-10-23 | 2026-10-26 | 2026-10-27 | 2026-10-28 | `MATURED` | `PENDING` | `SETTLED` (50 Outcomes) |
| **Cohort 3** | 2026-10-22 | 2026-10-23 | 2026-10-26 | 2026-10-27 | 2026-10-28 | 2026-10-29 | `MATURED` | `PENDING` | `SETTLED` (50 Outcomes) |
| **Cohort 4** | 2026-10-23 | 2026-10-26 | 2026-10-27 | 2026-10-28 | 2026-10-29 | 2026-10-30 | `MATURED` | `PENDING` | `SETTLED` (50 Outcomes) |
| **Cohort 5** | 2026-10-26 | 2026-10-27 | 2026-10-28 | 2026-10-29 | 2026-10-30 | 2026-11-02 | `MATURED` | `PENDING` | `SETTLED` (50 Outcomes) |
| **Cohort 6** | 2026-10-27 | 2026-10-28 | 2026-10-29 | 2026-10-30 | 2026-11-02 | 2026-11-03 | `MATURED` | `PENDING` | `SETTLED` (50 Outcomes) |

---

## 4. Market Data Provenance Chain

All observations supporting the settlement of Cohorts 2 through 6 derive from authentic 5-minute interval feeds:
- **Chunk 13:** Covered `2026-09-27` to `2026-10-22` (Entry for Cohorts 1, 2, 3; holding days $T+1, T+2$).
- **Chunk 14:** Covered `2026-10-23` to `2026-10-24` (Entry for Cohort 4; holding day $T+3$).
- **Chunk 15:** Covered `2026-10-25` to `2026-10-27` (Entry for Cohorts 5, 6; holding days $T+4, T+5$ for Cohort 1).
- **Chunk 16:** Covered `2026-10-28` to `2026-11-03` (Holding days and exits for Cohorts 2, 3, 4, 5, 6).

### Quality Verification Checklist
- [x] **Candle Count:** Exactly 75 5-minute candles per session per symbol across all 11 instruments (10 equities + NIFTY 50).
- [x] **Geometry:** $H \ge L$, $H \ge O$, $H \ge C$, $L \le O$, $L \le C$ strictly satisfied.
- [x] **Volume:** Traded shares verified $>1{,}000{,}000$ per day for all equities; zero synthetic volume multiplier applied.
- [x] **Corporate Actions:** Capital adjustment factor $k = 1.000000$ verified across all 10 equities (zero stock splits, bonuses, or dividends $>2\%$).

---

## 5. Summary of Settled Cohort Performance

Across all 300 settled prospective observations (representing the 10 liquid equities across 6 distinct market entry dates), realized market performance reflects an expanding market regime:
- Average realized equity return ($H=5\text{d}$ gross): $+1.25\%$
- Average net return (after 39 bps round-trip friction): $+0.86\%$
- Overall equity win rate (positive net return): $48.3\%$
- Downside event rate (holding period drawdown $> 1.5\%$): $75.0\%$

The performance, rank correlation, and risk calibration across the 5 candidate models are detailed in [PHASE5_2_13_STATISTICAL_METHOD_AUDIT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_13_STATISTICAL_METHOD_AUDIT.md).
