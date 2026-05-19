from __future__ import annotations

from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from medisphere.app_factory import create_app
from medisphere.auth import require_auth, require_roles
from medisphere.consultation_transcribe import (
    is_model_loading,
    is_transcription_enabled,
    transcribe_audio_buffer,
)
from medisphere.consultation_transcript import (
    append_segment,
    finalize_consultation_transcript,
    list_segments,
)
from medisphere.db import close_pool, get_pool, run_migrations
from medisphere.livekit_video import (
    consultation_video_payload,
    is_livekit_enabled,
    livekit_public_url,
    mint_livekit_token,
    participant_display_name,
    participant_identity,
    room_name_for_appointment,
    video_config_payload,
)

MIGRATION = """
CREATE TABLE IF NOT EXISTS consultations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id TEXT NOT NULL,
  appointment_id UUID NOT NULL,
  patient_id UUID NOT NULL,
  status TEXT NOT NULL DEFAULT 'scheduled',
  room_id TEXT NOT NULL,
  join_token TEXT NOT NULL,
  notes TEXT,
  started_at TIMESTAMPTZ,
  completed_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE consultations ADD COLUMN IF NOT EXISTS transcript_text TEXT;
ALTER TABLE consultations ADD COLUMN IF NOT EXISTS transcript_summary JSONB;

CREATE TABLE IF NOT EXISTS consultation_segments (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  consultation_id UUID NOT NULL,
  tenant_id TEXT NOT NULL,
  speaker TEXT NOT NULL,
  speaker_role TEXT NOT NULL DEFAULT 'unknown',
  text TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT 'en-US',
  source TEXT NOT NULL DEFAULT 'manual',
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_consultation_segments_consultation
  ON consultation_segments (consultation_id, created_at);
"""


@asynccontextmanager
async def lifespan(_: FastAPI):
    await run_migrations("consultation-service", MIGRATION)
    yield
    await close_pool()


app = create_app(name="consultation-service", lifespan=lifespan)


class ConsultationCreate(BaseModel):
    appointmentId: str


class ConsultationComplete(BaseModel):
    notes: str | None = None


class TranscriptSegmentBody(BaseModel):
    speaker: str | None = None
    speakerRole: str | None = None
    text: str
    language: str | None = "en-US"
    source: str | None = "manual"


class FinalizeTranscriptBody(BaseModel):
    doctorName: str | None = None
    patientName: str | None = None
    language: str | None = "en-US"
    manualNotes: str | None = None


def _response(
    auth: dict,
    *,
    consultation_id: str,
    appointment_id: str,
    room_id: str,
    status: str,
    join_token_legacy: str,
) -> dict:
    return consultation_video_payload(
        auth=auth,
        consultation_id=consultation_id,
        appointment_id=appointment_id,
        room_id=room_id,
        status=status,
        join_token_legacy=join_token_legacy,
    )


@app.get("/api/v1/consultations/video-config")
async def get_video_config(_auth: dict = Depends(require_auth)):
    """Public video SDK configuration for clients (no secrets)."""
    return video_config_payload()


@app.post("/api/v1/consultations")
async def create_consultation(body: ConsultationCreate, auth: dict = Depends(require_auth)):
    patient_id = auth.get("patientId")
    if not patient_id:
        raise HTTPException(400, "Patient profile required")

    pool = await get_pool()
    existing = await pool.fetchrow(
        """
        SELECT id, room_id, join_token, status, appointment_id
        FROM consultations
        WHERE appointment_id = $1::uuid AND tenant_id = $2
        ORDER BY created_at DESC
        LIMIT 1
        """,
        body.appointmentId,
        auth["tenantId"],
    )
    if existing:
        return _response(
            auth,
            consultation_id=str(existing["id"]),
            appointment_id=str(existing["appointment_id"]),
            room_id=existing["room_id"],
            status=existing["status"],
            join_token_legacy=existing["join_token"],
        )

    room_id = room_name_for_appointment(body.appointmentId)
    join_token = str(uuid4())
    row = await pool.fetchrow(
        """
        INSERT INTO consultations (
          tenant_id, appointment_id, patient_id, status, room_id, join_token
        ) VALUES ($1, $2::uuid, $3::uuid, 'waiting', $4, $5) RETURNING id
        """,
        auth["tenantId"],
        body.appointmentId,
        patient_id,
        room_id,
        join_token,
    )
    return _response(
        auth,
        consultation_id=str(row["id"]),
        appointment_id=body.appointmentId,
        room_id=room_id,
        status="waiting",
        join_token_legacy=join_token,
    )


@app.post("/api/v1/consultations/{consultation_id}/join")
async def join_consultation(
    consultation_id: str, auth: dict = Depends(require_auth)
):
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        SELECT id, appointment_id, room_id, join_token, status
        FROM consultations WHERE id = $1::uuid AND tenant_id = $2
        """,
        consultation_id,
        auth["tenantId"],
    )
    if not row:
        raise HTTPException(404, "Not found")

    await pool.execute(
        """
        UPDATE consultations SET status = 'in_progress', started_at = COALESCE(started_at, NOW())
        WHERE id = $1::uuid
        """,
        consultation_id,
    )

    return _response(
        auth,
        consultation_id=str(row["id"]),
        appointment_id=str(row["appointment_id"]),
        room_id=row["room_id"],
        status="in_progress",
        join_token_legacy=row["join_token"],
    )


@app.post("/api/v1/consultations/{consultation_id}/livekit-token")
async def refresh_livekit_token(
    consultation_id: str, auth: dict = Depends(require_auth)
):
    """Issue a fresh LiveKit JWT for an in-progress consultation (short-lived reconnect)."""
    if not is_livekit_enabled():
        raise HTTPException(
            503,
            detail="LiveKit video is not configured. Set LIVEKIT_API_KEY and LIVEKIT_API_SECRET.",
        )

    pool = await get_pool()
    row = await pool.fetchrow(
        """
        SELECT appointment_id, status FROM consultations
        WHERE id = $1::uuid AND tenant_id = $2
        """,
        consultation_id,
        auth["tenantId"],
    )
    if not row:
        raise HTTPException(404, "Not found")
    if row["status"] not in ("waiting", "in_progress"):
        raise HTTPException(400, "Consultation is not active")

    room = room_name_for_appointment(str(row["appointment_id"]))
    identity = participant_identity(auth)
    display = participant_display_name(auth)
    jwt = mint_livekit_token(room_name=room, identity=identity, name=display)

    return {
        "consultationId": consultation_id,
        "livekitToken": jwt,
        "livekitUrl": livekit_public_url(),
        "livekitRoom": room,
        "participantIdentity": identity,
        "participantName": display,
    }


async def _require_consultation(consultation_id: str, tenant_id: str) -> dict:
    pool = await get_pool()
    row = await pool.fetchrow(
        "SELECT * FROM consultations WHERE id = $1::uuid AND tenant_id = $2",
        consultation_id,
        tenant_id,
    )
    if not row:
        raise HTTPException(404, "Not found")
    return dict(row)


@app.post("/api/v1/consultations/{consultation_id}/segments")
async def add_transcript_segment(
    consultation_id: str,
    body: TranscriptSegmentBody,
    auth: dict = Depends(require_auth),
):
    if not body.text.strip():
        raise HTTPException(400, "text is required")
    await _require_consultation(consultation_id, auth["tenantId"])
    segment = await append_segment(
        consultation_id,
        auth["tenantId"],
        speaker=body.speaker or "Unknown",
        speaker_role=body.speakerRole or "unknown",
        text=body.text.strip(),
        language=body.language or "en-US",
        source=body.source or "manual",
    )
    return {"ok": True, "segmentId": segment["id"]}


@app.post("/api/v1/consultations/{consultation_id}/transcribe-audio")
async def transcribe_consultation_audio(
    consultation_id: str,
    auth: dict = Depends(require_auth),
    audio: UploadFile = File(...),
    speaker: str = Form("Unknown"),
    speakerRole: str = Form("unknown"),
    language: str = Form("en-US"),
):
    await _require_consultation(consultation_id, auth["tenantId"])

    if not is_transcription_enabled():
        raise HTTPException(503, "Transcription is disabled on this server.")

    if is_model_loading():
        raise HTTPException(
            503,
            detail="Speech model is loading. Retry in a few seconds.",
            headers={"Retry-After": "10"},
        )

    data = await audio.read()
    if not data:
        raise HTTPException(400, "audio file is required")

    try:
        result = await transcribe_audio_buffer(data, language)
    except Exception as exc:
        raise HTTPException(500, f"Failed to transcribe audio: {exc}") from exc

    if result.get("loading"):
        raise HTTPException(
            503,
            detail="Speech model is loading. Retry in a few seconds.",
            headers={"Retry-After": "10"},
        )

    text = (result.get("text") or "").strip()
    if not text:
        return {
            "ok": True,
            "text": "",
            "saved": False,
            "debug": result.get("debug"),
        }

    role = speakerRole if speakerRole in ("doctor", "patient") else (
        "patient" if auth.get("patientId") else "doctor" if auth.get("practitionerId") else "unknown"
    )
    segment = await append_segment(
        consultation_id,
        auth["tenantId"],
        speaker=speaker,
        speaker_role=role,
        text=text,
        language=language,
        source="call-audio",
    )
    return {"ok": True, "text": text, "saved": True, "segmentId": segment["id"]}


@app.post("/api/v1/consultations/{consultation_id}/finalize-transcript")
async def finalize_transcript(
    consultation_id: str,
    body: FinalizeTranscriptBody | None = None,
    auth: dict = Depends(require_auth),
):
    row = await _require_consultation(consultation_id, auth["tenantId"])
    meta = {
        "doctorName": (body.doctorName if body else None) or "Doctor",
        "patientName": (body.patientName if body else None) or "Patient",
        "language": (body.language if body else None) or "en-US",
        "manualNotes": body.manualNotes if body else None,
        "appointmentId": str(row["appointment_id"]),
    }
    return await finalize_consultation_transcript(
        consultation_id, auth["tenantId"], meta
    )


@app.get("/api/v1/consultations/{consultation_id}/transcript")
async def get_transcript(consultation_id: str, auth: dict = Depends(require_auth)):
    row = await _require_consultation(consultation_id, auth["tenantId"])
    segments = await list_segments(consultation_id, auth["tenantId"])
    return {
        "consultationId": consultation_id,
        "appointmentId": str(row["appointment_id"]),
        "transcript": row.get("transcript_text") or "",
        "summary": row.get("transcript_summary"),
        "segments": segments,
        "segmentCount": len(segments),
    }


@app.post("/api/v1/consultations/{consultation_id}/complete")
async def complete_consultation(
    consultation_id: str,
    body: ConsultationComplete | None = None,
    _auth: dict = Depends(require_auth),
):
    pool = await get_pool()
    notes = body.notes if body else None
    await pool.execute(
        """
        UPDATE consultations SET status = 'completed', completed_at = NOW(),
        notes = COALESCE($2, notes) WHERE id = $1::uuid
        """,
        consultation_id,
        notes,
    )
    return {"status": "completed"}


@app.get("/api/v1/consultations/patient/me")
async def list_patient_consultations(auth: dict = Depends(require_auth)):
    patient_id = auth.get("patientId")
    if not patient_id:
        raise HTTPException(400, "Patient profile required")
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT id, appointment_id, patient_id, status, room_id, notes,
               started_at, completed_at, created_at
        FROM consultations
        WHERE tenant_id = $1 AND patient_id = $2::uuid
        ORDER BY created_at DESC
        """,
        auth["tenantId"],
        patient_id,
    )
    return {
        "consultations": [
            {
                "id": str(r["id"]),
                "appointmentId": str(r["appointment_id"]),
                "status": r["status"],
                "notes": r["notes"],
                "startedAt": r["started_at"].isoformat() if r["started_at"] else None,
                "completedAt": r["completed_at"].isoformat() if r["completed_at"] else None,
                "createdAt": r["created_at"].isoformat(),
            }
            for r in rows
        ]
    }


@app.get("/api/v1/consultations/by-appointment/{appointment_id}")
async def get_by_appointment(appointment_id: str, auth: dict = Depends(require_auth)):
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        SELECT * FROM consultations
        WHERE appointment_id = $1::uuid AND tenant_id = $2
        ORDER BY created_at DESC
        LIMIT 1
        """,
        appointment_id,
        auth["tenantId"],
    )
    if not row:
        return {"consultation": None}
    return {
        "consultation": {
            "id": str(row["id"]),
            "appointmentId": str(row["appointment_id"]),
            "patientId": str(row["patient_id"]),
            "status": row["status"],
            "roomId": row["room_id"],
            "notes": row["notes"],
            "completedAt": row["completed_at"].isoformat() if row["completed_at"] else None,
        }
    }


@app.post("/api/v1/consultations/doctor")
async def doctor_create_consultation(
    body: ConsultationCreate, auth: dict = Depends(require_roles("doctor"))
):
    practitioner_id = auth.get("practitionerId")
    if not practitioner_id:
        raise HTTPException(400, "Practitioner required")
    pool = await get_pool()
    appt = await pool.fetchrow(
        """
        SELECT id, patient_id, practitioner_id
        FROM appointments
        WHERE id = $1::uuid AND tenant_id = $2
        """,
        body.appointmentId,
        auth["tenantId"],
    )
    if not appt:
        raise HTTPException(404, "Appointment not found")
    if appt["practitioner_id"] != practitioner_id:
        raise HTTPException(403, "Not assigned to this appointment")

    existing = await pool.fetchrow(
        """
        SELECT id, room_id, join_token, status, appointment_id
        FROM consultations
        WHERE appointment_id = $1::uuid AND tenant_id = $2
        ORDER BY created_at DESC
        LIMIT 1
        """,
        body.appointmentId,
        auth["tenantId"],
    )
    if existing:
        return _response(
            auth,
            consultation_id=str(existing["id"]),
            appointment_id=str(existing["appointment_id"]),
            room_id=existing["room_id"],
            status=existing["status"],
            join_token_legacy=existing["join_token"],
        )

    room_id = room_name_for_appointment(body.appointmentId)
    join_token = str(uuid4())
    row = await pool.fetchrow(
        """
        INSERT INTO consultations (
          tenant_id, appointment_id, patient_id, status, room_id, join_token
        ) VALUES ($1, $2::uuid, $3::uuid, 'waiting', $4, $5) RETURNING id
        """,
        auth["tenantId"],
        body.appointmentId,
        appt["patient_id"],
        room_id,
        join_token,
    )
    return _response(
        auth,
        consultation_id=str(row["id"]),
        appointment_id=body.appointmentId,
        room_id=room_id,
        status="waiting",
        join_token_legacy=join_token,
    )


@app.get("/api/v1/consultations/{consultation_id}")
async def get_consultation(consultation_id: str, auth: dict = Depends(require_auth)):
    pool = await get_pool()
    row = await pool.fetchrow(
        "SELECT * FROM consultations WHERE id = $1::uuid AND tenant_id = $2",
        consultation_id,
        auth["tenantId"],
    )
    if not row:
        raise HTTPException(404, "Not found")
    return {
        "id": str(row["id"]),
        "appointmentId": str(row["appointment_id"]),
        "status": row["status"],
        "roomId": row["room_id"],
        "notes": row["notes"],
        "transcript": row.get("transcript_text"),
        "summary": row.get("transcript_summary"),
    }
