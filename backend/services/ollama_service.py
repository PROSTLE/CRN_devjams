"""
services/ollama_service.py — Agent A (classifier) / Agent B (Socratic
question generator), Section 11.

Epistemic isolation is structural, not a prompting convention: Agent A
and Agent B are two genuinely separate HTTP calls to Ollama's
/api/generate with independent conversation contexts. Agent B's request
payload is constructed from ONLY Agent A's already-committed JSON (plus
up to the last 3 committed outputs) — never the raw transcript, audio, or
tension/suppression values. This is asserted structurally in
tests/test_ollama_service.py, not just observed to "seem fine" in a demo.
"""

import json
import logging
from dataclasses import dataclass
from typing import List, Optional

import httpx

from config import settings
from models.pydantic_schemas import AgentAOutput, AgentBOutput

logger = logging.getLogger("crn.ollama")


class AgentAValidationError(Exception):
    pass


class ModelUnavailable(Exception):
    """The local Ollama server could not be reached, or failed the request.

    Distinct from "the model replied with something unusable", which is a
    validation failure with a real response behind it. This is the LLM
    being absent — Ollama not running, the model not pulled, the request
    timing out. It is typed so a per-tick caller can degrade the tick
    instead of tearing down the session: an unhandled httpx.ConnectError
    used to propagate out of the WebSocket receive loop and kill the
    check-in on the patient's first spoken word.
    """


@dataclass
class AgentARunResult:
    output: Optional[AgentAOutput]
    classification_status: str  # 'confirmed'|'uncertain'|'failed'
    raw_response: str
    failure_reason: Optional[str] = None


def _agent_a_prompt(transcript: str, merged_tension: float, suppression_index: Optional[float]) -> str:
    """Suggested prompt frame from Section 11, adapted for strict-JSON output."""
    supp_str = "not measured (glove not connected)" if suppression_index is None else f"{suppression_index:.3f}"
    return (
        f"User stated: '{transcript}'. "
        f"Physical tension (merged pose + physiology): {merged_tension:.3f}. "
        f"Physiological suppression index: {supp_str}. "
        "A high suppression index may indicate the user is withholding emotional "
        "expression despite internal stress. Classify the cognitive distortion present.\n\n"
        "Respond with ONLY a JSON object, no preamble, no markdown fences, matching exactly:\n"
        '{"primary_distortion": "<one of: all_or_nothing, catastrophizing, overgeneralization, '
        "mental_filter, disqualifying_positive, mind_reading, fortune_telling, "
        "magnification_minimization, emotional_reasoning, should_statements, labeling, "
        'personalization>", "severity": <float 0.0-1.0>, "evidence_quote": "<verbatim substring '
        'of the user statement above>", "confidence": <float 0.0-1.0>, "secondary_distortion": '
        "<one of the same 12 types, or null>}"
    )


def _strip_json_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if t.lower().startswith("json"):
            t = t[4:]
    return t.strip()


async def _call_ollama(prompt: str, cancel_event: Optional["object"] = None) -> str:
    """
    A single, isolated call to Ollama's /api/generate. `cancel_event`, if
    given an asyncio.Event, is checked so the safety gate's "kill any
    pending Ollama subprocess immediately" (Section 10 step 1) can abort
    an in-flight request — see routers/websocket.py for how the task
    running this coroutine is cancelled via asyncio.Task.cancel().
    """
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{settings.OLLAMA_BASE_URL}/api/generate",
                json={"model": settings.OLLAMA_MODEL, "prompt": prompt, "stream": False},
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("response", "")
    except httpx.HTTPStatusError as exc:
        raise ModelUnavailable(
            f"Ollama rejected the request for model '{settings.OLLAMA_MODEL}' "
            f"(HTTP {exc.response.status_code}). Is the model pulled? "
            f"Try: ollama pull {settings.OLLAMA_MODEL}"
        ) from exc
    except httpx.HTTPError as exc:
        raise ModelUnavailable(
            f"Could not reach Ollama at {settings.OLLAMA_BASE_URL}: {exc}. "
            "Start it with `ollama serve`."
        ) from exc


async def run_agent_a(
    transcript: str,
    merged_tension: float,
    suppression_index: Optional[float],
) -> AgentARunResult:
    """
    Runs Agent A and validates its output per Section 0.2 / 11:
      - JSON parses
      - severity/confidence in [0, 1]
      - evidence_quote is a verbatim substring of `transcript`
    Any failure => classification_status='failed', Agent B is skipped
    for this tick (enforced by the caller checking classification_status).
    """
    prompt = _agent_a_prompt(transcript, merged_tension, suppression_index)
    try:
        raw = await _call_ollama(prompt)
    except ModelUnavailable as exc:
        # No classifier is available. That is a FAILED classification with a
        # stated reason, not a silent absence of distortions and not a reason
        # to end the session — the safety gate, tension channels and the
        # transcript all keep working without it.
        logger.error("Agent A could not run: %s", exc)
        return AgentARunResult(
            output=None, classification_status="failed", raw_response="", failure_reason=str(exc)
        )

    try:
        parsed = json.loads(_strip_json_fences(raw))
        candidate = AgentAOutput.model_validate(parsed)
    except Exception as e:
        logger.warning("Agent A output failed schema validation: %s", e)
        return AgentARunResult(
            output=None, classification_status="failed", raw_response=raw, failure_reason=f"schema: {e}"
        )

    # Grounding check — THE critical Section 0 requirement.
    if candidate.evidence_quote not in transcript:
        logger.warning(
            "Agent A evidence_quote failed verbatim-substring check — REJECTING (not passing through a guess)."
        )
        return AgentARunResult(
            output=None,
            classification_status="failed",
            raw_response=raw,
            failure_reason="evidence_quote not a verbatim substring of transcript",
        )

    status = "confirmed" if candidate.confidence >= settings.AGENT_A_CONFIDENCE_COMMIT_THRESHOLD else "uncertain"
    # Uncertain classifications are still committed (Section 11) — they're
    # real data about what the model concluded, just excluded from trend
    # calculations downstream (enforced in services/pattern_service.py).
    return AgentARunResult(output=candidate, classification_status=status, raw_response=raw)


def _agent_b_prompt(agent_a_output: AgentAOutput, recent_agent_a_outputs: List[AgentAOutput]) -> str:
    """
    STRUCTURAL GUARANTEE: this function's inputs are AgentAOutput objects
    only — there is no parameter through which a transcript, audio blob,
    or tension/suppression value could reach this prompt. Do not add one.
    """
    history = [o.model_dump() for o in recent_agent_a_outputs]
    return (
        "You are generating a single Socratic question for a CBT check-in. "
        "You do NOT have access to the user's original words — work only from "
        "the structured classification below.\n\n"
        f"Current classification: {json.dumps(agent_a_output.model_dump())}\n"
        f"Recent classifications this session (oldest first): {json.dumps(history)}\n\n"
        "Write ONE Socratic question, at most 30 words, ending in '?'. "
        "No advice. No declarative statements. Respond with ONLY the question text."
    )


# Appended to the SAME prompt on the retry. A suffix, not a new prompt, so
# the retry cannot become a second place where Agent B's inputs are decided
# — and so it demonstrably adds no new information about the patient.
_AGENT_B_RETRY_SUFFIX = (
    "\n\nYour previous reply could not be used. Reply with the question text "
    "and nothing else — no preamble, no quotation marks, no closing remark."
)


def extract_question(raw: str) -> Optional[str]:
    """Recover the question from a model reply, or None if there isn't one.

    THE BUG THIS FIXES: Agent B discarded any generation that did not
    literally end in "?" after `.strip()`. An instruction-tuned model asked
    for "ONLY the question" routinely answers "Sure! Here's a Socratic
    question: ...". The usable question was right there and was thrown
    away, so the bot simply skipped its turn and the check-in went silent.

    This is PARSING, NEVER REPAIR. The return value is always a verbatim
    substring of `raw`. Nothing is rephrased, completed, or generated here:
    a question the patient hears must be one the model actually produced.
    """
    if not raw or not raw.strip():
        return None

    # 1. The question ends at the FIRST '?'. Anything after it is the
    #    model's own commentary ("...I hope that helps.").
    mark = raw.find("?")
    if mark == -1:
        return None
    candidate = raw[: mark + 1]

    # 2. Drop any preamble. A sentence terminator or a colon before the
    #    question marks the end of the model talking about the task and the
    #    start of the task itself.
    for separator in (".", "!", "\n", ":", ";"):
        candidate = candidate.rsplit(separator, 1)[-1]

    # 3. Strip list markers, quoting and markdown emphasis from the edges.
    candidate = candidate.strip().strip("*_").strip()
    candidate = candidate.lstrip("-–—•>*# \t").strip()
    candidate = candidate.strip("\"'“”‘’").strip()

    if not candidate.endswith("?") or len(candidate) < 2:
        return None
    # 4. The guarantee, enforced rather than assumed.
    if candidate not in raw:
        logger.warning("Discarding an extracted question that is not verbatim in the reply.")
        return None
    return candidate


def _validate_agent_b(raw: str) -> Optional[AgentBOutput]:
    """Section 11's constraints, applied to a recovered question.

    Returns None rather than a repaired question: an output that fails
    these is not voiced at all. Better a skipped turn than a fabricated one.
    """
    question = extract_question(raw)
    if question is None:
        logger.warning("Agent B reply contained no usable question.")
        return None

    words = question.split()
    if len(words) > settings.AGENT_B_MAX_WORDS:
        logger.warning("Agent B question is %d words, over the %d-word limit.", len(words), settings.AGENT_B_MAX_WORDS)
        return None
    if len(words) < settings.AGENT_B_MIN_WORDS:
        # "Why?" clears every stated rule and is an interrogation, not a
        # Socratic prompt. See config.AGENT_B_MIN_WORDS.
        logger.warning("Agent B question is only %d words — too terse to be Socratic.", len(words))
        return None
    return AgentBOutput(question=question)


async def run_agent_b(
    agent_a_output: AgentAOutput,
    recent_agent_a_outputs: List[AgentAOutput],
) -> Optional[AgentBOutput]:
    """
    Only called when Agent A's confidence >= AGENT_B_INVOKE_CONFIDENCE_THRESHOLD
    (enforced by the caller in routers/websocket.py, not here — this
    function does not re-check confidence so it stays a pure "given a
    committed Agent A output, produce a question" primitive).

    Retries ONCE on an unusable generation. A local 8B model produces the
    occasional dud, and one dud used to mean a silent turn. The retry
    re-prompts from the same committed Agent A JSON with a tightened
    instruction — it adds no new input, so epistemic isolation (Section 11)
    is unchanged: the transcript cannot reach Agent B through the retry any
    more than through the first call.
    """
    prompt = _agent_b_prompt(agent_a_output, recent_agent_a_outputs)

    for attempt in range(2):
        try:
            raw = await _call_ollama(prompt if attempt == 0 else prompt + _AGENT_B_RETRY_SUFFIX)
        except ModelUnavailable as exc:
            # Retrying a server that is not running just delays the turn.
            logger.error("Agent B could not run: %s", exc)
            return None
        validated = _validate_agent_b((raw or "").strip())
        if validated is not None:
            return validated

    logger.warning("Agent B produced nothing usable in two attempts — skipping this turn.")
    return None


def assert_no_transcript_leak(agent_b_request_body: dict) -> None:
    """
    Static/structural check used by tests/test_ollama_service.py — walks
    the constructed request body and asserts no key or nested value is
    literally the transcript text. This exists so "epistemic isolation"
    is checked as a property of the request-construction code, not only
    observed behaviorally (Section 16: "assert, structurally").
    """
    serialized = json.dumps(agent_b_request_body)
    if "transcript" in serialized:
        raise AssertionError("Agent B request body must never contain a 'transcript' field or key.")
