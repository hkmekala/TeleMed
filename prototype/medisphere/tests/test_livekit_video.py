"""Tests for LiveKit video helpers."""

import os

import pytest

from medisphere.livekit_video import (
    is_livekit_enabled,
    mint_livekit_token,
    participant_identity,
    room_name_for_appointment,
    video_config_payload,
)


def test_room_name_stable_per_appointment():
    assert room_name_for_appointment("abc-123") == "consult-abc-123"


def test_participant_identity_patient():
    auth = {"patientId": "p1", "sub": "u1", "roles": ["patient"]}
    assert participant_identity(auth) == "patient-p1"


def test_participant_identity_doctor():
    auth = {"practitionerId": "d1", "sub": "u2", "roles": ["doctor"]}
    assert participant_identity(auth) == "doctor-d1"


def test_mint_token_returns_jwt():
    os.environ["LIVEKIT_API_KEY"] = "devkey"
    os.environ["LIVEKIT_API_SECRET"] = "secret"
    os.environ["VIDEO_PROVIDER"] = "livekit"
    jwt = mint_livekit_token(
        room_name="consult-x",
        identity="patient-p1",
        name="Ahmed",
    )
    assert jwt.count(".") == 2


def test_disabled_when_mock_provider(monkeypatch):
    monkeypatch.setenv("VIDEO_PROVIDER", "mock")
    assert is_livekit_enabled() is False
    cfg = video_config_payload()
    assert cfg["videoProvider"] == "mock"
    assert cfg["livekitEnabled"] is False
