"""S11/S15 screen-confidence aggregation and calibration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .contracts import FieldUncertainty, ScreenConfidence

_COMPONENTS = ("chart", "ocr", "symbol", "timeframe", "indicators", "candles")
_WEIGHTS = {
    "chart": 0.25,
    "ocr": 0.20,
    "symbol": 0.20,
    "timeframe": 0.15,
    "indicators": 0.10,
    "candles": 0.10,
}


@dataclass(frozen=True, slots=True)
class LabelledSample:
    """Sample for empirical confidence calibration validation."""

    confidence: float
    actual: bool
    field_name: str = ""

    def __post_init__(self) -> None:
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError("confidence must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class CalibrationReport:
    """Report on empirical calibration quality."""

    status: str  # "NOT_ESTABLISHED", "CALIBRATED", "UNCALIBRATED"
    sample_count: int
    brier_score: float | None = None
    ece: float | None = None  # Expected Calibration Error
    reliability_bins: tuple[tuple[float, float, int], ...] = ()
    message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "sample_count": self.sample_count,
            "brier_score": self.brier_score,
            "ece": self.ece,
            "reliability_bins": [list(b) for b in self.reliability_bins],
            "message": self.message,
        }


def evaluate_confidence_calibration(
    samples: Sequence[LabelledSample],
    num_bins: int = 5,
    min_samples: int = 30,
    max_acceptable_ece: float = 0.15,
) -> CalibrationReport:
    """Evaluate empirical confidence calibration via Brier score and ECE.

    When sample size < min_samples (default 30), status is strictly 'NOT_ESTABLISHED'.
    Heuristic scores without empirical evidence must never claim 'CALIBRATED'.
    """
    n = len(samples)
    if n < min_samples:
        return CalibrationReport(
            status="NOT_ESTABLISHED",
            sample_count=n,
            brier_score=None,
            ece=None,
            reliability_bins=(),
            message=f"Insufficient samples ({n} < {min_samples}); calibration status is NOT_ESTABLISHED.",
        )

    brier_sum = sum((float(s.confidence) - (1.0 if s.actual else 0.0)) ** 2 for s in samples)
    brier_score = round(brier_sum / n, 4)

    bins: list[list[LabelledSample]] = [[] for _ in range(num_bins)]
    for s in samples:
        c = float(s.confidence)
        bin_idx = min(int(c * num_bins), num_bins - 1)
        bins[bin_idx].append(s)

    ece = 0.0
    reliability: list[tuple[float, float, int]] = []
    for b in bins:
        count = len(b)
        if count == 0:
            continue
        avg_conf = sum(float(x.confidence) for x in b) / count
        acc = sum(1.0 for x in b if x.actual) / count
        weight = count / n
        ece += weight * abs(acc - avg_conf)
        reliability.append((round(avg_conf, 4), round(acc, 4), count))

    ece = round(ece, 4)
    status = "CALIBRATED" if ece <= max_acceptable_ece else "UNCALIBRATED"
    message = (
        f"Calibrated with ECE={ece:.4f} <= {max_acceptable_ece:.4f}"
        if status == "CALIBRATED"
        else f"Uncalibrated with ECE={ece:.4f} > {max_acceptable_ece:.4f}"
    )

    return CalibrationReport(
        status=status,
        sample_count=n,
        brier_score=brier_score,
        ece=ece,
        reliability_bins=tuple(reliability),
        message=message,
    )


def _validate_component(name: str, value: float) -> float:
    value = float(value)
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} confidence must be in [0, 1]")
    return value


def calculate_screen_confidence(
    *,
    chart: float,
    ocr: float,
    symbol: float,
    timeframe: float,
    indicators: float,
    candles: float,
    fields: Mapping[str, FieldUncertainty] | None = None,
    calibration_status: str = "NOT_ESTABLISHED",
) -> ScreenConfidence:
    values = {
        "chart": _validate_component("chart", chart),
        "ocr": _validate_component("ocr", ocr),
        "symbol": _validate_component("symbol", symbol),
        "timeframe": _validate_component("timeframe", timeframe),
        "indicators": _validate_component("indicators", indicators),
        "candles": _validate_component("candles", candles),
    }
    overall = sum(_WEIGHTS[name] * values[name] for name in _COMPONENTS)
    return ScreenConfidence(
        overall=round(overall, 4),
        symbol=round(values["symbol"], 4),
        timeframe=round(values["timeframe"], 4),
        chart=round(values["chart"], 4),
        candles=round(values["candles"], 4),
        indicators=round(values["indicators"], 4),
        ocr=round(values["ocr"], 4),
        fields=fields or {},
        calibration_status=calibration_status,
    )


def validate_screen_confidence(
    confidence: ScreenConfidence,
    *,
    minimum_overall: float = 0.55,
    minimum_chart: float = 0.45,
) -> tuple[bool, tuple[str, ...]]:
    """Return deterministic calibration result; never upgrades confidence."""

    if not 0.0 <= minimum_overall <= 1.0:
        raise ValueError("minimum_overall must be in [0, 1]")
    if not 0.0 <= minimum_chart <= 1.0:
        raise ValueError("minimum_chart must be in [0, 1]")

    reasons: list[str] = []
    for name in _COMPONENTS:
        value = float(getattr(confidence, name))
        if not 0.0 <= value <= 1.0:
            reasons.append(f"SCREEN_CONFIDENCE_{name.upper()}_OUT_OF_RANGE")

    if confidence.overall < minimum_overall:
        reasons.append("SCREEN_CONFIDENCE_OVERALL_LOW")
    if confidence.chart < minimum_chart:
        reasons.append("SCREEN_CONFIDENCE_CHART_LOW")

    return not reasons, tuple(reasons)


def screen_confidence_state(
    confidence: ScreenConfidence,
    *,
    minimum_overall: float = 0.55,
    minimum_chart: float = 0.45,
) -> str:
    """Return TRUSTED, DEGRADED, or REJECTED without changing evidence."""

    valid, reasons = validate_screen_confidence(
        confidence,
        minimum_overall=minimum_overall,
        minimum_chart=minimum_chart,
    )
    if valid:
        return "TRUSTED"

    # A structurally valid but low-confidence observation is degraded.
    # A confidence component outside [0, 1] is rejected.
    if any(reason.endswith("_OUT_OF_RANGE") for reason in reasons):
        return "REJECTED"
    return "DEGRADED"


def screen_is_usable(
    confidence: ScreenConfidence,
    *,
    minimum_overall: float = 0.55,
    require_chart: bool = True,
) -> bool:
    minimum_chart = minimum_overall if require_chart else 0.0
    valid, _ = validate_screen_confidence(
        confidence,
        minimum_overall=minimum_overall,
        minimum_chart=minimum_chart,
    )
    return valid
