import { useState } from "react";
import { api, type ConsultationVideoJoin } from "../api";
import { AppointmentId } from "../components/AppointmentId";
import ConsultVideoSession from "../components/video/ConsultVideoSession";
import { useApp } from "../context/AppContext";

export function StepConsult() {
  const { token, visit, setVisit, setStep, setError, clearError, error } = useApp();
  const [join, setJoin] = useState<ConsultationVideoJoin | null>(null);
  const [consultationId, setConsultationId] = useState<string | null>(
    visit.consultationId ?? null
  );
  const [notes, setNotes] = useState(
    visit.notes ?? "Teleconsult — vitals stable, continue current plan."
  );
  const [doctorName, setDoctorName] = useState("Doctor");
  const [phase, setPhase] = useState<"idle" | "live">("idle");
  const [busy, setBusy] = useState(false);

  async function start() {
    if (!token || !visit.appointmentId) return;
    clearError();
    setBusy(true);
    try {
      const me = await api.getMe(token).catch(() => null);
      if (me?.displayName) setDoctorName(me.displayName);

      const created = await api.startConsultation(token, visit.appointmentId);
      const joined = await api.joinConsultation(token, created.consultationId);
      setConsultationId(joined.consultationId);
      setJoin(joined);
      setVisit({ consultationId: joined.consultationId });
      setPhase("live");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start consultation");
    } finally {
      setBusy(false);
    }
  }

  async function endCall(combinedNotes: string) {
    if (!consultationId) return;
    setVisit({ consultationId, notes: combinedNotes || notes });
    setStep("prescribe");
  }

  return (
    <section className="card consult-step">
      <h2>Video consultation</h2>
      <p className="sub">
        With {visit.patientName ?? "patient"} · LiveKit video + speech notes
      </p>
      <AppointmentId id={visit.appointmentId} />
      {error && <div className="alert">{error}</div>}
      {phase === "idle" && (
        <button type="button" className="btn btn-primary" disabled={busy} onClick={start}>
          Open consult room
        </button>
      )}
      {phase === "live" && join && consultationId && token ? (
        <>
          <label htmlFor="clinician-notes">Clinical notes (optional, merged on end)</label>
          <textarea
            id="clinician-notes"
            className="consult-clinician-notes"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            rows={3}
          />
          <ConsultVideoSession
            authToken={token}
            consultationId={consultationId}
            join={join}
            role="doctor"
            displayName={join.participantName || doctorName}
            patientName={visit.patientName ?? "Patient"}
            doctorName={doctorName}
            manualNotes={notes}
            onEndCall={endCall}
            endCallLabel="End call & prescribe"
            busy={busy}
          />
          <div className="btn-row" style={{ marginTop: "0.75rem" }}>
            <button type="button" className="btn btn-secondary" onClick={() => setStep("visit")}>
              Back
            </button>
          </div>
        </>
      ) : null}
    </section>
  );
}
