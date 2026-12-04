# Prioritized Implementation Roadmap — Khata Voice

**Hackathon Deadline**: 6 December 2026, 8:00 PM IST (Solo builder).
Build strictly in tested vertical slices. Never start the next slice until the current slice is verified end-to-end.

## Vertical Slice Plan

### Slice 1 — Real-Time Voice Core (Immediate MVP)
**Goal**: Working bidirectional Gemini Live voice conversation in browser with live input/output transcriptions, visible latency, and barge-in interruption handling.
- **Backend**:
  - `backend/app/core/config.py`, `backend/app/core/logging.py`
  - `backend/app/agent/live_session.py` (Gemini Live `gemini-3.8-live` + `Aoede`, `input_audio_transcription`, `output_audio_transcription`, continuous `receive()` loop, interruption detection, latency measurement)
  - `backend/app/api/ws_voice.py` (`/ws/voice/{session_id}`)
  - `backend/app/main.py` (`/health`, CORS, WS router)
- **Frontend**:
  - Next.js App Router + Tailwind + shadcn/ui setup
  - `public/worklets/pcm-processor.js` (16 kHz PCM capture)
  - `src/lib/audio.ts` (AudioWorklet capture + 24 kHz playback queue + instant flush on `interrupted`)
  - `src/lib/ws.ts` (WebSocket client + reconnect)
  - Minimal clean Voice Console page with large Mic button, connection badge, latency badge, and live Hindi/Hinglish transcripts.
- **Verification**: Pytest unit tests for WS/session framing + Next.js build + live manual voice test with interruption.

### Slice 2 — Firestore Data Layer & Synthetic Seed
**Goal**: Deterministic repositories, Pydantic schemas, and idempotent synthetic kirana seed data.
- Seed `store_sharma_kirana` with synthetic customers (including duplicate `"Ramesh"` entries), inventory items (Maggi, Tata Salt, Amul Butter, Aashirvaad Atta, Parle-G, etc.), and store/user config.
- REST read endpoints for overview, customers, inventory, alerts, transactions, action logs.
- **Verification**: Pytest repository/service tests + Firestore integration check.

### Slice 3 — Controlled 10-Tool Registry & Atomic Transactions
**Goal**: Full spoken workflow: search/disambiguate -> check stock/balance -> `prepare_transaction` -> spoken read-back -> `confirm_transaction` -> atomic `execute_transaction` -> `undo_transaction`.
- Implement versioned `pending_transactions`, correction invalidation, idempotency keys, negative-stock prevention, low-stock reorder alerts, and compensating reversal.
- **Verification**: Unit tests for state machine, concurrency/idempotency, correction invalidation, negative stock rejection, and undo reversal; live voice test of *"Ramesh ka 500 udhaar likh do... nahi, 800 kar do aur 10 Maggi stock se kam kar do"*.

### Slice 4 — Human-in-the-Loop (HITL) Approval & Live Dashboard
**Goal**: Credit-limit breach detection, owner approval queue, post-approval condition revalidation, and real-time dashboard updates.
- Implement `request_approval`, `/api/v1/approvals/*`, WebSocket push notifications back to active shopkeeper voice session, and full SaaS dashboard UI tabs/panels.
- **Verification**: End-to-end credit-breach voice command -> pending approval -> owner approve -> atomic commit -> shopkeeper notification.

### Slice 5 — Benchmark Suite, Polish & Cloud Run Readiness
**Goal**: Reproducible 25-utterance Hindi/Hinglish evaluation (clean + market noise) writing CSV metrics, Dockerfiles, and README/demo script.
- Run benchmark script, record real measured P50/P95 latencies, accuracy, automation rate, time saved vs manual baseline, and token/audio cost calculation from observed usage.
- Verify no hardcoded mock numbers, clean responsive UI, and passing test suite.
