# STOCK_BOT — REMAINING WORK & DEPENDENCY TRACKER

**Document Status:** ACTIVE OPERATIONAL TRACKER  
**Last Updated:** 2026-11-21  
**Current Milestone:** Master Implementation Complete; Prospective Observation Active  

---

## 1. PENDING PROSPECTIVE MILESTONES (CHRONOLOGICAL)

| Target Date (IST) | Milestone Item | Description | Pre-conditions & Dependencies |
|---|---|---|---|
| **2026-11-26 15:30** | **Block 5 Settlement** | Close of Session 5 (5th regular session). Ingest confirmed NSE market close candles. Calculate realized net returns for Candidates 1–5. | `can_settle=true` only after 15:30:00 IST on Nov 26; Upstox market data stream. |
| **2026-11-26 16:00** | **Block 6 Prediction Generation** | Generate 50 prospective forecasts for Block 6 holding horizon (2026-11-27 to 2026-12-04). | Adherence to Block 6 Causal Data Contract ($T_1 \le T_2 \le T_3 < T_4$). |
| **2026-12-04 15:30** | **Block 6 Settlement** | Settle Block 6 outcomes and calculate cumulative 6-block metrics. | Confirmed session 5 close data. |
| **2026-12 to 2027-03** | **Blocks 7–40 Execution** | Continuous scheduled weekly prospective observation across remaining 34 blocks. | Weekly automated execution of observation pipeline. |
| **2027-03-31** | **40-Block Final Edge Audit** | Formal determination of commercial predictive alpha across full 200 trading sessions. | Completion of all 40 prospective observation blocks. |

---

## 2. PRODUCTION LIVE-TRADING PREREQUISITES (CURRENTLY HARD-LOCKED)

The system is strictly locked in observation mode (`OBSERVATION_ONLY=true`, `STOCK_BOT_LIVE_BROKER_ENABLED=false`). Any eventual transition to live capital execution requires fulfilling the following prerequisites:

1. **Full Protocol Completion:** Completion and formal sign-off of all 40 prospective observation blocks.
2. **Statistically Significant Alpha:** Verified Information Ratio $> 0.5$ and positive net alpha after all statutory costs and realistic slippage.
3. **Formal CTO & Compliance Sign-Off:** Written authorization and manual token issuance for live trading enablement.
4. **Broker Credentials & Dedicated Infrastructure:** Production API secret provisioning, colocated low-latency server deployment, and dedicated emergency kill-switch infrastructure.

---

## 3. UNBLOCKED OPERATIONAL CAPABILITIES

The repository is fully functional for:
- Unattended continuous paper trading and real-time market data ingestion.
- High-fidelity backtesting and shadow walk-forward model evaluation.
- Real-time telemetry monitoring via Desktop UI and dedicated REST endpoints.
- Automated generation of weekly prospective observation reports and audit ledgers.
