"""
tests/test_ollama_service.py — Section 16:
  - "Evidence-quote grounding: feed Agent A a transcript and a
     deliberately fabricated evidence_quote... validation step must
     reject it and mark classification_status = 'failed'."
  - "Epistemic isolation: assert, structurally, that the payload sent to
     Agent B contains no transcript field anywhere in its request body."

Ollama itself is mocked (monkeypatched _call_ollama) since no live Ollama
server is available in this environment — these tests exercise the
validation/isolation logic around the call, not the LLM's actual output
quality.
"""

import json

import pytest

from models.pydantic_schemas import AgentAOutput
from services import ollama_service


@pytest.mark.asyncio
async def test_evidence_quote_grounding_rejects_fabricated_quote(monkeypatch):
    transcript = "I think I did okay on the presentation today."
    fabricated = json.dumps(
        {
            "primary_distortion": "catastrophizing",
            "severity": 0.7,
            "evidence_quote": "this exact phrase never appeared in the transcript",
            "confidence": 0.9,
            "secondary_distortion": None,
        }
    )

    async def fake_call(prompt, cancel_event=None):
        return fabricated

    monkeypatch.setattr(ollama_service, "_call_ollama", fake_call)

    result = await ollama_service.run_agent_a(transcript, merged_tension=0.5, suppression_index=None)
    assert result.classification_status == "failed"
    assert result.output is None
    assert "evidence_quote" in (result.failure_reason or "")


@pytest.mark.asyncio
async def test_evidence_quote_grounding_accepts_valid_verbatim_quote(monkeypatch):
    transcript = "I think I completely failed the presentation today, everyone must think I'm incompetent."
    valid = json.dumps(
        {
            "primary_distortion": "catastrophizing",
            "severity": 0.7,
            "evidence_quote": "everyone must think I'm incompetent",
            "confidence": 0.85,
            "secondary_distortion": None,
        }
    )

    async def fake_call(prompt, cancel_event=None):
        return valid

    monkeypatch.setattr(ollama_service, "_call_ollama", fake_call)

    result = await ollama_service.run_agent_a(transcript, merged_tension=0.5, suppression_index=0.2)
    assert result.classification_status == "confirmed"
    assert result.output.evidence_quote == "everyone must think I'm incompetent"


@pytest.mark.asyncio
async def test_low_confidence_marked_uncertain_but_still_committed(monkeypatch):
    transcript = "Nothing ever works out for me."
    low_conf = json.dumps(
        {
            "primary_distortion": "overgeneralization",
            "severity": 0.4,
            "evidence_quote": "Nothing ever works out for me",
            "confidence": 0.3,
            "secondary_distortion": None,
        }
    )

    async def fake_call(prompt, cancel_event=None):
        return low_conf

    monkeypatch.setattr(ollama_service, "_call_ollama", fake_call)

    result = await ollama_service.run_agent_a(transcript, merged_tension=0.5, suppression_index=None)
    assert result.classification_status == "uncertain"
    assert result.output is not None  # still committed, per Section 11


@pytest.mark.asyncio
async def test_malformed_json_marks_failed(monkeypatch):
    async def fake_call(prompt, cancel_event=None):
        return "not json at all"

    monkeypatch.setattr(ollama_service, "_call_ollama", fake_call)
    result = await ollama_service.run_agent_a("some transcript", merged_tension=0.5, suppression_index=None)
    assert result.classification_status == "failed"
    assert result.output is None


def test_epistemic_isolation_agent_b_prompt_never_contains_transcript():
    """Structural check on the request-construction code itself, per
    Section 16: 'assert, structurally, that the payload sent to Agent B
    contains no transcript field anywhere in its request body — this
    should be a static check on the request-construction code, not just
    a behavioral test.'"""
    transcript = "THIS_SECRET_TRANSCRIPT_TEXT_MUST_NEVER_LEAK_TO_AGENT_B"
    agent_a_output = AgentAOutput(
        primary_distortion="catastrophizing",
        severity=0.6,
        evidence_quote="a b c d e",  # deliberately not equal to the transcript
        confidence=0.9,
        secondary_distortion=None,
    )
    prompt = ollama_service._agent_b_prompt(agent_a_output, [])
    assert transcript not in prompt

    # Also confirm the function signature itself cannot accept a
    # transcript — this is enforced by inspection, not just by omission.
    import inspect

    sig = inspect.signature(ollama_service._agent_b_prompt)
    assert "transcript" not in sig.parameters
    assert "audio" not in sig.parameters


def test_assert_no_transcript_leak_helper_catches_a_leak():
    with pytest.raises(AssertionError):
        ollama_service.assert_no_transcript_leak({"transcript": "leaked!"})


def test_assert_no_transcript_leak_helper_passes_clean_payload():
    ollama_service.assert_no_transcript_leak({"classification": {"primary_distortion": "catastrophizing"}})


@pytest.mark.asyncio
async def test_agent_b_rejects_output_over_word_limit(monkeypatch):
    long_question = " ".join(["word"] * 40) + "?"

    async def fake_call(prompt, cancel_event=None):
        return long_question

    monkeypatch.setattr(ollama_service, "_call_ollama", fake_call)
    agent_a_output = AgentAOutput(
        primary_distortion="catastrophizing", severity=0.6, evidence_quote="x", confidence=0.9
    )
    result = await ollama_service.run_agent_b(agent_a_output, [])
    assert result is None


@pytest.mark.asyncio
async def test_agent_b_rejects_output_not_ending_in_question_mark(monkeypatch):
    async def fake_call(prompt, cancel_event=None):
        return "This is a statement, not a question."

    monkeypatch.setattr(ollama_service, "_call_ollama", fake_call)
    agent_a_output = AgentAOutput(
        primary_distortion="catastrophizing", severity=0.6, evidence_quote="x", confidence=0.9
    )
    result = await ollama_service.run_agent_b(agent_a_output, [])
    assert result is None


@pytest.mark.asyncio
async def test_agent_b_accepts_valid_short_question(monkeypatch):
    async def fake_call(prompt, cancel_event=None):
        return "What evidence do you have that this thought is completely true?"

    monkeypatch.setattr(ollama_service, "_call_ollama", fake_call)
    agent_a_output = AgentAOutput(
        primary_distortion="catastrophizing", severity=0.6, evidence_quote="x", confidence=0.9
    )
    result = await ollama_service.run_agent_b(agent_a_output, [])
    assert result is not None
    assert result.question.endswith("?")
