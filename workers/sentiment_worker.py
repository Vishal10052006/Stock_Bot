"""Deterministic finance-aware sentiment analysis worker.

Consumes validated external sentiment evidence, normalized research documents, or raw text.
Uses the deterministic FinancialSentimentEngine to produce explainable, bounded sentiment.
Never invents sentiment, confidence, or trading signals.

Sentiment is contextual evidence only. Final trading decisions belong
to the downstream strategy/decision/risk pipeline.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from research.sentiment.engine import FinancialSentimentEngine, SentimentLabel
from workers.base_worker import BaseWorker


class SentimentWorker(BaseWorker):
    """Adapter for validated external sentiment information, normalized research documents, and deterministic financial sentiment."""

    name = "sentiment_worker"
    capabilities = [
        "sentiment_analysis",
        "news_analysis",
        "financial_sentiment",
    ]

    def __init__(self, engine: FinancialSentimentEngine | None = None) -> None:
        self.engine = engine or FinancialSentimentEngine()

    def execute(self, task: Any) -> dict[str, Any]:
        """Process sentiment evidence or analyze documents/text deterministically.

        Supported inputs:
            {"sentiment": {...}}  (external validated sentiment)
            {"text": "..."}       (direct financial text analysis)
            {"documents": (...), "analyze": True} (analyze normalized documents)
            {"documents": (...)}  (M1 normalized documents ingestion acknowledgement)
            {"event": ...}        (research event sentiment extraction)
        """
        # 1. External pre-computed sentiment
        sentiment = self._extract_sentiment(task)
        if sentiment is not None:
            return {
                "sentiment": sentiment,
                "confidence": None,
                "signal": "NO_SIGNAL",
                "success": True,
                "reason": (
                    "External sentiment evidence received. "
                    "No trading decision was made."
                ),
            }

        if isinstance(task, Mapping):
            # 2. Direct text analysis
            text = task.get("text") or task.get("content")
            if isinstance(text, str) and text.strip():
                analysis = self.engine.analyze_text(text)
                return {
                    "sentiment": analysis.label,
                    "score": analysis.score,
                    "confidence": analysis.confidence,
                    "signal": "NO_SIGNAL",
                    "success": True,
                    "matched_positive": list(analysis.matched_positive),
                    "matched_negative": list(analysis.matched_negative),
                    "model_version": analysis.model_version,
                    "reason": "Deterministic financial sentiment analysis completed; no trading decision was made.",
                }

            # 3. Normalized documents
            documents = self._extract_documents(task)
            if documents is not None:
                if task.get("analyze") is True or task.get("mode") == "analyze":
                    # M2 active document analysis
                    scores = []
                    confidences = []
                    for doc in documents:
                        res = self.engine.analyze(doc)
                        scores.append(res.score)
                        confidences.append(res.confidence)

                    if scores:
                        avg_score = round(sum(scores) / len(scores), 4)
                        avg_conf = round(sum(confidences) / len(confidences), 3)
                        label = (
                            SentimentLabel.POSITIVE.value if avg_score > 0.15
                            else SentimentLabel.NEGATIVE.value if avg_score < -0.15
                            else SentimentLabel.NEUTRAL.value
                        )
                    else:
                        label = SentimentLabel.UNAVAILABLE.value
                        avg_score = 0.0
                        avg_conf = 0.0

                    return {
                        "sentiment": label,
                        "score": avg_score,
                        "confidence": avg_conf,
                        "signal": "NO_SIGNAL",
                        "success": True,
                        "document_count": len(documents),
                        "ingestion_status": "ANALYZED",
                        "model_version": self.engine.model_version,
                        "reason": "Analyzed normalized documents using deterministic financial sentiment engine.",
                    }

                # M1 baseline ingestion acknowledgement
                return {
                    "sentiment": "UNAVAILABLE",
                    "confidence": None,
                    "signal": "NO_SIGNAL",
                    "success": True,
                    "document_count": len(documents),
                    "ingestion_status": "NORMALIZED_INGESTED",
                    "reason": (
                        "Normalized news documents received; sentiment inference model "
                        "not active in M1 ingestion layer (scheduled for M2)."
                    ),
                }

            # 4. ResearchEvent input
            event = task.get("event")
            if event is not None and hasattr(event, "attributes"):
                s_label = event.attributes.get("sentiment_label", SentimentLabel.NEUTRAL.value)
                s_score = event.attributes.get("sentiment_score", 0.0)
                s_conf = event.attributes.get("sentiment_confidence", 0.5)
                return {
                    "sentiment": s_label,
                    "score": s_score,
                    "confidence": s_conf,
                    "signal": "NO_SIGNAL",
                    "success": True,
                    "reason": "Extracted sentiment from research event attributes.",
                }

        return {
            "sentiment": "UNAVAILABLE",
            "confidence": None,
            "signal": "NO_SIGNAL",
            "success": False,
            "reason": (
                "Sentiment analysis requires validated external "
                "news/sentiment data; none was supplied."
            ),
        }

    @staticmethod
    def _extract_sentiment(task: Any) -> Any:
        if isinstance(task, Mapping):
            return task.get("sentiment")
        return None

    @staticmethod
    def _extract_documents(task: Any) -> Sequence[Any] | None:
        if isinstance(task, Mapping):
            docs = task.get("documents")
            if docs is not None:
                return tuple(docs) if isinstance(docs, (tuple, list)) else (docs,)
            doc = task.get("document")
            if doc is not None:
                return (doc,)
        return None
