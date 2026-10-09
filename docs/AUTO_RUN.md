# STOCK_BOT Local Validation and Observation Runner

## Normal command

```bash
chmod +x run_all.sh
./run_all.sh
```

Optional fast iteration when the full regression suite has already been run for the current code change:

```bash
./run_all.sh --skip-tests
```

The normal command runs the non-integration regression suite, attempts integration tests, checks the fail-closed readiness gate, and then runs the NSE scanner/review only when their prerequisites are present. It does not run a timed loop.

## Machine-readable results

Each run writes a timestamped log and JSON status under `artifacts/auto_run/`. The JSON contains an overall status plus a `stages` list with `PASS`, `FAIL`, `WARN`, `BLOCKED`, or `SKIPPED`. JSON is parsed again after writing so malformed status output cannot be reported as success.

- A mandatory regression failure produces non-zero exit status and overall `FAIL`.
- Missing provider/model prerequisites are explicitly `BLOCKED`; the runner does not repeatedly call a stage that cannot start.
- A fail-closed readiness result is expected until all independent release evidence exists; it is recorded as `BLOCKED`, not misrepresented as passing.
- Integration tests that fail or are unavailable are warnings, not a false claim of success.

## NSE provider prerequisites

Set one of the supported environment variables in your local shell (do not commit secrets):

```bash
export UPSTOX_ACCESS_TOKEN='your-current-token'
# UPSTOX_API_KEY is also accepted by the existing quote client if that is how your local setup is configured.
```

The runner checks presence without printing credentials. A present token is not proof of validity; the scanner's authenticated request is the actual check.

## Manual-review prerequisites

Manual review is only started if an existing model artifact and explicit data/feature contract versions are provided:

```bash
export STOCK_BOT_MODEL_ARTIFACT='/absolute/path/to/validated-model-artifact'
export STOCK_BOT_DATA_VERSION='your-frozen-data-version'
export STOCK_BOT_FEATURE_VERSION='your-frozen-feature-version'
# Optional:
export STOCK_BOT_MODEL_VERSION='phase9-logistic-v1'
export STOCK_BOT_MODEL_SHA256='expected-sha256'
export STOCK_BOT_OPERATOR_SNAPSHOT='/absolute/path/to/operator-snapshot.json'
export STOCK_BOT_PORTFOLIO_SNAPSHOT='/absolute/path/to/portfolio-snapshot.json'
```

If `STOCK_BOT_MODEL_SHA256` is omitted, the runner calculates the artifact's SHA-256 for the runtime invocation. Use a known, independently recorded checksum when available. It will not search for an arbitrary pickle/joblib file, train a model, or manufacture validation evidence.

## Safety boundary

The runner never enables or submits live broker orders. Research/scan/review are not execution authorization. Existing Strategy, Risk, Safety, Portfolio and human-review boundaries remain authoritative.

## Full roadmap

See `AUTO_RUN_ROADMAP.md` for the complete implementation and validation backlog.
