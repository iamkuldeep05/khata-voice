export type ConnectionState =
  | "disconnected"
  | "connecting"
  | "connected"
  | "reconnecting"
  | "closed"
  | "error";

export interface TranscriptEntry {
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
  finished: boolean;
  interrupted?: boolean;
  timestamp: string;
}

export type ServerEvent =
  | {
      type: "session_status";
      session_id: string;
      status: ConnectionState;
      detail?: string;
      model?: string;
      voice?: string;
    }
  | { type: "input_transcript"; text: string; finished: boolean }
  | { type: "output_transcript"; text: string; finished: boolean }
  | { type: "interrupted"; reason?: string }
  | { type: "turn_complete"; turn_index: number }
  | { type: "latency"; turn_index: number; first_audio_ms: number }
  | { type: "error"; code: string; message: string }
  | { type: "pong"; ts?: number };
