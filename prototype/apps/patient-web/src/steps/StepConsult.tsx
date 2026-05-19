import { useState } from "react";
import { api, type ConsultationVideoJoin } from "../api";
import { AppointmentId } from "../components/AppointmentId";
import ConsultVideoSession from "../components/video/ConsultVideoSession";
import { useApp } from "../context/AppContext";

export function StepConsult() {
  const { token, journey, setStep, updateJourney, setError, clearError, error } = useApp();
  const [join, setJoin] = useState<ConsultationVideoJoin | null>(null);
  const [consultationId, setConsultationId] = useState<string | null>(null);
  const [phase, setPhase] = useState<"idle" | "live">("idle");
  const [busy, setBusy] = useState(false);
  const [patientName, setPatientName] = useState("Patient");

  async function start() {
    if (!token || !journey.appointmentId) return;
    clearError();
    setBusy(true);
    try {
      const profile = await api.getPatientMe(token).catch(() => null);
      if (profile?.fullName) setPatientName(profile.fullName);

      const created = await api.startConsultation(token, journey.appointmentId);
      const joined = await api.joinConsultation(token, created.consultationId);
      setConsultationId(joined.consultationId);
      setJoin(joined);
      updateJourney({ consultationId: joined.consultationId });
      setPhase("live");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start consultation");
    } finally {
      setBusy(false);
    }
  }

  async function endCall(notes: string) {
    if (!token || !consultationId) return;
    setBusy(true);
    try {
      await api.completeConsultation(token, consultationId, notes);
      setStep("prescription");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not complete consultation");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card consult-step">
      <h2>Video consultation</h2>
      <p className="sub">LiveKit video with automatic speech notes (Whisper).</p>
      <AppointmentId id={journey.appointmentId} />
      {error ? <p className="alert">{error}</p> : null}
      {phase === "idle" && (
        <button type="button" className="btn btn-primary" disabled={busy} onClick={start}>
          Join consultation room
        </button>
      )}
      {phase === "live" && join && consultationId && token ? (
        <ConsultVideoSession
          authToken={token}
          consultationId={consultationId}
          join={join}
          role="patient"
          displayName={join.participantName || patientName}
          patientName={patientName}
          doctorName="Doctor"
          onEndCall={endCall}
          endCallLabel="End call & get prescription"
          busy={busy}
        />
      ) : null}
    </section>
  );
}
