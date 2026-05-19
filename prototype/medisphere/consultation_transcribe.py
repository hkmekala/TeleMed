"""Speech-to-text for consultation audio chunks (faster-whisper + ffmpeg)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import tempfile
from typing import Any

_model = None
_model_name: str | None = None
_model_loading = False

HALLUCINATIONS = {
    "you",
    "thank you.",
    "thanks for watching.",
    "thanks for watching!",
    "subscribe",
    "bye",
    "the end",
}


def is_transcription_enabled() -> bool:
    return os.getenv("TRANSCRIPTION_ENABLED", "true").lower() in ("1", "true", "yes")


def is_model_loading() -> bool:
    return _model_loading


def _pick_model(language_code: str) -> str:
    if str(language_code or "").startswith("hi"):
        return os.getenv("WHISPER_MODEL_MULTILINGUAL", "small")
    return os.getenv("WHISPER_MODEL_ENGLISH", "base.en")


def _get_model(language_code: str):
    global _model, _model_name, _model_loading
    if not is_transcription_enabled():
        raise RuntimeError("Transcription is disabled (TRANSCRIPTION_ENABLED=false)")

    name = _pick_model(language_code)
    if _model is not None and _model_name == name:
        return _model

    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper is not installed. Rebuild API image or pip install faster-whisper."
        ) from exc

    _model_loading = True
    try:
        device = os.getenv("WHISPER_DEVICE", "cpu")
        compute = os.getenv("WHISPER_COMPUTE", "int8")
        _model = WhisperModel(name, device=device, compute_type=compute)
        _model_name = name
        print(f"Whisper model ready: {name} ({device})")
        return _model
    finally:
        _model_loading = False


def _decode_webm_to_wav(webm_bytes: bytes) -> str:
    """Write webm to temp file, convert to 16kHz mono wav via ffmpeg."""
    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as webm_f:
        webm_f.write(webm_bytes)
        webm_path = webm_f.name

    wav_path = webm_path.replace(".webm", ".wav")
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                webm_path,
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "wav",
                wav_path,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            tail = (proc.stderr or "")[-300:]
            raise RuntimeError(f"ffmpeg failed: {tail}")
        return wav_path
    finally:
        try:
            os.unlink(webm_path)
        except OSError:
            pass


def _transcribe_sync(webm_bytes: bytes, language_code: str) -> dict[str, Any]:
    if len(webm_bytes) < 500:
        return {"text": "", "debug": {"reason": "audio_too_short", "size": len(webm_bytes)}}

    wav_path = _decode_webm_to_wav(webm_bytes)
    try:
        model = _get_model(language_code)
        lang = "hi" if str(language_code).startswith("hi") else None
        segments, _info = model.transcribe(
            wav_path,
            language=lang,
            beam_size=1,
            vad_filter=True,
        )
        parts = []
        for seg in segments:
            t = (seg.text or "").strip()
            if t and t.lower() not in HALLUCINATIONS:
                parts.append(t)
        text = " ".join(parts).strip()
        return {"text": text, "debug": {"segmentCount": len(parts)}}
    finally:
        try:
            os.unlink(wav_path)
        except OSError:
            pass


async def transcribe_audio_buffer(webm_bytes: bytes, language_code: str) -> dict[str, Any]:
    if is_model_loading():
        return {"text": "", "loading": True}
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _transcribe_sync, webm_bytes, language_code)
