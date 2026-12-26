# Phase 1 ("Data & Cost Truth") — Open Questions & Verification TODOs

Per Hard Constraint #4, any API detail, URL, field, or dependency not verifiable offline/in-sandbox is recorded here rather than guessed.

1. **Order Count Field in Upstox V3 `MarketDataFeedV3.proto` Depth (`D2`)**
   - The vendored `MarketDataFeedV3.proto` (`upstox-python-sdk==2.23.0`) defines `Quote` with fields `bidQ` (`int64`), `bidP` (`double`), `askQ` (`int64`), `askP` (`double`). There is **no `orders` (number of orders at price level) field** in the V3 protobuf schema.
   - **Action in D2:** Include an explicit nullable `orders` column (`Int64`, set to `None`) in `depth` Parquet schema and note this limitation rather than fabricating order counts.

2. **Upstox V3 Depth Cadence: Event-Level vs. Snapshot-Throttled (`D2`)**
   - Cannot be verified without a live market-hours capture.
   - **Action:** D2 generates `data/health/date=.../update_rates.json` and `docs/phase1/UPDATE_RATE_REPORT.md` from actual recorded inter-update deltas to resolve this empirically.

3. **Python 3.14 Compatibility & Package Pinning (`hypothesis`, `powernse`, `nselib`) (`D3`/`D5`)**
   - Verified installed locally on Python 3.14.4: `hypothesis==6.177.2`, `powernse==0.7.0`, `nselib==2.5.1`. Release-age >= 14 days check pending user confirmation; `powernse` and `nselib` remain optional scraping sources (cached to disk, never required for tests). `ruff`/`black` excluded per user instruction.
   - **Action:** Pin only packages Phase 1 code imports in `requirements-phase1.txt`.

4. **Vendoring `marketcalls/india-index-pit-universe` Snapshot (`D3`)**
   - **Resolved:** Snapshot vendored at `data/reference/nse/india_index_pit_universe/` (pinned commit SHA `10bd1e25f93327b8b2d5f199ffcdc23bfe4c9b97`, snapshot date `2026-12-22`, MIT `LICENSE` verified, 41 indices including `NIFTY100` from `2015-01-01` through `2026-12-02`, 100/100 current constituents resolving against `NSE.json.gz`).
   - **Rollout Gate:** First live sessions default to `nifty50` + indices; `--universe nifty100` is selectable via CLI and becomes default only after a zero-drop full session + frame-rate review.

5. **Cost Schedule & Exchange Transaction / IPFT Reconciliation (`D4`)**
   - **Resolved for NSE Equity Cash (effective `2026-03-01`):** NSE Exchange Transaction Charge `0.00297%` + IPFT `0.0001%` = `0.00307%` combined on each leg is verified (`verified: true`, `UNVERIFIED` removed from IPFT). Upstox calculator's `0.00345%` is treated as the BSE rate, not NSE.
   - **Remaining open item:** `upstox_intraday_equity` brokerage profile (`min(Rs 20, 0.05%)`) remains marked `UNVERIFIED` (comparison-only vs. `navia_intraday_equity` Rs 0 brokerage), and `scripts/reconcile_costs.py` must be validated against real Navia contract notes once supplied.

6. **Optional `fixed_monthly_costs` (`D4`)**
   - User-specific Upstox API / infra costs are not assumed. Included as an optional config field defaulting to `0.0` until filled by the user.

7. **Upstox Instrument Master URL & Intraday Candle API Behavior (`D1`/`D5`)**
   - `nse_universe/manager.py` uses `https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz`, and `data/reference/upstox/NSE.json.gz` is present locally. Confirm whether `NSE.json.gz` CDN URL refreshes cleanly during live pre-open check.

8. **Upstox Intraday Candle V3 vs. Tick-Replayed 5-min Candle Tolerance (`D5`, `G4`)**
   - Exact close/volume differences between Upstox `GET /v3/historical-candle/intraday/{instrumentKey}/minutes/5`, feed-delivered `marketOHLC` 1-min bars, `vtt`-delta replay candles, and summed-`ltq` candles cannot be guessed beforehand.
   - **Action:** `CANDLE_DIFF_REPORT.md` will report empirical per-symbol distributions first; `G4` stays informational until tolerance is set from evidence.

9. **Pre-Open Daily Token & System Health Check (`08:55 IST`) (`D1`)**
   - Upstox OAuth access tokens expire daily (~03:30 IST) and require daily regeneration before market open. Starting the recorder with an expired/missing token, stale clock (NTP drift), low disk space, or broken instrument mapping would cause silent data loss for the entire session.
   - **Action:** Implement a mandatory `08:55 IST` pre-open check (`python -m market_data.recorder --preopen-check`) calling a lightweight authenticated Upstox endpoint (`GET /v2/user/profile`), checking free disk space, NTP/clock offset, and instrument-key mapping resolution (`50/50` + indices). On any failure, send an alert via `jarvis.tasks.notifications.TelegramBotSink` (redacting all secrets) and exit non-zero. Verify live Telegram delivery and NTP probe behavior during dry-run/pre-open setup.

10. **NSE 2027 Trading Calendar Expiration (`2027-01-01`) (`D1`)**
    - `market/data/historical/nse_calendar.py` (`NSE_2026_TRADING_HOLIDAYS`) only lists 2026 holidays and expires on `2027-01-01`. No 2027 NSE holiday circular or cached Upstox 2027 holiday payload exists in the repo.
    - **Action:** At runtime, the recorder will query Upstox `GET /v2/market/holidays` (via `MarketHolidaysAndTimingsApi`) and fall back to static `NSETradingCalendar` only if the API is unreachable. Add verified 2027 holidays once fetched from Upstox `/v2/market/holidays` or an official NSE circular.

11. **Existing Nifty 50 PIT Ledger Horizon Ends `2026-10-15` (`D1-lite` / `D3`)**
    - `data/reference/nse/index_reconstitution/nifty50_point_in_time_ledger_v4.json` has `target_horizon.end = "2026-10-15"` (`effective_to = "2026-10-16"`), so `get_constituents_on_date("2026-12-22")` returns `0` symbols. Furthermore, `TATAMOTORS` (`INE155A01022` -> `TMPV`) and `ZOMATO` (`INE758T01015` -> `ETERNAL`) changed trading symbols.
    - **Action:** Integrated `marketcalls/india-index-pit-universe` (`10bd1e25f93327b8b2d5f199ffcdc23bfe4c9b97`) via `universe_as_of(...)` with `symbol_renames.csv` + ISIN mapping, and documented the `2026-10-15` diff (`TATAMOTORS -> TMPV`, `ZOMATO -> ETERNAL`, `WIPRO -> BSE`) in `docs/phase1/UNIVERSE_DIFF.md`.

12. **Corporate-Action Verified Splits/Bonuses Fixture Count (`7/10` Available in Repo) (`D3`)**
    - Inspecting all 18 JSONs under `data/reference/nse/corporate_actions/raw_circulars/` shows exactly **7 verified splits/bonuses** (`ITC 2016-07-01 BONUS 1:2`, `ICICIBANK 2017-06-20 BONUS 1:10`, `RELIANCE 2017-09-07 BONUS 1:1`, `TCS 2018-05-31 BONUS 1:1`, `INFY 2018-09-04 BONUS 1:1`, `HDFCBANK 2019-09-19 SPLIT 2->1`, `RELIANCE 2024-10-28 BONUS 1:1`).
    - Exact **unverified / unresolved corporate action circulars** on disk (`gap_count = 3` additional verified split/bonus circulars still needed to reach `>= 10`):
      1. `NSE_CMTR_57608.json` — `RELIANCE` Demerger of Jio Financial Services Limited (`ex_date=2023-07-20`, `unresolved_semantics=true`, missing verified cost allocation / discovered price ratio).
      2. `NSE_AUDIT_ITC-HOTELS-DEMERGER.json` — `ITC` Demerger of ITC Hotels Limited (`ex_date=2025-01-01`, `unresolved_semantics=true`, missing verified cost allocation / discovered price ratio).
      3. `NSE_CMTR_40842.json` (`BHARTIARTL` Rights 1:82 @ ₹220, `ex_date=2019-05-02`, `unresolved_semantics=true`), `NSE_CMTR_44365.json` (`RELIANCE` Rights 1:15 @ ₹1257, `ex_date=2020-05-13`, `unresolved_semantics=true`), `NSE_CMTR_49805.json` (`BHARTIARTL` Rights 1:14 @ ₹535, `ex_date=2021-10-05`, `unresolved_semantics=true`) — rights cum-prices / TERP unverified, plus `NSE_AUDIT_DIVIDENDS_PILOT10_2016_2026.json` (`262` pilot-10 aggregate dividends unverified).
    - The remaining circular files are non-adjusting mergers (`NSE_AUDIT_SBIN-AMALGAMATION-2017.json`, `NSE_CMTR_57427.json` HDFCBANK) and verified absence audits (`NSE_AUDIT_AXISBANK-CAPITAL-2016-2026.json`, `NSE_AUDIT_LT-CAPITAL-2016-2026.json`, `NSE_AUDIT_SBIN-CAPITAL-2016-2026.json`).
    - **Action:** `data/reference/nse/corporate_actions/phase1_verified_splits_bonuses.json` contains strictly these 7 verified records (`G7` reports `PARTIAL` until 3 additional NSE-verified split/bonus circulars or discovered demerger/TERP terms are supplied).
