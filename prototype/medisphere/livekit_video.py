"""LiveKit video consultation tokens and configuration (server-side only)."""

from __future__ import annotations

import os
from typing import Any

from livekit.api import AccessToken, VideoGrants

DEFAULT_PUBLIC_URL = "ws://localhost:7880"


def is_livekit_enabled() -> bool:
    provider = os.getenv("VIDEO_PROVIDER", "livekit").strip().lower()
    if provider in ("mock", "disabled", "off", "none"):
        return False
    api_key = os.getenv("LIVEKIT_API_KEY", "").strip()
    api_secret = os.getenv("LIVEKIT_API_SECRET", "").strip()
    return bool(api_key and api_secret)


def livekit_public_url() -> str:
    return (
        os.getenv("LIVEKIT_PUBLIC_URL", "").strip()
        or os.getenv("LIVEKIT_URL", "").strip()
        or os.getenv("SIGNALING_URL", "").strip()
        or DEFAULT_PUBLIC_URL
    )


def room_name_for_appointment(appointment_id: str) -> str:
    """Stable LiveKit room per appointment (doctor + patient join the same room)."""
    return f"consult-{appointment_id}"


def participant_identity(auth: dict[str, Any]) -> str:
    if auth.get("patientId"):
        return f"patient-{auth['patientId']}"
    if auth.get("practitionerId"):
        return f"doctor-{auth['practitionerId']}"
    sub = auth.get("sub") or "user"
    roles = auth.get("roles") or []
    role = roles[0] if roles else "user"
    return f"{role}-{sub}"


def participant_display_name(auth: dict[str, Any]) -> str:
    return str(auth.get("displayName") or participant_identity(auth))


def mint_livekit_token(
    *,
    room_name: str,
    identity: str,
    name: str,
    ttl_seconds: int | None = None,
) -> str:
    api_key = os.getenv("LIVEKIT_API_KEY", "devkey")
    api_secret = os.getenv("LIVEKIT_API_SECRET", "secret")

    token = AccessToken(api_key, api_secret)
    token.with_identity(identity).with_name(name)
    if ttl_seconds:
        token.with_ttl(ttl_seconds)

    token.with_grants(
        VideoGrants(
            room_join=True,
            room=room_name,
            can_publish=True,
            can_subscribe=True,
            can_publish_data=True,
        )
    )
    return token.to_jwt()


def video_config_payload() -> dict[str, Any]:
    enabled = is_livekit_enabled()
    url = livekit_public_url()
    return {
        "videoProvider": "livekit" if enabled else "mock",
        "livekitEnabled": enabled,
        "livekitUrl": url if enabled else None,
        "signalingUrl": url,
        "turnConfigured": os.getenv("LIVEKIT_TURN_CONFIGURED", "true").lower()
        in ("1", "true", "yes"),
        "mediaMode": "video",
        "audioOnlyFallback": True,
    }


def consultation_video_payload(
    *,
    auth: dict[str, Any],
    consultation_id: str,
    appointment_id: str,
    room_id: str,
    status: str,
    join_token_legacy: str,
) -> dict[str, Any]:
    """
    Build API response for create/join/get consultation.
    Preserves legacy fields; adds LiveKit JWT when configured.
    """
    base = video_config_payload()
    payload: dict[str, Any] = {
        "consultationId": consultation_id,
        "roomId": room_id,
        "joinToken": join_token_legacy,
        "status": status,
        **base,
    }

    if not base["livekitEnabled"]:
        return payload

    room = room_name_for_appointment(appointment_id)
    identity = participant_identity(auth)
    display = participant_display_name(auth)

    try:
        livekit_jwt = mint_livekit_token(
            room_name=room,
            identity=identity,
            name=display,
        )
    except Exception as exc:  # pragma: no cover - defensive
        payload["livekitEnabled"] = False
        payload["videoProvider"] = "mock"
        payload["livekitError"] = str(exc)
        return payload

    payload["livekitToken"] = livekit_jwt
    payload["livekitRoom"] = room
    payload["participantIdentity"] = identity
    payload["participantName"] = display
    return payload
