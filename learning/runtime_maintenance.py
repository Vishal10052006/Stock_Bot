"""Runtime log rotation and gzip archival for .stock_bot_runtime/.

Prevents unbounded disk growth (e.g., multi-GB canonical_decisions.jsonl and
observation logs) during 24/7 background operation by copy-truncating oversized
logs into timestamped .gz archives and pruning old archives beyond retention.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import gzip
from pathlib import Path
import shutil


@dataclass(frozen=True, slots=True)
class RotationReport:
    """Summary of runtime log rotation and archival."""

    scanned_files: int
    rotated_files: tuple[str, ...]
    pruned_archives: tuple[str, ...]
    bytes_reclaimed_estimate: int
    dry_run: bool


def rotate_runtime_logs(
    runtime_dir: Path | str = Path(".stock_bot_runtime"),
    *,
    max_file_mb: float = 250.0,
    keep_archives: int = 5,
    extensions: tuple[str, ...] = (".jsonl", ".log"),
    dry_run: bool = False,
) -> RotationReport:
    """Compress and truncate oversized runtime logs and prune old .gz archives.

    Args:
        runtime_dir: Root runtime directory to scan.
        max_file_mb: Rotate files strictly larger than this size in MiB.
        keep_archives: Number of newest .gz archives to retain per stem.
        extensions: File suffixes eligible for rotation.
        dry_run: When True, report candidates without modifying files.

    Returns:
        RotationReport summarizing rotated and pruned files.
    """
    root = Path(runtime_dir)
    if not root.exists():
        return RotationReport(0, (), (), 0, dry_run)

    threshold_bytes = int(max(1.0, float(max_file_mb)) * 1024 * 1024)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    scanned = 0
    rotated: list[str] = []
    pruned: list[str] = []
    reclaimed = 0

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in extensions:
            continue
        scanned += 1
        size = path.stat().st_size
        if size <= threshold_bytes:
            continue

        rotated.append(str(path))
        if dry_run:
            reclaimed += size
            continue

        archive_path = path.with_name(f"{path.stem}.{stamp}{path.suffix}.gz")
        with path.open("rb") as src, gzip.open(archive_path, "wb", compresslevel=6) as dst:
            shutil.copyfileobj(src, dst)

        # Truncate active log in-place so open file descriptors remain valid
        with path.open("wb"):
            pass

        gz_size = archive_path.stat().st_size if archive_path.exists() else 0
        reclaimed += max(0, size - gz_size)

    # Prune old .gz archives per directory + base stem
    if not dry_run and keep_archives >= 0:
        grouped: dict[tuple[Path, str], list[Path]] = {}
        for gz in root.rglob("*.gz"):
            if not gz.is_file():
                continue
            stem_prefix = gz.name.split(".")[0]
            grouped.setdefault((gz.parent, stem_prefix), []).append(gz)

        for _, files in grouped.items():
            files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            for old in files[keep_archives:]:
                reclaimed += old.stat().st_size
                pruned.append(str(old))
                old.unlink(missing_ok=True)

    return RotationReport(
        scanned_files=scanned,
        rotated_files=tuple(rotated),
        pruned_archives=tuple(pruned),
        bytes_reclaimed_estimate=reclaimed,
        dry_run=dry_run,
    )
