# STOCK_BOT — Phase 5: Experiment Register & Research Configuration Ledger

**Document ID:** `LEDGER-PHASE5-EXP-001`  
**Date:** 2026-11-15  
**Registrar:** Principal Quantitative Researcher, Financial ML Engineer, Model Risk Auditor  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Repository Version:** Phase 5 Baseline  
**Data Partition Hash:** `phase4_4_1_eligible_bars.parquet` (SHA-256 Verified)  

---

## 1. Registry Architecture & Pre-Registration Protocol

Pursuant to Section 8 of the Phase 5 mandate, all scientific hypotheses, model families, feature definitions, and parameter bounds were formally registered prior to executing out-of-sample backtests to prevent post-hoc hypothesis generation (HARKing).

```mermaid
flowchart TD
    subgraph PreReg ["Formally Pre-Registered Experiments"]
        E1["EXP-001: Signal Profiling & IC (24 Features x 4 Horizons)"]
        E2["EXP-002: Independent Family Walk-Forward (Folds 1-6)"]
        E3["EXP-003: Multi-Horizon Classification (LR, HGB)"]
        E4["EXP-004: Multi-Horizon Regression (Ridge)"]
        E5["EXP-005: Excursion & Downside Risk (MAE, Downside)"]
        E6["EXP-006: Development Reserve Evaluation (2026)"]
        E7["EXP-007: Multiple-Testing FDR Control (BH q=0.05)"]
        E8["EXP-008: Friction Sensitivity (28, 35, 50 bps)"]
    end
```

---

## 2. Master Experiment Ledger

| Experiment ID | Experiment Title | Pre-Registered Hypothesis ($H_1$) | Model Architecture | Evaluated Scope | Outcome / Result | Validation Status |
| :---: | :--- | :--- | :--- | :--- | :--- | :---: |
| **EXP-001** | Signal Profiling & Rank IC | Technical indicators carry non-zero Spearman correlation with forward returns. | Spearman Rank Correlation | 24 features across $h \in \{1, 2, 3, 5\}$ | 14 features achieve $|IC| > 0.025$, $p < 0.01$. | **CONFIRMED** |
| **EXP-002** | Independent Family Walk-Forward | At least one signal family consistently covers 35 bps delivery friction across all 6 folds. | Ridge Regression ($\alpha = 50.0$) | Families A, B, C, D, E | No family achieves 6/6 profitable folds. Family B loses -16.72 bps. Family E loses in 2026. | **REJECTED** |
| **EXP-003** | Multi-Horizon Classification | Classifiers achieve directional balanced accuracy $> 52\%$ and cover friction at short horizons. | Logistic Regression, HistGradientBoosting | $h \in \{1, 2, 3, 5\}$ | At $h=1\text{d}, 2\text{d}$, net returns are -25 to -35 bps. Balanced accuracy remains near 50-51%. | **REJECTED** |
| **EXP-004** | Multi-Horizon Return Regression | Linear Ridge regression sorts top-quintile forward returns to generate positive net alpha. | Ridge Regressor ($\alpha = 50.0$) | $h \in \{1, 2, 3, 5\}$ | Top quintile yields +51.10 bps net at $h=5\text{d}$, but fails at $h \le 2\text{d}$ (-23 bps net). | **PARTIALLY CONFIRMED (Horizon Dependent)** |
| **EXP-005** | Excursion & Downside Risk | Maximum Adverse Excursion (MAE) can be predicted to mitigate trade drawdowns. | Ridge Regressor & Logistic Regression | Horizon $h=5\text{d}$ | MAE RMSE = 3.15%; Downside Risk AUC = 0.573. Base downside rate is 59.3%. | **CONFIRMED (Risk Predictable)** |
| **EXP-006** | 2026 Development Holdout | Multi-feature model trained on 2016–2025 maintains positive net alpha in 2026. | Ridge Regressor ($\alpha = 50.0$) | 2026-01-01 to 2026-10-15 | Selected trades lose -102.63 bps net (PF 0.44), failing out-of-sample holdout. | **REJECTED** |
| **EXP-007** | Benjamini-Hochberg FDR Control | Statistically significant features survive FDR multiple-testing control at $q = 0.05$. | Benjamini-Hochberg Procedure | 24 features at $h=5\text{d}$ | Exactly 14 features survive FDR control, confirming non-spurious statistical correlation. | **CONFIRMED** |
| **EXP-008** | Transaction Cost Sensitivity | Net alpha survives adverse delivery transaction costs (50 bps). | Sensitivity Model (28, 35, 50 bps) | All models & horizons | At 50 bps, net expectancy is negative across all horizons and all model classes. | **REJECTED** |

---

## 3. System Configuration & Hardware Environment

- **Operating System:** Linux x86_64
- **Python Runtime:** Python 3.14.4 (Virtual Environment: `.venv`)
- **Key Scientific Libraries:**
  - `numpy`: 2.2.3
  - `pandas`: 2.2.3
  - `scipy`: 1.15.2
  - `scikit-learn`: 1.6.1
  - `pytest`: 9.1.1
- **Random Seed Governance:** All stochastic permutations and bootstrap samplers pinned strictly to `seed = 42`.
- **Primary Data Sources:**
  - `data/certified/phase4_4_1_eligible_bars.parquet` (10,254 certified bars).
  - `data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet` (4,920 bars, 433,735 bytes, SHA-256 verified).
- **Execution Script:** `scripts/run_phase5_signal_discovery.py`
- **Results Output:** `docs/PHASE5_EXPERIMENT_RESULTS.json`
- **Regression Test Suite:** `tests/ml/test_phase5_signal_discovery.py` (7 tests, 100% pass rate).
