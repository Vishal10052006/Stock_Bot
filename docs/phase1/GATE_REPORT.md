# Phase 1 Gate Report (`Data & Cost Truth`)

- **Generated (UTC):** `2026-12-23T12:01:26.561092+00:00`
- **Data Root:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data`
- **Recorded Sessions Under `data/raw`:** `0` / `20`
- **Counts:** `PASS=1`, `PASS (fixture only)=1`, `PARTIAL=1`, `FAIL=0`, `NOT_YET_EVALUABLE=6`

| Gate | Check | Status | Summary |
| --- | --- | --- | --- |
| `G1` | Decode Fidelity & Idempotency | **NOT_YET_EVALUABLE** | No live recorded sessions and decoded tables yet under data/raw & data/ticks (D2 decoder & replay verified on fake-WS fixtures; B1 schemas verified). |
| `G2` | Session Completeness (>=99% 1m bins) | **NOT_YET_EVALUABLE** | Requires >= 1 decoded live session under /home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/ticks (recorded_sessions=0). |
| `G3` | Replay Determinism (SHA-256 parity) | **NOT_YET_EVALUABLE** | Requires >= 1 recorded live raw session + live candles to verify replay SHA-256 == live SHA-256 (D2 fake-WS end-to-end candle parity verified). |
| `G4` | Candle Sanity vs Upstox API | **NOT_YET_EVALUABLE** | Awaiting live recorded session and Upstox V3 intraday candle reference to generate CANDLE_DIFF_REPORT.md. |
| `G5` | Prefix Invariance & Negative Controls | **PASS** | All 38 feature column(s) prefix-invariant across 20 cuts (rtol=1e-09). Negative controls caught: shift=True, center=True, full_z=True. |
| `G6` | Cost Model & Reconciliation | **PASS (fixture only)** | Navia RT=3.54812 bps (gst_on_ipft=True); core/backtest parity=True; reconcile passed=True (sample fixture only; no real broker contract notes reconciled yet, max_diff=0.0 INR); slippage_source=CONSERVATIVE_FALLBACK_LIQUIDITY_TIER. |
| `G7` | PIT Universe & Corporate Actions | **PARTIAL** | NIFTY100 symmetric diff (2020-06-15 vs 2026-12-02)=71 symbols; renames ok=True; verified CA splits/bonuses checked=7/10 (shortfall of 3 action(s) noted in OPEN_QUESTIONS.md); gap detector ok=True. |
| `G8` | Recorder Reliability (0 drops) | **NOT_YET_EVALUABLE** | No session_health.json found under data/health/date=* yet (offline fake-WebSocket zero-drop & reconnect suite passes). |
| `G9` | Recorded Session Volume (>=20 sessions) | **NOT_YET_EVALUABLE** | 0 / 20 recorded raw session(s) found under data/raw/date=* (awaiting live capture rollout). |

## Detailed Evidence

### G1 — Decode Fidelity & Idempotency (`NOT_YET_EVALUABLE`)

- **Summary:** No live recorded sessions and decoded tables yet under data/raw & data/ticks (D2 decoder & replay verified on fake-WS fixtures; B1 schemas verified).
- **Evidence JSON:** `{"depth_schema_fields": 11, "recorded_sessions": 0, "ticks_schema_fields": 16}`

### G2 — Session Completeness (>=99% 1m bins) (`NOT_YET_EVALUABLE`)

- **Summary:** Requires >= 1 decoded live session under /home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/ticks (recorded_sessions=0).
- **Evidence JSON:** `{"recorded_sessions": 0, "threshold_pct": 99.0}`

### G3 — Replay Determinism (SHA-256 parity) (`NOT_YET_EVALUABLE`)

- **Summary:** Requires >= 1 recorded live raw session + live candles to verify replay SHA-256 == live SHA-256 (D2 fake-WS end-to-end candle parity verified).
- **Evidence JSON:** `{"recorded_sessions": 0}`

### G4 — Candle Sanity vs Upstox API (`NOT_YET_EVALUABLE`)

- **Summary:** Awaiting live recorded session and Upstox V3 intraday candle reference to generate CANDLE_DIFF_REPORT.md.
- **Evidence JSON:** `{"candle_diff_report_exists": false, "recorded_sessions": 0}`

### G5 — Prefix Invariance & Negative Controls (`PASS`)

- **Summary:** All 38 feature column(s) prefix-invariant across 20 cuts (rtol=1e-09). Negative controls caught: shift=True, center=True, full_z=True.
- **Evidence JSON:** `{"cut_count": 20, "negative_controls_caught": {"centered_rolling": true, "full_sample_zscore": true, "shift_minus_1": true}, "prefix_invariance_passed": true}`

### G6 — Cost Model & Reconciliation (`PASS (fixture only)`)

- **Summary:** Navia RT=3.54812 bps (gst_on_ipft=True); core/backtest parity=True; reconcile passed=True (sample fixture only; no real broker contract notes reconciled yet, max_diff=0.0 INR); slippage_source=CONSERVATIVE_FALLBACK_LIQUIDITY_TIER.
- **Evidence JSON:** `{"core_vs_backtest_parity": true, "fixture_reconcile_passed": true, "navia_rt_bps_max": 3.54812, "navia_rt_bps_min": 3.54812, "real_contract_notes_reconciled": false, "reconcile_max_diff_inr": 0.0, "slippage_source": "CONSERVATIVE_FALLBACK_LIQUIDITY_TIER"}`

### G7 — PIT Universe & Corporate Actions (`PARTIAL`)

- **Summary:** NIFTY100 symmetric diff (2020-06-15 vs 2026-12-02)=71 symbols; renames ok=True; verified CA splits/bonuses checked=7/10 (shortfall of 3 action(s) noted in OPEN_QUESTIONS.md); gap detector ok=True.
- **Evidence JSON:** `{"gap_detector_ok": true, "nifty100_latest_count": 100, "nifty100_past_count": 101, "nifty100_sym_diff": 71, "renames_ok": true, "required_verified_ca": 10, "verified_ca_checked": 7}`

### G8 — Recorder Reliability (0 drops) (`NOT_YET_EVALUABLE`)

- **Summary:** No session_health.json found under data/health/date=* yet (offline fake-WebSocket zero-drop & reconnect suite passes).
- **Evidence JSON:** `{"health_file_count": 0}`

### G9 — Recorded Session Volume (>=20 sessions) (`NOT_YET_EVALUABLE`)

- **Summary:** 0 / 20 recorded raw session(s) found under data/raw/date=* (awaiting live capture rollout).
- **Evidence JSON:** `{"recorded_sessions": 0, "required_sessions": 20}`
