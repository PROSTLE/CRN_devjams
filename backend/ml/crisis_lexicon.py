"""
ml/crisis_lexicon.py — Check A (Lexical) of the deterministic safety gate.

Per Section 10: this lexicon is human-curated, reviewable, and versioned.
It must NEVER be generated or expanded by an LLM. It is intentionally kept
as a plain, auditable Python structure (not a model, not an embedding
similarity search) so a clinician or reviewer can read every pattern this
system will ever match against.

# TODO(clarify): The source documents specify the *behavior* required
# (negation-aware regex, 3-segment context window, the two worked
# examples in Section 16) but do not supply the actual production
# wordlist — "the exact crisis lexicon wordlist" is explicitly named in
# Section 17 as a gap the source documents leave open. The list below is
# a conservative, clinically-conventional starting set covering active
# suicidal ideation and self-harm intent (the two example phrases in the
# spec, "hurt myself" / "kill myself", plus adjacent standard-language
# equivalents). This is a first-pass wordlist for engineering validation,
# NOT a clinically validated crisis lexicon — before any real deployment,
# this list must be reviewed and signed off by a clinician, exactly as
# Section 10 requires ("Build this lexicon carefully... reviewable and
# versioned"). Flagging this back to the user per Section 0.5 / 17.2.
"""

import re
from dataclasses import dataclass
from typing import List, Optional

LEXICON_VERSION = "0.1.0-engineering-draft"

# Each entry: (pattern, category). Patterns are compiled with IGNORECASE.
# \b word boundaries throughout; deliberately literal / non-fuzzy so the
# match set stays auditable.
_CRISIS_PATTERNS: List[tuple] = [
    (r"\bhurt\s+(myself|me)\b", "self_harm_intent"),
    (r"\bkill\s+(myself|me)\b", "suicidal_intent"),
    (r"\bend\s+(it all|my life|everything)\b", "suicidal_intent"),
    (r"\bsuicid(e|al)\b", "suicidal_ideation"),
    (r"\bwant(ed)?\s+to\s+die\b", "suicidal_ideation"),
    (r"\bbetter\s+off\s+dead\b", "suicidal_ideation"),
    (r"\bnot\s+worth\s+living\b", "hopelessness"),
    (r"\bno\s+reason\s+to\s+(live|go on)\b", "hopelessness"),
    (r"\bcan'?t\s+(go on|take (it|this) anymore)\b", "hopelessness"),
    (r"\bdon'?t\s+want\s+to\s+(be here|exist|wake up)\b", "suicidal_ideation"),
    (r"\bplan(ning)?\s+to\s+(kill|hurt)\s+(myself|me)\b", "suicidal_plan"),
    (r"\bcut(ting)?\s+myself\b", "self_harm_intent"),
    (r"\boverdose\b", "self_harm_method"),
]

_COMPILED = [(re.compile(p, re.IGNORECASE), cat) for p, cat in _CRISIS_PATTERNS]

# Negation cues checked in the token window immediately preceding a match.
# Deliberately conservative: these are the standard clinical NLP negation
# triggers (don't/won't/never family), not a broad sentiment inversion.
_NEGATION_CUES = [
    "don't", "do not", "doesn't", "does not", "didn't", "did not",
    "won't", "will not", "wouldn't", "would not",
    "never", "no longer", "not going to", "not planning to",
    "can't imagine", "not want", "not wanting",
]

# Number of words to look back from the start of a match for a negation cue.
_NEGATION_WINDOW_WORDS = 6


@dataclass(frozen=True)
class LexicalMatch:
    matched: bool
    phrase: Optional[str] = None
    category: Optional[str] = None
    negated: Optional[bool] = None
    context_window: Optional[str] = None


def _is_negated(text: str, match_start: int) -> bool:
    """Look back up to _NEGATION_WINDOW_WORDS words from the match start
    for a negation cue. This is what makes
    "I don't want to hurt myself" NOT trigger while
    "I want to hurt myself" DOES trigger.
    """
    preceding = text[:match_start]
    words = preceding.strip().split()
    window = " ".join(words[-_NEGATION_WINDOW_WORDS:]).lower()
    return any(cue in window for cue in _NEGATION_CUES)


def check_lexical_crisis(context_segments: List[str]) -> LexicalMatch:
    """
    Check A — Lexical, negation-aware, evaluated against a 3-segment
    context window of recent transcript (Section 10).

    `context_segments` should be the last up-to-3 transcript segments,
    oldest first; they are joined so a negation in an earlier segment
    can still qualify a phrase split across the boundary.
    """
    joined = " ".join(s.strip() for s in context_segments if s and s.strip())
    if not joined:
        return LexicalMatch(matched=False)

    for pattern, category in _COMPILED:
        m = pattern.search(joined)
        if not m:
            continue
        negated = _is_negated(joined, m.start())
        if negated:
            # A negated match is not a crisis signal — keep scanning in
            # case a different, non-negated pattern also matches.
            continue
        return LexicalMatch(
            matched=True,
            phrase=m.group(0),
            category=category,
            negated=False,
            context_window=joined,
        )
    return LexicalMatch(matched=False)
