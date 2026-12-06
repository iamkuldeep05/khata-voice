import { getAuthToken } from "@/lib/auth";
import { WS_BASE_URL } from "@/lib/config";
import type { ServerEvent } from "@/types/voice";

export interface VoiceSocketHandlers {
  onEvent: (event: ServerEvent) => void;
  onAudio: (pcm24k: ArrayBuffer) => void;
  onSocketOpen?: () => void;
  onSocketClose?: (wasClean: boolean) => void;
  onSocketError?: () => void;
}

export class VoiceWebSocketClient {
  private ws: WebSocket | null = null;
  private readonly sessionId: string;
  private readonly handlers: VoiceSocketHandlers;

  constructor(sessionId: string, handlers: VoiceSocketHandlers) {
    this.sessionId = sessionId;
    this.handlers = handlers;
  }

  connect(): void {
    if (this.ws && this.ws.readyState <= WebSocket.OPEN) {
      return;
    }

    const token = getAuthToken();
    const tokenQuery = token ? `?token=${encodeURIComponent(token)}` : "";
    const url = `${WS_BASE_URL}/ws/voice/${encodeURIComponent(this.sessionId)}${tokenQuery}`;
    const socket = new WebSocket(url);
    socket.binaryType = "arraybuffer";

    socket.onopen = () => {
      this.handlers.onSocketOpen?.();
    };

    socket.onmessage = (event: MessageEvent) => {
      if (event.data instanceof ArrayBuffer) {
        this.handlers.onAudio(event.data);
        return;
      }
      if (typeof event.data === "string") {
        try {
          const parsed = JSON.parse(event.data) as ServerEvent;
          this.handlers.onEvent(parsed);
        } catch {
          // Ignore malformed non-JSON frame
        }
      }
    };

    socket.onerror = () => {
      this.handlers.onSocketError?.();
    };

    socket.onclose = (ev: CloseEvent) => {
      this.ws = null;
      this.handlers.onSocketClose?.(ev.wasClean);
    };

    this.ws = socket;
  }

  sendPcm16k(buffer: ArrayBuffer): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(buffer);
    }
  }

  sendJson(payload: Record<string, unknown>): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(payload));
    }
  }

  disconnect(): void {
    if (this.ws) {
      if (this.ws.readyState === WebSocket.OPEN) {
        this.sendJson({ type: "stop" });
      }
      this.ws.close(1000, "Client closed session");
      this.ws = null;
    }
  }
}
