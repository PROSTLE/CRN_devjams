"""
services/suppression_service.py — orchestrates suppression detection on
each glove tick: compute first (pure, <5ms), persist after (async).

Section 8: "Compute the suppression index and detect the event within 5ms
of receiving a tension_glove tick... if your implementation is doing
anything slower than that (a database round-trip before computing, for
instance), restructure it to compute first, persist asynchronously
after." This module enforces exactly that ordering.
"""

import logging
import time
from dataclasses import dataclass
from typing import Optional

from config import settings
from ml.tension_utils import (
    compute_composite_glove_tension,
    compute_merged_tension,
    compute_suppression_index,
    check_suppression_event,
    SuppressionCheckResult,
)

logger = logging.getLogger("crn.suppression")


@dataclass
class TickComputeResult:
    tension_pose: float
    composite_glove_tension: Optional[float]
    merged_tension: float
    suppression_index: Optional[float]
    suppression_check: Optional[SuppressionCheckResult]
    compute_ms: float
    within_budget: bool


def compute_tick(
    tension_pose: float,
    hrv_tension: Optional[float],
    clench_score: Optional[float],
    fidget_score: Optional[float],
    glove_connected: bool,
) -> TickComputeResult:
    """
    Pure computation, no I/O. Caller persists the result afterward (see
    routers/websocket.py step 2 in the per-tick sequence, and
    routers/websocket.py's glove_ticks / session_events writes).
    """
    start = time.perf_counter()

    composite = None
    suppression_check = None
    if glove_connected and hrv_tension is not None and clench_score is not None and fidget_score is not None:
        composite = compute_composite_glove_tension(hrv_tension, clench_score, fidget_score)
        suppression_check = check_suppression_event(
            fidget_score=fidget_score,
            clench_score=clench_score,
            hrv_tension=hrv_tension,
            tension_pose=tension_pose,
        )

    merged = compute_merged_tension(tension_pose, composite, glove_connected)
    suppression_idx = compute_suppression_index(composite, tension_pose, glove_connected)

    elapsed_ms = (time.perf_counter() - start) * 1000.0
    within_budget = elapsed_ms <= settings.SUPPRESSION_COMPUTE_BUDGET_MS
    if not within_budget:
        logger.warning(
            "Suppression compute exceeded %.1fms budget: took %.3fms",
            settings.SUPPRESSION_COMPUTE_BUDGET_MS,
            elapsed_ms,
        )

    return TickComputeResult(
        tension_pose=tension_pose,
        composite_glove_tension=composite,
        merged_tension=merged,
        suppression_index=suppression_idx,
        suppression_check=suppression_check,
        compute_ms=elapsed_ms,
        within_budget=within_budget,
    )
