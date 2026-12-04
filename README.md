# Khata Voice

**Khata Voice** is a real-time, voice-driven agentic workflow platform for Indian *kirana* stores and small distributors, built for the **Build with Gemini: Voice & Conversational AI Challenge**.

Shopkeepers manage customer credit (*udhaar*), inventory, stock alerts, human-in-the-loop (HITL) owner approvals, and compensating undo using natural **Hindi, English, and Hinglish** voice commands over native bidirectional audio (`gemini-3.8-live`, voice `Aoede`).

---

## Key Capabilities
- **Real-Time Native Voice**: Browser `AudioWorklet` streams `16 kHz` mono signed 16-bit LE PCM to FastAPI WebSocket (`/ws/voice/{session_id}`) and plays back `24 kHz` PCM from Gemini Live with instant barge-in playback queue cancellation.
- **Mid-Sentence Corrections & Read-Back Gate**: Spoken corrections supersede or increment `pending_transactions` versions, clearing prior confirmations until the shopkeeper re-confirms the spoken read-back.
- **Controlled 10-Tool Backend**: Gemini never accesses Firestore directly. All reads, preparations, confirmations, approvals, atomic executions, and compensating reversals pass through validated FastAPI/Pydantic services.
- **Atomic Credit + Inventory + Alerts**: Combined customer balance updates, inventory deductions, negative-stock guards, immutable ledger records, audit logs, and low-stock reorder alerts execute inside a single Firestore transaction (monetary amounts stored as integer paise).
- **Human-in-the-Loop (HITL) Owner Approval**: Credit-limit breaches pause execution, create an `approvals` record in the Owner Dashboard (with optional WhatsApp webhook notification), revalidate stock/version on approval, commit atomically, and push real-time resolution notices back to the shopkeeper's active voice session.
- **Compensating Undo**: Voice and UI undo create immutable `REVERSAL` transactions while marking originals `REVERSED`.

---

## Project Structure
- [CLAUDE.md](CLAUDE.md) — Master engineering guide and invariants
- [docs/](docs/) — `BRD.md`, `PRD.md`, `architecture.md`, `flow.md`, `database.md`, `api.md`, `implementation.md`, `benchmark.md`
- `backend/` — FastAPI app, Gemini Live bridge, 10-tool executor, Firestore repositories, transactional services, and Pytest suite
- `frontend/` — Next.js App Router, Tailwind CSS, AudioWorklet capture/playback, Voice Console, and Operations Dashboard
- `scripts/` — Preserved GCP smoke tests (`test_gemini_live.py`, `test_firestore.py`) and benchmark generator/runner
- `benchmarks/` — 25 Hindi/Hinglish utterances and measured CSV results

---

## Local Development

### Prerequisites
- Google Cloud Application Default Credentials (`gcloud auth application-default login`) for project `khata-voice-516709`
- Python 3.11 (`backend/.venv` already configured)
- Node.js 22+

### 1. Start Backend (FastAPI)
```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 2. Start Frontend (Next.js)
```powershell
cd frontend
npm run dev
```
Open `http://localhost:3000`. If the demo store is empty, click **Load Demo Store Data** (or `POST /api/v1/dev/seed`).

---

## Verification & Benchmarks

### Run Backend Tests
```powershell
.\backend\.venv\Scripts\python.exe -m pytest -c backend/pyproject.toml backend/tests -v
```

### Run Preserved GCP Smoke Tests
```powershell
.\backend\.venv\Scripts\python.exe scripts/test_gemini_live.py
.\backend\.venv\Scripts\python.exe scripts/test_firestore.py
```

### Run Reproducible 25-Utterance Benchmark (Clean & Market Noise)
```powershell
.\backend\.venv\Scripts\python.exe scripts/generate_benchmark_audio.py
.\backend\.venv\Scripts\python.exe scripts/run_benchmark.py
```
Measured CSV outputs are written to `benchmarks/results/runs_clean.csv`, `benchmarks/results/runs_noisy.csv`, and `benchmarks/results/summary.csv`.

---

## Cloud Run Deployment
Dockerfiles are provided at `backend/Dockerfile` and `frontend/Dockerfile`. Deploy with an IAM service account holding Vertex AI User (`roles/aiplatform.user`) and Cloud Datastore User (`roles/datastore.user`) permissions, injecting any optional `WHATSAPP_WEBHOOK_URL` via Google Cloud Secret Manager.
