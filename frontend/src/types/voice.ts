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

export interface PendingDraftItem {
  product_id: string;
  product_name: string;
  qty_delta: number;
  unit_price_paise: number;
}

export interface PendingTransactionDraft {
  pending_id: string;
  version: number;
  customer_id: string | null;
  customer_name: string | null;
  credit_delta_paise: number;
  items: PendingDraftItem[];
  status: string;
  requires_approval: boolean;
}

export interface ToolActivityItem {
  id: string;
  tool: string;
  status: "started" | "completed" | "canceled" | "error";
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
  | {
      type: "tool_event";
      tool: string;
      status: "started" | "completed" | "canceled" | "error";
      payload?: Record<string, unknown>;
    }
  | { type: "pending_tx"; pending_tx: PendingTransactionDraft }
  | {
      type: "pending_tx_status";
      pending_id: string;
      version: number;
      status: string;
    }
  | { type: "state_sync"; scope: string }
  | {
      type: "approval_resolved";
      status: "APPROVED" | "REJECTED";
      spoken_notice?: string;
    }
  | {
      type: "whatsapp_notice";
      message: string;
      customer_name?: string;
      sent_to?: string;
    }
  | { type: "error"; code: string; message: string }
  | { type: "pong"; ts?: number };
