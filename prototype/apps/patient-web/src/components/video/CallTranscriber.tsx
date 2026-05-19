import { useCallback, useState, type FormEvent } from "react";
import { api } from "../../api";
import { CONSULTATION_LANGUAGES, getLanguageLabel } from "../../lib/consultLanguages";

interface SessionInfo {
  displayName: string;
  role: "patient" | "doctor";
}

interface Props {
  authToken: string;
  consultationId: string;
  session: SessionInfo;
  language: string;
  onLanguageChange: (code: string) => void;
  recentLines?: string[];
  status?: string;
  segmentCount?: number;
}

export default function CallTranscriber({
  authToken,
  consultationId,
  session,
  language,
  onLanguageChange,
  recentLines = [],
  status = "Starting…",
  segmentCount: externalCount,
}: Props) {
  const [manualText, setManualText] = useState("");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [localCount, setLocalCount] = useState(0);
  const segmentCount = externalCount ?? localCount;

  const saveNote = useCallback(
    async (text: string) => {
      if (!text.trim()) return false;
      setSaveError(null);
      try {
        await api.saveTranscriptSegment(authToken, consultationId, {
          speaker: session.displayName,
          speakerRole: session.role,
          text: text.trim(),
          language,
          source: "manual",
        });
        setLocalCount((c) => c + 1);
        return true;
      } catch (err) {
        setSaveError(err instanceof Error ? err.message : "Could not save note");
        return false;
      }
    },
    [authToken, consultationId, session, language]
  );

  async function handleManualAdd(e: FormEvent) {
    e.preventDefault();
    const ok = await saveNote(manualText);
    if (ok) setManualText("");
  }

  const isListening = status.includes("Listening");

  return (
    <div className="transcriber-panel">
      <div className="transcriber-header">
        <div>
          <strong>Consultation notes</strong>
          <span className={`transcriber-status ${isListening ? "active" : ""}`}>
            {status}
          </span>
        </div>
        <select
          className="transcriber-lang-select"
          value={language}
          onChange={(e) => onLanguageChange(e.target.value)}
          aria-label="Note language"
        >
          {CONSULTATION_LANGUAGES.map((lang) => (
            <option key={lang.code} value={lang.code}>
              {lang.label}
            </option>
          ))}
        </select>
      </div>

      <p className="transcriber-hint">
        Whisper on the server — best for English. Speak clearly for 8+ seconds per phrase. Language:{" "}
        <strong>{getLanguageLabel(language)}</strong>.
      </p>

      {saveError ? <p className="transcriber-error">Save error: {saveError}</p> : null}

      <div className="transcriber-live">
        <p className="transcriber-live-label">Live text from your speech</p>
        {recentLines.length === 0 ? (
          <p className="transcriber-empty">
            Speak during the call — text appears here every few seconds.
          </p>
        ) : (
          recentLines.map((line, i) => (
            <p key={`${i}-${line.slice(0, 12)}`} className="transcriber-line">
              <span className="transcriber-you">You:</span> {line}
            </p>
          ))
        )}
      </div>

      <form className="transcriber-manual" onSubmit={handleManualAdd}>
        <label htmlFor="manual-note">Add manual note (optional)</label>
        <textarea
          id="manual-note"
          rows={2}
          value={manualText}
          onChange={(e) => setManualText(e.target.value)}
          placeholder="Type an extra note…"
        />
        <button type="submit" className="btn btn-secondary transcriber-btn" disabled={!manualText.trim()}>
          Add note
        </button>
      </form>

      <p className="transcriber-count">{segmentCount} note(s) saved this call</p>
    </div>
  );
}
