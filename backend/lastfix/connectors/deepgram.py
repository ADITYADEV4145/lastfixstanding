from __future__ import annotations

import io
import wave
from dataclasses import dataclass

from ..contracts.models import ConnectorEvidence
from ..security.redact import redact
from .gateway import ConnectorError, GatewayClient

MAX_CLIP_BYTES = 8_000_000
MAX_CLIP_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class Transcript:
    text: str
    confidence: float | None
    seconds: float
    evidence: ConnectorEvidence


def _wav_seconds(clip: bytes) -> float:
    """Only WAV is accepted, because its length can be checked before anything is billed."""
    try:
        with wave.open(io.BytesIO(clip)) as audio:
            frame = audio.getnchannels() * audio.getsampwidth()
            # The header's own count can be wrong, so the bytes that are there decide.
            frames = len(audio.readframes(audio.getnframes())) // frame
            return float(frames / audio.getframerate())
    except (wave.Error, EOFError, ZeroDivisionError) as exc:
        raise ConnectorError("audio_refused", "The clip has to be a PCM WAV file.", 422) from exc


class Transcriber:
    """Turns one short recording into text. The clip is not stored here."""

    def __init__(self, gateway: GatewayClient, *, model: str = "nova-3") -> None:
        self._gateway = gateway
        self._model = model

    async def transcribe(self, clip: bytes, *, language: str = "en") -> Transcript:
        if not clip or len(clip) > MAX_CLIP_BYTES:
            raise ConnectorError("too_large", "The clip is empty or larger than 8 MB.", 413)
        seconds = _wav_seconds(clip)
        if not 0 < seconds <= MAX_CLIP_SECONDS:
            raise ConnectorError("too_long", "The clip is empty or longer than a minute.", 422)
        answer = await self._gateway.request(
            "POST",
            "v1/listen",
            operation="transcribe clip",
            resource_id=self._model,
            params={"model": self._model, "language": language, "smart_format": "true"},
            headers={"Content-Type": "audio/wav"},
            content=clip,
        )
        found = answer.json_object()
        try:
            best = found["results"]["channels"][0]["alternatives"][0]
            text = best["transcript"]
            confidence = best.get("confidence")
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ConnectorError("unreadable_answer", "Deepgram returned no transcript.") from exc
        if not isinstance(text, str) or not text.strip():
            raise ConnectorError("no_speech", "Deepgram heard no words in the clip.", 422)
        return Transcript(
            text=redact(text, 200_000)[:4_000],
            confidence=float(confidence) if isinstance(confidence, int | float) else None,
            seconds=round(seconds, 2),
            evidence=answer.evidence,
        )
