# STOCK_BOT — MODEL GOVERNANCE & PROMOTION CHARTER
**Document Identifier:** `GOV-MODEL-CHARTER-2026-V1`  
**Governance Authority:** Project Owner Exclusive Sign-Off Required  
**Execution Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Production Model & Candidate Inventory

```
+----------------------------------------------------------------------------------------------------+
|                                    ACTIVE PRODUCTION CHAMPION                                      |
|                                       `v2.5-prod-champion`                                         |
|  Status: LOCKED AND IMMUTABLE                                                                      |
|  Enforcement: Inviolable code lock; cannot be replaced or retrained autonomously                   |
+----------------------------------------------------------------------------------------------------+
                                                  │
                 ┌────────────────────────────────┼────────────────────────────────┐
                 ▼                                ▼                                ▼
+--------------------------------+ +-------------------------------+ +-------------------------------+
|         CANDIDATE C5           | |         CANDIDATE C6          | |         CANDIDATE C9          |
|    (Frozen Benchmark Spec)     | | (Primary Active Challenger)   | |  (Experimental Challenger)    |
| Status: FROZEN CONTROL         | | Status: PROSPECTIVE SOAK      | | Status: SILENT OBSERVATION    |
| Historical Trades: 62          | | Historical Trades: 41         | | Historical Trades: 13         |
| Historical Net R: +4.0887R     | | Historical Net R: +7.5996R    | | Historical Net R: +6.3670R    |
| Prospective Goal: Baseline Ref | | Prospective Goal: 30 Sessions | | Prospective Goal: 50 Trades   |
| Current Counter: 31 Sessions   | | Current Counter: 0 / 30       | | Current Counter: 0 / 50       |
+--------------------------------+ +-------------------------------+ +-------------------------------+
```

---

## 2. Inviolable Governance Principles

1. **Production Champion Immutability:**
   - `v2.5-prod-champion` is locked.
   - No autonomous algorithm, agent, workflow, or optimization process is permitted to alter the champion model weights, parameters, or configurations.
2. **Strict Prohibition of Autonomous Promotion:**
   - Model promotion requires manual, explicit owner approval after all prospective criteria are certified by independent audits.
3. **No Automatic Strategy Retraining on Losses:**
   - A losing trade is analyzed through the error investigation bridge to identify whether the cause was normal probabilistic variance, data glitch, or strategy invalidation.
   - Models are **never** retrained immediately following losing trades (preventing overfitting to recent market noise).
4. **Prospective Evidence Sanctity:**
   - Historical backtests, synthetic market fixtures, walk-forward replays, and pre-deployment logs **never** count toward prospective milestones.
   - Only prospective, real-time, uninterrupted sessions observing the live cash market qualify.

---

## 3. Challenger Promotion Gate Criteria

### Candidate C6 Promotion Requirements:
To be eligible for governance review for promotion over `v2.5-prod-champion`, Candidate C6 must satisfy ALL of the following:
1. **Sample Size:** Complete at least **30 qualifying prospective sessions** ($\ge 95\%$ candle completeness per session).
2. **Positive Out-of-Sample Expectancy:** Demonstrate positive cumulative net return ($E[R] > 0$) after deducting full friction ($14\text{ bps}$) and adverse slippage ($4\text{ bps}$).
3. **Statistically Defensible Superiority over C5:**
   - Paired one-sided $t$-test $p$-value $< 0.05$.
   - Wilcoxon signed-rank test $p$-value $< 0.05$.
   - 95% block-bootstrap confidence interval strictly bounded above zero ($CI_{\text{lower}} > 0.00R$).
4. **Drawdown Boundary:** Maximum prospective drawdown must not exceed $1.5 \times$ historical benchmark drawdown.
5. **Parity Audit:** 100% compliance on point-in-time candidate parity records with zero input discrepancy across candidates.

### Current Challenger Status:
- **Completed Qualifying Prospective Sessions:** **0 / 30** (0.0%).
- **Promotion Status:** **STRICTLY BLOCKED**.

### Candidate C9 Promotion Requirements:
- Complete at least **50 qualifying prospective trades** during silent observation.
- Current trades accumulated: **0 / 50** (0.0%).
- **Promotion Status:** **STRICTLY BLOCKED**.

---

## 4. Controlled Model Evolution Lifecycle

```
[Observation]
     │
     ▼
[Error Investigation] ──> Categorize: Variance | Data Error | Prediction Failure | Risk Failure
     │
     ▼
[Hypothesis Formulation] ──> Falsifiable rule with quantifiable success metrics
     │
     ▼
[Candidate Experiment] ──> Isolated sandbox evaluation; non-mutating
     │
     ▼
[Walk-Forward Validation] ──> Out-of-sample chronological backtest
     │
     ▼
[Prospective Soak] ──> 30 qualifying live market sessions
     │
     ▼
[Governance Review] ──> Authoritative statistical audit report
     │
     ▼
[Owner Sign-Off] ──> Manual promotion by Project Owner only
```
