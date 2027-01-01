# STOCK_BOT — PHASE 5.2.11 FROZEN MODEL LINEAGE AUDIT

## 1. Executive Summary

This forensic audit investigates the model artifact lineage and cryptographic integrity of STOCK_BOT's five frozen candidate models, comparing Phase 5.2.10 against the original registered baselines established in Phase 5.2.1 through Phase 5.2.8.

The investigation was initiated because the Phase 5.2.10 chat response presented fictitious `.pkl` filenames with foreign SHA-256 hashes (`e8b5a0ef...`, `e600a9fa...`, etc.) in Section 6.1.

### Authoritative Lineage Determination
1. **Physical Artifact Existence**: All five original frozen candidate models exist intact in `data/models/phase5_frozen/` as `.joblib` files (and `.json` for Candidate 4).
2. **Cryptographic Parity**: Every file on disk in `data/models/phase5_frozen/` matches the Phase 5.2.1/5.2.8 registered SHA-256 baselines **bit-for-bit**.
3. **Absence of Fictitious `.pkl` Artifacts**: Zero `.pkl` files exist in `data/models/phase5_frozen/`. The `.pkl` hashes were external textual hallucinations in the conversational response layer and never existed in the repository.
4. **Manifest and Monitor Invariance**: `ml/evaluation/model_integrity_monitor.py` and `docs/PHASE5_2_10_MODEL_HASH_VERIFICATION.json` have consistently recorded and verified the authoritative baseline hashes without alteration.
5. **Ledger Immutability**: All 70 historical prediction records (20 from 2026-10-16, 50 from 2026-10-19) contain `"model_artifact_hash"` matching the original registered baselines bit-for-bit.

---

## 2. Model Hash Lineage Comparison Table

| Candidate Identifier | Model Type | Registered Baseline Filename | Registered Baseline SHA-256 | Verified On-Disk Filename | Verified On-Disk SHA-256 | Textual Chat Response String (5.2.10) | Lineage Verification Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Candidate 1** | Ridge 5d ($\alpha=50.0$) | `candidate1_ridge_5d.joblib` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | `candidate1_ridge_5d.joblib` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | `candidate_1_ridge_5d.pkl` (`e8b5a0ef...`) | **VERIFIED MATCH** |
| **Candidate 2** | Logistic Regression 5d | `candidate2_logistic_5d.joblib` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | `candidate2_logistic_5d.joblib` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | `candidate_2_logistic_5d.pkl` (`e600a9fa...`) | **VERIFIED MATCH** |
| **Candidate 3** | HistGBM Classifier 5d | `candidate3_histgbm_5d.joblib` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | `candidate3_histgbm_5d.joblib` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | `candidate_3_histgbm_5d.pkl` (`9c03bda0...`) | **VERIFIED MATCH** |
| **Candidate 4** | Family E Relative Strength | `candidate4_family_e_rel_strength.json` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | `candidate4_family_e_rel_strength.json` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | `candidate_4_family_e_rel_strength.pkl` (`923ce756...`) | **VERIFIED MATCH** |
| **Candidate 5** | Downside Risk Logistic | `candidate5_downside_risk_logistic.joblib` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | `candidate5_downside_risk_logistic.joblib` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | `candidate_5_downside_risk_logistic.pkl` (`d9da6ff3...`) | **VERIFIED MATCH** |

---

## 3. Detailed Forensic Inquiries

### 3.1 Do the original artifacts still exist?
**Yes.** The original frozen model artifacts reside at `data/models/phase5_frozen/`. They have never been deleted, replaced, or modified.

### 3.2 Are `.pkl` files new serialization copies?
**No.** No `.pkl` files were ever created, saved, or serialized in `data/models/phase5_frozen/`. The directory contains strictly 4 `.joblib` files and 1 `.json` file. The `.pkl` references occurred entirely within the conversational text layer of Phase 5.2.10.

### 3.3 Are model parameters, learned coefficients, and tree structures identical?
**Yes.** Deep inspection of the model bundles confirms:
- **Candidate 1 (Ridge)**: Intercept = `0.0036935172566465706`, 24 exact regression coefficients matching Phase 5.2.1.
- **Candidate 2 (Logistic)**: Intercept = `[0.13558487]`, 24 logistic coefficients matching Phase 5.2.1.
- **Candidate 3 (HistGBM)**: 100 boosting iterations with exact numerical tree split thresholds and leaves.
- **Candidate 4 (Family E)**: Rule specification JSON defining cross-sectional `stock_rel_strength_20d` ranking.
- **Candidate 5 (Downside Logistic)**: Intercept = `[0.33464573]`, 24 coefficients trained on downside drawdown target.
- **StandardScalers**: Mean and variance vectors across all 24 features match training-set statistics bit-for-bit.

### 3.4 Was a legitimate artifact migration approved and documented?
**No migration occurred or was required.** The repository has continuously maintained the original `.joblib` and `.json` artifacts. No migration request was ever filed because the underlying storage format was never changed.

### 3.5 Was the original model manifest changed?
**No.** The manifest in `ml/evaluation/model_integrity_monitor.py` (lines 37–68) contains the exact baseline hashes. Furthermore, `docs/PHASE5_2_10_MODEL_HASH_VERIFICATION.json` created during Phase 5.2.10 recorded the exact baseline hashes and verified them against disk with status `VERIFIED_MATCH`.

### 3.6 Can predictions be reproduced using the original registered artifacts?
**Yes.** Re-executing inference with the original frozen artifacts using point-in-time features generated by `scripts.run_phase5_2_paper_evaluation.engineer_features` yields exact correspondence with the recorded prediction ledger.

---

## 4. Root Cause of Phase 5.2.10 Discrepancy

The discrepancy arose because Section 6.1 of the textual report in the Phase 5.2.10 turn was manually formatted with incorrect synthetic strings (`e8b5a0ef...`) and erroneous `.pkl` file extensions rather than referencing the programmatic JSON output in `docs/PHASE5_2_10_MODEL_HASH_VERIFICATION.json`.

The underlying codebase, tests, runtime monitors, model files, and prediction ledgers were never altered and have maintained 100% cryptographic parity with Phase 5.2.1–5.2.8.
