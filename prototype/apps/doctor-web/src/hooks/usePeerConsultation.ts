import { useCallback, useEffect, useRef, useState } from "react";

type Role = "patient" | "doctor";
type CallStatus = "idle" | "connecting" | "live" | "ended" | "error";

interface SignalMessage {
  id: number;
  sender: Role;
  type: "offer" | "answer" | "ice";
  payload: RTCSessionDescriptionInit | RTCIceCandidateInit;
}

interface TranscriptPayload {
  provider: string;
  language: string;
  text?: string;
  audioMimeType?: string;
  audioSizeBytes?: number;
  status: string;
}

interface PeerApi {
  sendSignal: (
    token: string,
    consultationId: string,
    signal: { sender: Role; type: string; payload: unknown }
  ) => Promise<unknown>;
  getSignals: (
    token: string,
    consultationId: string,
    after: number
  ) => Promise<{ signals: SignalMessage[] }>;
  createTranscript: (
    token: string,
    consultationId: string,
    payload: TranscriptPayload
  ) => Promise<unknown>;
}

interface BrowserSpeechRecognition {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: BrowserSpeechRecognitionEvent) => void) | null;
  start: () => void;
  stop: () => void;
}

interface BrowserSpeechRecognitionEvent {
  results: ArrayLike<ArrayLike<{ transcript: string }>>;
}

type BrowserSpeechRecognitionConstructor = new () => BrowserSpeechRecognition;

declare global {
  interface Window {
    SpeechRecognition?: BrowserSpeechRecognitionConstructor;
    webkitSpeechRecognition?: BrowserSpeechRecognitionConstructor;
  }
}

export function usePeerConsultation(
  api: PeerApi,
  token: string | null,
  consultationId: string | null,
  role: Role
) {
  const [status, setStatus] = useState<CallStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const [transcript, setTranscript] = useState("");
  const [audioBytes, setAudioBytes] = useState(0);
  const [recording, setRecording] = useState(false);
  const localVideoRef = useRef<HTMLVideoElement | null>(null);
  const remoteVideoRef = useRef<HTMLVideoElement | null>(null);
  const peerRef = useRef<RTCPeerConnection | null>(null);
  const localStreamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const speechRef = useRef<BrowserSpeechRecognition | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const lastSignalIdRef = useRef(0);
  const startedRef = useRef(false);
  const transcriptRef = useRef("");

  const sendSignal = useCallback(
    async (type: string, payload: unknown) => {
      if (!token || !consultationId) return;
      await api.sendSignal(token, consultationId, { sender: role, type, payload });
    },
    [api, consultationId, role, token]
  );

  const stopRecording = useCallback(() => {
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
    try {
      speechRef.current?.stop();
    } catch {
      speechRef.current = null;
    }
    setRecording(false);
  }, []);

  useEffect(() => {
    transcriptRef.current = transcript;
  }, [transcript]);

  const startRecording = useCallback(
    (stream: MediaStream) => {
      if (!token || !consultationId || !window.MediaRecorder) return;
      const audioStream = new MediaStream(stream.getAudioTracks());
      if (!audioStream.getAudioTracks().length) return;
      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : "audio/webm";
      const recorder = new MediaRecorder(audioStream, { mimeType });
      chunksRef.current = [];
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onstop = async () => {
        const blob = new Blob(chunksRef.current, { type: mimeType });
        setAudioBytes(blob.size);
        await api.createTranscript(token, consultationId, {
          provider: "browser-speech-provider-ready",
          language: "en",
          text: transcriptRef.current.trim() || undefined,
          audioMimeType: blob.type,
          audioSizeBytes: blob.size,
          status: transcriptRef.current.trim() ? "transcribed" : "audio-captured",
        });
      };
      recorder.start(2000);
      recorderRef.current = recorder;
      setRecording(true);

      const SpeechCtor = window.SpeechRecognition ?? window.webkitSpeechRecognition;
      if (SpeechCtor) {
        const speech = new SpeechCtor();
        speech.continuous = true;
        speech.interimResults = true;
        speech.lang = "en-US";
        speech.onresult = (event) => {
          const text = Array.from(event.results)
            .map((result) => result[0]?.transcript ?? "")
            .join(" ")
            .trim();
          setTranscript(text);
        };
        try {
          speech.start();
          speechRef.current = speech;
        } catch {
          speechRef.current = null;
        }
      }
    },
    [api, consultationId, token]
  );

  const start = useCallback(async () => {
    if (!token || !consultationId || startedRef.current) return;
    startedRef.current = true;
    lastSignalIdRef.current = 0;
    setStatus("connecting");
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: true });
      localStreamRef.current = stream;
      if (localVideoRef.current) localVideoRef.current.srcObject = stream;

      const peer = new RTCPeerConnection({
        iceServers: [{ urls: "stun:stun.l.google.com:19302" }],
      });
      peerRef.current = peer;
      stream.getTracks().forEach((track) => peer.addTrack(track, stream));
      peer.ontrack = (event) => {
        if (remoteVideoRef.current) remoteVideoRef.current.srcObject = event.streams[0];
      };
      peer.onicecandidate = (event) => {
        if (event.candidate) void sendSignal("ice", event.candidate.toJSON());
      };
      peer.onconnectionstatechange = () => {
        if (peer.connectionState === "connected") setStatus("live");
        if (peer.connectionState === "failed") setStatus("error");
      };

      startRecording(stream);

      if (role === "doctor") {
        const offer = await peer.createOffer();
        await peer.setLocalDescription(offer);
        await sendSignal("offer", offer);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start media session");
      setStatus("error");
      startedRef.current = false;
    }
  }, [consultationId, role, sendSignal, startRecording, token]);

  const stop = useCallback(() => {
    stopRecording();
    peerRef.current?.close();
    localStreamRef.current?.getTracks().forEach((track) => track.stop());
    peerRef.current = null;
    localStreamRef.current = null;
    startedRef.current = false;
    setStatus("ended");
  }, [stopRecording]);

  useEffect(() => {
    if (!token || !consultationId || status === "idle" || status === "ended") return undefined;
    const interval = window.setInterval(async () => {
      const peer = peerRef.current;
      if (!peer) return;
      const { signals } = await api.getSignals(token, consultationId, lastSignalIdRef.current);
      for (const signal of signals) {
        lastSignalIdRef.current = Math.max(lastSignalIdRef.current, signal.id);
        if (signal.type === "offer") {
          await peer.setRemoteDescription(signal.payload as RTCSessionDescriptionInit);
          const answer = await peer.createAnswer();
          await peer.setLocalDescription(answer);
          await sendSignal("answer", answer);
        }
        if (signal.type === "answer" && !peer.currentRemoteDescription) {
          await peer.setRemoteDescription(signal.payload as RTCSessionDescriptionInit);
        }
        if (signal.type === "ice") {
          await peer.addIceCandidate(signal.payload as RTCIceCandidateInit);
        }
      }
    }, 1200);
    return () => window.clearInterval(interval);
  }, [api, consultationId, sendSignal, status, token]);

  useEffect(() => stop, [stop]);

  return {
    audioBytes,
    error,
    localVideoRef,
    recording,
    remoteVideoRef,
    start,
    status,
    stop,
    transcript,
  };
}
