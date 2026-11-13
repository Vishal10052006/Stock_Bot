# STOCK_BOT — C5 vs C6 PAIRED SESSION COMPARISON REPORT
## Statistical Rigor, Preserved Tied Sessions & Block-Bootstrap Analysis

**Document ID:** `DOC-STAT-C5-C6-PAIRED-COMPARISON-V2`  
**Classification:** Inferential Statistics & Multiple Testing Governance  
**Author:** Principal Quantitative Researcher, CTO & Senior Algorithmic Trading Systems Engineer  

---

## 1. PAIRED COMPARISON METHODOLOGY

To isolate strategy edge from common daily market variance, candidate performance is evaluated pairwise per session:
`Delta_s = R_{s, C6} - R_{s, C5}`

- **Tied Sessions (Delta_s = 0.0R):** Sessions where both candidates took identical trades or neither traded. **Tied sessions must NOT be discarded**, as discarding them artificially inflates significance.
- **Non-Tied Sessions (Delta_s != 0.0R):** Sessions where C6's regime filter diverged from C5.

---

## 2. EMPIRICAL SESSION-LEVEL COMPARISON TABLE

| Session Date | C5 Net R | C6 Net R | Paired Delta (R) | Outcome Classification |
| :--- | :---: | :---: | :---: | :--- |
| `2026-08-03` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-08-04` | +0.51R | +0.00R | **-0.5054R** | C6 UNDERPERFORMED |
| `2026-08-05` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-08-06` | -0.73R | -0.73R | **+0.0000R** | TIED (0.00R) |
| `2026-08-07` | -0.87R | -0.87R | **+0.0000R** | TIED (0.00R) |
| `2026-08-10` | -0.27R | -0.27R | **+0.0000R** | TIED (0.00R) |
| `2026-08-11` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-08-12` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-08-13` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-08-14` | +6.04R | +6.04R | **+0.0000R** | TIED (0.00R) |
| `2026-08-17` | +0.28R | +0.28R | **+0.0000R** | TIED (0.00R) |
| `2026-08-18` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-08-19` | +0.14R | +0.00R | **-0.1350R** | C6 UNDERPERFORMED |
| `2026-08-20` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-08-21` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-08-24` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-08-25` | -0.61R | -0.61R | **+0.0000R** | TIED (0.00R) |
| `2026-08-26` | -0.22R | -0.22R | **+0.0000R** | TIED (0.00R) |
| `2026-08-27` | -2.56R | +0.00R | **+2.5571R** | C6 OUTPERFORMED |
| `2026-08-28` | +0.26R | +0.26R | **+0.0000R** | TIED (0.00R) |
| `2026-08-31` | -0.72R | +0.00R | **+0.7207R** | C6 OUTPERFORMED |
| `2026-09-01` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-09-02` | -0.21R | -0.21R | **+0.0000R** | TIED (0.00R) |
| `2026-09-03` | -0.61R | +0.00R | **+0.6130R** | C6 OUTPERFORMED |
| `2026-09-04` | +0.15R | +0.15R | **+0.0000R** | TIED (0.00R) |
| `2026-09-07` | -0.26R | +0.00R | **+0.2605R** | C6 OUTPERFORMED |
| `2026-09-08` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
| `2026-09-09` | -0.62R | -0.62R | **+0.0000R** | TIED (0.00R) |
| `2026-09-10` | -0.73R | -0.73R | **+0.0000R** | TIED (0.00R) |
| `2026-09-11` | +5.13R | +5.13R | **+0.0000R** | TIED (0.00R) |
| `2026-09-15` | +0.00R | +0.00R | **+0.0000R** | TIED (0.00R) |
---

## 3. STATISTICAL HYPOTHESIS TESTING SUMMARY

```
========================================================================================
Test Metric / Procedure                 | Full Sample (N=31)     | Non-Tied Sample (n=6)
----------------------------------------------------------------------------------------
Total Sessions                          | 31                     | 6
Tied Sessions (Delta = 0.0R)            | 25 (80.65%)            | 0 (Excluded)
C6 Outperformed Sessions                | 4 (12.90%)             | 4 (66.67%)
C6 Underperformed Sessions              | 2 ( 6.45%)             | 2 (33.33%)
Cumulative Net Delta                    | ++3.5109R             | ++3.5109R
Mean Paired Difference (per session)    | ++0.1133R             | ++0.5852R
----------------------------------------------------------------------------------------
Paired t-test t-statistic               | 1.2716                 | 1.6371
Paired t-test p-value (one-sided)       | p = 0.1067               | p = 0.0812
Wilcoxon Signed-Rank Test Statistic     | W = 4.0                   | W = 4.0
Wilcoxon p-value (one-sided)            | p = 0.1094               | p = 0.1094
Block-Bootstrap 95% Mean CI             | [-0.0158R, +0.3305R] | [-0.0691R, +1.4783R]
P(Delta <= 0) Under Bootstrap           | 5.57%                  | 5.49%
========================================================================================
```

---

## 4. SCIENTIFIC CONCLUSION & DECISION RULE

1. **Why Statistical Superiority Cannot Be Claimed Yet:**
   In the full paired sample ($N=31$), 80.65% of sessions are tied. The paired t-test yields p = 0.1067 > 0.05 and the block bootstrap CI spans zero ([-0.0158R, +0.3305R]). Discarding tied sessions yields p = 0.0812 > 0.05.
2. **Defensible Path to Promotion:**
   Statistical superiority can only be certified after at least 30 genuinely prospective shadow sessions post-deployment demonstrate sustained alpha with p < 0.05.
