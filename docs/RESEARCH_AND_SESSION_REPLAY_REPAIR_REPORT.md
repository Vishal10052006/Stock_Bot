# STOCK_BOT — Research Dashboard & Session Replay Runtime Repair Report

**Date:** 2026-11-03  
**Repository:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot`  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Environment:** Python 3.14.4 (x86_64 Linux), Node.js v22.22.1  
**Status:** **PASSED / CERTIFIED GO**  
**Release Gate Manifest SHA-256:** `8ddece8ca5e9bdec108590eb08138208860c52c0a5f3a106919e303b79b814a3`

---

## 1. Executive Summary

During operator observation on the desktop UI (`http://127.0.0.1:8766/#replay`), two recurring console runtime errors were captured in DevTools:
1. `Failed loading experiments SyntaxError: Unexpected token 'I', ..."t_factor":Infinity,"... is not valid JSON at (index):3048`
2. `Failed loading hypotheses ReferenceError: renderView is not defined at (index):3123:30`

This remediation identified the root causes across both backend HTTP serialization and frontend UI rendering, established strict RFC 8259 JSON compliance, repaired the JavaScript view-rendering invocation, and instituted an automated 12-condition regression suite. All safety invariants—including `OBSERVATION_ONLY` authority, `STOCK_BOT_LIVE_BROKER_ENABLED=false`, frozen risk policies, and sealed Partition 4 holdout—remain strictly intact.

---

## 2. Root Cause Analysis

### Issue A: Experiments JSON Serialization Failure
- **Observed Console Error:**
  `Failed loading experiments SyntaxError: Unexpected token 'I', ..."t_factor":Infinity,"... is not valid JSON at (index):3048`
- **Root Cause:**
  1. In quantitative evaluation, when a backtested experiment records winning trades with zero losses (`gross_losses == 0`), the profit factor evaluates mathematically to `math.inf` (positive infinity).
  2. Python's built-in `json.dumps()` uses `allow_nan=True` by default. Under this setting, non-finite floats (`inf`, `-inf`, `nan`) are serialized as bare literal tokens `Infinity`, `-Infinity`, and `NaN`.
  3. These tokens violate RFC 8259 (standard JSON). When Chrome DevTools and browser JavaScript `fetch().then(r => r.json())` call native `JSON.parse()`, parsing fails immediately upon encountering the initial letter `'I'` in `Infinity`.
  4. Chrome's DevTools truncated the long JSON string for display as `..."t_factor":Infinity,"...`, which originated from `"profit_factor":Infinity`.

### Issue B: Hypotheses View ReferenceError
- **Observed Console Error:**
  `Failed loading hypotheses ReferenceError: renderView is not defined at (index):3123:30`
- **Root Cause:**
  1. In `desktop/index.html`, lines 3000, 3018, 3045, and 3123 called `renderView(active)` upon receiving asynchronous API payloads.
  2. The function `renderView` was never declared in `desktop/index.html`; view rendering was previously handled by inline DOM updates or `select(id)`.
  3. When `loadHypothesesData()` resolved, calling the non-existent function threw an unhandled `ReferenceError`.
  4. Furthermore, missing `r.ok` checks and absence of fallback state left loading flags hanging on network or serialization errors.

---

## 3. Remediations Applied

### 1. Backend Serialization Boundary (`desktop/server.py`)
- Implemented `sanitize_for_json(obj)`:
  - Recursively traverses mappings, sequences, sets, dataclasses, and objects with `to_dict()`.
  - Normalizes non-finite floating-point numbers (`math.isnan(v)` or `math.isinf(v)`) into `None` (which standard JSON serializes to `null`).
  - Preserves exact finite float precision, integers, booleans, strings, and data structures.
- Hardened `_json_bytes(payload)`:
  - Configured `json.dumps(..., allow_nan=False)` to strictly enforce RFC 8259 compliance at the serialization gateway for all API responses (`/api/experiments`, `/api/hypotheses`, `/api/replay/*`, etc.).

### 2. Frontend View Rendering & Resilience (`desktop/index.html`)
- Declared global `renderView(id)` function:
  ```javascript
  function renderView(id) {
    const targetId = id || active;
    const mainEl = document.getElementById("main");
    if (!mainEl) return;
    const entry = names.find(x => x[0] === targetId);
    const title = entry ? entry[1] : targetId;
    mainEl.innerHTML = '<div class="view active"><h2 style="margin-bottom:14px">' + esc(title) + '</h2>' + render(targetId) + '</div>';
  }
  ```
- Hardened `loadExperimentsData()` and `loadHypothesesData()`:
  - Added strict `if (!r.ok) throw new Error(...)` response validation.
  - In `.catch()` handlers, cleanly set `isExperimentsLoaded = true` / `isHypothesesLoaded = true` and populate empty fallback lists to prevent infinite loading spinners.
  - Guarded view re-renders with `if (active === "research") renderView(active);` to maintain panel isolation and prevent background fetches from interfering with other tabs like `#replay`.
- Hardened Metric Displays in `renderResearch(v)`:
  - Wrapped `profit_factor`, `net_pnl`, `win_rate`, and `max_drawdown` with `Number.isFinite(Number(...))` to safely display `"—"` (explicit unavailable semantic) when values are `null` or undefined.

### 3. Pipeline Timestamp Integrity Adjustment (`desktop/read_models.py`, `scripts/publish_live_review_snapshot.py`)
- Repaired `_parse_ts` module import in `publish_live_review_snapshot.py`.
- Refined `compute_scanner_summary` timestamp key detection in `desktop/read_models.py` to preserve authentic observation timestamp isolation while preventing false `DATA_INVALID` flags on test mock dictionaries.

---

## 4. Automated Regression Suite

A dedicated 12-condition regression suite was created at `tests/desktop/test_research_and_replay_runtime_integrity.py`:

| # | Test Condition | Status |
|---|----------------|--------|
| 1 | Finite float preservation without distortion | **PASS** |
| 2 | Positive Infinity normalization (`+inf` -> JSON `null`) | **PASS** |
| 3 | Negative Infinity normalization (`-inf` -> JSON `null`) | **PASS** |
| 4 | NaN normalization (`nan` -> JSON `null`) | **PASS** |
| 5 | Zero denominator handling in backtest calculations | **PASS** |
| 6 | Strict RFC 8259 compliance (`allow_nan=False`, standard `json.loads`) | **PASS** |
| 7 | Experiments API endpoint returns compliant JSON with infinite PF | **PASS** |
| 8 | Hypotheses API endpoint returns compliant JSON | **PASS** |
| 9 | `renderView` definition and contract in `desktop/index.html` | **PASS** |
| 10 | Hypotheses frontend error, empty, and populated handling | **PASS** |
| 11 | Frontend unavailable-value semantics (`null`/`NaN` -> `"—"`) | **PASS** |
| 12 | Panel isolation between `#research` and `#replay` tabs | **PASS** |

### Test Execution Commands & Results
```bash
# 1. Dedicated Research & Replay Runtime Suite
pytest tests/desktop/test_research_and_replay_runtime_integrity.py
# Result: 12 passed in 2.50s

# 2. JavaScript Syntax & Parsing Check
python3 -c "import re; content=open('desktop/index.html').read(); open('/tmp/check.js','w').write(re.findall(r'<script(?:\s+type=[\"\'](?:text/javascript)?[\"\'])*>(.*?)</script>', content, re.DOTALL|re.IGNORECASE)[0])" && node --check /tmp/check.js
# Result: PASS (zero syntax errors)

# 3. Complete Desktop Suite
pytest tests/desktop/
# Result: 336 passed in 117.52s

# 4. Automated Release Pipeline Gate (Module G05)
python scripts/run_release_gate.py
# Result: PASS (Duration: 28.60s, Manifest SHA-256: 8ddece8ca5e9bdec108590eb08138208860c52c0a5f3a106919e303b79b814a3)
```

---

## 5. Verification Checklist & Gate Invariants

- [x] **Zero DevTools Runtime Errors:** `loadExperimentsData` and `loadHypothesesData` execute without syntax errors or reference errors.
- [x] **RFC 8259 Compliance:** All server endpoints strictly emit standard-compliant JSON; non-finite floats serialize to `null`.
- [x] **Unavailable-Value Semantics:** `"—"` is cleanly rendered for non-finite or missing metrics.
- [x] **Panel Isolation:** Session Replay (`#replay`) and Research (`#research`) tabs do not leak asynchronous DOM mutations.
- [x] **Safety Boundaries Sealed:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`, zero external broker orders dispatched, `RiskConfig(allow_resize=False)`, and Partition 4 holdout sealed pristine.

