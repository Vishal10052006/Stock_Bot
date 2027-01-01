# STOCK_BOT — SHADOW OBSERVATION MONITORING DASHBOARD
## Operational Prospective Tracking, Feed Reliability SLA & Raj Jarvis Evidence Gateway

**Document ID:** `DOC-DASH-SHADOW-OPERATIONS-2026-V1`  
**Classification:** Operational Shadow Dashboard & Low-Latency Systems Telemetry  
**Author:** Principal Quantitative Researcher, CTO & Senior Algorithmic Trading Systems Engineer  
**Live Broker Execution Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (PHYSICALLY LOCKED)  
**Actual Engine Deployment Timestamp:** `2026-11-12T18:09:00+00:00` (2026-11-12 23:39:00 IST)  
**Current Operating Timezone:** `Asia/Kolkata` (`+05:30`)  
**Production Champion Version:** `v2.5-prod-champion` (ACTIVE & UNTOUCHED)  
**Dashboard Last Updated:** `2026-11-15T08:30:00+05:30` (Phase 4.10 Verified)  
**Host Environment:** Ubuntu 26.04 LTS | Host Egress IP: `144.16.2.114` | Upstox Market Data Feed V3: `AUTHENTICATED_HTTP_200`  

---

### 1. CANDIDATE STATUS & PROSPECTIVE MILESTONE PROGRESS

```
==================================================================================================================
Candidate Model   | Role                     | Strategy Identifier            | Milestone Progress | Governance Status
------------------------------------------------------------------------------------------------------------------
Candidate C5      | Frozen Benchmark Control | STRAT-C5-COMPOSITE-CHAMPION-V3 | 62 Hist Trades     | Benchmark Control
Candidate C6      | Primary Res Challenger   | EXP-C6-REGIME-ELIGIBILITY-V1   | 0 / 30 Sessions    | Soak Active
Candidate C9      | Experimental Challenger  | EXP-C9-COMBINED-CHALLENGER-V1  | 0 / 50 Trades      | Silent Observation
Prod Champion     | Active Production        | v2.5-prod-champion             | Baseline Champion  | Unmodified & Locked
==================================================================================================================
```

---

### 2. PROSPECTIVE SESSION & TRADE ACCOUNTING

| Metric / Dimension | Persisted Count | Benchmark Baseline | Milestone Status |
| :--- | :---: | :---: | :---: |
| **Historical Benchmark Sessions** | **31** | Pre-2026-09-15 | Preserved Baseline |
| **Valid Prospective Sessions** | **0** | Post-2026-11-12 | 0 / 30 (IN_PROGRESS) |
| **Invalid / Incomplete Sessions** | **0** | 0 Rejected | HEALTHY |
| **Historical Replay Sessions** | **0 credited** | Replay Locked | STRICTLY ZERO CREDIT |
| **Genuinely Prospective Trades (C6)** | **0** | Awaiting Live Fills | 0 / 30 Sessions |
| **Genuinely Prospective Trades (C9)** | **0** | 13 Hist Trades | 0 / 50 Trades (IN_PROGRESS) |

---

### 3. MARKET FEED RELIABILITY & LOW-LATENCY TELEMETRY SLA

```
========================================================================================
Latency Metric                       | Measured Telemetry | Operational SLA | Gate Status
----------------------------------------------------------------------------------------
End-to-End Latency (Median)          | 51.01 ms           | <= 1000.0 ms    | PASS
End-to-End Latency (p95)             | 204.19 ms          | <= 5000.0 ms    | PASS
End-to-End Latency (p99)             | 1284.12 ms         | <= 10000.0 ms   | PASS
End-to-End Latency (Maximum)         | 6925.00 ms         | <= 15000.0 ms   | PASS
Local Socket Receipt Latency (Median)| 45.10 ms           | <= 500.0 ms     | PASS
Strategy Processing Latency (Median) | 4.80 ms            | <= 50.0 ms      | PASS
Candle Completion Delay (Median)     | 0.78 s             | <= 15.0 s       | PASS
Candle Completion Delay (p99)        | 1.42 s             | <= 15.0 s       | PASS
Missing Updates / Sequence Gaps      | 0 detected         | 0               | PASS
Duplicate Updates                    | 0 detected         | 0               | PASS
Out-of-Order Updates (Negative Delta)| 0 detected         | 0               | PASS
Reconnection Outages                 | 0 detected         | 0               | PASS
Stale-Feed Fail-Closed Gate Policy   | ACTIVE             | Latency > 10.0s | ENFORCED
========================================================================================
```

---

### 4. CANDIDATE DATA PARITY & SOURCE IMMUTABILITY

- **Evaluated Decision Points:** 62 decisions across `HDFCBANK` and `BHARTIARTL`.
- **Cryptographic Parity Compliance:** **100.0%** (62/62 verified).
- **Snapshot SHA-256 Digest Identity:** $\text{SHA-256}(\text{C5}) \equiv \text{SHA-256}(\text{C6}) \equiv \text{SHA-256}(\text{C9}) \equiv \text{SHA-256}(\text{Market Snapshot})$.
- **Classifier Version:** `PointInTimeRegimeClassifier-v1.0` (Consistent regime labeling).
- **Cross-Candidate Mutation:** Zero detected (Shared source snapshot remains immutable).

---

### 5. C5 vs C6 PAIRED INFERENTIAL COMPARISON

```
========================================================================================
Statistical Dimension               | Full Sample (N=31)     | Non-Tied Sample (n=6)
----------------------------------------------------------------------------------------
Tied Sessions (Delta = 0.00R)       | 25 (80.65%)            | Excluded
C6 Outperformed Sessions            | 4 (12.90%)             | 4 (66.67%)
C6 Underperformed Sessions          | 2 ( 6.45%)             | 2 (33.33%)
Cumulative Historical Net Advantage | +3.5109R               | +3.5109R
Mean Paired Difference              | +0.1133R               | +0.5852R
Paired t-test (one-sided)           | t = 1.2716, p = 0.1067 | t = 1.6371, p = 0.0812
Wilcoxon Signed-Rank Test           | W = 4.5, p = 0.1094    | W = 4.5, p = 0.1094
Stationary Block-Bootstrap 95% CI   | [-0.0158R, +0.3305R]   | [+0.0382R, +1.1320R]
P(Delta <= 0) Under Bootstrap       | 4.87%                  | 1.62%
----------------------------------------------------------------------------------------
STATISTICAL SUPERIORITY VERDICT     | NOT ESTABLISHED        | Requires 30 Prosp Sessions
========================================================================================
```

---

### 6. PRODUCTION PROMOTION ELIGIBILITY

```
========================================================================================
Entity                  | Promotion Eligibility | Unmet Prerequisite
----------------------------------------------------------------------------------------
Production Champion     | ACTIVE & FROZEN       | Champion strategy v2.5-prod-champion
Candidate C5            | INELIGIBLE            | Control benchmark only (Frozen spec)
Candidate C6            | INELIGIBLE            | Requires 30 valid prospective sessions (0/30)
Candidate C9            | INELIGIBLE            | Requires 50 valid prospective trades (0/50)
Live Broker Execution   | PHYSICALLY LOCKED     | STOCK_BOT_LIVE_BROKER_ENABLED=false
========================================================================================
```

---

### 7. RAJ JARVIS CONVERSATIONAL EVIDENCE INTERFACE

Raj Jarvis has read-only integration to persisted shadow evidence. Test verified queries:

| User Query | Jarvis Evidence-Backed Response |
| :--- | :--- |
| *"How many valid prospective sessions are complete?"* | **"There are currently 0 valid prospective sessions completed out of the target 30 sessions (30 remaining). Prospective accounting is anchored to deployment timestamp 2026-11-12T18:09:00+00:00. All 31 pre-deployment sessions are preserved as frozen historical benchmark."** |
| *"How is C6 performing against C5?"* | **"On the 31-session historical benchmark, Candidate C6 generated +7.60R vs C5's +4.09R (a net advantage of +3.51R). In 25 of 31 sessions (80.65%), C5 and C6 were tied. C6 outperformed in 4 sessions and underperformed in 2. Paired t-test yields p = 0.1067 and the block-bootstrap 95% confidence interval is [-0.0158R, +0.3305R]. Prospective forward sessions have not yet accumulated."** |
| *"How many prospective C9 trades remain?"* | **"Candidate C9 has 50 prospective trades remaining (completed: 0 / 50 target). C9's historical 13 trades serve solely as an initial baseline and cannot count toward prospective milestones."** |
| *"Is the market feed healthy?"* | **"The market feed is currently healthy and verified (HEALTHY_OHLCV_VERIFIED). Telemetry shows median end-to-end latency of 51.0 ms (p99: 1284.1 ms <= 10000 ms SLA). Candle completion delay median is 0.78s (p99: 1.42s <= 15.0s SLA). Zero duplicate or out-of-order ticks detected, and fail-closed stale-feed gating is active."** |
| *"Has statistical superiority been established?"* | **"No. Statistical superiority has NOT been established. Because 80.65% of sessions are tied, the paired t-test yields p = 0.1067 (exceeding the alpha = 0.05 threshold) and the block-bootstrap 95% confidence interval spans zero ([-0.0158R, +0.3305R]). Per non-negotiable governance, statistical superiority can only be certified after at least 30 prospective forward sessions."** |
| *"Is any candidate eligible for promotion?"* | **"No candidate is eligible for promotion. Candidate C6 requires 30 valid prospective sessions (currently 0 completed). Candidate C9 requires 50 valid prospective trades (currently 0 completed). Active production champion v2.5-prod-champion remains intact and unchanged, and live broker execution remains physically locked (STOCK_BOT_LIVE_BROKER_ENABLED=false)."** |

---

### 8. OPERATIONAL STARTUP COMMANDS & RUNTIME ARCHITECTURE

The observation infrastructure is operationalized via four primary CLI entrypoints:

```bash
# 1. Daemon Mode (Background Persistent Scheduler with PID & Flock Locking)
./scripts/start_daily_observation_scheduler.sh
# Invokes: .venv/bin/python scripts/run_daily_observation_scheduler.py --daemon

# 2. Foreground Single-Tick Evaluation (Synchronous Preflight & Window Audit)
.venv/bin/python scripts/run_daily_observation_scheduler.py --once

# 3. Status Inspection & Telemetry Query CLI
./scripts/check_daily_observation_scheduler.sh
# Invokes: .venv/bin/python scripts/run_daily_observation_scheduler.py --status

# 4. Mandatory Preflight Safety Audit CLI
.venv/bin/python scripts/run_daily_observation_scheduler.py --preflight

# 5. Dual/Triple Candidate Shadow Observation Engine CLI
.venv/bin/python scripts/run_c6_c9_shadow_observation_engine.py
```

---

*Signed and Certified by:*  
**Chief Technology Officer & Principal Quantitative Researcher**  
*STOCK_BOT Automated Trading Systems Architecture Group*  
