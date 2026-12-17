"""File and Project Assistant for Module F02.

Provides bounded, safe search, read, summary, and structural organization
of approved project files confined within designated repository roots.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import fnmatch
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


class FileAccessError(PermissionError):
    """Raised when an operation attempts to access files outside approved roots."""


@dataclass(frozen=True, slots=True)
class FileSearchResult:
    """Result of a bounded file search query."""

    query: str
    matches: tuple[str, ...]
    count: int
    root_dir: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "matches": list(self.matches),
            "count": self.count,
            "root_dir": self.root_dir,
        }


@dataclass(frozen=True, slots=True)
class FileReadResult:
    """Bounded content read from an approved project file."""

    path: str
    content: str
    total_lines: int
    lines_read: int
    truncated: bool
    size_bytes: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "content": self.content,
            "total_lines": self.total_lines,
            "lines_read": self.lines_read,
            "truncated": self.truncated,
            "size_bytes": self.size_bytes,
        }


@dataclass(frozen=True, slots=True)
class FileSummary:
    """Structural metadata and header summary of a project file."""

    path: str
    extension: str
    size_bytes: int
    line_count: int
    header_preview: str
    is_code: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "extension": self.extension,
            "size_bytes": self.size_bytes,
            "line_count": self.line_count,
            "header_preview": self.header_preview,
            "is_code": self.is_code,
        }


class FileProjectAssistant:
    """Assists with searching, reading, summarizing, and organizing project files within allowed boundaries."""

    MAX_READ_BYTES = 65_536  # 64 KB per read limit
    MAX_SEARCH_RESULTS = 100

    def __init__(self, approved_roots: Sequence[Path | str] | None = None) -> None:
        if approved_roots:
            self._approved_roots = tuple(Path(r).resolve() for r in approved_roots)
        else:
            self._approved_roots = (Path.cwd().resolve(),)

    @property
    def approved_roots(self) -> tuple[Path, ...]:
        return self._approved_roots

    def _validate_path(self, target: Path | str) -> Path:
        """Verify that target resolves strictly within at least one approved root."""
        p = Path(target)
        if not p.is_absolute():
            resolved = (self._approved_roots[0] / p).resolve()
        else:
            resolved = p.resolve()

        for root in self._approved_roots:
            try:
                resolved.relative_to(root)
                return resolved
            except ValueError:
                continue
        raise FileAccessError(
            f"Path '{target}' resolves to '{resolved}' which is outside approved project roots: "
            f"{[str(r) for r in self._approved_roots]}"
        )

    def search_files(
        self,
        pattern: str = "*",
        extension: str | None = None,
        max_results: int = 50,
        subfolder: str | None = None,
    ) -> FileSearchResult:
        """Search for files matching name or extension patterns within approved workspace."""
        base_dir = self._approved_roots[0]
        if subfolder:
            base_dir = self._validate_path(base_dir / subfolder)

        limit = min(max_results, self.MAX_SEARCH_RESULTS)
        matches: list[str] = []

        ext_filter = f".{extension.lstrip('.')}" if extension else None

        for root, dirs, files in os.walk(base_dir):
            # Skip hidden and cache directories
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__" and d != "node_modules"]
            for f in sorted(files):
                if ext_filter and not f.endswith(ext_filter):
                    continue
                if fnmatch.fnmatch(f, pattern):
                    full_p = Path(root) / f
                    try:
                        rel = str(full_p.relative_to(self._approved_roots[0]))
                    except ValueError:
                        rel = str(full_p)
                    matches.append(rel)
                    if len(matches) >= limit:
                        break
            if len(matches) >= limit:
                break

        return FileSearchResult(
            query=f"pattern={pattern}, ext={extension}",
            matches=tuple(matches),
            count=len(matches),
            root_dir=str(base_dir),
        )

    def read_file(
        self,
        rel_or_abs_path: str,
        start_line: int = 1,
        end_line: int | None = None,
    ) -> FileReadResult:
        """Read safe, bounded slice of an approved project file."""
        target = self._validate_path(rel_or_abs_path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {rel_or_abs_path}")

        file_size = target.stat().st_size
        text = target.read_text(encoding="utf-8", errors="replace")
        all_lines = text.splitlines()
        total_lines = len(all_lines)

        s_idx = max(start_line - 1, 0)
        e_idx = min(end_line, total_lines) if end_line is not None else total_lines
        selected_lines = all_lines[s_idx:e_idx]

        content = "\n".join(selected_lines)
        truncated = False
        if len(content.encode("utf-8")) > self.MAX_READ_BYTES:
            content = content[: self.MAX_READ_BYTES]
            truncated = True

        return FileReadResult(
            path=str(target),
            content=content,
            total_lines=total_lines,
            lines_read=len(selected_lines),
            truncated=truncated,
            size_bytes=file_size,
        )

    def summarize_file(self, rel_or_abs_path: str) -> FileSummary:
        """Inspect structural file summary and preview docstrings/headers."""
        target = self._validate_path(rel_or_abs_path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {rel_or_abs_path}")

        file_size = target.stat().st_size
        ext = target.suffix.lower()
        is_code = ext in {".py", ".sh", ".js", ".ts", ".html", ".css", ".sql", ".json", ".yaml", ".yml"}

        text = target.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        preview = "\n".join(lines[:10]) if lines else ""

        return FileSummary(
            path=str(target),
            extension=ext,
            size_bytes=file_size,
            line_count=len(lines),
            header_preview=preview,
            is_code=is_code,
        )

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module F02 file assistant tools with the Jarvis ToolRegistry."""

        def search_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            pattern = str(params.get("pattern", "*")).strip()
            ext = params.get("extension")
            max_res = int(params.get("max_results", 30))
            sub = params.get("subfolder")
            res = self.search_files(
                pattern=pattern or "*",
                extension=str(ext).strip() if ext else None,
                max_results=max_res,
                subfolder=str(sub).strip() if sub else None,
            )
            return res.as_dict()

        def read_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            path = str(params.get("path", "")).strip()
            start = int(params.get("start_line", 1))
            end = params.get("end_line")
            res = self.read_file(
                path,
                start_line=start,
                end_line=int(end) if end is not None else None,
            )
            return res.as_dict()

        def summary_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            path = str(params.get("path", "")).strip()
            res = self.summarize_file(path)
            return res.as_dict()

        registry.register(
            ToolDefinition(
                tool_id="project_file_search",
                name="project_file_search",
                description="Search for approved project files by name pattern or extension.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("pattern", str, "File name pattern (e.g. *.py, *test*)", required=False, default="*"),
                    ToolParameter("extension", str, "File extension filter (e.g. py, md, json)", required=False, default=None),
                    ToolParameter("max_results", int, "Max results to return", required=False, default=30),
                    ToolParameter("subfolder", str, "Optional subfolder to constrain search", required=False, default=None),
                ),
                handler=search_handler,
                is_idempotent=True,
            )
        )

        registry.register(
            ToolDefinition(
                tool_id="project_file_read",
                name="project_file_read",
                description="Read bounded lines from an approved project file.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("path", str, "Path to the project file", required=True),
                    ToolParameter("start_line", int, "Line number to start reading from (1-indexed)", required=False, default=1),
                    ToolParameter("end_line", int, "Optional end line number", required=False, default=None),
                ),
                handler=read_handler,
                is_idempotent=True,
            )
        )

        registry.register(
            ToolDefinition(
                tool_id="project_file_summary",
                name="project_file_summary",
                description="Inspect file metadata, size, line count, and header docstring.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("path", str, "Path to the project file", required=True),
                ),
                handler=summary_handler,
                is_idempotent=True,
            )
        )
