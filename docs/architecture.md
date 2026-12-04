# Technical Architecture — Khata Voice

## 1. System Overview
Khata Voice uses a **three-tier real-time architecture**:
1. **Browser Voice & Operations Client (Next.js App Router + TypeScript)**
   - Captures microphone audio via `AudioWorklet` (`16 kHz`, mono, `pcm_s16le`) and plays model audio (`24 kHz`, mono, `pcm_s16le`).
   - Maintains a persistent WebSocket to FastAPI for binary PCM frames + JSON control/transcript/UI sync events.
   - Fetches and mutates operational state via FastAPI REST endpoints.
2. **Orchestration & Safety Backend (FastAPI + Python 3.11)**
   - Manages one isolated `google-genai` Gemini Live (`gemini-3.8-live`, voice `Aoede`) session per WebSocket connection.
   - Runs concurrent async tasks: client audio/control reader, Gemini receive loop, and tool execution dispatcher.
   - Enforces all business, confirmation, approval, idempotency, and atomicity rules in deterministic Python services.
3. **Data & Audit Plane (Google Cloud Firestore — `(default)`, `asia-south1`)**
   - Stores stores, users, customers, inventory, pending transactions, immutable transactions, approvals, action logs, reorder alerts, sessions, and metrics.

## 2. High-Level Architecture Diagram

```mermaid
flowchart LR
    subgraph Browser["Browser Client (Next.js + Tailwind + shadcn/ui)"]
        Mic["Microphone -> AudioWorklet\n(16 kHz PCM s16le)"]
        Spk["Web Audio Playback Queue\n(24 kHz PCM s16le)"]
        UI["Voice Console & Operations Dashboard"]
    end

    subgraph Backend["FastAPI Backend (Python 3.11)"]
        WS["WebSocket Gateway\n/ws/voice/{session_id}"]
        REST["REST API\n/api/v1/*"]
        LiveMgr["Gemini Live Session Manager\n(per-session AsyncSession)"]
        Tools["Controlled 10-Tool Registry"]
        Services["Domain Services\n(Credit, Inventory, Tx, Approval, Undo)"]
        Repo["Firestore Repositories"]
    end

    subgraph GCP["Google Cloud Platform (khata-voice-516709)"]
        Gemini["Vertex AI Gemini Live\n(gemini-3.8-live / Aoede)"]
        FS[("Cloud Firestore\n(asia-south1)")]
    end

    Mic -->|Binary PCM 16k| WS
    WS -->|Binary PCM 24k + JSON Events| Spk
    WS <-->|JSON Control & Transcripts| UI
    UI <-->|HTTPS JSON| REST

    WS <--> LiveMgr
    LiveMgr <-->|Bidirectional Stream| Gemini
    LiveMgr -->|Function Calls| Tools
    Tools --> Services
    REST --> Services
    Services --> Repo
    Repo <-->|ADC / Atomic Tx| FS
```

## 3. Real-Time Audio & Concurrency Design

```mermaid
sequenceDiagram
    participant U as Shopkeeper (Browser)
    participant W as FastAPI WebSocket
    participant G as Gemini Live (AsyncSession)
    participant T as Backend Services & Firestore

    U->>W: Connect WS /ws/voice/{session_id}
    W->>G: client.aio.live.connect(gemini-3.8-live)
    W-->>U: JSON {type: "session_status", status: "connected"}

    par Uplink Task (Client -> Gemini)
        loop Mic Frames
            U->>W: Binary PCM (16 kHz, 20-40ms chunks)
            W->>G: send_realtime_input(audio=Blob(16k))
        end
    and Downlink Task (Gemini -> Client)
        loop while session_active
            G-->>W: server_content (input_transcription, output_transcription, data, interrupted, turn_complete)
            alt interrupted == true
                W-->>U: JSON {type: "interrupted"}
                Note over U: Immediately clear queued 24kHz audio buffer
            else audio bytes present
                W-->>U: Binary PCM (24 kHz)
            end
            alt tool_call present
                W->>T: Validate & execute controlled tool(s)
                T-->>W: Structured JSON result
                W->>G: send_tool_response(function_responses)
                W-->>U: JSON {type: "tool_event", ...}
            end
        end
    end
```

### Critical SDK Behavior Noted
- `google-genai` `AsyncSession.receive()` stops yielding when `server_content.turn_complete` is `True`. Therefore, the downlink loop wraps `async for message in session.receive():` inside `while active:` so multi-turn conversations run continuously.
- If `tool_call_cancellation` arrives mid-speech:
  - In-flight unexecuted calls in the batch are skipped and logged as `CANCELED`.
  - Any already committed Firestore transaction is **never** assumed rolled back; only an explicit compensating `undo_transaction` reverses committed state.

## 4. Controlled 10-Tool Registry Boundary
Gemini receives function declarations for exactly 10 tools grouped into three privilege tiers:

| Tier | Tools | Firestore Access |
| :--- | :--- | :--- |
| **Read-Only** | `search_customer`, `get_customer_balance`, `search_product`, `check_inventory`, `get_transaction_status` | Read queries only |
| **Preparation / Gate** | `prepare_transaction`, `confirm_transaction`, `request_approval` | Writes only to `pending_transactions`, `approvals`, `action_logs` |
| **Mutation (Guarded)** | `execute_transaction`, `undo_transaction` | Executes atomic `@firestore.transactional` mutations only after independent backend state validation |

## 5. Architectural Decisions
1. **No LangChain / LangGraph**: Direct `google-genai` Live SDK + explicit Python state machine keeps latency minimal and control deterministic.
2. **Integer Paise**: Eliminates floating-point rounding drift in credit balances and ledger reconciliation.
3. **REST + WebSocket Hybrid**: WebSocket carries real-time audio, transcripts, interruptions, and lightweight event notifications (`tx_updated`, `approval_updated`); REST endpoints power dashboard views and owner actions cleanly.
4. **Same-Origin / Configurable CORS**: Local development runs FastAPI on `127.0.0.1:8000` and Next.js on `localhost:3000`; production Cloud Run services communicate over HTTPS/WSS.
