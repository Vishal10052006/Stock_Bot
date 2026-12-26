# BLOCK 6 CAUSAL DATA CONTRACT & POINT-IN-TIME GOVERNANCE

**Contract Version:** `1.0.0-PROSPECTIVE`  
**Effective Date:** Beginning Block 6 Cycle Initialization  
**Audit Reference:** Phase 5.2.46 Lineage Audit  
**Audit Determination Token:** `TIMESTAMP_LABELING_ERROR_CONFIRMED`  
**Status:** BINDING GOVERNANCE STANDARD  
**Enforcement Authority:** Independent Quantitative Audit & Model Integrity Gate  

---

## 1. EXECUTIVE SUMMARY & PURPOSE

The Phase 5.2.46 Timestamp Lineage Audit confirmed that historical prediction records in Block 5 recorded `prediction_timestamp = "2026-11-18T15:30:00+05:30"`. While this timestamp accurately designated the regular market session price cutoff, it created semantic conflation with the actual model inference execution time (`~15:45 - 16:00 IST` or overnight batch). Because exchange post-market closing auctions and VWAP calculation finalize between `15:30:00` and `15:40:00 IST`, the daily close and volume inputs are formally disseminated at `~15:45:00 IST`. Under audit token `TIMESTAMP_LABELING_ERROR_CONFIRMED`, this timestamp represents session cutoff labeling rather than real-world predictive leakage.

To permanently eliminate timestamp ambiguity, prevent point-in-time leakage, and ensure strict causality across all future prospective evaluation blocks (Block 6 onward), this contract establishes the **Four-Timestamp Lifecycle Schema** and **Zero-Tolerance Causal Data Contract**.

---

## 2. THE FOUR-TIMESTAMP LIFECYCLE SCHEMA

Every prospective prediction record generated for Block 6 and subsequent blocks MUST explicitly record four distinct, monotonically non-decreasing timestamps:

```
[ T1: Market Cutoff ] ---> [ T2: Source Availability ] ---> [ T3: Model Inference ] ---> [ T4: Modeled Execution ]
      15:30:00 IST                15:45:00 - 16:00:00 IST             >= 16:00:00 IST               09:15:00 IST (T+1)
```

### Formal Schema Definitions:

| Timestamp Field | Field Name | Description | Verification Authority |
|---|---|---|---|
| **$T_1$** | `market_data_cutoff_timestamp` | Exact closing instant of continuous market price observation window (e.g., `15:30:00+05:30` for regular NSE equity sessions). No ticks or bars beyond this timestamp may enter feature engineering. | Exchange Trading Calendar & Continuous Session Bell |
| **$T_2$** | `source_data_availability_timestamp` | Certified wall-clock instant when vendor feed published the finalized OHLCV data, official closing price, and aggregated daily volume. | Provider Feed Metadata, Bhavcopy Dissemination Header, or File System Ingestion Receipt |
| **$T_3$** | `model_inference_timestamp` | Exact system wall-clock time when model inference script executes, consuming the engineered features. | OS System Monotonic Wall-Clock Time at Model Execution |
| **$T_4$** | `modeled_execution_timestamp` | Exact prospective order execution reference instant (e.g., `09:15:00+05:30` next session open auction). | Market Opening Schedule & Simulated Fill Reference |

---

## 3. MATHEMATICAL ORDERING & CAUSAL INVARIANTS

For every prediction record $p$, the following ordering invariant is strictly enforced:

$$\mathbf{T_1(p) \le T_2(p) \le T_3(p) < T_4(p)}$$

### Specific Mathematical Inequalities:

1. **Market Cutoff to Availability Gap:**
   $$T_2(p) - T_1(p) \ge \Delta_{\text{auction\_buffer}} \ge 10 \text{ minutes}$$
   *(Reflects the mandatory NSE 15:30–15:40 post-close auction and VWAP reconciliation period).*

2. **Source Availability to Model Inference Gap:**
   $$T_3(p) - T_2(p) \ge \Delta_{\text{verification\_buffer}} \ge 15 \text{ minutes}$$
   *(Inference may never commence until source data is verified and frozen on disk with SHA-256 manifest).*

3. **Inference to Execution Horizon:**
   $$T_4(p) - T_3(p) \ge \Delta_{\text{execution\_gap}} \ge 30 \text{ minutes}$$
   *(For next-open execution strategies, this gap is approximately $17.25$ hours overnight).*

---

## 4. STRICT PROHIBITION ON STATIC HARDCODING

1. **Dynamic Verification Required:**
   - Inference scripts are strictly forbidden from hardcoding `15:45:00` or `16:00:00` as an unverified static constant.
   - The ingestion pipeline must inspect the physical data arrival metadata (vendor feed response header, WebSocket EOF, or chunk file timestamp).
   - If vendor data delivery is delayed beyond `16:00:00 IST`, the inference orchestrator MUST dynamically shift $T_3$ or hold the inference in pending state.

2. **Cross-Sectional Synchronization Invariant:**
   - Cross-sectional features (`stock_rel_strength_20d`, `market_breadth_sma50`) require data from all $N=10$ universe equities.
   - The effective universe availability timestamp is defined as:
     $$T_{2,\text{universe}} = \max_{s \in \text{Universe}} \left( T_2(s) \right)$$
   - Model inference for ANY asset in the universe may not trigger until:
     $$T_3 \ge T_{2,\text{universe}} + \Delta_{\text{verification\_buffer}}$$

---

## 5. CONTINGENCY & INCIDENT PROTOCOLS

If data availability fails to verify prior to the scheduled inference window:

| Condition | Protocol Response | Governance Action |
|---|---|---|
| **Feed Delayed ($T_2 > 16:30$ IST)** | Delay inference until verified. Log `INCIDENT_FEED_DELAYED`. | Keep block in `INITIALIZED_AWAITING_DATA`. Do not use stale or interpolated data. |
| **Incomplete Feed (< 75 candles)** | Abort inference for affected symbol. Log `INCIDENT_INPUT_INCOMPLETE`. | Symbol marked `INELIGIBLE_DATA_INCOMPLETE`. Capital assigned to 100% Cash. |
| **Missing Bhavcopy / Close** | Suspend inference run. Log `INCIDENT_OFFICIAL_CLOSE_MISSING`. | Observation marked `BLOCKED_AWAITING_VERIFIED_CLOSE`. Zero synthetic fills. |
| **$T_3 < T_2$ (Causal Breach Attempt)** | Hard exception raised by `InputQualityGate`. Script exits immediately with code `1`. | Prediction pipeline blocked. Immediate audit incident logged. |

---

## 6. PREDICTION LEDGER SCHEMA SPECIFICATION (BLOCK 6+)

The future prediction ledger CSV format must adhere to this exact column layout:

```csv
prediction_id,temporal_block_id,symbol,sector,candidate_id,market_data_cutoff_timestamp,source_data_availability_timestamp,model_inference_timestamp,modeled_execution_timestamp,scheduled_exit_reference,predicted_return,predicted_direction,prediction_confidence,predicted_downside_probability,model_file_sha256,data_provenance_hash,execution_status,settlement_status
```

Any ledger missing `market_data_cutoff_timestamp`, `source_data_availability_timestamp`, or `model_inference_timestamp` will be immediately rejected during automated validation.

---

## 7. SIGN-OFF & CERTIFICATION

This contract is permanently sealed as of Phase 5.2.46 under audit decision token `TIMESTAMP_LABELING_ERROR_CONFIRMED`. All test suites and prospective pipeline orchestrators must validate against these invariants.
