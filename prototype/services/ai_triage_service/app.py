from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from anthropic import AsyncAnthropic
from anthropic._exceptions import APIError, AuthenticationError
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from medisphere.app_factory import create_app
from medisphere.auth import require_auth, require_roles
from medisphere.db import close_pool, get_pool, run_migrations
from medisphere.triage_engine import (
    TRIAGE_SYSTEM_PROMPT,
    TRIAGE_SUMMARY_PROMPT,
    assess_symptoms,
    greeting_message,
)

# ---------------------------------------------------------------------------
# DB migrations
# ---------------------------------------------------------------------------

MIGRATION_V1 = """
CREATE TABLE IF NOT EXISTS triage_assessments (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id TEXT NOT NULL,
  patient_id UUID NOT NULL,
  symptoms JSONB NOT NULL,
  result JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

MIGRATION_V2 = """
ALTER TABLE triage_assessments ADD COLUMN IF NOT EXISTS chat_transcript JSONB;
ALTER TABLE triage_assessments ADD COLUMN IF NOT EXISTS intake_data JSONB;

CREATE TABLE IF NOT EXISTS triage_chat_sessions (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id TEXT NOT NULL,
  patient_id UUID NOT NULL,
  messages JSONB NOT NULL DEFAULT '[]',
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE(tenant_id, patient_id)
);
"""

# ---------------------------------------------------------------------------
# Anthropic client
# ---------------------------------------------------------------------------

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5").strip()

_client: AsyncAnthropic | None = (
    AsyncAnthropic(api_key=ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else None
)

# ---------------------------------------------------------------------------
# Prompts (intake extraction — shared system prompt lives in triage_engine)
# ---------------------------------------------------------------------------

INTAKE_EXTRACTION_PROMPT = """You are a clinical documentation assistant. Extract structured intake data from the patient conversation below and return ONLY valid JSON in this exact format:

{
  "chiefComplaint": "string",
  "duration": "string",
  "severity": "string",
  "character": "string",
  "associatedSymptoms": ["string"],
  "currentMedications": ["string"],
  "allergies": ["string"],
  "medicalHistory": ["string"],
  "familyHistory": ["string"],
  "aggravatingFactors": "string",
  "relievingFactors": "string",
  "symptoms": ["list of distinct symptoms mentioned"],
  "suggestedSpecialty": "one of: General Practice | Cardiology | ENT | Gastroenterology | Neurology | Orthopedics | Dermatology | Psychiatry",
  "riskLevel": "one of: low | medium | high",
  "riskScore": 0,
  "clinicalSummary": "2-3 sentence clinical summary for the doctor including chief complaint, key findings, and recommended next steps"
}

Return only the JSON object. No explanation, no markdown fences."""


# ---------------------------------------------------------------------------
# App lifecycle
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(_: FastAPI):
    await run_migrations("ai-triage-service", MIGRATION_V1)
    await run_migrations("ai-triage-service-v2", MIGRATION_V2)
    yield
    await close_pool()


app = create_app(name="ai-triage-service", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class TriageRequest(BaseModel):
    symptoms: list[str] = []


class TriageChatRequest(BaseModel):
    symptoms: list[str] = []
    message: str | None = None
    history: list[dict[str, Any]] = []


# ---------------------------------------------------------------------------
# Session helpers
# ---------------------------------------------------------------------------


def _sse(payload: dict) -> bytes:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


async def _upsert_session(pool, tenant_id: str, patient_id: str, messages: list) -> None:
    await pool.execute(
        """
        INSERT INTO triage_chat_sessions (tenant_id, patient_id, messages)
        VALUES ($1, $2::uuid, $3::jsonb)
        ON CONFLICT (tenant_id, patient_id)
        DO UPDATE SET messages = EXCLUDED.messages, updated_at = NOW()
        """,
        tenant_id,
        patient_id,
        json.dumps(messages),
    )


async def _get_session_messages(pool, tenant_id: str, patient_id: str) -> list:
    row = await pool.fetchrow(
        "SELECT messages FROM triage_chat_sessions WHERE tenant_id = $1 AND patient_id = $2::uuid",
        tenant_id,
        patient_id,
    )
    if not row:
        return []
    msgs = row["messages"]
    if isinstance(msgs, str):
        msgs = json.loads(msgs)
    return msgs or []


# ---------------------------------------------------------------------------
# AI streaming generator
# ---------------------------------------------------------------------------


async def _stream_ai_chat(
    messages: list[dict],
    tenant_id: str,
    patient_id: str,
) -> AsyncIterator[bytes]:
    assert _client is not None
    accumulated = ""

    try:
        async with _client.messages.stream(
            model=ANTHROPIC_MODEL,
            max_tokens=512,
            system=TRIAGE_SYSTEM_PROMPT,
            messages=messages,
        ) as stream:
            async for text in stream.text_stream:
                if text:
                    accumulated += text
                    yield _sse({"type": "delta", "text": text})
        yield _sse({"type": "done"})
    except AuthenticationError as exc:
        yield _sse({"type": "error", "message": f"Auth: {exc.message}"})
        return
    except APIError as exc:
        yield _sse({"type": "error", "message": f"Upstream: {exc.message}"})
        return
    except Exception as exc:
        yield _sse({"type": "error", "message": f"Unexpected: {exc}"})
        return

    # Signal ready-to-assess if the model appended the token
    if "[READY_TO_ASSESS]" in accumulated:
        yield _sse({"type": "ready_to_assess"})

    # Persist full updated conversation (user turn already saved; append assistant reply)
    clean_reply = accumulated.replace("[READY_TO_ASSESS]", "").strip()
    full_messages = messages + [{"role": "assistant", "content": clean_reply}]
    try:
        pool = await get_pool()
        await _upsert_session(pool, tenant_id, patient_id, full_messages)
    except Exception:
        pass  # non-fatal for prototype


async def _fallback_stream(reply: str) -> AsyncIterator[bytes]:
    yield _sse({"type": "delta", "text": reply})
    yield _sse({"type": "done"})


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/api/v1/triage/greeting")
async def triage_greeting():
    return {"message": greeting_message()}


@app.get("/api/v1/triage/info")
async def triage_info():
    return {
        "configured": _client is not None,
        "model": ANTHROPIC_MODEL,
        "mode": "ai" if _client is not None else "rules_fallback",
    }


@app.post("/api/v1/triage/chat")
async def triage_chat(body: TriageChatRequest, auth: dict = Depends(require_auth)):
    patient_id = auth.get("patientId")
    if not patient_id:
        raise HTTPException(400, "Patient profile required")
    if not body.message:
        raise HTTPException(400, "message required")

    tenant_id = auth.get("tenantId", "")

    # Client sends its full in-memory history so server stays in sync with UI state.
    # Append the new user turn; the assistant reply is appended after streaming.
    messages = body.history + [{"role": "user", "content": body.message}]

    # Persist user turn immediately (assistant turn persisted after stream)
    pool = await get_pool()
    await _upsert_session(pool, tenant_id, patient_id, messages)

    if _client is None:
        # Graceful fallback to rules-based when no API key configured
        from medisphere.triage_engine import chat_reply

        reply = chat_reply(body.symptoms, body.message)
        full_messages = messages + [{"role": "assistant", "content": reply}]
        await _upsert_session(pool, tenant_id, patient_id, full_messages)
        return StreamingResponse(
            _fallback_stream(reply),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return StreamingResponse(
        _stream_ai_chat(messages, tenant_id, patient_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/v1/triage/patient/{patient_id}/latest")
async def latest_for_patient(patient_id: str, auth: dict = Depends(require_roles("doctor"))):
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        SELECT id, symptoms, result, chat_transcript, intake_data, created_at
        FROM triage_assessments
        WHERE tenant_id = $1 AND patient_id = $2::uuid
        ORDER BY created_at DESC
        LIMIT 1
        """,
        auth["tenantId"],
        patient_id,
    )
    if not row:
        return {"assessment": None}

    def _parse(v: Any) -> Any:
        if isinstance(v, str):
            return json.loads(v)
        return v

    return {
        "assessment": {
            "id": str(row["id"]),
            "symptoms": _parse(row["symptoms"]),
            "result": _parse(row["result"]),
            "chatTranscript": _parse(row["chat_transcript"]) if row["chat_transcript"] else None,
            "intakeData": _parse(row["intake_data"]) if row["intake_data"] else None,
            "createdAt": row["created_at"].isoformat(),
        }
    }


@app.post("/api/v1/triage/assess")
async def assess(body: TriageRequest, auth: dict = Depends(require_auth)):
    patient_id = auth.get("patientId")
    if not patient_id:
        raise HTTPException(400, "Patient profile required")

    tenant_id = auth.get("tenantId", "")
    pool = await get_pool()

    # Read the stored chat session for this patient
    chat_transcript = await _get_session_messages(pool, tenant_id, patient_id)

    if _client and chat_transcript:
        intake_data = await _extract_intake(chat_transcript)
        clinical_report = await _generate_clinical_report(chat_transcript, intake_data)
        symptoms = intake_data.get("symptoms") or body.symptoms or []
        result = {
            "riskScore": intake_data.get("riskScore", 0),
            "riskLevel": intake_data.get("riskLevel", "low"),
            "recommendedSpecialty": intake_data.get("suggestedSpecialty", "General Practice"),
            "recommendedAction": _action_from_risk(intake_data.get("riskLevel", "low")),
            "explanation": intake_data.get("clinicalSummary") or clinical_report[:280],
            "clinicalReport": clinical_report,
        }
    else:
        # Fallback: rules-based using symptom list
        symptoms = body.symptoms or []
        if not symptoms:
            raise HTTPException(400, "At least one symptom required")
        result = assess_symptoms(symptoms)
        result["clinicalReport"] = _format_report_from_symptoms(symptoms, result)
        intake_data: dict = {}

    row = await pool.fetchrow(
        """
        INSERT INTO triage_assessments (tenant_id, patient_id, symptoms, result, chat_transcript, intake_data)
        VALUES ($1, $2::uuid, $3::jsonb, $4::jsonb, $5::jsonb, $6::jsonb)
        RETURNING id
        """,
        tenant_id,
        patient_id,
        json.dumps(symptoms),
        json.dumps(result),
        json.dumps(chat_transcript) if chat_transcript else None,
        json.dumps(intake_data) if intake_data else None,
    )
    return {"assessmentId": str(row["id"]), **result, "intakeData": intake_data, "clinicalReport": result.get("clinicalReport")}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _action_from_risk(risk_level: str) -> str:
    if risk_level == "high":
        return "Book urgent teleconsultation within 24 hours"
    if risk_level == "medium":
        return "Book specialist consultation this week"
    return "Self-care guidance; book GP if symptoms persist"


async def _extract_intake(chat_transcript: list[dict]) -> dict:
    """LLM call to extract structured intake from the full conversation."""
    assert _client is not None
    conversation_text = "\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in chat_transcript
    )
    try:
        response = await _client.messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=1024,
            system=INTAKE_EXTRACTION_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": f"Patient intake conversation:\n\n{conversation_text}",
                }
            ],
        )
        raw = response.content[0].text.strip()
        if raw.startswith("```"):
            parts = raw.split("```")
            raw = parts[1].lstrip("json").strip() if len(parts) > 1 else raw
        return json.loads(raw)
    except Exception:
        return {}


def _conversation_text(chat_transcript: list[dict]) -> str:
    return "\n".join(
        f"{'Patient' if m.get('role') == 'user' else 'Triage nurse'}: {m.get('content', '')}"
        for m in chat_transcript
        if str(m.get("content", "")).strip()
    )


async def _generate_clinical_report(chat_transcript: list[dict], intake_data: dict) -> str:
    """Physician handover note from the full intake conversation."""
    conversation_text = _conversation_text(chat_transcript)
    if _client and conversation_text:
        try:
            response = await _client.messages.create(
                model=ANTHROPIC_MODEL,
                max_tokens=1536,
                system=TRIAGE_SUMMARY_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": f"Patient intake conversation:\n\n{conversation_text}",
                    }
                ],
            )
            report = response.content[0].text.strip()
            if report:
                return report
        except Exception:
            pass
    return _format_report_from_intake(intake_data, chat_transcript)


def _format_report_from_intake(intake_data: dict, chat_transcript: list[dict]) -> str:
    lines = ["# Patient intake report", ""]
    if intake_data.get("chiefComplaint"):
        lines.append(f"**Chief Complaint:** {intake_data['chiefComplaint']}")
    hpi_parts = [
        intake_data.get("duration"),
        intake_data.get("severity") and f"Severity: {intake_data['severity']}",
        intake_data.get("character") and f"Character: {intake_data['character']}",
    ]
    assoc = intake_data.get("associatedSymptoms") or []
    if assoc:
        hpi_parts.append(f"Associated: {', '.join(assoc)}")
    if intake_data.get("aggravatingFactors"):
        hpi_parts.append(f"Worse with: {intake_data['aggravatingFactors']}")
    if intake_data.get("relievingFactors"):
        hpi_parts.append(f"Better with: {intake_data['relievingFactors']}")
    hpi = ". ".join(p for p in hpi_parts if p)
    lines.append(f"**History of Presenting Illness:** {hpi or 'See conversation transcript below.'}")

    meds = intake_data.get("currentMedications") or []
    lines.append(f"**Current Medications:** {', '.join(meds) if meds else 'None reported'}")
    allergies = intake_data.get("allergies") or []
    lines.append(f"**Allergies:** {', '.join(allergies) if allergies else 'None reported'}")
    hx = intake_data.get("medicalHistory") or []
    lines.append(f"**Past Medical History:** {', '.join(hx) if hx else 'None reported'}")
    fhx = intake_data.get("familyHistory") or []
    lines.append(f"**Family History:** {', '.join(fhx) if fhx else 'Not elicited'}")
    lines.append(
        f"**Recommended Specialty:** {intake_data.get('suggestedSpecialty', 'General Practice')}"
    )
    lines.append(f"**Triage Priority:** {_priority_label(intake_data.get('riskLevel', 'low'))}")

    if chat_transcript:
        lines.extend(["", "**Intake conversation transcript:**", ""])
        for turn in chat_transcript:
            role = "Patient" if turn.get("role") == "user" else "Triage nurse"
            content = str(turn.get("content", "")).strip()
            if content:
                lines.append(f"- **{role}:** {content}")
    return "\n".join(lines)


def _format_report_from_symptoms(symptoms: list[str], result: dict) -> str:
    return "\n".join(
        [
            "# Patient intake report",
            "",
            f"**Chief Complaint:** {', '.join(symptoms)}",
            f"**History of Presenting Illness:** Patient reported {', '.join(symptoms)} via symptom checklist (limited intake).",
            "**Current Medications:** Not elicited",
            "**Allergies:** Not elicited",
            "**Past Medical History:** Not elicited",
            "**Family History:** Not elicited",
            f"**Recommended Specialty:** {result.get('recommendedSpecialty', 'General Practice')}",
            f"**Triage Priority:** {_priority_label(str(result.get('riskLevel', 'low')))}",
            "",
            f"**Risk score:** {result.get('riskScore', '—')}/100",
        ]
    )


def _priority_label(risk_level: str) -> str:
    if risk_level == "high":
        return "Urgent (within 24 h)"
    if risk_level == "medium":
        return "Soon (within 1 week)"
    return "Routine"
