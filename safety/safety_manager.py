# safety/safety_manager.py

import math

MAX_RISK = 0.8


def is_safe(action: dict) -> bool:
    """Check if action is safe to execute (fail-closed on missing, bool, or non-finite risk)."""
    if not isinstance(action, dict) or "risk" not in action:
        return False
    risk = action["risk"]
    if risk is None or isinstance(risk, bool):
        return False
    try:
        risk_val = float(risk)
    except (TypeError, ValueError):
        return False
    return math.isfinite(risk_val) and 0.0 <= risk_val <= MAX_RISK