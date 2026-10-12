"""Deterministic historical replay clock for Module M5.

Provides an injectable, discrete time authority that advances chronologically
across historical decision intervals with zero dependency on system wall-clock time.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterator, Sequence
import pandas as pd


class ReplayClock:
    """Deterministic, monotonically non-decreasing replay clock."""

    def __init__(
        self,
        start_time: datetime | pd.Timestamp,
        end_time: datetime | pd.Timestamp,
        step_delta: timedelta = timedelta(minutes=5),
        explicit_timestamps: Sequence[datetime | pd.Timestamp] | None = None,
    ) -> None:
        if isinstance(start_time, pd.Timestamp):
            if start_time.tzinfo is None:
                raise ValueError("start_time must be timezone-aware")
            self._start = start_time.to_pydatetime().astimezone(timezone.utc)
        elif start_time.tzinfo is None:
            raise ValueError("start_time must be timezone-aware")
        else:
            self._start = start_time.astimezone(timezone.utc)

        if isinstance(end_time, pd.Timestamp):
            if end_time.tzinfo is None:
                raise ValueError("end_time must be timezone-aware")
            self._end = end_time.to_pydatetime().astimezone(timezone.utc)
        elif end_time.tzinfo is None:
            raise ValueError("end_time must be timezone-aware")
        else:
            self._end = end_time.astimezone(timezone.utc)

        if self._end <= self._start:
            raise ValueError("end_time must be strictly after start_time")

        if step_delta <= timedelta(0):
            raise ValueError("step_delta must be strictly positive")
        self._step_delta = step_delta

        if explicit_timestamps is not None:
            aware_ts = []
            for t in explicit_timestamps:
                if isinstance(t, pd.Timestamp):
                    if t.tzinfo is None:
                        raise ValueError("explicit timestamp must be timezone-aware")
                    aware_ts.append(t.to_pydatetime().astimezone(timezone.utc))
                elif t.tzinfo is None:
                    raise ValueError("explicit timestamp must be timezone-aware")
                else:
                    aware_ts.append(t.astimezone(timezone.utc))
            # Sort and deduplicate
            sorted_unique = sorted(set(aware_ts))
            # Filter strictly within [start, end]
            self._timeline = tuple(t for t in sorted_unique if self._start <= t <= self._end)
        else:
            ts_list: list[datetime] = []
            cur = self._start
            while cur <= self._end:
                ts_list.append(cur)
                cur += self._step_delta
            self._timeline = tuple(ts_list)

        self._current_index = 0

    @property
    def start_time(self) -> datetime:
        return self._start

    @property
    def end_time(self) -> datetime:
        return self._end

    @property
    def timeline(self) -> tuple[datetime, ...]:
        return self._timeline

    @property
    def current_time(self) -> datetime:
        if not self._timeline:
            return self._start
        return self._timeline[self._current_index]

    @property
    def is_finished(self) -> bool:
        return self._current_index >= len(self._timeline)

    @property
    def progress_pct(self) -> float:
        if not self._timeline:
            return 100.0
        return (self._current_index / len(self._timeline)) * 100.0

    def advance(self) -> datetime | None:
        """Advance by one step. Returns the new current_time, or None if finished."""
        if self._current_index < len(self._timeline):
            self._current_index += 1
        if self._current_index < len(self._timeline):
            return self._timeline[self._current_index]
        return None

    def seek_to(self, timestamp: datetime) -> bool:
        """Seek clock to specific timestamp (useful for resume from checkpoint)."""
        target = timestamp if timestamp.tzinfo is not None else timestamp.replace(tzinfo=timezone.utc)
        for idx, t in enumerate(self._timeline):
            if t >= target:
                self._current_index = idx
                return True
        self._current_index = len(self._timeline)
        return False

    def __iter__(self) -> Iterator[datetime]:
        while not self.is_finished:
            yield self.current_time
            self.advance()
