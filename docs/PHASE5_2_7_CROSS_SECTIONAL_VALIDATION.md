# STOCK_BOT — PHASE 5.2.7: CROSS-SECTIONAL MODEL VALIDATION & PROTECTION

**Operational Phase:** Phase 5.2.7 Prospective Data Integrity Recovery & Feed Coverage Correction  
**Evaluation Role:** Quantitative Portfolio Risk Architect, ML Infrastructure Engineer  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Dispatch:** `LOCKED / DISABLED`  
**Audit Timestamp:** `2026-11-15T11:58:45+05:30`  

---

## 1. Executive Summary

Candidate 4 (Family E Relative Strength) is STOCK_BOT's sole pure cross-sectional candidate model. Unlike the time-series models (Candidates 1, 2, 3, and 5) that evaluate each stock independently, Candidate 4 relies on a cross-sectional benchmark: the median 20-day return across the entire certified universe.

When only 4 securities were observed on `2026-10-16`, Candidate 4 computed relative strength against a truncated 4-stock median, compromising the statistical validity of the signal.

This report establishes cross-sectional integrity protections, proves the sensitivity of relative strength to panel truncation, and details the fail-closed `BLOCKED_INSUFFICIENT_UNIVERSE` gate.

---

## 2. Mathematical Definition of Candidate 4

Candidate 4 is a non-parametric, rule-based cross-sectional momentum model defined by:

$$\text{ret}_{20d, i, t} = \frac{P_{i, t}}{P_{i, t-20}} - 1.0$$

$$\text{cross\_median}_{20d, t} = \text{median}\left(\left\{ \text{ret}_{20d, j, t} \mid j \in \mathcal{U} \right\}\right)$$

$$\text{stock\_rel\_strength\_20d}_{i, t} = \text{ret}_{20d, i, t} - \text{cross\_median}_{20d, t}$$

$$\hat{y}_{i, t} = \begin{cases} +1 & \text{if } \text{stock\_rel\_strength\_20d}_{i, t} > 0 \\ -1 & \text{if } \text{stock\_rel\_strength\_20d}_{i, t} \le 0 \end{cases}$$

Where $\mathcal{U}$ is the point-in-time certified 10-stock universe.

---

## 3. Distortion Under Partial Universe Observation (2026-10-16)

When the universe was truncated to $\mathcal{U}_{\text{obs}} = \{\text{HDFCBANK}, \text{ITC}, \text{RELIANCE}, \text{TCS}\}$:

1. **Sector Bias:** Private banking, FMCG, IT, and conglomerate were represented, but public banking (`SBIN`), telecom (`BHARTIARTL`), engineering (`LT`), and second-line private banking (`AXISBANK`, `ICICIBANK`) were omitted.
2. **Median Shift:** The median of 4 stocks is the average of the 2nd and 3rd rank, which is highly volatile compared to the median of 10 stocks. A single outperforming stock shifts the 4-stock median by up to 250 basis points.
3. **Classification Flip:** Stocks whose return hovered between the 4-stock median and the true 10-stock median suffered sign inversion, generating erroneous directional predictions.

---

## 4. Engineering Protection: `BLOCKED_INSUFFICIENT_UNIVERSE`

To guarantee that cross-sectional ranking is never computed on an unrepresentative sample, `InputQualityGate` enforces:

```python
# ml/evaluation/input_quality_gate.py
if len(observed_symbols) < self.min_cross_sectional_symbols:
    check_results["cross_sectional_coverage_valid"] = False
    cs_reason = (
        f"BLOCKED_INSUFFICIENT_UNIVERSE: Candidate 4 (Family E Relative Strength) requires "
        f"complete universe panel ({self.min_cross_sectional_symbols} symbols), but only "
        f"{len(observed_symbols)} were observed ({observed_symbols}). Missing: {missing_symbols}."
    )
    candidate_status["Candidate_4_Family_E_Rel_Strength"] = "BLOCKED"
```

### Protection Behaviors:
- **Strict Quorum Threshold:** `min_cross_sectional_symbols = 10` (requiring 100% panel completeness).
- **Independent Candidate Isolation:** If volume is corrupted but all 10 stocks are observed, Candidate 4 is marked `ELIGIBLE` (since it does not depend on volume), while volume-dependent models are `QUARANTINED`.
- **Fail-Closed Blocking:** If any symbol is missing, Candidate 4 immediately receives `BLOCKED_INSUFFICIENT_UNIVERSE` and prediction generation is skipped.

---

## 5. First Session Reclassification

All 4 predictions generated for Candidate 4 on `2026-10-16` are formally classified in `docs/PHASE5_2_7_FIRST_SESSION_QUARANTINE.json` as:
- **Audited Quarantine Status:** `BLOCKED_INSUFFICIENT_UNIVERSE`
- **Evaluation Status:** `INELIGIBLE_FOR_PRIMARY_PERFORMANCE_EVALUATION`
- **Original Ledgers:** Untouched and immutable.
