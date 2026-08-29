"""
services/whisper_service.py — local transcription of the browser's audio
chunks.

Raw audio is held only in the in-memory buffer passed into this module and
is never written to disk, logged, or persisted anywhere (Section 14). Only
the resulting `transcript` string crosses into application state.

WHAT CHANGED, AND WHY
---------------------
Three things here were wrong in ways no test could see, because nothing
ever put real audio through them:

  1. `openai-whisper` decodes by shelling out to an **ffmpeg binary**,
     which pip cannot install and which is not present. The first spoken
     word of any session raised. Decoding now goes through PyAV, which
     links libav directly — no subprocess, no binary on PATH.

  2. The previous implementation wrote every chunk to a temporary file.
     That contradicted this module's own docstring. Unlinking afterwards
     is not the same as never writing: the bytes reach the filesystem,
     survive a crash between write and unlink, and on a journalled or
     copy-on-write filesystem can outlive the unlink. `decode_to_pcm`
     works entirely in memory.

  3. `duration_ms` was `len(bytes) / (2 * sample_rate)`, which treats a
     compressed Opus stream as raw 16-bit PCM. The browser's MediaRecorder
     sends WebM/Opus, so a compressed byte count was being recorded as
     milliseconds in `session_events.utterance_duration_ms`. Duration is
     now measured from the decoded sample count.

FAILURE IS NOT SILENCE
----------------------
An empty transcript is indistinguishable from a patient who said nothing,
and the safety gate's lexical check scans transcripts. So a decode failure
is reported explicitly on the result (`decode_error`, `decoded_samples`),
and a model that cannot load raises `TranscriptionUnavailable` rather than
returning "". A session where someone said something alarming must never
be recorded as a quiet one because the audio stack failed.
"""

import asyncio
import io
import logging
from dataclasses import dataclass
from typing import Optional

from config import settings

logger = logging.getLogger("crn.whisper")

# Whisper models are trained on 16 kHz mono audio; anything else is
# resampled to this before inference.
TARGET_SAMPLE_RATE = 16000


class AudioDecodeError(Exception):
    """The chunk could not be decoded — a codec or transport fault.

    Distinct from "the patient was quiet", which is a valid empty
    transcript from audio that decoded fine.
    """


class TranscriptionUnavailable(Exception):
    """The speech-to-text model could not be loaded or run."""


@dataclass
class TranscriptionResult:
    transcript: str
    duration_ms: int
    # Set when the chunk did not decode. `transcript` is then empty for a
    # reason the caller can distinguish from silence.
    decode_error: Optional[str] = None
    decoded_samples: int = 0


_model = None


def reset_model_cache() -> None:
    """Drop the cached model. Used by tests; also the recovery path if a
    model is ever swapped at runtime."""
    global _model
    _model = None


def _get_model():
    """Load the faster-whisper model once, on first use.

    faster-whisper runs the CTranslate2 backend, which does its own audio
    handling and needs no ffmpeg binary — the reason this project is not on
    `openai-whisper`.
    """
    global _model
    if _model is None:
        try:
            from faster_whisper import WhisperModel  # heavy; imported on first use
        except ImportError as exc:
            raise TranscriptionUnavailable(
                "faster-whisper is not installed, so speech cannot be transcribed. "
                "Install it with `pip install faster-whisper`."
            ) from exc
        try:
            _model = WhisperModel(
                settings.WHISPER_MODEL_SIZE,
                device=settings.WHISPER_DEVICE,
                compute_type=settings.WHISPER_COMPUTE_TYPE,
            )
        except Exception as exc:  # noqa: BLE001 — download failure, bad device, corrupt cache
            raise TranscriptionUnavailable(
                f"Could not load the '{settings.WHISPER_MODEL_SIZE}' speech model: {exc}"
            ) from exc
    return _model


def decode_to_pcm(audio_bytes: bytes):
    """Decode a browser audio chunk to mono float32 at TARGET_SAMPLE_RATE.

    Accepts whatever container MediaRecorder produced (WebM/Opus in
    Chrome and Firefox, MP4/AAC in Safari) — PyAV probes it. Everything
    happens in memory: the bytes are wrapped in a BytesIO and never
    touch the filesystem.

    Raises AudioDecodeError if the bytes are not a readable audio stream.
    """
    import av
    import numpy as np

    if not audio_bytes:
        return np.zeros(0, dtype=np.float32)

    resampler = av.AudioResampler(format="s16", layout="mono", rate=TARGET_SAMPLE_RATE)
    blocks = []

    try:
        with av.open(io.BytesIO(audio_bytes)) as container:
            streams = container.streams.audio
            if not streams:
                raise AudioDecodeError("The chunk contains no audio stream.")
            for frame in container.decode(streams[0]):
                for resampled in resampler.resample(frame):
                    blocks.append(resampled.to_ndarray().reshape(-1))
            # Flush whatever the resampler is still holding, or the tail of
            # every chunk is silently dropped.
            for resampled in resampler.resample(None):
                blocks.append(resampled.to_ndarray().reshape(-1))
    except AudioDecodeError:
        raise
    except Exception as exc:  # noqa: BLE001 — PyAV raises several unrelated types
        raise AudioDecodeError(f"Could not decode the audio chunk: {exc}") from exc

    if not blocks:
        return np.zeros(0, dtype=np.float32)

    pcm = np.concatenate(blocks).astype(np.float32) / 32768.0
    return pcm


async def transcribe_chunk(audio_bytes: bytes) -> TranscriptionResult:
    """Transcribe one audio chunk from the browser.

    Decoding and inference are both CPU-bound, so they run in a worker
    thread — the event loop must stay free for the safety gate's latency
    budget on concurrent ticks (Section 4).

    IMPORTANT: `audio_bytes` must never be written to disk here or by any
    caller. The only persisted artifact of this function is the returned
    `transcript` string.
    """
    if not audio_bytes:
        return TranscriptionResult(transcript="", duration_ms=0)

    try:
        samples = decode_to_pcm(audio_bytes)
    except AudioDecodeError as exc:
        # Reported, not swallowed: an undecodable chunk must not read as a
        # quiet patient.
        logger.error("Audio chunk did not decode: %s", exc)
        return TranscriptionResult(
            transcript="", duration_ms=0, decode_error=str(exc), decoded_samples=0
        )

    duration_ms = int(round(len(samples) / TARGET_SAMPLE_RATE * 1000))
    if len(samples) == 0:
        return TranscriptionResult(transcript="", duration_ms=0, decoded_samples=0)

    model = _get_model()

    def _run() -> str:
        # ANTI-HALLUCINATION. Real sessions produced output like
        #   "How are you? How are you?"
        #   "I'm not sure if you can see it. I'm not sure if you can see it."
        # That doubling is the decoder LOOPING, not mishearing. It matters
        # more here than in a captions app: this text is what Agent A
        # classifies, what the SAFETY GATE scans for crisis language, and a
        # permanent session_events row in a clinical record. Invented words
        # in that record are worse than missing ones.
        segments, _info = model.transcribe(
            samples,
            language=settings.WHISPER_LANGUAGE or None,
            beam_size=1,  # greedy: this is a latency-sensitive per-chunk path
            # The biggest fix. Each chunk is an independent 5-second window,
            # so conditioning on the previous text only feeds the loop.
            condition_on_previous_text=False,
            # The default temperature sweep escapes a bad decode by SAMPLING,
            # which makes unclear audio MORE inventive, not less. Pinned to
            # greedy so an unclear chunk comes back short rather than fluent
            # and wrong.
            temperature=0.0,
            no_speech_threshold=settings.WHISPER_NO_SPEECH_THRESHOLD,
            # A high gzip ratio is repetition — the signature of a loop.
            compression_ratio_threshold=settings.WHISPER_COMPRESSION_RATIO_THRESHOLD,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()

    loop = asyncio.get_running_loop()
    try:
        text = await loop.run_in_executor(None, _run)
    except Exception as exc:  # noqa: BLE001
        raise TranscriptionUnavailable(f"Transcription failed: {exc}") from exc

    return TranscriptionResult(
        transcript=text,
        duration_ms=duration_ms,
        decode_error=None,
        decoded_samples=len(samples),
    )
