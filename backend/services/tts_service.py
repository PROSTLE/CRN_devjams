"""
services/tts_service.py — TTS synthesis for greetings and Socratic
questions.

PROVIDERS
---------
Local-first, per Section 4. Two local engines and one cloud exception:

  pyttsx3    (default) the operating system's own speech engine. Offline,
             no API key, no model download, present on Windows/macOS/Linux.
  coqui      local neural TTS, better quality, heavy download.
  elevenlabs the ONE explicit exception to this system's local-first
             design, permitted only as a demo-only convenience. Opt-in via
             CRN_TTS_PROVIDER, never a default, so nobody accidentally
             ships the cloud path to production.

WHAT CHANGED, AND WHY
---------------------
  1. The provider was read with `os.environ.get("CRN_TTS_PROVIDER")`. The
     .env file is loaded by pydantic-settings and never reaches
     os.environ, so whatever the deployment configured was silently
     ignored and every install ran the Coqui path. It now comes from
     `settings`, like every other configured value.

  2. Synthesis wrote to a hard-coded `/tmp/crn_tts_tmp.wav`: a path that
     does not exist on Windows, and one filename shared process-wide — so
     two concurrent sessions could be handed each other's questions.
     `_temp_wav_path()` returns a unique path per call, in the OS
     temporary directory.

  3. Failure raised whatever the engine raised. The per-tick loop cannot
     tell an engine fault from a bug, so a missing voice tore down the
     whole session instead of degrading to text. Failures are now
     `SynthesisUnavailable`, and callers degrade (see
     `routers/websocket.py::_send_bot_turn`).

Synthesized speech IS written to a temp file by every local engine — they
render to a file, not to a buffer. That is CRN's own generated speech, not
patient audio; the Section 14 "never written to disk" rule covers the
microphone path (services/whisper_service.py), which touches no file.
"""

import asyncio
import base64
import logging
import os
import tempfile
import uuid
from dataclasses import dataclass

from config import settings

logger = logging.getLogger("crn.tts")


class SynthesisUnavailable(Exception):
    """Speech could not be synthesized — no engine, no voice, or a failure
    inside one. Typed so the per-tick loop can degrade to text instead of
    treating it as a bug and ending the session."""


@dataclass
class TTSResult:
    audio_b64: str
    provider: str
    # Callers put this straight into a `data:` URL, so guessing wrong makes
    # the audio silently unplayable. Both local engines emit WAV.
    mime_type: str = "audio/wav"


def _temp_wav_path() -> str:
    """A unique output path for one synthesis.

    Unique per call: the previous single shared filename meant two
    concurrent sessions raced on the same file, and the loser played the
    other patient's question.
    """
    return os.path.join(tempfile.gettempdir(), f"crn_tts_{uuid.uuid4().hex}.wav")


async def synthesize(text: str) -> TTSResult:
    """Render `text` to speech with the configured local engine."""
    if not text or not text.strip():
        # Not an engine failure, but the caller asked for speech and there
        # is none to give. Returning empty audio would put a silent clip on
        # the wire labelled as a spoken turn.
        raise SynthesisUnavailable("Cannot synthesize empty text.")

    provider = (settings.TTS_PROVIDER or "pyttsx3").lower()
    if provider == "elevenlabs":
        return await _synthesize_elevenlabs(text)
    if provider == "coqui":
        return await _synthesize_coqui(text)
    return await _synthesize_pyttsx3(text)


def _read_and_remove(path: str) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            logger.warning("Could not remove temporary speech file %s", path)


async def _synthesize_pyttsx3(text: str) -> TTSResult:
    """The OS speech engine. Offline, no key, no download."""

    def _run() -> bytes:
        import pyttsx3

        path = _temp_wav_path()
        # A fresh engine per call. pyttsx3's driver is not safe to share
        # across threads, and this runs in an executor.
        engine = pyttsx3.init()
        try:
            engine.save_to_file(text, path)
            engine.runAndWait()
        finally:
            try:
                engine.stop()
            except Exception:  # noqa: BLE001 — some drivers raise on stop
                pass
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            raise SynthesisUnavailable(
                "The OS speech engine produced no audio. On Linux this usually means "
                "espeak is not installed."
            )
        return _read_and_remove(path)

    try:
        audio_bytes = await asyncio.get_running_loop().run_in_executor(None, _run)
    except SynthesisUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SynthesisUnavailable(f"pyttsx3 synthesis failed: {exc}") from exc

    return TTSResult(
        audio_b64=base64.b64encode(audio_bytes).decode("ascii"),
        provider="pyttsx3",
        mime_type="audio/wav",
    )


async def _synthesize_coqui(text: str) -> TTSResult:
    def _run() -> bytes:
        path = _temp_wav_path()
        _get_coqui_engine().tts_to_file(text=text, file_path=path)
        return _read_and_remove(path)

    try:
        audio_bytes = await asyncio.get_running_loop().run_in_executor(None, _run)
    except Exception as exc:  # noqa: BLE001
        raise SynthesisUnavailable(f"Coqui synthesis failed: {exc}") from exc

    return TTSResult(
        audio_b64=base64.b64encode(audio_bytes).decode("ascii"),
        provider="coqui",
        mime_type="audio/wav",
    )


_coqui_engine = None


def _get_coqui_engine():
    global _coqui_engine
    if _coqui_engine is None:
        try:
            from TTS.api import TTS
        except ImportError as exc:
            raise SynthesisUnavailable(
                "CRN_TTS_PROVIDER=coqui but the TTS package is not installed."
            ) from exc
        _coqui_engine = TTS(model_name="tts_models/en/ljspeech/tacotron2-DDC", progress_bar=False)
    return _coqui_engine


async def _synthesize_elevenlabs(text: str) -> TTSResult:
    import httpx

    if not settings.ELEVENLABS_API_KEY:
        raise SynthesisUnavailable(
            "CRN_TTS_PROVIDER=elevenlabs but CRN_ELEVENLABS_API_KEY is not set. "
            "This path is demo-only; do not stub a fake key."
        )
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.elevenlabs.io/v1/text-to-speech/21m00Tcm4TlvDq8ikWAM",
                headers={"xi-api-key": settings.ELEVENLABS_API_KEY},
                json={"text": text, "model_id": "eleven_monolingual_v1"},
            )
            resp.raise_for_status()
            content = resp.content
    except Exception as exc:  # noqa: BLE001
        raise SynthesisUnavailable(f"ElevenLabs synthesis failed: {exc}") from exc

    return TTSResult(
        audio_b64=base64.b64encode(content).decode("ascii"),
        provider="elevenlabs",
        # ElevenLabs returns MP3, not WAV — the one provider where the
        # default would be wrong.
        mime_type="audio/mpeg",
    )
