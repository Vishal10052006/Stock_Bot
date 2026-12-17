# STOCK_BOT — Unified Reliability, Prediction Quality & Operational Monitoring System

**Version:** 3.2.0  
**Date:** Monday, November 2, 2026  
**Status:** IMPLEMENTATION_COMPLETE | AWAITING_OPERATOR_ACTION  
**Review Authority:** `OBSERVATION_ONLY`  
**Live Broker Order Submission:** `LOCKED (0 orders placed)`  
**Baseline Risk Configuration:** `RiskConfig(allow_resize=False)` (Frozen)  
**Holdout Partition 4:** `SEALED_PRISTINE (0 accesses)`  

---

## 1. Executive Architecture Overview

The STOCK_BOT reliability and monitoring infrastructure has been upgraded into a production-grade, unified monitoring and qualification system. Built strictly on existing engines and contracts, the system continuously assesses six foundational dimensions:

1. **Trading System Reliability:** Broker containment, pipeline crash prevention, cash reconciliation, timestamp monotonicity, and risk preflight sanity.
2. **Prediction Reliability:** Overall and stratified accuracy (symbol, timeframe, horizon, regime), multiclass Brier score vs. uninformative prior baseline, Expected Calibration Error (ECE) across 10 calibration bins, directional accuracy preserving neutral `NO_EDGE`, and Population Stability Index (PSI) drift monitoring.
3. **Market Data Quality:** Symbol-level data freshness (`LIVE`, `DELAYED`, `STALE`, `MISSING`, `INVALID`), missing candle detection against NSE trading hours (09:15–15:30 IST), deterministic deduplication keys, out-of-order event tracking, feed latency percentiles (P50, P95, P99, Max), and a composite data quality score.
4. **Operational Reliability:** Subsystem availability across 10 critical operational services, Mean Time to Recovery (MTTR) calculation, failure frequency tracking, and 5-stage incident lifecycle management.
5. **Risk and Execution Safety:** Continuous verification of non-negotiable safety invariants (live broker lock, sizing frozen, holdout sealed, zero unauthorized broker orders).
6. **Controlled Observation Qualification:** Strict 15-dimension session qualification protocol, separation of evaluated ($n=3$) vs. pending ($n=1$) sessions, streak tracking ($0/3$), and bar completeness derivation ($385 / 1125$).

---

## 2. Metric Governance & Statistical Discipline

Statistical validity is strictly enforced in `trading/observation/metric_governance.py`:

- **Wilson 95% Confidence Intervals:** Applied exclusively to binomial proportions representing independent Bernoulli trials (e.g. Session Success Rate, Market Bar Completeness).
- **Sequence Streaks:** The consecutive qualified streak ($0/3$) is a run-length stopping-time metric. Computing a binomial confidence interval on a streak is mathematically invalid, so `confidence_interval_95: None` is explicitly enforced.
- **Continuous Metrics:** Latencies, MTTR, Brier scores, and calibration error distributions do not use Wilson score intervals.
- **Honest Sample Size Handling:** Metrics evaluated on samples below `min_sample_required` (e.g., $< 30$ predictions for accuracy/ECE) report `INSUFFICIENT_DATA` rather than claiming a false `PASS`.

---

## 3. Subsystem Implementation Map

| Subsystem Module | File Path | Primary Responsibilities |
| :--- | :--- | :--- |
| **Metric Governance** | `trading/observation/metric_governance.py` | Catalog definitions, formulas, sample size gates, Wilson CI computation. |
| **Prediction Reliability** | `trading/observation/prediction_metrics.py` | Accuracy, Brier score, ECE calibration bins, directional accuracy, PSI drift. |
| **Market Data Quality** | `trading/observation/data_quality.py` | Symbol freshness, missing candles, deduplication, latency distribution, composite score. |
| **Operational Reliability** | `trading/observation/operational_metrics.py` | 10-service availability, MTTR, recovery duration, incident lifecycle tracking. |
| **Alerting & Human Review** | `trading/observation/alerting.py` | Typed operational alerts, human approval boundaries, safety context. |
| **Unified Orchestrator** | `trading/observation/unified_monitoring.py` | Central workspace synthesis consumed by desktop read models and REST endpoints. |
| **Desktop Integration** | `desktop/read_models.py`, `desktop/server.py`, `desktop/index.html` | Unified workspace payload, REST API endpoints, and red/yellow/black dashboard view. |

---

## 4. Key Formulas & Derivations

### 4.1 Market Bar Completeness Denominator ($1125$ Bars)
$$\text{Expected Bars} = 3 \text{ evaluated sessions} \times 75 \text{ bars/session} \times 5 \text{ universe symbols} = 1125 \text{ bars}$$
- **Evaluated Bars Received:** Session 1 ($375$) + Session 2 ($10$) + Session 3 ($0$) $= 385$ bars ($34.22\%$).
- **Session 4 (`SESSION-20261102-STAGE-B`):** Held `PENDING_EXECUTION` awaiting operator IP allowlist, properly excluded from the evaluated denominator.

### 4.2 Multiclass Brier Score
$$\text{Brier Score} = \frac{1}{N} \sum_{i=1}^N \sum_{k=1}^K (p_{ik} - y_{ik})^2$$
- Evaluated against canonical uninformative prior baseline ($K=3 \implies \text{Baseline} = 2/3 \approx 0.6667$).

### 4.3 Expected Calibration Error (ECE)
$$\text{ECE} = \sum_{b=1}^B \frac{|B_b|}{N} |\text{acc}(B_b) - \text{conf}(B_b)|$$
- Binned into 10 uniform intervals across confidence $[0.0, 1.0]$.

### 4.4 Composite Data Quality Score
$$\text{Score} = 100 \times \left(0.40 \times \text{FreshnessRate} + 0.30 \times \text{CompletenessRate} + 0.15 \times \text{DeduplicationRate} + 0.15 \times \text{LatencyComplianceRate}\right)$$

### 4.5 Population Stability Index (PSI) Drift
$$\text{PSI} = \sum_{b=1}^B (P_{\text{actual}, b} - P_{\text{reference}, b}) \times \ln\left(\frac{P_{\text{actual}, b}}{P_{\text{reference}, b}}\right)$$
- $\text{PSI} < 0.10 \implies \text{Stable}$; $0.10 \le \text{PSI} < 0.20 \implies \text{Moderate Drift}$; $\text{PSI} \ge 0.20 \implies \text{Significant Drift (Alert)}$.

---

## 5. Verification & Test Evidence

All 70 dedicated tests across 5 test suites pass with 100% success:
- `tests/observation/test_controlled_observation_qualification.py`: 46 passed.
- `tests/observation/test_metric_governance.py`: 6 passed.
- `tests/observation/test_prediction_reliability.py`: 6 passed.
- `tests/observation/test_market_data_quality.py`: 4 passed.
- `tests/observation/test_operational_reliability.py`: 4 passed.
- `tests/observation/test_unified_monitoring_system.py`: 4 passed.
- Full release gate pipeline (`scripts/run_release_gate.py`): PASS across all 7 gates (SHA-256: `1889b606...`).

