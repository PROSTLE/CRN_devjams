"""
services/tts_service.py — TTS synthesis for greetings and Socratic
questions.

Per Section 4: Coqui TTS (local) is production. ElevenLabs is the ONE
explicit exception in this entire system's local-first design, permitted
only as a demo-only convenience. This module makes that split an
explicit, opt-in code path (CRN_TTS_PROVIDER=elevenlabs) rather than a
silent default, so nobody accidentally ships the cloud path to
production.

# ENVIRONMENT NOTE: neither Coqui TTS nor the ElevenLabs SDK were
# installed/exercised here (no audio output device / no API key in this
# sandbox). Interfaces are correct against the spec; unverified until run
# with a real key or a real local Coqui model checkpoint.
"""

import base64
import logging
import os
from dataclasses import dataclass

from config import settings

logger = logging.getLogger("crn.tts")

TTS_PROVIDER = os.environ.get("CRN_TTS_PROVIDER", "coqui")  # 'coqui' (default/prod) | 'elevenlabs' (demo only)


@dataclass
class TTSResult:
    audio_b64: str
    provider: str


async def synthesize(text: str) -> TTSResult:
    if TTS_PROVIDER == "elevenlabs":
        return await _synthesize_elevenlabs(text)
    return await _synthesize_coqui(text)


async def _synthesize_coqui(text: str) -> TTSResult:
    import asyncio

    def _run() -> bytes:
        from TTS.api import TTS  # local import - heavy dependency

        tts = _get_coqui_engine()
        wav_path = "/tmp/crn_tts_tmp.wav"
        tts.tts_to_file(text=text, file_path=wav_path)
        with open(wav_path, "rb") as f:
            data = f.read()
        os.remove(wav_path)
        return data

    loop = asyncio.get_running_loop()
    audio_bytes = await loop.run_in_executor(None, _run)
    return TTSResult(audio_b64=base64.b64encode(audio_bytes).decode("ascii"), provider="coqui")


_coqui_engine = None


def _get_coqui_engine():
    global _coqui_engine
    if _coqui_engine is None:
        from TTS.api import TTS
        _coqui_engine = TTS(model_name="tts_models/en/ljspeech/tacotron2-DDC", progress_bar=False)
    return _coqui_engine


async def _synthesize_elevenlabs(text: str) -> TTSResult:
    import httpx

    if not settings.ELEVENLABS_API_KEY:
        raise RuntimeError(
            "CRN_TTS_PROVIDER=elevenlabs but CRN_ELEVENLABS_API_KEY is not set. "
            "This path is demo-only; do not stub a fake key."
        )
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            "https://api.elevenlabs.io/v1/text-to-speech/21m00Tcm4TlvDq8ikWAM",
            headers={"xi-api-key": settings.ELEVENLABS_API_KEY},
            json={"text": text, "model_id": "eleven_monolingual_v1"},
        )
        resp.raise_for_status()
        return TTSResult(audio_b64=base64.b64encode(resp.content).decode("ascii"), provider="elevenlabs")
