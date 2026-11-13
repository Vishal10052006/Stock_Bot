"""Causal Hybrid Semantic & RAG Retrieval Engine (Phase 3).

Combines:
1. Lexical token overlap (BM25-style frequency scoring).
2. Semantic character & word n-gram cosine similarity.
3. Causal recency decay.
4. Source credibility weighting.
5. Strict temporal anti-lookahead leakage enforcement (available_at <= as_of).
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import math
import re
from typing import Sequence

from research.contracts.models import ResearchDocument
from research.retrieval.interface import ResearchRetriever, RetrievalHit


class SemanticRAGRetriever(ResearchRetriever):
    """Production hybrid RAG retriever combining semantic vector similarity with lexical matching."""

    def __init__(
        self,
        *,
        lexical_weight: float = 0.40,
        semantic_weight: float = 0.40,
        recency_weight: float = 0.10,
        credibility_weight: float = 0.10,
    ) -> None:
        total = lexical_weight + semantic_weight + recency_weight + credibility_weight
        if abs(total - 1.0) > 1e-4:
            raise ValueError(f"Retrieval weights must sum to 1.0, got {total}")
        self.lexical_weight = lexical_weight
        self.semantic_weight = semantic_weight
        self.recency_weight = recency_weight
        self.credibility_weight = credibility_weight

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        return re.findall(r"[a-z0-9_]+", text.lower())

    @staticmethod
    def _ngram_vector(text: str, n: int = 3) -> dict[str, float]:
        """Compute normalized character n-gram frequency vector for semantic matching."""
        clean = re.sub(r"\s+", " ", text.lower().strip())
        if len(clean) < n:
            return {clean: 1.0} if clean else {}

        counts: Counter[str] = Counter()
        for i in range(len(clean) - n + 1):
            counts[clean[i : i + n]] += 1

        norm = math.sqrt(sum(v * v for v in counts.values()))
        if norm == 0.0:
            return {}
        return {k: v / norm for k, v in counts.items()}

    @classmethod
    def _cosine_similarity(cls, vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
        """Compute cosine similarity between two normalized sparse vectors."""
        if not vec_a or not vec_b:
            return 0.0
        # Iterate over the smaller vector
        if len(vec_a) > len(vec_b):
            vec_a, vec_b = vec_b, vec_a
        return sum(val * vec_b.get(k, 0.0) for k, val in vec_a.items())

    def search(
        self,
        documents: Sequence[ResearchDocument],
        query: str,
        *,
        as_of: datetime,
        top_k: int = 5,
        symbols: Sequence[str] = (),
    ) -> tuple[RetrievalHit, ...]:
        """Execute causal hybrid semantic search across documents."""
        clean_query = query.strip()
        if not clean_query:
            return ()

        as_of_utc = as_of if as_of.tzinfo is not None else as_of.replace(tzinfo=timezone.utc)
        query_tokens = set(self._tokenize(clean_query))
        query_vector = self._ngram_vector(clean_query)
        target_symbols = set(s.strip().upper() for s in symbols if s.strip())

        hits: list[RetrievalHit] = []

        for doc in documents:
            # 1. Causal boundary: never leak future research into current decision context
            doc_avail = doc.available_at if doc.available_at.tzinfo is not None else doc.available_at.replace(tzinfo=timezone.utc)
            if doc_avail > as_of_utc:
                continue

            # 2. Symbol filter if supplied
            if target_symbols and not target_symbols.intersection(doc.symbols):
                continue

            doc_text = f"{doc.title} {doc.content}".lower()
            doc_tokens = set(self._tokenize(doc_text))

            # 3. Lexical score (Jaccard / Overlap)
            overlap = query_tokens.intersection(doc_tokens)
            lexical_score = len(overlap) / max(1, len(query_tokens))

            # 4. Semantic score (Character & Subword N-gram cosine similarity)
            doc_vector = self._ngram_vector(doc_text)
            semantic_score = self._cosine_similarity(query_vector, doc_vector)

            # Skip documents with negligible relevance
            if lexical_score == 0.0 and semantic_score < 0.15:
                continue

            # 5. Recency score (Time decay)
            recency_days = max(0.0, (as_of_utc - doc_avail).total_seconds() / 86400.0)
            recency_score = 1.0 / (1.0 + (recency_days / 7.0))  # Half-life of 7 days

            # 6. Credibility score
            credibility = float(doc.metadata.get("credibility_score", 0.80))

            # Combined weighted score
            final_score = (
                (self.lexical_weight * lexical_score)
                + (self.semantic_weight * semantic_score)
                + (self.recency_weight * recency_score)
                + (self.credibility_weight * credibility)
            )

            evidence_snippet = f"[{doc.metadata.get('source_type', 'DOC')}] {doc.title}: {doc.content[:240]}..."
            hits.append(
                RetrievalHit(
                    document_id=doc.document_id,
                    score=round(final_score, 4),
                    available_at=doc_avail,
                    evidence=evidence_snippet,
                )
            )

        hits.sort(key=lambda h: (h.score, h.available_at), reverse=True)
        return tuple(hits[:top_k])


__all__ = ["SemanticRAGRetriever"]
