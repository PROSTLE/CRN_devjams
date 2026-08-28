"""
utils/derivative_utils.py — dR/dt and d2R/dt2 (Section 12/18).

Kept as pure, dependency-free functions per Section 3's file layout
(utils/derivative_utils.py). services/cfc_service.py imports from here
rather than duplicating the math, so there is exactly one implementation
of the derivative formulas in the codebase.
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class DerivativeResult:
    delta_R: float
    delta2_R: float


def compute_derivatives(
    resilience_new: float,
    resilience_prev: Optional[float],
    delta_r_prev: Optional[float],
    session_gap_hours: Optional[float],
) -> DerivativeResult:
    """
    dR/dt   = (R_new - R_prev) / session_gap_hours
    d2R/dt2 = (dR_current - dR_prev) / session_gap_hours

    Guards (Section 12): session_gap_hours <= 0, or no prior session/prior
    derivative to compare against, returns (0.0, 0.0) or a first-derivative
    -only result rather than dividing by zero or fabricating a value.
    """
    if session_gap_hours is None or session_gap_hours <= 0:
        return DerivativeResult(delta_R=0.0, delta2_R=0.0)

    if resilience_prev is None:
        return DerivativeResult(delta_R=0.0, delta2_R=0.0)

    delta_r_current = (resilience_new - resilience_prev) / session_gap_hours

    if delta_r_prev is None:
        return DerivativeResult(delta_R=delta_r_current, delta2_R=0.0)

    delta2_r = (delta_r_current - delta_r_prev) / session_gap_hours
    return DerivativeResult(delta_R=delta_r_current, delta2_R=delta2_r)
