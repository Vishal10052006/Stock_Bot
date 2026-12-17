# STOCK_BOT — Top 3 Intraday Stock Selection Engine

## 1. Executive Summary & Architectural Philosophy

The **Top 3 Intraday Stock Selection Engine** transforms STOCK_BOT from an unfiltered multi-stock observation feed into an autonomous, model-driven decision engine. Rather than requiring the human operator to manually evaluate, compare, or select candidate symbols, the quantitative stack evaluates every symbol in the configured universe (`STOCK_BOT_WATCHLIST`) against strict mathematical, statistical, structural, and risk gates, deterministically selecting at most the three highest-conviction trading setups.

### Core Architectural Principles

1. **Model-Driven Autonomous Selection**: The quantitative machine learning model, statistical feature engine, and risk manager select the stocks. The operator never manually chooses them.
2. **Quality Over Quantity**: The engine never forces three candidates. If only two stocks meet all hard gates, exactly two are presented. If zero qualify, the system displays a high-visibility `NO QUALIFIED INTRADAY OPPORTUNITY` banner. Standing aside is recognized as an active, capital-preserving trading decision.
3. **Point-in-Time Causal Integrity**: Look-ahead timestamps ($> 2.0\text{s}$ skew relative to evaluation time) and stale data ($> 300\text{s}$) are rejected immediately.
4. **Permanent Safety Enclosure**: The engine executes strictly within `OBSERVATION_ONLY` authority. Live broker order mutation remains physically disabled (`STOCK_BOT_LIVE_BROKER_ENABLED=false`), and Partition 4 holdout data remains sealed.

---

## 2. Deterministic Ranking Formula & Methodology

Eligible stocks that pass all seven mandatory qualification gates are scored using a deterministic, multi-factor ranking model:

$$S = w_{\text{model}} \cdot S_{\text{model}} + w_{\text{edge}} \cdot S_{\text{edge}} + w_{\text{rr}} \cdot S_{\text{rr}} + w_{\text{conf}} \cdot S_{\text{conf}} + w_{\text{regime}} \cdot S_{\text{regime}}$$

### Configured Weights

All weights are strictly non-negative and sum to exactly $1.000$:

| Factor | Weight ($w_i$) | Component Meaning | Sub-Score Calculation |
| :--- | :---: | :--- | :--- |
| **Model Directional Probability** | `0.35` | Pure calibrated probability of directional success | $S_{\text{model}} = \min(1.0, \max(0.0, P(\text{Direction})))$ |
| **Predictive Edge Over Neutral** | `0.25` | Statistical edge of directional prediction over $P(\text{NO\_EDGE})$ | $S_{\text{edge}} = \min(1.0, \max(0.0, 2.0 \cdot (P(\text{Direction}) - P(\text{NO\_EDGE}))))$ |
| **Risk / Reward Efficiency** | `0.20` | Trade structure reward-to-risk ratio | $S_{\text{rr}} = \min(1.0, \max(0.0, (\text{RR} - 1.0) / 2.0))$ |
| **Model Confidence** | `0.10` | Calibrated certainty / margin of confidence | $S_{\text{conf}} = \text{explicit confidence} \lor P(\text{Direction})$ |
| **Regime Alignment** | `0.10` | Macro/index trend alignment with signal direction | $S_{\text{regime}} = 1.0$ (aligned), $0.5$ (range/neutral), $0.2$ (counter-trend) |

### Deterministic Tie-Breaking Hierarchy

Candidates are ordered deterministically using the tuple:
$$\text{Sort Key} = (-\text{ranking\_score}, -\text{risk\_reward}, \text{symbol})$$
1. **Primary**: Composite ranking score (highest first).
2. **Secondary**: Risk/reward ratio (highest efficiency first).
3. **Tertiary**: Alphabetical symbol ordering (deterministic tie-break).

---

## 3. Seven Mandatory Hard Eligibility Gates

Every symbol in the universe must satisfy all seven gates without exception to qualify:

```mermaid
flowchart TD
    A["Universe Symbol Observation"] --> G1{"Gate 1: Valid Price?<br/>price > 0 & finite"}
    G1 -- No --> R1["Rejection: INVALID_OR_MISSING_PRICE"]
    G1 -- Yes --> G2{"Gate 2: Point-in-Time?<br/>future_skew <= 2.0s"}
    G2 -- No --> R2["Rejection: LOOKAHEAD_TIMESTAMP_VIOLATION"]
    G2 -- Yes --> G3{"Gate 3: Data Freshness?<br/>age <= 300s"}
    G3 -- No --> R3["Rejection: STALE_MARKET_DATA"]
    G3 -- Yes --> G4{"Gate 4: Directional Strategy?<br/>LONG or SHORT setup"}
    G4 -- No --> R4["Rejection: STRATEGY_NO_TRADE"]
    G4 -- Yes --> G5{"Gate 5: Geometry & RR?<br/>LONG: stop < entry < target<br/>SHORT: target < entry < stop<br/>RR >= 1.00R"}
    G5 -- No --> R5["Rejection: INVALID_GEOMETRY / INSUFFICIENT_RR"]
    G5 -- Yes --> G6{"Gate 6: Risk Engine Clearance?<br/>risk_status == APPROVED"}
    G6 -- No --> R6["Rejection: RISK_CHECK_FAILED"]
    G6 -- Yes --> G7{"Gate 7: Predictive Edge?<br/>P(dir) >= 0.50 & P(dir) > P(no_edge)"}
    G7 -- No --> R7["Rejection: INSUFFICIENT_PREDICTIVE_EDGE"]
    G7 -- Yes --> Q["Qualified Intraday Candidate"]
    Q --> S["Compute Composite Opportunity Score"]
    S --> RK["Rank Deterministically"]
    RK --> T3{"Rank <= 3?"}
    T3 -- Yes --> TOP["Selected Top Intraday Pick (#1, #2, #3)"]
    T3 -- No --> R8["Rejection: RANK_CAP_EXCEEDED"]
```

---

## 4. Selection Rules & Zero-Opportunity Behavior

### Quality Over Quantity Rules
- If **3 or more** candidates qualify: The top 3 are presented with rank badges `🥇 #1 TOP SELECTION`, `🥈 #2 RUNNER UP`, and `🥉 #3 THIRD CANDIDATE`. Candidates ranked #4 and beyond are moved to the rejection audit section under reason code `RANK_CAP_EXCEEDED`.
- If **exactly 2** candidates qualify: Exactly 2 cards are rendered. The third slot is not fabricated.
- If **exactly 1** candidate qualifies: Exactly 1 card is rendered.
- If **0 candidates** qualify: The dashboard renders the prominent `NO QUALIFIED INTRADAY OPPORTUNITY` banner.

### The Zero-Opportunity Guarantee
Standing aside is a disciplined and protective decision. The banner explicitly states:
> **NO QUALIFIED INTRADAY OPPORTUNITY**  
> *The quantitative selection engine evaluated X stock(s) across the universe. Zero candidates satisfied all mandatory gates: model predictive edge (≥50% directional probability over neutral), positive risk/reward (≥1.00R), valid order geometry, and risk engine clearance. Antigravity preserves capital by enforcing quality over quantity: standing aside is a valid and protective trading decision.*

---

## 5. Candidate Card Contract (All 13 Required Fields)

Every selected card exposes all 13 required decision fields:

1. **Rank Badge**: `#1 TOP SELECTION`, `#2 RUNNER UP`, or `#3 THIRD CANDIDATE` with color-coded medals.
2. **Stock Symbol & Company Name**: Canonical ticker (e.g., `RELIANCE`) and legal corporate entity (e.g., `Reliance Industries Ltd`).
3. **Directional Classification**: High-contrast badge: `LONG` (Bullish advantage) or `SHORT` (Bearish advantage).
4. **Ranking Score & Score Meaning**: e.g., `0.842 / 1.000` with detailed multi-factor breakdown.
5. **Prediction Probabilities with Actual Class Labels**:
   - `LONG_SUCCESS`: Calibrated bullish breakout probability.
   - `SHORT_SUCCESS`: Calibrated bearish breakdown probability.
   - `NO_EDGE`: Calibrated neutral / choppy regime probability.
   - Multi-segment progress bar visually displaying simplex distribution.
6. **Model Version**: Canonical identifier (e.g., `phase9-logistic-v1`, calibration version `cal-isotonic-v1`).
7. **Selection Rationale**: Human-readable narrative detailing directional thesis, edge, and target efficiency.
8. **Latest Market Price & Timestamp**: Live price with IST timestamp and data freshness badge (`LIVE FRESH`, `DELAYED`, `STALE`).
9. **Proposed Entry Price**: Calculated breakout/pullback entry reference level.
10. **Proposed Stop-Loss**: Structural invalidation price level.
11. **Proposed Target Price**: Take-profit objective level.
12. **Risk/Reward Ratio**: Calculated ratio ($\ge 1.00\text{R}$).
13. **Data Freshness & Strategy/Risk Status**: Verified `LIVE FRESH` (<300s), `BUY_SETUP`/`SELL_SETUP`, and `✓ APPROVED (Risk Limits Passed)`.

---

## 6. Transparent Universe Evaluation & Rejection Audit

To prevent black-box opacity, any symbol in the monitored universe that is excluded from the Top 3 selections is recorded in the **Universe Evaluation & Rejection Audit** section.

### Standard Rejection Reason Codes

| Reason Code | Trigger Condition | Operator Explanation |
| :--- | :--- | :--- |
| `INVALID_OR_MISSING_PRICE` | `price <= 0` or NaN | Market price feed unavailable or corrupted. |
| `LOOKAHEAD_TIMESTAMP_VIOLATION` | `future_skew > 2.0s` | Timestamp lies in the future relative to observation clock. |
| `STALE_MARKET_DATA` | `age > 300s` | Data freshness exceeded the maximum 5-minute intraday window. |
| `STRATEGY_NO_TRADE` | `strategy == NO_TRADE` | Strategy logic did not identify a qualified breakout or momentum setup. |
| `INVALID_LONG_GEOMETRY` | Long $\neg(\text{stop} < \text{entry} < \text{target})$ | Stop is placed above entry or target below entry. |
| `INVALID_SHORT_GEOMETRY` | Short $\neg(\text{target} < \text{entry} < \text{stop})$ | Stop is placed below entry or target above entry. |
| `INSUFFICIENT_RISK_REWARD` | $\text{RR} < 1.00$ | Reward-to-risk ratio fails minimum 1:1 threshold. |
| `RISK_CHECK_FAILED` | `risk_status != APPROVED` | Risk engine blocked trade (drawdown ceiling, exposure cap, or volatility veto). |
| `INSUFFICIENT_PREDICTIVE_EDGE` | $P(\text{dir}) < 0.50 \lor P(\text{dir}) \le P(\text{no\_edge})$ | Statistical directional probability does not satisfy edge threshold over neutral. |
| `RANK_CAP_EXCEEDED` | Qualified, but rank $> 3$ | Qualified with valid edge, but surpassed by three higher-conviction candidates. |

---

## 7. Safety, Verification, and Audit Locks

1. **`STOCK_BOT_LIVE_BROKER_ENABLED=false`**: Real broker execution is physically locked. Zero real broker orders can be submitted or mutated.
2. **`OBSERVATION_ONLY` Authority**: Both backend state and desktop UI reflect non-mutating observational status.
3. **Sealed Holdout Partition**: Partition 4 (`SEALED_PRISTINE`) remains strictly isolated.
4. **Deterministic Reproducibility**: Given the same observation snapshot, candidate scoring and sorting yield identical rankings across all environments.
