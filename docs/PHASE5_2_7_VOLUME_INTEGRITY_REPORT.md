# STOCK_BOT — PHASE 5.2.7: VOLUME INTEGRITY & PROXY ERADICATION REPORT

**Operational Phase:** Phase 5.2.7 Prospective Data Integrity Recovery & Feed Coverage Correction  
**Evaluation Role:** Quantitative Data Quality Engineer, Market Data Architect  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Dispatch:** `LOCKED / DISABLED`  
**Audit Timestamp:** `2026-11-15T11:58:15+05:30`  

---

## 1. Executive Summary

Phase 5.2.6 identified a uniform volume anomaly where all observed securities on `2026-10-16` shared an identical volume figure of `2,535,000`. This report details the forensic diagnosis, the elimination of the synthetic multiplier, the verification of authentic exchange traded volume, and the automated gating preventing future contamination.

---

## 2. Forensic Diagnosis: The 2,535,000 Multiplier

In `scripts/run_phase5_2_4_daily_observation.py` (legacy lines 47–63):
```python
# Legacy ingestion snippet:
rows.append({
    "date": pd.Timestamp(session_date),
    "symbol": sym,
    "open": float(p_list[0]),
    "high": float(max(p_list)),
    "low": float(min(p_list)),
    "close": float(p_list[-1]),
    "volume": int(len(p_list) * 1000),  # <--- SYNTHETIC PROXY MULTIPLIER
})
```
- In high-frequency shadow execution session `V1_11_3_FULL_DAY_SHADOW_20261016`, exactly $2,535$ execution cycles were recorded.
- For each security, the price list contained $2,535$ tick observations.
- The scalar operation $2,535 \times 1,000 = 2,535,000$ produced an identical volume for every stock.
- Traded share volume was completely absent from the cycle telemetry.

---

## 3. Authentic Traded Volume Reconciliation (2026-10-16)

Authentic 5-minute OHLCV candles retrieved directly from the Upstox Historical/Live API (persisted in `paper/sessions/H16_DATA/raw_chunks/`) were reconciled against the proxy figures for all 10 certified securities:

| Symbol | Reported Proxy Volume | Authentic NSE Traded Volume | True vs Proxy Ratio | Distortion Impact |
| :--- | :---: | :---: | :---: | :---: |
| **AXISBANK** | 2,535,000 | 8,766,817 | 3.46x | Volume suppressed |
| **BHARTIARTL** | 2,535,000 | 25,481,655 | 10.05x | Volume severely suppressed |
| **HDFCBANK** | 2,535,000 | 28,926,422 | 11.41x | Volume severely suppressed |
| **ICICIBANK** | 2,535,000 | 14,924,095 | 5.89x | Volume suppressed |
| **INFY** | 2,535,000 | 25,562,321 | 10.08x | Volume severely suppressed |
| **ITC** | 2,535,000 | 12,987,873 | 5.12x | Volume suppressed |
| **LT** | 2,535,000 | 1,873,502 | 0.74x | Volume overstated |
| **RELIANCE** | 2,535,000 | 17,221,171 | 6.79x | Volume suppressed |
| **SBIN** | 2,535,000 | 7,841,887 | 3.09x | Volume suppressed |
| **TCS** | 2,535,000 | 12,163,965 | 4.80x | Volume suppressed |

---

## 4. Mathematical Impact on Frozen Feature Engineering

The 24-feature schema relies on four volume terms:

1. **$\text{rel\_vol\_20} = \frac{v}{\text{SMA}_{20}(v) + 10^{-10}}$:**
   Because true traded volumes for large caps typically range between 12M and 30M shares, feeding a constant $2.535\text{M}$ collapsed relative volume by 70% to 90%, falsely signaling liquidity drying up.
2. **$\text{vol\_expansion} = \mathbb{I}(v > 1.5 \times \text{SMA}_{20}(v))$:**
   Under-reported volume prevented breakout volume confirmation from triggering.
3. **$\text{vol\_capitulation} = \mathbb{I}(v > 2.0 \times \text{SMA}_{20}(v) \land \text{ret}_{1d} < -1.5\%)$:**
   Exhaustion selling flags failed to register.
4. **$\text{obv\_slope\_5d} = \frac{\Delta_5(\text{OBV})}{5 \times \text{SMA}_{20}(v) + 10^{-10}}$:**
   On-Balance Volume accumulation/distribution trends were completely compressed.

### Candidate Model Vulnerability Matrix

| Candidate Model | Volume Dependency | Impact of Proxy Contamination | Quarantine Decision |
| :--- | :---: | :--- | :---: |
| **Candidate 1 (Ridge 5d)** | High (4 features) | Ridge linear predictions altered by distorted z-scores | **QUARANTINED** |
| **Candidate 2 (Logistic 5d)** | High (4 features) | Up-probabilities dampened toward prior base rates | **QUARANTINED** |
| **Candidate 3 (HistGBM 5d)** | High (4 features) | Tree splits conditioned on volume expansion missed | **QUARANTINED** |
| **Candidate 4 (Family E RS)** | **Zero (Price Only)** | Relative strength relies exclusively on 20d returns | **IMMUNE TO VOLUME** |
| **Candidate 5 (Downside Logistic)** | High (4 features) | Tail-risk capitulation probabilities under-estimated | **QUARANTINED** |

---

## 5. Engineering Remediation in Phase 5.2.7

1. **Proxy Eradication:**
   The `int(len(p_list) * 1000)` operation was deleted from the codebase.
2. **Authentic Ingestion Adapter:**
   Implemented `extract_authentic_daily_bars_from_chunks` to parse authentic 5-minute Upstox candles with exact traded volumes for all 10 universe securities.
3. **Automated Anomaly Detection in `InputQualityGate`:**
   - Detects uniform volume across securities: if $\text{len}(\text{unique}(v)) == 1$ for $N > 1$ stocks, flags `has_uniform_volume_anomaly=True`.
   - Detects scalar round multiples: flags `has_proxy_multiplier_anomaly=True`.
   - Requires non-zero positive volume.
   - If authentic volume is absent, models 1, 2, 3, and 5 fail closed and are quarantined.
