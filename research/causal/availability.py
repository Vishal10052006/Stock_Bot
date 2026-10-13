"""RB-4 point-in-time availability gate.

A document or event is eligible only when available_at <= decision_time.
"""
from __future__ import annotations
from datetime import datetime
from typing import Sequence
from research.contracts import ResearchDocument, ResearchEvent


def is_available(document: ResearchDocument, decision_time: datetime) -> bool:
    return document.available_at <= decision_time


def filter_point_in_time(documents: tuple[ResearchDocument, ...] | list[ResearchDocument], decision_time: datetime) -> tuple[ResearchDocument, ...]:
    return tuple(d for d in documents if is_available(d, decision_time))


def is_event_available(event: ResearchEvent, decision_time: datetime) -> bool:
    return event.available_at <= decision_time


def filter_events_point_in_time(events: Sequence[ResearchEvent], decision_time: datetime) -> tuple[ResearchEvent, ...]:
    return tuple(e for e in events if is_event_available(e, decision_time))
