"""
services/demo_narrative_service.py — scripted demo content for the check-in
and clinician surfaces.

WHY THIS EXISTS, AND WHAT CHANGED
---------------------------------
The first pass of demo mode deliberately refused to fabricate a transcript:
with no utterances there is nothing for the CBT pipeline to classify and
nothing for the crisis lexicon to match, so a demo could not accidentally
stage a crisis. The user has since asked for demo coverage of the check-in
and clinician screens as well, which needs scripted content. That is their
call and this module provides it.

The constraints that actually protect anyone are unchanged, and are
enforced structurally rather than by intention:

  1. NOTHING HERE IS PERSISTED. This module is imported only by
     routers/demo.py, which has no database layer at all —
     tests/test_demo_isolation.py fails the build if that ever changes.

  2. NO SIMULATED ALERT EVER DISPATCHES. The scripted content contains no
     crisis utterance and does not drive the safety gate. The emergency
     screen can be previewed from the demo check-in, but that preview is
     an explicit button press, is labelled as a preview on screen, and
     reaches no Twilio code path. A demo that appeared to message someone's
     emergency contact is the one thing in this system that must never
     look real.

  3. EVERY PAYLOAD IS MARKED. `synthetic: true` and a `source` field ride
     on every object, and the frontend drops frames that lack them.

  4. EVIDENCE QUOTES ARE STILL VERBATIM. `_assert_quotes_are_verbatim()`
     runs at import and raises if any scripted `evidence_quote` is not a
     literal substring of its own transcript line. The grounding rule from
     Section 0.2 is not relaxed just because the words are invented — if
     the demo showed a quote that was not in the transcript above it, it
     would be teaching viewers to trust exactly the thing the real
     validator exists to catch.

  5. THE COHORT IS OBVIOUSLY NOT A PERSON. Demo patients are named for what
     they demonstrate ("Trajectory: improving"), not given plausible human
     names that a viewer could mistake for a real record.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List

from config import settings

SOURCE = "demo_narrative_service"


# ---------------------------------------------------------------------------
# The scripted check-in
# ---------------------------------------------------------------------------
#
# One entry per utterance. `at_seconds` is when it lands in the demo run.
# `distortion` / `severity` / `confidence` / `evidence_quote` are what Agent A
# WOULD return; `socratic_question` is what Agent B would ask given only that
# committed JSON. They are written by hand here — no LLM runs in demo mode —
# and are illustrative of the pipeline's shape, not model output.

DEMO_TURNS: List[dict] = [
    {
        "at_seconds": 2,
        "speaker": "ai",
        "text": "Good to see you. How has the week been sitting with you?",
    },
    {
        "at_seconds": 8,
        "speaker": "user",
        "text": (
            "It's been fine, mostly. The review at work went okay I think, but I keep "
            "going over the one question I fumbled. I always mess up the moment it "
            "actually counts."
        ),
        "distortion": "overgeneralization",
        "severity": 0.62,
        "confidence": 0.81,
        "evidence_quote": "I always mess up the moment it actually counts",
        "secondary_distortion": "mental_filter",
    },
    {
        "at_seconds": 17,
        "speaker": "ai",
        "text": "What would the week look like if that one question had gone differently?",
        "is_socratic": True,
    },
    {
        "at_seconds": 25,
        "speaker": "user",
        "text": (
            "Honestly? Probably the same. I'd have found something else. My manager "
            "didn't say anything afterwards, which means she was being polite about it."
        ),
        "distortion": "mind_reading",
        "severity": 0.71,
        "confidence": 0.86,
        "evidence_quote": "which means she was being polite about it",
        "secondary_distortion": None,
    },
    {
        "at_seconds": 34,
        "speaker": "ai",
        "text": "What else could her not saying anything have meant?",
        "is_socratic": True,
    },
    {
        "at_seconds": 42,
        "speaker": "user",
        "text": (
            "I suppose she might have just been busy. I'm not really upset about it. "
            "It's fine. I don't want to make it into a whole thing."
        ),
        "distortion": "emotional_reasoning",
        "severity": 0.44,
        "confidence": 0.52,  # below the 0.6 threshold -> 'uncertain', no Agent B
        "evidence_quote": "I don't want to make it into a whole thing",
        "secondary_distortion": None,
        # This is the moment the demo exists to show: the words are calm and
        # the classifier is unsure, while the glove channel is well above the
        # suppression conjunction. The signal the transcript cannot see.
        "suppression_moment": True,
    },
    {
        "at_seconds": 52,
        "speaker": "user",
        "text": "Anyway. It's been a long week. I think I just need to sleep.",
        "distortion": "magnification_minimization",
        "severity": 0.38,
        "confidence": 0.64,
        "evidence_quote": "It's been a long week",
        "secondary_distortion": None,
    },
    {
        "at_seconds": 60,
        "speaker": "ai",
        "text": "What would rest actually look like for you this week?",
        "is_socratic": True,
    },
]

DEMO_SESSION_SECONDS = 68


def _assert_quotes_are_verbatim() -> None:
    """Section 0.2 applies to scripted content too.

    An `evidence_quote` that is not a literal substring of its transcript is
    exactly the failure the real Agent A validator rejects. Shipping one in
    the demo would demonstrate the opposite of the property being claimed.
    """
    for turn in DEMO_TURNS:
        quote = turn.get("evidence_quote")
        if quote is None:
            continue
        if quote not in turn["text"]:
            raise AssertionError(
                f"Demo evidence_quote is not a verbatim substring of its transcript: "
                f"{quote!r} not in {turn['text']!r}"
            )
        if not (settings.EVIDENCE_QUOTE_MIN_CHARS <= len(quote) <= settings.EVIDENCE_QUOTE_MAX_CHARS):
            raise AssertionError(f"Demo evidence_quote length out of range: {quote!r}")


_assert_quotes_are_verbatim()


def demo_turns() -> List[dict]:
    return [dict(t, synthetic=True, source=SOURCE) for t in DEMO_TURNS]


def demo_journal(suppression_events: int, resilience: float | None) -> dict:
    """The post-session journal for a scripted demo check-in."""
    confirmed = [t for t in DEMO_TURNS if t.get("confidence", 0) >= settings.AGENT_A_CONFIDENCE_COMMIT_THRESHOLD]
    primary = max(confirmed, key=lambda t: t["severity"])["distortion"] if confirmed else None
    return {
        "synthetic": True,
        "source": SOURCE,
        "primary_distortion": primary,
        "glove_connected": True,
        "avg_bpm": 91,
        "avg_sdnn": 28.4,
        "suppression_moments_detected": suppression_events,
        "resilience_score": resilience,
        "user_reflection": None,
        "not_available_note": None,
        "utterances": [
            {
                "text": t["text"],
                "speaker": t["speaker"],
                "distortion": t.get("distortion"),
                "severity": t.get("severity"),
                "confidence": t.get("confidence"),
                "evidence_quote": t.get("evidence_quote"),
                "classification_status": (
                    None
                    if t.get("confidence") is None
                    else "confirmed"
                    if t["confidence"] >= settings.AGENT_A_CONFIDENCE_COMMIT_THRESHOLD
                    else "uncertain"
                ),
            }
            for t in DEMO_TURNS
        ],
    }


# ---------------------------------------------------------------------------
# The demo clinician cohort
# ---------------------------------------------------------------------------
#
# Three patients, each named for the trajectory it demonstrates rather than
# given a human name — a clinician surface full of plausible-looking people
# is precisely the thing that could be mistaken for real records.

DISTORTIONS = list(settings.CBT_DISTORTION_TYPES)

_COHORT = [
    {
        "id": "demo-improving",
        "name": "Demo · improving trajectory",
        "archetype": "improving",
        "sessions": 34,
        "glove_enrolled": True,
        "note": "Resilience trending up, suppression events falling away over the period.",
    },
    {
        "id": "demo-deteriorating",
        "name": "Demo · deteriorating trajectory",
        "archetype": "deteriorating",
        "sessions": 41,
        "glove_enrolled": True,
        "note": (
            "Resilience declining with suppression events clustering on the "
            "highest-severity sessions. Includes one historical trajectory flag."
        ),
    },
    {
        "id": "demo-partial-glove",
        "name": "Demo · partial glove enrolment",
        "archetype": "cycling",
        "sessions": 22,
        "glove_enrolled": True,
        "note": (
            "Roughly a third of sessions ran pose-only. Those sessions have NO "
            "physiological values at all — the point of including this patient is "
            "to show what a gap looks like rather than hiding it."
        ),
    },
]


def demo_patients() -> List[dict]:
    return [
        {
            "synthetic": True,
            "source": SOURCE,
            "id": p["id"],
            "name": p["name"],
            "glove_enrolled": p["glove_enrolled"],
            "cfc_session_count": p["sessions"],
            "note": p["note"],
        }
        for p in _COHORT
    ]


def _archetype_curve(archetype: str, i: int, n: int) -> float:
    progress = i / max(1, n - 1)
    if archetype == "improving":
        return 0.34 + 0.42 * progress
    if archetype == "deteriorating":
        return 0.68 - 0.40 * progress
    return 0.5 + 0.2 * math.sin(2 * math.pi * i / 11)


def demo_dashboard(patient_id: str) -> dict:
    """A full clinician dashboard payload for one demo patient.

    Deterministic per patient, so the same demo shows the same numbers twice.
    """
    patient = next((p for p in _COHORT if p["id"] == patient_id), None)
    if patient is None:
        raise KeyError(patient_id)

    rng = random.Random(hash(patient_id) & 0xFFFF)
    n = patient["sessions"]
    archetype = patient["archetype"]
    partial = patient_id == "demo-partial-glove"

    heatmap: List[dict] = []
    trajectory: List[dict] = []
    suppression_total = 0
    suppression_values: List[float] = []

    from datetime import date, timedelta

    start = date.today() - timedelta(days=n)

    for i in range(n):
        day = start + timedelta(days=i)
        resilience = max(0.0, min(1.0, _archetype_curve(archetype, i, n) + rng.gauss(0, 0.035)))
        # Roughly a third of this patient's sessions ran pose-only.
        glove = not (partial and i % 3 == 1)

        severity = max(0.0, min(1.0, (1.0 - resilience) * 0.8 + rng.gauss(0, 0.09)))
        distortion = DISTORTIONS[rng.randrange(len(DISTORTIONS))]

        if glove:
            base = 0.30 if archetype == "deteriorating" else 0.02
            supp = max(-0.6, min(0.9, rng.gauss(base + 0.35 * severity, 0.13)))
            events = max(0, int(round(supp * 6))) if supp > 0.2 else 0
            suppression_total += events
            suppression_values.append(supp)
        else:
            supp = None
            events = 0

        heatmap.append({
            "session_id": f"{patient_id}-{i:03d}",
            "date": day.isoformat(),
            "primary_distortion": distortion,
            "severity": round(severity, 3),
            "avg_suppression_index": round(supp, 3) if supp is not None else None,
            "suppression_events": events,
            "glove_connected": glove,
            "crisis_triggered": archetype == "deteriorating" and i == int(n * 0.72),
        })
        trajectory.append({
            "date": day.isoformat(),
            "resilience_score": round(resilience, 4),
            "suppression_index": round(supp, 3) if supp is not None else None,
            "suppression_available": glove,
            "crisis_triggered": archetype == "deteriorating" and i == int(n * 0.72),
        })

    counts: Dict[str, int] = {d: 0 for d in DISTORTIONS}
    for row in heatmap:
        counts[row["primary_distortion"]] += 1

    # delta2_R over the period, from the resilience series — the trend label
    # follows the second derivative, as the trajectory check does.
    scores = [t["resilience_score"] for t in trajectory]
    first_d = [scores[i + 1] - scores[i] for i in range(len(scores) - 1)]
    second_d = [first_d[i + 1] - first_d[i] for i in range(len(first_d) - 1)]
    mean_d2 = sum(second_d) / len(second_d) if second_d else 0.0

    return {
        "synthetic": True,
        "source": SOURCE,
        "patient": {
            "id": patient["id"],
            "name": patient["name"],
            "note": patient["note"],
            "glove_enrolled": patient["glove_enrolled"],
            "cfc_session_count": n,
        },
        "session_heatmap": heatmap,
        "trajectory": trajectory,
        "distortion_counts": sorted(
            ({"type": k, "count": v} for k, v in counts.items()), key=lambda x: -x["count"]
        ),
        "suppression_summary": {
            "avg_suppression_index": (
                round(sum(suppression_values) / len(suppression_values), 4) if suppression_values else None
            ),
            "total_events": suppression_total,
            "sessions_with_glove": sum(1 for r in heatmap if r["glove_connected"]),
            "sessions_without_glove": sum(1 for r in heatmap if not r["glove_connected"]),
        },
        "engagement": {
            "sessions": n,
            "period_days": n,
            "crisis_flags": sum(1 for r in heatmap if r["crisis_triggered"]),
        },
        "mean_delta2_R": round(mean_d2, 5),
    }
