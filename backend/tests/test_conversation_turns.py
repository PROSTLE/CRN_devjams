"""
tests/test_conversation_turns.py — the bot actually takes its turns.

WHY THIS FILE EXISTS
--------------------
The check-in was silent in both directions, for two separate reasons:

  1. Technical flow step 1.7 ("FastAPI generates context-aware TTS
     greeting") was never implemented. `utils/greeting_utils.build_greeting`
     existed from the first commit and was called from nowhere, so a session
     opened with an ambient glow and nothing said.

  2. Agent B — the Socratic generator, which IS the talk bot per Section 11
     — discarded any generation that did not literally end in "?" and fit
     the word budget. An instruction-tuned model asked for "ONLY the
     question" routinely replies "Sure! Here's a question: ...", so the
     usable question was present and thrown away, and the turn was skipped.

These tests cover the turn-taking itself. They deliberately do NOT
introduce a second conversational path: the greeting and Agent B questions
go through the same `_send_bot_turn`, and that is asserted below.
"""

import inspect

import pytest

from models.pydantic_schemas import AgentAOutput
from routers import websocket as ws_router
from services import ollama_service
from utils.greeting_utils import build_greeting


# ---------------------------------------------------------------------------
# One path, not two
# ---------------------------------------------------------------------------

def test_greeting_and_agent_b_share_one_send_path():
    """No parallel 'speak to the patient' implementation.

    A second send path is a second place for the TTS-degradation rule, the
    persistence rule and the wire format to drift apart.
    """
    source = inspect.getsource(ws_router)
    # Exactly one place constructs a `question` payload.
    assert source.count('"type": "question"') == 1

    sends = source.count("_send_bot_turn(")
    # One definition plus the two call sites (greeting, Agent B).
    assert sends >= 3, f"expected the greeting and Agent B to share the helper, saw {sends}"


def test_greeting_is_actually_called():
    """THE BUG: build_greeting existed and nothing invoked it."""
    assert "build_greeting(" in inspect.getsource(ws_router.session_stream)


# ---------------------------------------------------------------------------
# The opening turn
# ---------------------------------------------------------------------------

def test_greeting_varies_with_session_history():
    first = build_greeting("Asha", is_first_session=True, last_session_days_ago=None)
    returning = build_greeting("Asha", is_first_session=False, last_session_days_ago=5)
    recent = build_greeting("Asha", is_first_session=False, last_session_days_ago=1)

    assert first != returning != recent
    for text in (first, returning, recent):
        assert "Asha" in text


def test_greeting_names_no_score():
    """Section 7 — nothing measured is spoken during the session."""
    banned = ("tension", "resilience", "suppression", "score", "distortion")
    for kwargs in (
        dict(is_first_session=True, last_session_days_ago=None),
        dict(is_first_session=False, last_session_days_ago=9),
    ):
        text = build_greeting("Sam", **kwargs).lower()
        assert not any(word in text for word in banned), text


# ---------------------------------------------------------------------------
# Agent B question recovery — the model-quality fix
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw, expected",
    [
        # Bare, already correct.
        ("What evidence supports that conclusion?", "What evidence supports that conclusion?"),
        # The common failure: conversational preamble before the question.
        (
            "Sure! Here's a Socratic question: What evidence supports that conclusion?",
            "What evidence supports that conclusion?",
        ),
        # Preamble on its own line.
        (
            "Here is one question.\nWhat might a friend say about this?",
            "What might a friend say about this?",
        ),
        # Wrapped in quotes.
        ('"What would change your mind about that?"', "What would change your mind about that?"),
        # Markdown bullet.
        ("- What else could explain it?", "What else could explain it?"),
        # Trailing commentary after the question is dropped.
        (
            "What else could explain it? I hope that helps.",
            "What else could explain it?",
        ),
    ],
)
def test_extract_question_recovers_the_question(raw, expected):
    assert ollama_service.extract_question(raw) == expected


def test_extract_question_is_verbatim_never_invented():
    """Parsing, not repair — the result must be a substring of the reply."""
    raw = "Certainly: What has changed since last week?"
    got = ollama_service.extract_question(raw)
    assert got in raw


def test_no_question_means_none_not_a_fabrication():
    assert ollama_service.extract_question("I cannot help with that.") is None
    assert ollama_service.extract_question("") is None


def test_validation_still_enforces_section_11_constraints():
    from config import settings

    too_long = " ".join(["word"] * (settings.AGENT_B_MAX_WORDS + 5)) + "?"
    assert ollama_service._validate_agent_b(too_long) is None
    assert ollama_service._validate_agent_b("This is a statement.") is None
    assert ollama_service._validate_agent_b("Why?") is None  # not a Socratic prompt

    ok = ollama_service._validate_agent_b("What would you tell a friend here?")
    assert ok is not None and ok.question.endswith("?")


@pytest.mark.asyncio
async def test_agent_b_retries_once_before_giving_up(monkeypatch):
    """A single malformed generation must not silence the turn."""
    calls = []

    async def flaky(prompt, cancel_event=None):
        calls.append(prompt)
        if len(calls) == 1:
            return "I'm not sure what to ask."          # unusable
        return "What would you tell a friend in this situation?"

    monkeypatch.setattr(ollama_service, "_call_ollama", flaky)

    out = await ollama_service.run_agent_b(_agent_a_output(), [])
    assert out is not None
    assert out.question == "What would you tell a friend in this situation?"
    assert len(calls) == 2
    # The retry tightens the SAME prompt; it does not add new input.
    assert calls[1].startswith(calls[0])


@pytest.mark.asyncio
async def test_agent_b_gives_up_rather_than_voicing_something_unvalidated(monkeypatch):
    async def always_bad(prompt, cancel_event=None):
        return "Here is some advice: you should relax."

    monkeypatch.setattr(ollama_service, "_call_ollama", always_bad)
    assert await ollama_service.run_agent_b(_agent_a_output(), []) is None


@pytest.mark.asyncio
async def test_retry_does_not_leak_the_transcript(monkeypatch):
    """Epistemic isolation survives the retry (Section 11).

    The retry re-prompts the same model from the same committed Agent A
    JSON. It must not become a channel through which raw patient speech
    reaches Agent B.
    """
    seen = []

    async def capture(prompt, cancel_event=None):
        seen.append(prompt)
        return "nope"

    monkeypatch.setattr(ollama_service, "_call_ollama", capture)
    await ollama_service.run_agent_b(_agent_a_output(), [])

    assert len(seen) == 2
    for prompt in seen:
        assert "I always ruin everything" not in prompt


def _agent_a_output() -> AgentAOutput:
    return AgentAOutput(
        primary_distortion="catastrophizing",
        severity=0.7,
        evidence_quote="ruin everything",
        confidence=0.8,
    )
