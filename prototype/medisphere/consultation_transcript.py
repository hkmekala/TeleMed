"""Persist consultation speech segments and build transcripts / summaries."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from medisphere.consultation_summary import generate_summary
from medisphere.db import get_pool


async def append_segment(
    consultation_id: str,
    tenant_id: str,
    *,
    speaker: str,
    speaker_role: str,
    text: str,
    language: str = "en-US",
    source: str = "manual",
) -> dict[str, Any]:
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        INSERT INTO consultation_segments (
          id, consultation_id, tenant_id, speaker, speaker_role, text, language, source
        ) VALUES ($1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8)
        RETURNING id, created_at
        """,
        str(uuid4()),
        consultation_id,
        tenant_id,
        speaker,
        speaker_role,
        text,
        language,
        source,
    )
    return {
        "id": str(row["id"]),
        "timestamp": row["created_at"].isoformat(),
        "speaker": speaker,
        "speakerRole": speaker_role,
        "text": text,
        "language": language,
        "source": source,
    }


async def list_segments(consultation_id: str, tenant_id: str) -> list[dict[str, Any]]:
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT id, speaker, speaker_role, text, language, source, created_at
        FROM consultation_segments
        WHERE consultation_id = $1::uuid AND tenant_id = $2
        ORDER BY created_at ASC
        """,
        consultation_id,
        tenant_id,
    )
    return [
        {
            "id": str(r["id"]),
            "timestamp": r["created_at"].isoformat(),
            "speaker": r["speaker"],
            "speakerRole": r["speaker_role"],
            "text": r["text"],
            "language": r["language"],
            "source": r["source"],
        }
        for r in rows
    ]


def _format_transcript(segments: list[dict[str, Any]]) -> str:
    lines = []
    for s in segments:
        role = s.get("speakerRole")
        label = (
            "Doctor"
            if role == "doctor"
            else "Patient"
            if role == "patient"
            else s.get("speaker", "Speaker")
        )
        lines.append(f"[{s.get('timestamp', '')}] {label}: {s.get('text', '')}")
    return (
        "\n".join(lines)
        if lines
        else "(No speech was captured during this consultation.)"
    )


async def finalize_consultation_transcript(
    consultation_id: str,
    tenant_id: str,
    meta: dict[str, Any],
) -> dict[str, Any]:
    segments = await list_segments(consultation_id, tenant_id)
    transcript = _format_transcript(segments)
    finalized_at = datetime.now(timezone.utc).isoformat()
    meta = {**meta, "consultationId": consultation_id, "finalizedAt": finalized_at}
    summary = await generate_summary(transcript, meta)

    pool = await get_pool()
    overview = summary.get("overview") or ""
    notes_blob = overview
    if meta.get("manualNotes"):
        notes_blob = f"{overview}\n\nClinician notes:\n{meta['manualNotes']}"

    await pool.execute(
        """
        UPDATE consultations
        SET transcript_text = $2,
            transcript_summary = $3::jsonb,
            notes = COALESCE($4, notes)
        WHERE id = $1::uuid AND tenant_id = $5
        """,
        consultation_id,
        transcript,
        summary,
        notes_blob,
        tenant_id,
    )

    return {
        **meta,
        "summary": summary,
        "transcript": transcript,
        "segmentCount": len(segments),
        "hasTranscript": len(segments) > 0,
    }
