"""Generate consultation summary from transcript (Gemini optional, rule-based fallback)."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx


async def generate_summary(transcript: str, meta: dict[str, Any]) -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if api_key and len(transcript.strip()) > 20:
        try:
            return await _summarize_with_gemini(transcript, meta, api_key)
        except Exception as exc:
            print(f"Gemini summary failed, using fallback: {exc}")
    return _summarize_basic(transcript, meta)


def _summarize_basic(transcript: str, meta: dict[str, Any]) -> dict[str, Any]:
    lines = [ln.strip() for ln in transcript.split("\n") if ln.strip()]
    sentences = [
        s.strip()
        for s in transcript.replace("[", " ").split(".")
        if len(s.strip()) > 12
    ]
    key_points = [s[:120] + ("..." if len(s) > 120 else "") for s in sentences[:5]]
    if not key_points and lines:
        key_points = [ln[:120] for ln in lines[:3]]

    lang = meta.get("language") or "en-US"
    lang_label = (
        "Hindi"
        if str(lang).startswith("hi")
        else "Dhivehi"
        if str(lang).startswith("dv")
        else "English"
    )

    doctor = meta.get("doctorName") or "Doctor"
    patient = meta.get("patientName") or "Patient"

    return {
        "consultationId": meta.get("consultationId"),
        "generatedAt": meta.get("finalizedAt"),
        "language": lang,
        "overview": (
            f"Video consultation between {doctor} (doctor) and {patient} (patient). "
            f"Notes were captured in {lang_label} during the call ({len(lines)} recorded segments)."
        ),
        "keyPoints": key_points
        or [
            "Consultation notes were limited or unclear.",
            "Please follow up with your doctor if you have questions.",
        ],
        "recommendations": [
            "Follow your doctor's advice and prescribed treatment plan.",
            "Contact the clinic if symptoms worsen or new symptoms appear.",
            "Keep a record of any medicines and dosages discussed.",
        ],
        "disclaimer": (
            "This summary is auto-generated from speech notes for reference only. "
            "It is not a medical diagnosis. Always follow your doctor's direct instructions."
        ),
        "aiPowered": False,
    }


async def _summarize_with_gemini(
    transcript: str, meta: dict[str, Any], api_key: str
) -> dict[str, Any]:
    lang = meta.get("language") or "en-US"
    if str(lang).startswith("hi"):
        lang_hint = "The consultation may include Hindi."
    elif str(lang).startswith("dv"):
        lang_hint = "The consultation may include Dhivehi."
    else:
        lang_hint = "The consultation is primarily in English."

    prompt = f"""You are a medical consultation assistant for a telehealth app in the Maldives.
{lang_hint}

Analyze this consultation transcript and respond ONLY with valid JSON (no markdown):
{{
  "overview": "2-3 sentence summary for the patient",
  "keyPoints": ["bullet 1", "bullet 2", "up to 5 bullets"],
  "recommendations": ["action 1", "action 2", "up to 4 patient-friendly recommendations"]
}}

Doctor: {meta.get("doctorName", "Doctor")}
Patient: {meta.get("patientName", "Patient")}

Transcript:
{transcript[:12000]}"""

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.0-flash:generateContent?key={api_key}"
    )
    async with httpx.AsyncClient(timeout=60.0) as client:
        res = await client.post(
            url,
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.3, "maxOutputTokens": 1024},
            },
        )
        res.raise_for_status()
        data = res.json()

    text = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [{}])[0].get(
        "text", ""
    )
    text = (text or "").strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("Invalid Gemini response")
    parsed = json.loads(text[start : end + 1])

    return {
        "consultationId": meta.get("consultationId"),
        "generatedAt": meta.get("finalizedAt"),
        "language": lang,
        "overview": parsed.get("overview") or "",
        "keyPoints": parsed.get("keyPoints") if isinstance(parsed.get("keyPoints"), list) else [],
        "recommendations": parsed.get("recommendations")
        if isinstance(parsed.get("recommendations"), list)
        else [],
        "disclaimer": (
            "AI-generated summary for reference only. "
            "Not a substitute for professional medical advice."
        ),
        "aiPowered": True,
    }
