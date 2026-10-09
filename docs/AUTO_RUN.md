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

The normal command runs the non-integration regression suite, attempts integration tests, checks the fail-closed readiness gate, and runs the NSE scanner/review only when prerequisites are present. There is no timed loop.

## Machine-readable results

Each run writes a timestamped log and JSON status under `artifacts/auto_run/`. The JSON contains an overall status plus a `stages` list with `PASS`, `FAIL`, `WARN`, `BLOCKED`, or `SKIPPED`. JSON is parsed again after writing.

- Mandatory regression failure produces non-zero exit status and overall `FAIL`.
- Missing provider/model prerequisites are `BLOCKED`; the runner does not repeatedly call a stage that cannot start.
- A fail-closed readiness result is recorded as `BLOCKED`, not misrepresented as passing.
- Integration tests that fail or are unavailable are warnings, not a false claim of success.

## Local environment

The runner automatically loads project-local `.env` and `deploy_local/.env` files if present. Those files are sourced as shell assignments, so only use trusted local files. Existing environment variables may be overridden by these files because the runner loads them before checking prerequisites. Never commit access tokens or other secrets. If you prefer not to use dotenv files, export the required variables in the terminal.

## NSE provider prerequisites

The scanner accepts `UPSTOX_ACCESS_TOKEN` or `UPSTOX_API_KEY`:

```bash
export UPSTOX_ACCESS_TOKEN='your-current-token'
```

The runner checks presence without printing credentials. A present token is not proof of validity; the scanner's authenticated request is the actual check.

## Manual-review prerequisites

Manual review starts only when an existing model artifact is present. The runner first checks the canonical repository path `data/models/phase9/phase9_logistic_v1.pkl`; an explicit `STOCK_BOT_MODEL_ARTIFACT` overrides it. The default contract versions are `upstox-live-v1` and `v1.0`, and can be overridden with environment variables:

```bash
export STOCK_BOT_MODEL_ARTIFACT='/absolute/path/to/validated-model-artifact'
export STOCK_BOT_DATA_VERSION='your-frozen-data-version'  # optional override
export STOCK_BOT_FEATURE_VERSION='your-frozen-feature-version'  # optional override
# Optional:
export STOCK_BOT_MODEL_VERSION='phase9-logistic-v1'
export STOCK_BOT_MODEL_SHA256='expected-sha256'
export STOCK_BOT_OPERATOR_SNAPSHOT='/absolute/path/to/operator-snapshot.json'
export STOCK_BOT_PORTFOLIO_SNAPSHOT='/absolute/path/to/portfolio-snapshot.json'
```

If `STOCK_BOT_MODEL_SHA256` is omitted, the runner calculates the artifact's SHA-256 for this invocation. Use an independently recorded checksum when available. It will not select an arbitrary pickle/joblib file or fabricate a model.

If the canonical artifact is absent, the review stage is explicitly blocked. The repository provides `scripts/export_phase9_logistic_artifact.py` to train/export from an explicit frozen dataset. Only run it with the actual approved dataset and provenance values:

```bash
python scripts/export_phase9_logistic_artifact.py \
  --dataset /absolute/path/to/frozen_training_dataset.parquet \
  --output data/models/phase9/phase9_logistic_v1.pkl \
  --dataset-version YOUR_FROZEN_DATASET_VERSION \
  --feature-version v1.0 \
  --code-version YOUR_GIT_COMMIT_SHA
```

Review the script's train/calibration/validation/test row counts and save its printed SHA-256. Exporting an artifact does not prove OOS, walk-forward, paper, or production readiness; those gates remain independent.

## Safety boundary

The runner never enables or submits live broker orders. Research/scan/review are not execution authorization. Existing Strategy, Risk, Safety, Portfolio and human-review boundaries remain authoritative.

## Full roadmap

See `AUTO_RUN_ROADMAP.md` for the complete implementation and validation backlog.
