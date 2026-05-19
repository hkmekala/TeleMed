# LiveKit video consultation

Real-time video (LiveKit) and speech notes (Whisper) are integrated in patient and doctor consult steps.

## Components

| Piece | Location |
|-------|----------|
| Token + config | `medisphere/livekit_video.py` |
| Transcript + Whisper | `medisphere/consultation_transcript.py`, `consultation_transcribe.py`, `consultation_summary.py` |
| Consultation API | `services/consultation_service/app.py` |
| BFF proxies | `bff/patient_bff`, `bff/doctor_bff` |
| Patient UI | `apps/patient-web/src/components/video/`, `steps/StepConsult.tsx` |
| Doctor UI | `apps/doctor-web/src/components/video/`, `steps/StepConsult.tsx` |
| LiveKit server | `deploy/docker-compose.yml` service `livekit` |
| Dev keys | `deploy/livekit.yaml` (`devkey` / `secret`) |

## API

### Video (start / join responses)

When `VIDEO_PROVIDER=livekit` and keys are set:

| Field | Description |
|-------|-------------|
| `livekitEnabled` | `true` when configured |
| `livekitUrl` | WebSocket URL (e.g. `ws://localhost:7880`) |
| `livekitToken` | JWT for `@livekit/components-react` |
| `livekitRoom` | `consult-{appointmentId}` |
| `participantIdentity` | From JWT (`patient-…` / `doctor-…`) |
| `participantName` | Display name |

### Speech notes

| Method | Path | Purpose |
|--------|------|---------|
| POST | `.../segments` | Manual note line |
| POST | `.../transcribe-audio` | WebM chunk → Whisper |
| POST | `.../finalize-transcript` | Merge segments + AI/rule summary |
| GET | `.../transcript` | Transcript + summary |

Proxied on patient BFF (`:4100`) and doctor BFF (`:4101`).

## Run locally

```powershell
# From prototype/
docker compose -f deploy/docker-compose.yml up livekit -d
copy deploy\.env.example deploy\.env

# Install portal deps (once per app)
cd apps\patient-web; npm install
cd ..\doctor-web; npm install

# Backends + LiveKit
python scripts/run_all.py

# Terminals: patient :5173, doctor :5174
.\scripts\dev_web.ps1
.\scripts\dev_doctor_web.ps1
```

First transcription request downloads the Whisper model (~150MB) inside the consultation-service container.

## Environment

| Variable | Default | Purpose |
|----------|---------|---------|
| `VIDEO_PROVIDER` | `livekit` | Set `mock` to disable tokens |
| `LIVEKIT_API_KEY` / `SECRET` | `devkey` / `secret` | JWT signing |
| `LIVEKIT_PUBLIC_URL` | `ws://localhost:7880` | Browser URL |
| `TRANSCRIPTION_ENABLED` | `true` | Disable Whisper endpoints |
| `WHISPER_MODEL_ENGLISH` | `base.en` | English model |
| `WHISPER_MODEL_MULTILINGUAL` | `small` | Hindi, etc. |
| `GEMINI_API_KEY` | (optional) | AI summaries |

## Test

1. Book/join an appointment in patient portal.
2. Open consult in **two browsers** (patient + doctor) or two profiles.
3. Allow camera/mic; speak for 8+ seconds — notes panel should update.
4. End call — notes saved to consultation; doctor prescribe step uses merged notes.

## Disable LiveKit (mock placeholder)

Set `VIDEO_PROVIDER=mock` — UI shows placeholder box without WebRTC.
