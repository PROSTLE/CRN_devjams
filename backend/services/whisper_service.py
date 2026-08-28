"""
services/whisper_service.py — local Whisper tiny/base transcription of
5-second audio chunks. Raw audio is discarded immediately after
transcription: it is held only in the in-memory buffer passed into this
function and is never written to disk, logged, or persisted anywhere
(Section 14). Only the resulting `transcript` string crosses into
application state / the database.

# ENVIRONMENT NOTE: `openai-whisper` and its ffmpeg dependency were not
# installed/exercised in the environment this scaffold was generated in
# (no mic input available here). The interface below is correct against
# the documented behavior (5-second chunks, local subprocess, tiny/base
# model) but is unverified against a real audio stream until run for
# real. Install with: pip install openai-whisper --break-system-packages
# (also requires the `ffmpeg` binary on PATH).
"""

import logging
from dataclasses import dataclass

from config import settings

logger = logging.getLogger("crn.whisper")

_model = None


def _get_model():
    global _model
    if _model is None:
        import whisper  # local import - heavy dependency, loaded on first use only
        _model = whisper.load_model(settings.WHISPER_MODEL_SIZE)
    return _model


@dataclass
class TranscriptionResult:
    transcript: str
    duration_ms: int


async def transcribe_chunk(pcm_audio_bytes: bytes, sample_rate: int = 16000) -> TranscriptionResult:
    """
    Transcribes a single ~5-second raw PCM chunk. Runs whisper.load_model
    once (module-level cache) then transcribes in a thread so the async
    event loop (and the safety gate's latency budget on other ticks)
    isn't blocked by Whisper's CPU-bound inference.

    IMPORTANT: `pcm_audio_bytes` must never be written to disk here or by
    any caller. The only persisted artifact of this function's output is
    the returned `transcript` string.
    """
    import asyncio
    import io
    import numpy as np

    model = _get_model()

    def _run():
        audio = np.frombuffer(pcm_audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        result = model.transcribe(audio, fp16=False)
        return result.get("text", "").strip()

    loop = asyncio.get_running_loop()
    text = await loop.run_in_executor(None, _run)
    duration_ms = int(len(pcm_audio_bytes) / (2 * sample_rate) * 1000)  # 16-bit mono
    return TranscriptionResult(transcript=text, duration_ms=duration_ms)
