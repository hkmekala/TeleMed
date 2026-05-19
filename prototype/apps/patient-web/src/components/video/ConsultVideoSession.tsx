import { useCallback, useState } from "react";
import VideoRoom from "./VideoRoom";
import CallTranscriber from "./CallTranscriber";
import { api, type ConsultationVideoJoin } from "../../api";

interface Props {
  authToken: string;
  consultationId: string;
  join: ConsultationVideoJoin;
  role: "patient" | "doctor";
  displayName: string;
  patientName?: string;
  doctorName?: string;
  manualNotes?: string;
  onEndCall: (combinedNotes: string) => Promise<void>;
  endCallLabel: string;
  busy?: boolean;
}

export default function ConsultVideoSession({
  authToken,
  consultationId,
  join,
  role,
  displayName,
  patientName = "Patient",
  doctorName = "Doctor",
  manualNotes = "",
  onEndCall,
  endCallLabel,
  busy = false,
}: Props) {
  const [leaving, setLeaving] = useState(false);
  const [notesLanguage, setNotesLanguage] = useState("en-US");
  const [recentLines, setRecentLines] = useState<string[]>([]);
  const [noteStatus, setNoteStatus] = useState("Connecting…");
  const [segmentCount, setSegmentCount] = useState(0);

  const livekitEnabled = Boolean(join.livekitEnabled && join.livekitToken && join.livekitUrl);
  const serverUrl = join.livekitUrl || import.meta.env.VITE_LIVEKIT_URL || "ws://localhost:7880";

  const handleTranscript = useCallback((text: string) => {
    setRecentLines((prev) => [...prev.slice(-19), text]);
    setSegmentCount((c) => c + 1);
  }, []);

  async function handleEndCall() {
    if (leaving || busy) return;
    setLeaving(true);
    try {
      const finalized = await api.finalizeConsultationTranscript(authToken, consultationId, {
        doctorName,
        patientName,
        language: notesLanguage,
        manualNotes: manualNotes.trim() || undefined,
      });
      const overview = finalized.summary?.overview || "";
      const combined = manualNotes.trim()
        ? `${overview}\n\nAdditional notes:\n${manualNotes.trim()}`
        : overview;
      await onEndCall(combined || "Consultation completed.");
    } finally {
      setLeaving(false);
    }
  }

  const captureProps = livekitEnabled
    ? {
        consultationId,
        authToken,
        speaker: displayName,
        speakerRole: role,
        language: notesLanguage,
        enabled: !leaving,
        onTranscript: handleTranscript,
        onStatusChange: setNoteStatus,
      }
    : null;

  return (
    <div className="consult-video-layout">
      <div className="consult-video-main">
        {livekitEnabled ? (
          <div className="consult-video-room">
            <VideoRoom
              token={join.livekitToken!}
              serverUrl={serverUrl}
              captureEnabled
              captureProps={captureProps}
            />
          </div>
        ) : (
          <div className="video-mock video-mock-fallback">
            LiveKit is not configured — showing placeholder.
            <br />
            <small>
              Start LiveKit: <code>docker compose -f deploy/docker-compose.yml up livekit -d</code>
            </small>
            <br />
            <small>Room: {join.roomId?.slice(0, 16)}…</small>
          </div>
        )}

        <button
          type="button"
          className="btn btn-primary consult-end-btn"
          disabled={busy || leaving}
          onClick={handleEndCall}
        >
          {leaving ? "Saving notes…" : endCallLabel}
        </button>
      </div>

      <CallTranscriber
        authToken={authToken}
        consultationId={consultationId}
        session={{ displayName, role }}
        language={notesLanguage}
        onLanguageChange={setNotesLanguage}
        recentLines={recentLines}
        status={noteStatus}
        segmentCount={segmentCount}
      />
    </div>
  );
}
