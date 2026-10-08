# STOCK_BOT One-Command Automation

## Commands

```bash
chmod +x run_all.sh
./run_all.sh
```

Bounded one-hour market-session observation/paper mode:

```bash
./run_all.sh --one-hour
```

## What the runner does

- single-instance lock;
- Python environment check;
- full non-integration regression;
- integration test attempt;
- readiness check;
- whole-NSE observation scan;
- existing NSE manual-review pipeline;
- five-minute bounded cycles in one-hour mode;
- structured terminal status;
- machine-readable artifact under `artifacts/auto_run/`.

## Safety

The runner never enables or submits live broker orders. It is an orchestration launcher over the repository's existing boundaries. Live execution remains locked by design.

## Failure policy

Mandatory regression failure returns non-zero. Provider-dependent stages may warn and continue when their credentials or external services are unavailable. Critical data/risk/safety failures must remain fail-closed inside the underlying engines.

## Roadmap

See `AUTO_RUN_ROADMAP.md` for the complete implementation and validation backlog.
