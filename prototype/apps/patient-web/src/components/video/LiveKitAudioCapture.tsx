import { useEffect, useRef } from "react";
import { useLocalParticipant } from "@livekit/components-react";
import { Track } from "livekit-client";
import { api } from "../../api";

const CHUNK_MS = 8000;

interface Props {
  consultationId: string;
  authToken: string;
  speaker: string;
  speakerRole: "patient" | "doctor";
  language: string;
  enabled: boolean;
  onTranscript: (text: string) => void;
  onStatusChange: (status: string) => void;
}

export default function LiveKitAudioCapture({
  consultationId,
  authToken,
  speaker,
  speakerRole,
  language,
  enabled,
  onTranscript,
  onStatusChange,
}: Props) {
  const { localParticipant, isMicrophoneEnabled } = useLocalParticipant();
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const stopTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const activeRef = useRef(enabled);

  activeRef.current = enabled;

  useEffect(() => {
    if (!enabled || !consultationId) return;

    let cancelled = false;

    async function waitForMicTrack(maxAttempts = 40) {
      for (let i = 0; i < maxAttempts; i++) {
        if (cancelled) return null;
        const pub = localParticipant.getTrackPublication(Track.Source.Microphone);
        const mediaTrack = pub?.track?.mediaStreamTrack;
        if (mediaTrack && mediaTrack.readyState === "live") {
          return mediaTrack;
        }
        onStatusChange("Waiting for call microphone…");
        await new Promise((r) => setTimeout(r, 500));
      }
      return null;
    }

    async function sendBlob(blob: Blob) {
      if (blob.size < 500) return;
      onStatusChange("Transcribing…");
      try {
        const result = await api.transcribeAudioChunk(authToken, consultationId, {
          audioBlob: blob,
          speaker,
          speakerRole,
          language,
        });
        if (cancelled) return;
        if (result.loading) {
          onStatusChange("Loading speech model (first time may take 1–2 min)…");
          return;
        }
        if (result.error) {
          onStatusChange(`Error: ${result.error}`);
          return;
        }
        if (result.text) {
          onTranscript(result.text);
          onStatusChange(
            isMicrophoneEnabled
              ? "Listening to call audio ●"
              : "Mic muted — unmute to capture speech"
          );
        } else {
          onStatusChange(
            isMicrophoneEnabled ? "Listening to call audio ●" : "Mic muted in call"
          );
        }
      } catch (err) {
        onStatusChange(
          `Transcribe failed: ${err instanceof Error ? err.message : "unknown"}`
        );
      }
    }

    function startRecorder(mediaTrack: MediaStreamTrack) {
      const stream = new MediaStream([mediaTrack]);
      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/webm")
          ? "audio/webm"
          : "";
      if (!mimeType) {
        onStatusChange("Audio recording not supported in this browser.");
        return;
      }

      const recorder = new MediaRecorder(stream, {
        mimeType,
        audioBitsPerSecond: 128000,
      });
      chunksRef.current = [];

      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunksRef.current.push(event.data);
      };

      recorder.onstop = async () => {
        if (cancelled || !activeRef.current) return;
        const blob = new Blob(chunksRef.current, { type: mimeType });
        chunksRef.current = [];
        await sendBlob(blob);
        if (!cancelled && activeRef.current) startRecorder(mediaTrack);
      };

      recorder.start();
      recorderRef.current = recorder;
      if (stopTimerRef.current) clearTimeout(stopTimerRef.current);
      stopTimerRef.current = setTimeout(() => {
        if (
          !cancelled &&
          activeRef.current &&
          recorderRef.current?.state === "recording"
        ) {
          recorderRef.current.stop();
        }
      }, CHUNK_MS);
    }

    async function boot() {
      const mediaTrack = await waitForMicTrack();
      if (cancelled || !mediaTrack) {
        onStatusChange("Microphone not available on this call.");
        return;
      }
      onStatusChange("Listening to call audio ●");
      startRecorder(mediaTrack);
    }

    boot();

    return () => {
      cancelled = true;
      activeRef.current = false;
      if (stopTimerRef.current) clearTimeout(stopTimerRef.current);
      if (recorderRef.current?.state !== "inactive") {
        try {
          recorderRef.current?.stop();
        } catch {
          /* ignore */
        }
      }
      recorderRef.current = null;
      chunksRef.current = [];
    };
  }, [
    consultationId,
    authToken,
    speaker,
    speakerRole,
    language,
    enabled,
    localParticipant,
    isMicrophoneEnabled,
    onTranscript,
    onStatusChange,
  ]);

  return null;
}
