# STOCK_BOT local deployment A-J

Local-first runtime for the personal STOCK_BOT project. GitHub remains source control and CI. Live broker execution remains locked.

## V1 local manual-review workflow

The canonical V1 dashboard is local-only and binds to loopback (`127.0.0.1` by default).

It is connected to the V1 real-market manual-review runtime:

**Upstox Market Data → Research → Analysis → Prediction → Strategy → Risk → V1 Snapshot → Local Dashboard → Vishal ACCEPT/REJECT → Manual BUY/SELL**

No dashboard action submits a broker order.

### Setup

    bash deploy_local/install.sh
    cp deploy_local/.env.example .env
    chmod 600 .env
    bash deploy_local/preflight.sh

Configure the required Upstox, model, and read-only risk-context values in `.env`.

### Start the V1 review runtime

    bash deploy_local/start.sh review

The runtime writes the authoritative observation-only snapshot to:

    .stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json

Set `STOCK_BOT_SESSION_ID` and `STOCK_BOT_OPERATOR_SNAPSHOT` if you want a different session/path.

### Start the dashboard

    bash deploy_local/start_dashboard.sh

Open:

    http://127.0.0.1:8765/

The dashboard journal is stored locally at:

    .stock_bot_runtime/sessions/LOCAL-REVIEW/manual_review.jsonl

Use `bash deploy_local/stop.sh` to stop the runtime and dashboard.

## Runtime preflight

Before the first real-market review session:

    python -m scripts.validate_live_review_env

For a bounded read-only market/account observation:

    python -m scripts.validate_live_review_runtime --symbol RELIANCE

A successful preflight does not authorize trading. It only confirms configuration shape; live risk freshness and the human-review boundary remain authoritative.

## Other local modes

Run virtual paper mode:

    bash deploy_local/start.sh paper

Run market-feed shadow mode:

    bash deploy_local/start.sh shadow

Run the dashboard only when a V1 operator snapshot already exists:

    bash deploy_local/start_dashboard.sh

The V1 dashboard intentionally does not use the legacy paper dashboard server.