# U01-U07 — Whole-NSE Candidate Selection

## Purpose

STOCK_BOT no longer needs a hand-maintained RELIANCE/ITC watchlist to discover trade candidates. The U01-U07 boundary scans the NSE cash-equity universe, filters it, ranks opportunity, then hands only the selected candidates to the existing canonical V1 pipeline.

## Modules

1. **U01 NSE Universe Manager**
   - downloads the official NSE Equity-segment security list;
   - resolves each NSE symbol/ISIN to an Upstox NSE_EQ / EQ instrument key;
   - caches both source files locally;
   - produces a deterministic universe fingerprint.

2. **U02 Tradability Filter**
   - keeps NSE cash-equity EQ instruments;
   - defaults to NORMAL securities;
   - excludes NSE-listed ETFs, REITs and INVITs using the exchange's
     dedicated classification lists;
   - applies configured symbol exclusions before market scanning.

3. **U03 Market Scanner**
   - requests Full Market Quotes V3 in batches of up to 500 instruments;
   - evaluates price, turnover, absolute momentum and order-book imbalance;
   - removes low-price and low-turnover candidates.

4. **U04 Sector Scanner**
   - resolves sector membership only from the repository's explicit point-in-time sector mapping;
   - calculates cross-sectional sector strength from the same quote snapshot;
   - never infers a sector from a company name or ticker.

5. **U05 Candidate Ranking**
   - combines market, liquidity, sector and momentum scores;
   - returns a deterministic ranked candidate set.

6. **U06 Dynamic Multi-Stock Runtime**
   - converts the ranked candidates into the existing shared-feed V1 runtime;
   - no manual watchlist or thousands of .env instrument keys are required;
   - benchmark/context mappings already configured in runtime environment are preserved.

7. **U07 Portfolio Gate**
   - reuses the existing PortfolioManager;
   - evaluates max positions and exposure constraints when an authoritative PortfolioSnapshot is supplied;
   - does not size risk, authorize execution, or call a broker.

## Runtime commands

Whole-universe scan:

    python main.py --mode nse-scan --scan-top 20

Dynamic V1 manual-review flow:

    python main.py --mode nse-review \
      --benchmark-symbol NIFTY50 \
      --model-artifact <artifact> \
      --model-sha256 <sha256> \
      --model-version phase9-logistic-v1 \
      --data-version upstox-live-v1 \
      --feature-version v1.0 \
      --scan-top 20 \
      --operator-snapshot .stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json

Local launcher equivalents:

    bash deploy_local/start.sh nse-scan
    bash deploy_local/start.sh nse-review

## Safety boundary

U01-U07 is candidate discovery and routing, not broker execution.

    NSE universe
      -> tradability
      -> market scan
      -> sector context
      -> candidate ranking
      -> Prediction
      -> Strategy
      -> Risk
      -> V1 human review
      -> manual BUY/SELL

ACCEPT still does not submit a broker order. Live broker execution remains locked.

## Stock-only universe boundary

The scanner's trading universe is **ordinary NSE equity shares**, not every
security that happens to appear under the NSE_EQ/EQ segment. NSE separately
publishes ETF, REIT and INVIT security lists because those products can coexist
with equity instruments in the broader equity segment. U01 loads those lists,
caches them with the other universe inputs, and U02 removes their symbols before
quote scanning. If those classification lists cannot be established, the
scanner fails closed rather than silently treating an unclassified universe as
stocks.

## Data-source boundary

NSE is the authoritative listing source for the equity universe. Upstox is the provider identity and quote source used to resolve instruments and acquire market data. The scanner therefore does not pretend that a provider-only list is the same thing as the exchange's listing universe.

Sector membership remains a separate point-in-time research dependency. A missing sector mapping is represented as UNAVAILABLE; it is never inferred.

## Capacity boundary

The whole NSE universe is not subscribed to the 5-minute WebSocket feed. U01-U05 first screen the universe with batched REST quotes, then U06 subscribes only to the selected top-N candidates. This keeps the high-frequency pipeline focused on the small set that actually reaches V1 review.


## Sector evidence contract

U04 now exposes explicit point-in-time coverage for the symbols that reached
the market scanner:

- `AVAILABLE` means the symbol has an explicit dated sector mapping.
- `UNAVAILABLE` means no valid mapping exists for the requested date.
- Missing sector membership is never inferred from a ticker or company name.
- Multiple simultaneous sector-index memberships are reduced by the existing
  deterministic `sector_context_priority` policy before candidate ranking.
- Candidate records preserve `sector_status` so downstream V1 evidence can
  distinguish real sector context from missing context.

The NSE scan reports:

```
Sector coverage : mapped / resolved candidates
```

This is a **data-quality metric**, not a permission to trade. A candidate with
unavailable sector context may still be scanned, but the missing evidence must
remain visible to downstream decision and human-review layers.

## U06/U07 handoff

U06 receives the ranked candidate symbols and their provider instrument keys
from U01-U05. `nse-review` injects those keys into the existing shared-feed
multi-stock V1 runtime; it does not require a manually maintained watchlist.

U07 remains a separate portfolio gate. It may approve/reject candidate intents
against an authoritative `PortfolioSnapshot`, but it does not size risk,
authorize broker execution, or bypass the canonical Risk Engine.

The final ordering is therefore:

    U01-U05 candidate discovery
      -> U06 dynamic V1 market-data routing
      -> Prediction
      -> Strategy
      -> Risk
      -> U07 portfolio constraints
      -> V1 human review
      -> manual execution

Broker execution remains locked.


## U07 Portfolio Gate — implementation contract

U07 is now wired into `nse-review` as an **explicit portfolio compatibility gate**.

### Required input

The gate accepts a decision-time `PortfolioSnapshot` containing:

- timezone-aware `as_of`
- authoritative portfolio equity
- current positions
- position mark prices
- explicit sector metadata where available

The CLI can load this contract from JSON with `--portfolio-snapshot`.

### Policies

The existing deterministic `PortfolioManager` remains authoritative for:

- maximum position count
- maximum gross exposure
- maximum symbol exposure
- maximum sector exposure

No new portfolio limits are invented when they are omitted.

### Missing state is fail-closed

If `--portfolio-snapshot` is not supplied, `nse-review` reports:

```
U07 portfolio gate: UNAVAILABLE
```

It does **not** claim portfolio approval and does not fabricate a zero-position account.

If a sector-exposure limit is active and a candidate has no explicit sector mapping, U07 rejects that candidate with:

```
SECTOR_CONTEXT_UNAVAILABLE
```

### Position size boundary

U07 uses a one-unit intent only to test portfolio feasibility. It does not authorize final position size. The canonical Risk Engine remains the authority for risk sizing and risk approval.

### Runtime flow

```
U01-U05
  -> U07 portfolio compatibility gate (when explicit snapshot supplied)
  -> U06 dynamic V1 runtime
  -> Prediction
  -> Strategy
  -> Risk
  -> V1 manual review
```

This ordering is a **pre-screen**, not a replacement for downstream Risk. The portfolio gate never calls a broker and never changes the V1 human-execution boundary.


## Final Candidate Decision Engine

The final candidate layer sits after the existing Strategy, Risk and U07 portfolio authorities. It applies **hard eligibility gates first** and performs ranking only on candidates that survive those gates.

Hard gates:

1. Strategy direction must be actionable; `NO_TRADE` is rejected.
2. Prediction probability/edge evidence must be present.
3. Prediction timestamp, when supplied, must not be later than the Strategy decision timestamp.
4. Candidate and Strategy symbols must match.
5. Risk must be `APPROVED`.
6. U07 portfolio approval must be true.
7. Required evidence must be complete.

Only eligible candidates receive the deterministic final score. The score is configurable through `FinalRankingWeights`; it combines scanner opportunity, prediction, strategy, risk, market/sector and evidence components. Tie-breaking is deterministic: final score, original candidate rank, then symbol.

If no candidate survives the hard gates, the result is `WAIT` rather than a forced trade.

The engine does not create predictions, modify StrategyConfig, override Risk, size positions, authorize execution, or call a broker. It is an orchestration/ranking boundary feeding the existing V1 manual-review path.


## U09 — Whole-NSE final setup handoff to V1 Desk

U09 makes the final candidate result visible as a first-class V1 dashboard segment. The dashboard reads `views.final_candidate` produced by the observation-only runtime snapshot and uses its selected symbol as the preferred setup when a canonical V1 signal for that symbol is available.

The dashboard never treats the NSE scanner rank as a trade decision. A candidate is shown as a final valid setup only after the existing Strategy, Risk, U07 Portfolio and Final Candidate gates have produced an eligible result. If no candidate survives, the desk remains in `WAIT`.

U09 does not add broker authority or bypass the existing manual-review controls.

## Final Trade Setup Desk — completion boundary

The local V1 desk now exposes one canonical final_trade_setup object containing:

- selected stock and direction;
- entry, stop-loss and target;
- deterministic risk/reward;
- final ranking score;
- prediction probability/edge;
- Strategy and Risk versions/status;
- matching V1 signal identity when observed.

The dashboard displays this object as the **Final Trade Setup**. It does not allow ACCEPT/REJECT for an arbitrary scanner or intermediate V1 observation. Human review is enabled only when:

1. the final candidate status is VALID_SETUP;
2. the selected symbol has a matching canonical V1 signal;
3. the dashboard selection is the final candidate.

The dashboard server independently enforces the same boundary, so UI manipulation cannot turn a non-final candidate into a reviewable setup.

The final setup remains recommendation-only:

    STOCK_BOT final decision
      -> dashboard trade setup
      -> Vishal ACCEPT / REJECT
      -> manual BUY / SELL

No paper-execution requirement is introduced and broker automation remains disabled.

