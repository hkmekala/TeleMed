# LiveKit video consultation (backend)

Backend-only integration on branch `feat/video_consultation_service`. **No UI files were changed.**

## Components

| Piece | Location |
|-------|----------|
| Token + config helpers | `medisphere/livekit_video.py` |
| Consultation API | `services/consultation_service/app.py` |
| BFF proxies | `bff/patient_bff`, `bff/doctor_bff` |
| LiveKit server | `deploy/docker-compose.yml` service `livekit` |
| Dev keys | `deploy/livekit.yaml` (`devkey` / `secret`) |

## API (additive fields)

Existing endpoints unchanged in shape. Responses now **add** when `VIDEO_PROVIDER=livekit`:

| Field | Description |
|-------|-------------|
| `livekitEnabled` | `true` when API key/secret set |
| `livekitUrl` | Browser WebSocket URL (e.g. `ws://localhost:7880`) |
| `livekitToken` | JWT for `@livekit/components-react` |
| `livekitRoom` | Room name `consult-{appointmentId}` |
| `participantIdentity` | Stable identity from JWT auth |
| `participantName` | Display name |

Legacy fields kept: `consultationId`, `roomId`, `joinToken`, `signalingUrl`, `status`.

### New endpoints

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v1/consultations/video-config` | SDK config (no secrets) |
| POST | `/api/v1/consultations/{id}/livekit-token` | Refresh JWT mid-call |

Proxied through patient BFF (`:4100`) and doctor BFF (`:4101`) at the same paths.

## Run locally

```powershell
# From prototype/
docker compose -f deploy/docker-compose.yml up livekit -d
copy deploy\.env.example deploy\.env
# Add LIVEKIT_* vars to .env for host-run services
python scripts/run_all.py
```

## Wire UI later (permission required)

When ready, connect existing consult screens to:

- `livekitUrl` + `livekitToken` from start/join response
- `@livekit/components-react` `LiveKitRoom` (no UI layout changes required if placeholder is replaced in-place)

## Disable LiveKit (mock mode)

Set `VIDEO_PROVIDER=mock` — API behaves as before without `livekitToken`.
