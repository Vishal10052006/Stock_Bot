"""Finance-aware deterministic sentiment analysis for Indian equities.

Operates strictly on factual evidence without predicting stock returns or hallucinating signals.
Supports negation handling, Indian corporate phraseology, banking NPA dynamics,
and provides auditable attribution.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping, Sequence

from research.contracts.models import ResearchDocument, SentimentResult


class SentimentLabel(str, Enum):
    POSITIVE = "POSITIVE"
    NEGATIVE = "NEGATIVE"
    NEUTRAL = "NEUTRAL"
    MIXED = "MIXED"
    UNCERTAIN = "UNCERTAIN"
    UNAVAILABLE = "UNAVAILABLE"


# Finance lexicon weights
_POSITIVE_WORDS = {
    "growth": 0.5,
    "strong": 0.5,
    "positive": 0.4,
    "beat": 0.8,
    "profit": 0.6,
    "upgrade": 0.7,
    "improve": 0.5,
    "improved": 0.5,
    "record": 0.6,
    "surge": 0.8,
    "surged": 0.8,
    "jump": 0.7,
    "jumped": 0.7,
    "rises": 0.6,
    "rose": 0.6,
    "expansion": 0.6,
    "outperform": 0.8,
    "robust": 0.6,
    "turnaround": 0.8,
    "dividend": 0.5,
    "buyback": 0.6,
    "bagged": 0.7,
    "awarded": 0.6,
    "order": 0.4,
    "deal": 0.4,
    "expansion": 0.5,
    "recovery": 0.6,
}

_NEGATIVE_WORDS = {
    "loss": -0.7,
    "losses": -0.7,
    "weak": -0.5,
    "negative": -0.5,
    "miss": -0.8,
    "missed": -0.8,
    "downgrade": -0.8,
    "decline": -0.6,
    "declined": -0.6,
    "fell": -0.6,
    "fall": -0.6,
    "drops": -0.6,
    "dropped": -0.6,
    "penalty": -0.9,
    "penalized": -0.9,
    "risk": -0.4,
    "slump": -0.8,
    "plunge": -0.9,
    "compression": -0.6,
    "pressure": -0.4,
    "npa": -0.5,
    "slippages": -0.7,
    "default": -1.0,
    "fraud": -1.0,
    "raid": -0.8,
    "investigation": -0.6,
    "shutdown": -0.7,
    "fire": -0.7,
    "strike": -0.6,
    "insolvency": -0.9,
    "dispute": -0.5,
    "cancel": -0.8,
    "cancelled": -0.8,
    "resignation": -0.5,
}

# Multi-word finance phrases with higher priority
_PHRASE_POLARITY = [
    # Positive phrases
    (re.compile(r"\bloss(?:es)?\s+(?:narrowed|shrunk|declined)\b", re.I), 0.75, "loss narrowed"),
    (re.compile(r"\b(?:gross|net)\s+npa\s+(?:fell|declined|dropped|improved)\b", re.I), 0.7, "npa improved"),
    (re.compile(r"\bslippages\s+(?:fell|declined|eased)\b", re.I), 0.65, "slippages fell"),
    (re.compile(r"\bmargin\s+expansion\b", re.I), 0.7, "margin expansion"),
    (re.compile(r"\bbeats?\s+(?:estimates?|expectations?|street)\b", re.I), 0.85, "beat estimates"),
    (re.compile(r"\brecord\s+(?:high|profit|revenue|quarter)\b", re.I), 0.8, "record high"),
    (re.compile(r"\bdebt[\s-]free\b", re.I), 0.7, "debt free"),
    (re.compile(r"\border\s+win(?:s)?\b", re.I), 0.7, "order win"),

    # Negative phrases
    (re.compile(r"\bloss(?:es)?\s+(?:widened|increased|surged)\b", re.I), -0.85, "loss widened"),
    (re.compile(r"\b(?:gross|net)\s+npa\s+(?:rose|increased|surged)\b", re.I), -0.8, "npa rose"),
    (re.compile(r"\bslippages\s+(?:surged|rose|increased)\b", re.I), -0.75, "slippages surged"),
    (re.compile(r"\bmargin\s+(?:compression|contraction|squeeze)\b", re.I), -0.7, "margin compression"),
    (re.compile(r"\bmiss(?:es)?\s+(?:estimates?|expectations?|street)\b", re.I), -0.85, "missed estimates"),
    (re.compile(r"\bfailed\s+to\s+meet\b", re.I), -0.7, "failed to meet"),
    (re.compile(r"\bshow[\s-]cause\s+notice\b", re.I), -0.8, "show cause notice"),
    (re.compile(r"\bsebi\s+(?:penalty|ban|action|order)\b", re.I), -0.9, "sebi regulatory action"),
    (re.compile(r"\bauditor\s+resigns?\b", re.I), -0.85, "auditor resignation"),
    (re.compile(r"\bforensic\s+audit\b", re.I), -0.9, "forensic audit"),
    (re.compile(r"\btax\s+demand\b", re.I), -0.65, "tax demand"),
    (re.compile(r"\bno\s+interim\s+dividend\b", re.I), -0.4, "no interim dividend"),
]

# Negation scope terms
_NEGATION_TERMS = {"not", "no", "never", "hardly", "barely", "failed", "denies", "denied", "without"}


@dataclass(frozen=True, slots=True)
class FinancialSentimentAnalysis:
    """Rich explainable sentiment outcome."""

    label: str
    score: float
    confidence: float
    positive_score: float
    negative_score: float
    model_version: str
    matched_positive: tuple[str, ...] = ()
    matched_negative: tuple[str, ...] = ()
    is_negated: bool = False
    evidence_count: int = 0

    def to_sentiment_result(self) -> SentimentResult:
        return SentimentResult(
            label=self.label.lower(),
            score=self.score,
            confidence=self.confidence,
            model_version=self.model_version,
        )


class FinancialSentimentEngine:
    """Deterministic, auditable sentiment engine for financial text."""

    model_version = "fin-sentiment-2.0"

    def analyze_text(self, text: str) -> FinancialSentimentAnalysis:
        if not text or not text.strip():
            return FinancialSentimentAnalysis(
                label=SentimentLabel.UNAVAILABLE.value,
                score=0.0,
                confidence=0.0,
                positive_score=0.0,
                negative_score=0.0,
                model_version=self.model_version,
            )

        pos_matches: list[str] = []
        neg_matches: list[str] = []
        pos_sum = 0.0
        neg_sum = 0.0

        # 1. Match multi-word phrases first
        remaining_text = text
        for pattern, weight, phrase_label in _PHRASE_POLARITY:
            for match in pattern.finditer(text):
                if weight > 0:
                    pos_sum += weight
                    pos_matches.append(phrase_label)
                else:
                    neg_sum += abs(weight)
                    neg_matches.append(phrase_label)
                # Mask out matched phrase to prevent double-counting sub-tokens,
                # but preserve leading negation terms (e.g. 'failed', 'not', 'no') for scope
                start, end = match.span()
                match_str = match.group(0)
                lead_word = match_str.split()[0].lower()
                if lead_word in _NEGATION_TERMS:
                    mask_start = start + len(lead_word)
                    remaining_text = remaining_text[:mask_start] + (" " * (end - mask_start)) + remaining_text[end:]
                else:
                    remaining_text = remaining_text[:start] + (" " * (end - start)) + remaining_text[end:]

        # 2. Token-level analysis with negation windows on remaining unmasked text
        words = re.findall(r"[a-z0-9\-]+", remaining_text.lower())
        for i, word in enumerate(words):
            # Check 3-word backward negation window
            is_negated = any(words[j] in _NEGATION_TERMS for j in range(max(0, i - 3), i))

            if word in _POSITIVE_WORDS:
                val = _POSITIVE_WORDS[word]
                if is_negated:
                    # Inverted: e.g. "not strong", "no profit" -> negative
                    neg_sum += val * 0.8
                    neg_matches.append(f"not {word}")
                else:
                    pos_sum += val
                    pos_matches.append(word)
            elif word in _NEGATIVE_WORDS:
                val = abs(_NEGATIVE_WORDS[word])
                if is_negated:
                    # Inverted: e.g. "not declining", "no loss" -> positive/neutral
                    pos_sum += val * 0.6
                    pos_matches.append(f"not {word}")
                else:
                    neg_sum += val
                    neg_matches.append(word)

        total_weight = pos_sum + neg_sum
        evidence_count = len(pos_matches) + len(neg_matches)

        if evidence_count == 0 or total_weight == 0.0:
            return FinancialSentimentAnalysis(
                label=SentimentLabel.NEUTRAL.value,
                score=0.0,
                confidence=0.3,
                positive_score=0.0,
                negative_score=0.0,
                model_version=self.model_version,
            )

        # Compute normalized score bounded strictly in [-1.0, 1.0]
        raw_score = (pos_sum - neg_sum) / (pos_sum + neg_sum)
        score = max(-1.0, min(1.0, round(raw_score, 4)))

        # Classification logic
        min_both = min(pos_sum, neg_sum)
        max_both = max(pos_sum, neg_sum)

        if min_both >= 0.8 and (min_both / max_both) >= 0.5:
            # Significant conflict between positive and negative evidence
            label = SentimentLabel.MIXED.value
        elif total_weight < 0.5 and evidence_count <= 1:
            label = SentimentLabel.UNCERTAIN.value
        elif score > 0.15:
            label = SentimentLabel.POSITIVE.value
        elif score < -0.15:
            label = SentimentLabel.NEGATIVE.value
        else:
            label = SentimentLabel.NEUTRAL.value

        # Confidence bounded in [0.0, 1.0], saturating at 5 strong evidence items
        confidence = max(0.2, min(1.0, round(evidence_count / 5.0, 3)))

        return FinancialSentimentAnalysis(
            label=label,
            score=score,
            confidence=confidence,
            positive_score=round(pos_sum, 4),
            negative_score=round(neg_sum, 4),
            model_version=self.model_version,
            matched_positive=tuple(pos_matches),
            matched_negative=tuple(neg_matches),
            is_negated=any("not " in m for m in pos_matches + neg_matches),
            evidence_count=evidence_count,
        )

    def analyze(self, document: ResearchDocument) -> SentimentResult:
        """Analyze a canonical ResearchDocument and return a SentimentResult."""
        text = f"{document.title} {document.content}"
        analysis = self.analyze_text(text)
        return analysis.to_sentiment_result()
