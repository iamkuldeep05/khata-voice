# CLAUDE.md — Khata Voice Master Project Context & Engineering Guide

## 1. Project Overview
**Khata Voice** is a real-time, voice-driven agentic workflow automation platform for Indian kirana stores and small distributors, built for the *Build with Gemini: Voice & Conversational AI Challenge* (Prototype deadline: **6 December 2026, 8:00 PM IST**).

Shopkeepers manage customer credit (*udhaar*), inventory, transactions, and stock alerts using natural **Hindi, English, and Hinglish** voice commands with mid-sentence corrections, barge-in interruptions, spoken read-back confirmation, human-in-the-loop (HITL) owner approvals, atomic database updates, and spoken undo.

## 2. Preserved GCP & Environment Configuration
Do **NOT** recreate GCP infrastructure, introduce Gemini API keys, or overwrite working smoke tests.
- **GCP Project**: `khata-voice-516709`
- **Authentication**: Google Cloud Application Default Credentials (ADC) (`GOOGLE_GENAI_USE_VERTEXAI=true`)
- **Gemini Region**: Configured in `backend/.env` (`GOOGLE_CLOUD_LOCATION=asia-south1`)
- **Gemini Model**: `gemini-3.8-live` (via Vertex AI Agent Platform / `google-genai`)
- **Voice**: `Aoede`
- **Firestore**: `(default)` database, Standard edition, `asia-south1`
- **Smoke Tests**: `scripts/test_gemini_live.py`, `scripts/test_firestore.py` (must continue to pass)

## 3. Technology Stack
- **Frontend (`frontend/`)**: Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui, Web Audio API + `AudioWorklet`, WebSocket client.
- **Backend (`backend/`)**: Python 3.11 (`backend/.venv`), FastAPI, `google-genai` (Gemini Live API), native Gemini function calling, `google-cloud-firestore`, Pydantic v2, `uvicorn`, `pytest`.
- **Deployment**: Docker, Google Cloud Run, Secret Manager (optional external channels such as WhatsApp), IAM service account authentication.
- **Explicitly Excluded**: Do not use LangChain, LangGraph, or separate STT/TTS pipelines for the core voice loop.

## 4. Architecture & Layering Rules
Separate concerns strictly inside `backend/app/`:
- `core/` — centralized `pydantic-settings` config, structured logging, exceptions, Firestore client initialization.
- `schemas/` — Pydantic request/response, WebSocket event, and Firestore document models.
- `repositories/` — Firestore data access only (no business logic, no Gemini imports).
- `services/` — business rules, pending transaction state machine, atomic credit+inventory execution, compensating undo, HITL approvals, metrics.
- `agent/` — Gemini Live session manager, system prompt, controlled 10-tool registry, tool dispatcher.
- `api/` — FastAPI HTTP routes and WebSocket endpoint (`/ws/voice/{session_id}`).

Inside `frontend/`:
- `src/app/` — App Router pages (Voice Assistant & Operations Dashboard).
- `src/lib/` — WebSocket client, AudioWorklet capture/playback manager, REST API client, types.
- `src/components/` — UI components (VoiceConsole, TranscriptFeed, PendingConfirmationCard, Dashboard panels, ApprovalQueue, ActionTimeline).
- `public/worklets/` — `pcm-processor.js` AudioWorkletProcessor (16 kHz mono signed 16-bit LE PCM capture).

## 5. Non-Negotiable Safety & Correctness Invariants
1. **Integer Money**: Store and compute all monetary values in **integer paise** (`1 INR = 100 paise`). Never use floats for money.
2. **No Direct DB Access by LLM**: Gemini never touches Firestore directly. All 10 tools route through validated backend services.
3. **Explicit Confirmation Gate**: Never execute financial or inventory mutations without an explicit shopkeeper confirmation validated in backend state (`pending_transactions` with unique `pending_id` + `version`).
4. **Correction Invalidates Prior Confirmation**: Any spoken correction increments `version` (or creates a new pending version) and invalidates previous confirmation state.
5. **Idempotency & Concurrency**: Use idempotency keys and Firestore transactions (`@firestore.transactional`) for atomic credit + inventory updates.
6. **Cancelled Tool Calls**: Never assume cancelling a Gemini response or `tool_call_cancellation` reverses an already committed Firestore transaction. Undo must use explicit compensating transactions.
7. **HITL Approval**: Credit-limit breaches or policy violations create an `approvals` record and block execution until an authorized owner approves and backend revalidates conditions.
8. **Immutable Audit Trail**: Never delete or overwrite `transactions` or `action_logs`. Reversals append compensating transactions.

## 6. Real-Time Audio Contract
- **Client → Server**: Mono, signed 16-bit little-endian PCM at **16,000 Hz** (`audio/pcm;rate=16000`) streamed over WebSocket binary frames.
- **Server → Client**: Mono, signed 16-bit little-endian PCM at **24,000 Hz** streamed over WebSocket binary frames.
- **Control & Transcripts**: JSON text frames on the same WebSocket (`session_status`, `input_transcript`, `output_transcript`, `interrupted`, `turn_complete`, `latency`, `tool_event`, `pending_tx`, `error`).
- **Session Loop**: Wrap `session.receive()` in an active session loop because `google-genai`'s `AsyncSession.receive()` stops yielding once `turn_complete` is received.
- **Interruption Handling**: On `server_content.interrupted`, backend immediately notifies frontend (`{"type": "interrupted"}`) and frontend flushes its queued audio playback buffer at once.

## 7. Coding & Verification Standards
- Follow DRY, KISS, small single-purpose functions, shallow nesting, early returns.
- Never hardcode secrets, API keys, or mock dashboard numbers.
- All code changes must be verified with tests (`pytest` in `backend/.venv`, TypeScript/build checks in `frontend`) and live smoke tests when touching Gemini/Firestore integration.
- Keep `docs/` synchronized whenever contracts, schemas, or workflows change.
