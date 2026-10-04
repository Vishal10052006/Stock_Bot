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
   - applies symbol exclusions before market scanning.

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

## Data-source boundary

NSE is the authoritative listing source for the equity universe. Upstox is the provider identity and quote source used to resolve instruments and acquire market data. The scanner therefore does not pretend that a provider-only list is the same thing as the exchange's listing universe.

Sector membership remains a separate point-in-time research dependency. A missing sector mapping is represented as UNAVAILABLE; it is never inferred.

## Capacity boundary

The whole NSE universe is not subscribed to the 5-minute WebSocket feed. U01-U05 first screen the universe with batched REST quotes, then U06 subscribes only to the selected top-N candidates. This keeps the high-frequency pipeline focused on the small set that actually reaches V1 review.
