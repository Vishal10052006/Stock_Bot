# Phase 5.2: Model Freeze Register & Cryptographic Integrity Manifest

**Document Version:** 1.0.0  
**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Execution Timestamp:** 2026-11-15T10:17:40+05:30  
**Directory:** [data/models/phase5_frozen/](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/models/phase5_frozen/)  

---

## 1. Governance & Freeze Policy

In accordance with quantitative research governance and model audit requirements:
- All candidate model architectures, hyperparameters, feature transformations, and decision logic evaluated in Phase 5.2 are **permanently frozen**.
- **Prohibitions:**
  1. No retraining or online parameter updates.
  2. No hyperparameter tuning or regularizer adjustment.
  3. No post-hoc modification of decision thresholds.
  4. No ensembling or model blending.
  5. No retrospective feature re-engineering.
- **Verification Rule:** Before generating any prospective prediction, the evaluation engine verifies the SHA-256 hash of the serialized model artifact against the hashes registered below. Any checksum mismatch triggers immediate execution abort.

---

## 2. Cryptographic Model Artifact Manifest

| Candidate Identifier | Artifact Filename | Model Architecture | Cryptographic SHA-256 Checksum |
| :--- | :--- | :--- | :--- |
| **Candidate 1: Ridge 5d** | `candidate1_ridge_5d.joblib` | `Ridge(alpha=50.0)` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` |
| **Candidate 2: Logistic 5d** | `candidate2_logistic_5d.joblib` | `LogisticRegression(C=1.0)` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` |
| **Candidate 3: HistGBM 5d** | `candidate3_histgbm_5d.joblib` | `HistGradientBoosting(max_iter=100)` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` |
| **Candidate 4: Family E RS** | `candidate4_family_e_rel_strength.json` | `RuleBased_CrossSectional_RS` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` |
| **Candidate 5: Downside Risk** | `candidate5_downside_risk_logistic.joblib` | `LogisticRegression(C=1.0)` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` |

---

## 3. Canonical Feature Universe (24 Frozen Features)

All machine learning models consume the identical 24 engineered features scaled via a frozen `StandardScaler` fitted strictly on training data ($\le \text{2018-12-31}$):

```json
[
  "price_to_sma20",
  "price_to_sma50",
  "sma20_sma50_ratio",
  "ret_1d",
  "ret_3d",
  "ret_5d",
  "ret_10d",
  "ret_20d",
  "trend_persistence_10d",
  "rsi_14",
  "rsi_7",
  "z_score_20",
  "bb_pct_b",
  "ret_3d_zscore",
  "rel_vol_20",
  "vol_expansion",
  "vol_capitulation",
  "obv_slope_5d",
  "atr_14_pct",
  "realized_vol_20d",
  "vol_ratio_20_50",
  "bb_bandwidth",
  "stock_rel_strength_20d",
  "market_breadth_sma50"
]
```

### Feature Construction Rules:
- **Price Ratios:** Scaled relative to the respective rolling simple moving averages.
- **Oscillators:** Standard Wilder RSI (7 and 14 periods), Bollinger $\%B$, and rolling standard deviation $Z$-scores.
- **Volume Metrics:** Normalized relative to 20-day moving average volume.
- **Cross-Sectional Metrics:** Trailing 20-day return relative to the contemporaneous universe median; market breadth defined as the fraction of universe stocks trading above their 50-day moving average.
- **Point-in-Time Constraint:** All rolling windows are calculated strictly using data up to day $T$. Forward labels ($fwd\_ret\_5d$, $y\_dir\_5d$, $mae\_5d$) are quarantined and never exposed to the feature pipeline.

---

## 4. Frozen Target Definitions

1. **Forward Return Target ($h=5\text{d}$):**
   $$R_{5d} = \frac{\text{Close}_{T+5}}{\text{Close}_{T}} - 1.0$$
2. **Directional Target ($h=5\text{d}$):**
   $$Y_{\text{dir}} = \mathbb{I}(R_{5d} > 0)$$
3. **Downside Risk Exceedance Target ($h=5\text{d}$):**
   $$Y_{\text{down}} = \mathbb{I}\left(\min_{1 \le t \le 5} \frac{\text{Low}_{T+t} - \text{Close}_{T}}{\text{Close}_{T}} \le -0.015\right)$$

---

## 5. Certification Sign-Off

The models listed above represent the definitive benchmark candidates for prospective evaluation. Any modification of model weights, code, or serialization files requires the creation of an entirely new evaluation phase and register.
