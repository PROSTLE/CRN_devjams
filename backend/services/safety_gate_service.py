"""
services/safety_gate_service.py — pure Check A / B / C logic (Section 10).

Deliberately free of I/O (no DB, no WebSocket, no Ollama) so these
functions can be profiled and unit-tested in isolation against the exact
boundary values in Section 16. Orchestration (killing Ollama, pushing
CRISIS_OVERRIDE, writing crisis_events, the countdown, Twilio dispatch)
lives in middleware/safety_gate.py, which calls into this module.
"""

from dataclasses import dataclass
from typing import List, Optional

from config import settings
from ml.crisis_lexicon import check_lexical_crisis, LexicalMatch


@dataclass(frozen=True)
class LexicalCheckResult:
    fired: bool
    match: LexicalMatch


@dataclass(frozen=True)
class TrajectoryCheckResult:
    fired: bool
    delta2_R: Optional[float]
    threshold: float


@dataclass(frozen=True)
class SuppressionCooccurrenceResult:
    fired: bool
    suppression_index: Optional[float]
    threshold: float


@dataclass(frozen=True)
class SafetyGateResult:
    lexical: LexicalCheckResult
    trajectory: TrajectoryCheckResult
    suppression_cooccurrence: SuppressionCooccurrenceResult
    should_override: bool
    trigger_type: Optional[str]  # 'lexical'|'trajectory'|'both'|'lexical_with_suppression'


# --------------------------------------------------------------------- #
# Check A — Lexical
# --------------------------------------------------------------------- #

def check_a_lexical(context_segments: List[str]) -> LexicalCheckResult:
    match = check_lexical_crisis(context_segments)
    return LexicalCheckResult(fired=match.matched, match=match)


# --------------------------------------------------------------------- #
# Check B — Trajectory
# --------------------------------------------------------------------- #

def check_b_trajectory(delta2_R: Optional[float]) -> TrajectoryCheckResult:
    """Fires when delta2_R < TRAJECTORY_DELTA2R_THRESHOLD (-0.15 /hr^2).
    Strict '<' per spec. None (no prior session to derive a second
    derivative from) never fires."""
    threshold = settings.TRAJECTORY_DELTA2R_THRESHOLD
    fired = delta2_R is not None and delta2_R < threshold
    return TrajectoryCheckResult(fired=fired, delta2_R=delta2_R, threshold=threshold)


# --------------------------------------------------------------------- #
# Check C — Physiological suppression co-occurrence
# --------------------------------------------------------------------- #

def check_c_suppression_cooccurrence(
    lexical_fired: bool,
    suppression_index: Optional[float],
) -> SuppressionCooccurrenceResult:
    """
    Fires ONLY when Check A has already fired AND suppression_index > 0.50.
    Never independently triggers CRISIS_OVERRIDE — enriches the record.
    Strict '>' per spec.
    """
    threshold = settings.SUPPRESSION_COOCCURRENCE_THRESHOLD
    fired = (
        lexical_fired
        and suppression_index is not None
        and suppression_index > threshold
    )
    return SuppressionCooccurrenceResult(fired=fired, suppression_index=suppression_index, threshold=threshold)


# --------------------------------------------------------------------- #
# Combined evaluation
# --------------------------------------------------------------------- #

def evaluate_safety_gate(
    context_segments: List[str],
    delta2_R: Optional[float],
    suppression_index: Optional[float],
) -> SafetyGateResult:
    """
    Runs all three checks and derives should_override + trigger_type.

    should_override is True iff Check A or Check B fired (Section 10:
    "If Check A or Check B fires"). Check C alone never sets
    should_override — it only changes trigger_type to
    'lexical_with_suppression' when it co-fires with a lexical-only
    trigger.

    # TODO(clarify): the source spec enumerates exactly four trigger_type
    # values ('lexical'|'trajectory'|'both'|'lexical_with_suppression')
    # but doesn't say what trigger_type should be when BOTH Check A and
    # Check B fire AND Check C also co-occurs (suppression_index > 0.50).
    # The literal reading implemented here is: 'both' takes precedence
    # over 'lexical_with_suppression' when B has also fired, since 'both'
    # is the more specific/informative label for that combination and
    # 'lexical_with_suppression' is only mentioned in the spec as a
    # refinement of an A-only trigger. The suppression_cooccurrence
    # result (fired=True) is still returned here regardless, so the
    # caller can still enrich the crisis_events record's
    # suppression_index_at_trigger / suppression_active_at_trigger
    # fields even when trigger_type ends up as 'both'.
    """
    lexical = check_a_lexical(context_segments)
    trajectory = check_b_trajectory(delta2_R)
    suppression_cooc = check_c_suppression_cooccurrence(lexical.fired, suppression_index)

    should_override = lexical.fired or trajectory.fired

    trigger_type: Optional[str] = None
    if lexical.fired and trajectory.fired:
        trigger_type = "both"
    elif lexical.fired and suppression_cooc.fired:
        trigger_type = "lexical_with_suppression"
    elif lexical.fired:
        trigger_type = "lexical"
    elif trajectory.fired:
        trigger_type = "trajectory"

    return SafetyGateResult(
        lexical=lexical,
        trajectory=trajectory,
        suppression_cooccurrence=suppression_cooc,
        should_override=should_override,
        trigger_type=trigger_type,
    )
