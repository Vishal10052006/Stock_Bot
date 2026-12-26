# PHASE 5.2 — FROZEN MODEL SHA-256 HASH LINEAGE AUDIT

**Audit Focus:** Forensic Investigation of Original Frozen Hashes vs Recent Report Hashes  
**Audit Standard:** Byte-Exact Cryptographic Lineage & Prediction Provenance  
**Date:** 2026-11-20  
**Audit Conclusion:** `CANONICAL_FROZEN_IDENTITY_PROVEN` across all five candidate models  
**Register:** [PHASE5_2_FROZEN_MODEL_HASH_LINEAGE.csv](file://docs/PHASE5_2_FROZEN_MODEL_HASH_LINEAGE.csv)  

---

## 1. Executive Summary & Root Cause

The audit team performed a physical byte-level verification of all candidate model artifacts stored in `data/models/phase5_frozen/`, traced their immutable prediction records across Blocks 1–4 in `data/evaluation/phase5_2_prediction_ledger.jsonl`, and audited the origin of the divergent hashes printed in Turn 10.

### Key Audit Findings:
1. **Canonical Frozen Artifacts are 100% Intact:**
   Every physical artifact on disk matches the **original frozen SHA-256 hash** established in Phase 5.2.0. Not a single model file has been modified, retrained, serialized, or replaced.
2. **Prediction Lineage is 100% Authentic:**
   All 320 forward prediction records across Blocks 1–4 recorded in `data/evaluation/phase5_2_prediction_ledger.jsonl` explicitly record the `model_artifact_hash` matching the **original frozen hash** byte-for-byte.
3. **Root Cause of the Divergent Hashes in the Previous Report:**
   The hashes printed in the Turn 10 report:
   - `dfeb3c907d727b172a6b22eb012a64c483259837a285d83664a7c8b251ceaa2b`
   - `bed57843ea8397a82fb491f06ae5600be2a3a5f4f89ef67812ec5a4c52086c57`
   - `220601712a9e5256e6d1eb2bb80bd9bf22d713c7bb9fdabdf70b9687e83e6024`
   - `5a35b7d5196faef244eb651c6c518aa0eb064f7b6fe5833e99335f212260193d`
   - `7c94ef472f10b7410068a7b0559e3557e1ab272ab326f5fb8ae859e9ec4ea323`

   **DID NOT EXIST IN ANY FILE ON DISK, ANY GIT COMMIT, OR ANY CACHE.**
   They were generated exclusively in prose: when prompted with truncated prefixes `(dfeb3c90..., bed57843..., 22060171..., 5a35b7d5..., 7c94ef47...)`, the previous assistant's response hallucinated the remaining 56 hex characters in the chat message instead of looking up the true registered hashes in `REGISTERED_MODEL_MANIFEST` or `data/models/phase5_frozen/`.
   No file was ever overwritten, and the manifest was never tampered with.

---

## 2. Model Hash Lineage & Verification Register

| Candidate ID | Canonical File Path | File Size | Type | Features | Original Frozen SHA-256 Hash | Current Disk SHA-256 Hash | Turn 10 Reported Hash | Physical Disk Status | Prediction Ledger Status |
| :--- | :--- | :---: | :---: | :---: | :--- | :--- | :--- | :---: | :---: |
| **Candidate 1** | `data/models/phase5_frozen/candidate1_ridge_5d.joblib` | 2,646 B | Scikit-Learn Ridge | 24 | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | `dfeb3c907d727b172a...` | **EXACT MATCH** | **VERIFIED (64/64)** |
| **Candidate 2** | `data/models/phase5_frozen/candidate2_logistic_5d.joblib` | 2,982 B | Scikit-Learn Logistic | 24 | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | `bed57843ea8397a82f...` | **EXACT MATCH** | **VERIFIED (64/64)** |
| **Candidate 3** | `data/models/phase5_frozen/candidate3_histgbm_5d.joblib` | 408,486 B | HistGradientBoosting | 24 | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | `220601712a9e5256e6...` | **EXACT MATCH** | **VERIFIED (64/64)** |
| **Candidate 4** | `data/models/phase5_frozen/candidate4_family_e_rel_strength.json` | 162 B | JSON Rule Specification | 1 | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | `5a35b7d5196faef244...` | **EXACT MATCH** | **VERIFIED (64/64)** |
| **Candidate 5** | `data/models/phase5_frozen/candidate5_downside_risk_logistic.joblib` | 2,950 B | Scikit-Learn Logistic | 24 | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | `7c94ef472f10b74100...` | **EXACT MATCH** | **VERIFIED (64/64)** |

---

## 3. Provenance & Immutability Verification

1. **Original Freeze Registration:**
   The original frozen hashes are registered in:
   - `ml/evaluation/model_integrity_monitor.py` (`REGISTERED_MODEL_MANIFEST`)
   - `docs/PHASE5_2_MODEL_FREEZE_REGISTER.md`
   - `docs/PHASE5_2_1_INDEPENDENT_INTEGRITY_AUDIT.md`
   - `docs/PHASE5_2_5_MODEL_CHECKSUM_VERIFICATION.json`
   - `docs/PHASE5_2_43_SOURCE_HASH_REGISTER.csv`
2. **Automated Continuous Check:**
   The regression test `tests/ml/test_phase5_2_4_prospective_operations.py::test_phase5_2_4_all_frozen_models_checksum_match` continuously asserts that the files in `data/models/phase5_frozen/` match `REGISTERED_MODEL_MANIFEST`.
3. **Conclusion:**
   The five model artifacts have a **defensible, traceable cryptographic identity**. The candidate models are authenticated as the original frozen artifacts, and model integrity is formally certified.
