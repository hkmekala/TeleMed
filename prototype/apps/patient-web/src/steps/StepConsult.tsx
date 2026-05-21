import { useState } from "react";
import { api } from "../api";
import { AppointmentId } from "../components/AppointmentId";
import { useApp } from "../context/AppContext";
import { usePeerConsultation } from "../hooks/usePeerConsultation";

export function StepConsult() {
  const { token, journey, setStep, updateJourney, setError, clearError, error } = useApp();
  const [roomId, setRoomId] = useState<string | null>(null);
  const [consultationId, setConsultationId] = useState<string | null>(null);
  const [phase, setPhase] = useState<"idle" | "live" | "done">("idle");
  const [busy, setBusy] = useState(false);
  const call = usePeerConsultation(api, token, consultationId, "patient");

  async function start() {
    if (!token || !journey.appointmentId) return;
    clearError();
    setBusy(true);
    try {
      const created = await api.startConsultation(token, journey.appointmentId);
      setConsultationId(created.consultationId);
      setRoomId(created.roomId);
      await api.joinConsultation(token, created.consultationId);
      updateJourney({ consultationId: created.consultationId });
      setPhase("live");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start consultation");
    } finally {
      setBusy(false);
    }
  }

  async function endCall() {
    if (!token || !consultationId) return;
    setBusy(true);
    try {
      call.stop();
      await api.completeConsultation(token, consultationId);
      setPhase("done");
      setStep("prescription");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not complete consultation");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <h2>Video consultation</h2>
      <p className="sub">Secure WebRTC session (prototype UI — TURN-ready backend).</p>
      <AppointmentId id={journey.appointmentId} />
      {error ? <p className="alert">{error}</p> : null}
      {phase === "idle" && (
        <button type="button" className="btn btn-primary" disabled={busy} onClick={start}>
          Join consultation room
        </button>
      )}
      {phase === "live" && (
        <>
          <div className="video-grid" aria-label="Peer to peer video consultation">
            <div className="video-tile">
              <video ref={call.remoteVideoRef} autoPlay playsInline />
              <span>Doctor</span>
            </div>
            <div className="video-tile video-tile-self">
              <video ref={call.localVideoRef} autoPlay muted playsInline />
              <span>You</span>
            </div>
          </div>
          <div className="call-status">
            <strong>{call.status === "idle" ? "Room ready" : call.status}</strong>
            <span>Room {roomId?.slice(0, 8)} · STUN peer media · API signaling only</span>
          </div>
          {call.error ? <p className="alert">{call.error}</p> : null}
          {call.transcript || call.recording || call.audioBytes ? (
            <div className="transcript-panel">
              <strong>Audio capture</strong>
              <p>
                {call.recording
                  ? "Recording audio for transcript handoff"
                  : `Captured ${Math.round(call.audioBytes / 1024)} KB of audio`}
              </p>
              {call.transcript ? <p className="transcript-text">{call.transcript}</p> : null}
            </div>
          ) : null}
          <button
            type="button"
            className="btn btn-secondary"
            disabled={busy || call.status === "connecting" || call.status === "live"}
            onClick={call.start}
          >
            Start camera & mic
          </button>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={endCall}>
            End call & get prescription
          </button>
        </>
      )}
    </section>
  );
}
