"""Deterministic, boundary-safe entity and symbol resolution for Indian equities."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Mapping

from research.entities.registry import (
    AMBIGUOUS_GROUP_ALIASES,
    COMMON_WORD_STOPWORDS,
    DEFAULT_EQUITY_ALIASES,
    LEGAL_SUFFIXES,
    normalize_symbol,
)


@dataclass(frozen=True, slots=True)
class EntityResolutionDetails:
    """Detailed audit record of entity resolution."""
    symbols: tuple[str, ...]
    matched_aliases: tuple[tuple[str, str], ...]  # (matched_text, canonical_symbol)
    ambiguous_mentions: tuple[str, ...]
    unresolved_tokens: tuple[str, ...]


class EntityResolver:
    """RB-3 deterministic symbol/entity resolution with boundary and ambiguity guards."""

    def __init__(
        self,
        aliases: Mapping[str, str] | None = None,
        *,
        include_defaults: bool = True,
        stopwords: frozenset[str] | set[str] | None = None,
    ) -> None:
        merged_aliases: dict[str, str] = {}
        if include_defaults:
            merged_aliases.update(DEFAULT_EQUITY_ALIASES)
        if aliases:
            for k, v in aliases.items():
                canonical = normalize_symbol(v)
                clean_key = k.strip().upper()
                if clean_key and canonical:
                    merged_aliases[clean_key] = canonical

        self._aliases: dict[str, str] = merged_aliases
        self._stopwords: frozenset[str] = frozenset(stopwords or COMMON_WORD_STOPWORDS)

        # Build alias lookup sorted by descending length (word count then char count)
        # to ensure multi-word phrases match before their subcomponents.
        self._sorted_aliases: tuple[tuple[str, str], ...] = tuple(
            sorted(
                self._aliases.items(),
                key=lambda item: (len(item[0].split()), len(item[0])),
                reverse=True,
            )
        )

        # Precompile exchange-ticker regex patterns (e.g. NSE:TCS, ITC.NS, INFY-EQ)
        self._exchange_prefix_pattern = re.compile(r"\b(?:NSE|BSE):([A-Za-z0-9_\-]+)\b")
        self._exchange_suffix_pattern = re.compile(r"\b([A-Za-z0-9_\-]+)\.(?:NS|BO)\b", re.IGNORECASE)
        self._series_suffix_pattern = re.compile(r"\b([A-Za-z0-9_\-]+)-(?:EQ|BE)\b", re.IGNORECASE)

    def resolve(self, text: str) -> tuple[str, ...]:
        """Resolve canonical equity symbols mentioned in text with strict boundary safety."""
        details = self.resolve_detailed(text)
        return details.symbols

    def resolve_detailed(self, text: str) -> EntityResolutionDetails:
        """Resolve canonical symbols and return detailed provenance and ambiguity tracking."""
        if not text or not text.strip():
            return EntityResolutionDetails(
                symbols=(),
                matched_aliases=(),
                ambiguous_mentions=(),
                unresolved_tokens=(),
            )

        # Normalize text typography for consistent matching
        cleaned_text = (
            text.replace("\xa0", " ")
            .replace("\u200b", "")
            .replace("’", "'")
            .replace("‘", "'")
            .replace("“", '"')
            .replace("”", '"')
            .replace("—", "-")
            .replace("–", "-")
        )

        resolved_symbols: set[str] = set()
        matched_provenance: list[tuple[str, str]] = []
        matched_spans: list[tuple[int, int]] = []

        # 1. Check explicit exchange prefixes and suffixes (e.g. NSE:ITC, TCS.NS, INFY-EQ)
        for pattern in (self._exchange_prefix_pattern, self._exchange_suffix_pattern, self._series_suffix_pattern):
            for match in pattern.finditer(cleaned_text):
                raw_token = match.group(1)
                canonical = normalize_symbol(raw_token)
                # Map through alias registry if known, or use canonical symbol if registered
                mapped = self._aliases.get(canonical, canonical)
                if mapped in self._aliases.values() or canonical in self._aliases.values():
                    final_sym = mapped if mapped in self._aliases.values() else canonical
                    resolved_symbols.add(final_sym)
                    matched_provenance.append((match.group(0), final_sym))
                    matched_spans.append((match.start(), match.end()))

        # 2. Match multi-word aliases first (longest phrases have highest priority)
        # Multi-word aliases can be matched case-insensitively with boundary checks.
        for alias, symbol in self._sorted_aliases:
            words = alias.split()
            if len(words) < 2:
                continue

            # Build regex pattern with whitespace flexibility (handles "L & T" vs "L&T")
            pattern_str = r"\b" + r"\s+".join(re.escape(w) for w in words) + r"\b"
            pattern = re.compile(pattern_str, re.IGNORECASE)

            for match in pattern.finditer(cleaned_text):
                # Verify match span doesn't completely overlap with an already matched span
                m_start, m_end = match.start(), match.end()
                if not any(s <= m_start and m_end <= e for s, e in matched_spans):
                    resolved_symbols.add(symbol)
                    matched_provenance.append((match.group(0), symbol))
                    matched_spans.append((m_start, m_end))

        # 3. Match single-word aliases with strict boundary and stopword safety
        # Case rules:
        # - Short tickers (<= 3 chars, e.g. ITC, TCS, SBI, RIL): require uppercase in original text.
        # - Stopwords (e.g. IT, ON, CAN, CARE, IDEA, SAIL): strictly rejected unless explicit prefix.
        # - Longer company names (e.g. Reliance, Infosys, Wipro): case-insensitive boundary match.
        for alias, symbol in self._sorted_aliases:
            words = alias.split()
            if len(words) >= 2:
                continue

            clean_alias = words[0]
            if clean_alias in self._stopwords:
                # Stopwords are never matched as bare tokens
                continue

            if len(clean_alias) <= 3:
                # Short tickers must appear uppercase with word boundaries
                pattern = re.compile(rf"\b{re.escape(clean_alias)}\b")
            else:
                # Longer unique names can match case-insensitively with word boundaries
                pattern = re.compile(rf"\b{re.escape(clean_alias)}\b", re.IGNORECASE)

            for match in pattern.finditer(cleaned_text):
                m_start, m_end = match.start(), match.end()
                # Check if this token was already subsumed by a multi-word phrase match
                if any(s <= m_start and m_end <= e for s, e in matched_spans):
                    continue

                resolved_symbols.add(symbol)
                matched_provenance.append((match.group(0), symbol))
                matched_spans.append((m_start, m_end))

        # 4. Handle ambiguous umbrella group aliases (e.g. "TATA", "BAJAJ", "ADANI")
        ambiguous_found: list[str] = []
        for group_term, sub_entities in AMBIGUOUS_GROUP_ALIASES.items():
            pattern = re.compile(rf"\b{re.escape(group_term)}\b", re.IGNORECASE)
            for match in pattern.finditer(cleaned_text):
                m_start, m_end = match.start(), match.end()
                # If part of an already matched multi-word phrase (e.g. "Tata Motors" or "Tata Consultancy Services"),
                # it is disambiguated and not an orphan ambiguity.
                if any(s <= m_start and m_end <= e for s, e in matched_spans):
                    continue

                # If any of the group's sub-entities are present in the resolved symbols,
                # the group mention is safely contextualized.
                if any(sub in resolved_symbols for sub in sub_entities):
                    continue

                # Otherwise, it is an ambiguous standalone mention that cannot be safely resolved
                ambiguous_found.append(group_term)

        # Deduplicate and sort results canonically
        sorted_symbols = tuple(sorted(resolved_symbols))
        sorted_provenance = tuple(sorted(set(matched_provenance)))
        sorted_ambiguous = tuple(sorted(set(ambiguous_found)))

        return EntityResolutionDetails(
            symbols=sorted_symbols,
            matched_aliases=sorted_provenance,
            ambiguous_mentions=sorted_ambiguous,
            unresolved_tokens=sorted_ambiguous,
        )
