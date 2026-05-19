import {
  LiveKitRoom,
  VideoConference,
  RoomAudioRenderer,
} from "@livekit/components-react";
import "@livekit/components-styles";
import LiveKitAudioCapture from "./LiveKitAudioCapture";

interface CaptureProps {
  consultationId: string;
  authToken: string;
  speaker: string;
  speakerRole: "patient" | "doctor";
  language: string;
  enabled: boolean;
  onTranscript: (text: string) => void;
  onStatusChange: (status: string) => void;
}

interface VideoRoomProps {
  token: string;
  serverUrl: string;
  captureEnabled: boolean;
  captureProps: CaptureProps | null;
}

export default function VideoRoom({
  token,
  serverUrl,
  captureEnabled,
  captureProps,
}: VideoRoomProps) {
  return (
    <LiveKitRoom
      video
      audio
      token={token}
      serverUrl={serverUrl}
      connect
      data-lk-theme="default"
      style={{ height: "100%", minHeight: "280px" }}
    >
      <VideoConference />
      <RoomAudioRenderer />
      {captureEnabled && captureProps ? (
        <LiveKitAudioCapture {...captureProps} />
      ) : null}
    </LiveKitRoom>
  );
}
