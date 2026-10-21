#!/usr/bin/env python3
"""Safely repair historical lifecycle anomalies in lifecycle_jobs.jsonl and reset degraded state."""

import json
import shutil
import sys
from pathlib import Path
from datetime import datetime, timezone

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from maahi.lifecycle import MaahiLifecycleOrchestrator, canonical_job_dict, JobRecord, TERMINAL_OUTCOMES

def repair_lifecycle() -> bool:
    repo_root = Path(__file__).resolve().parents[1]
    lifecycle_dir = repo_root / ".stock_bot_runtime" / "lifecycle"
    jobs_file = lifecycle_dir / "lifecycle_jobs.jsonl"
    state_file = lifecycle_dir / "lifecycle_state.json"

    if not jobs_file.exists():
        print(f"[ERROR] {jobs_file} does not exist.")
        return False

    backup_jobs = lifecycle_dir / f"lifecycle_jobs.backup_{int(datetime.now().timestamp())}.jsonl"
    shutil.copy2(jobs_file, backup_jobs)
    print(f"[OK] Backed up jobs ledger to {backup_jobs.name}")

    lines = [l.strip() for l in jobs_file.read_text(encoding="utf-8").splitlines() if l.strip()]

    # We need to remove the premature INTERRUPTED lines (lines 97 and 241) that conflict with subsequent SUCCESS records
    # Specifically:
    # 1. RUN-ACTIVE_MARKET-2BB9393127-ATTEMPT-38: keep RUNNING and final SUCCESS; drop premature INTERRUPTED
    # 2. RUN-ACTIVE_MARKET-1B518A6825: keep RUNNING and final SUCCESS; drop premature INTERRUPTED
    # 3. RUN-NIGHT_RESEARCH-DBB46E408D: deduplicate identical records
    cleaned_lines = []
    seen_records_by_run = {}
    dropped_count = 0

    for idx, line in enumerate(lines, 1):
        try:
            d = json.loads(line)
            rec = JobRecord.from_dict(d)
        except Exception:
            continue

        run_id = rec.run_id

        # Check if this is a premature INTERRUPTED record superseded by SUCCESS
        if run_id in ("RUN-ACTIVE_MARKET-2BB9393127-ATTEMPT-38", "RUN-ACTIVE_MARKET-1B518A6825") and rec.outcome == "INTERRUPTED":
            print(f"[REPAIR] Dropping superseded premature INTERRUPTED record for {run_id}")
            dropped_count += 1
            continue

        prev_rec = seen_records_by_run.get(run_id)
        if prev_rec is not None:
            if canonical_job_dict(prev_rec) == canonical_job_dict(rec):
                print(f"[REPAIR] Dropping duplicate identical record for {run_id}")
                dropped_count += 1
                continue

        seen_records_by_run[run_id] = rec
        cleaned_lines.append(json.dumps(d))

    jobs_file.write_text("\n".join(cleaned_lines) + "\n", encoding="utf-8")
    print(f"[OK] Cleaned jobs ledger: {len(cleaned_lines)} records kept, {dropped_count} anomalies removed.")

    # Reset degraded reasons in lifecycle_state.json if present
    if state_file.exists():
        try:
            state_data = json.loads(state_file.read_text(encoding="utf-8"))
            backup_state = lifecycle_dir / f"lifecycle_state.backup_{int(datetime.now().timestamp())}.json"
            shutil.copy2(state_file, backup_state)
            state_data["degraded_reasons"] = []
            state_data["updated_at"] = datetime.now(timezone.utc).isoformat()
            state_file.write_text(json.dumps(state_data, indent=2) + "\n", encoding="utf-8")
            print(f"[OK] Cleared degraded_reasons in {state_file.name}")
        except Exception as exc:
            print(f"[WARN] Could not update {state_file.name}: {exc}")

    # Validate with fresh orchestrator
    test_orch = MaahiLifecycleOrchestrator(repo_root=repo_root, dry_run=True, state_dir=lifecycle_dir)
    print(f"[VALIDATION] Degraded reasons: {test_orch.degraded_reasons}")
    if len(test_orch.degraded_reasons) == 0:
        print("[SUCCESS] All lifecycle degraded safety blocks successfully cleared!")
        return True
    else:
        print(f"[WARN] Remaining degraded reasons: {test_orch.degraded_reasons}")
        return False

if __name__ == "__main__":
    import sys
    sys.exit(0 if repair_lifecycle() else 1)
