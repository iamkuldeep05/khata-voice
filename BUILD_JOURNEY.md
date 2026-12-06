# Build Journey — Khata Voice

**Event:** Build with Google Gemini — *Shape What's Next* (Voice-Driven Agentic Workflow Automation)  
**Team:** ONEPIXEL (Solo Build by **Kuldeep Singh**)  
**Live Prototype:** https://khata-voice-frontend-388860934458.asia-south1.run.app *(Reviewer login credentials are in the submitted Prototype Deck PDF)*  
**Repository:** https://github.com/iamkuldeep05/khata-voice

---

## 1. Why I Built Khata Voice

At busy Indian kirana stores and small distributor counters, shopkeepers juggle customer queues while speaking naturally in **Hindi, Hinglish, and Tamil**. Traditional khata and billing apps force multi-screen tapping and English navigation, so entries often get postponed or scribbled on paper—leading to missed *udhaar* (credit) recoveries and inaccurate stock counts.

As a solo builder under Team **ONEPIXEL**, I wanted to build an agent that **acts transactionally on spoken intent in real time** rather than merely transcribing voice notes.

---

## 2. How the Project Developed (Step by Step)

### Phase 1: Real-Time Audio + Controlled 11-Tool Agent Architecture
I connected a browser Web Audio client to **Gemini Live API (`gemini-3.8-live`) on Vertex AI** via a **FastAPI WebSocket** proxy (`google-genai==3.7.0`), backed by **Cloud Firestore**.

Instead of trusting free-form model output with ledger math, I enforced a typed 11-tool boundary (`search_customer`, `get_customer_balance`, `search_product`, `check_inventory`, `prepare_transaction`, `confirm_transaction`, `request_approval`, `execute_transaction`, `get_transaction_status`, `undo_transaction`, `send_whatsapp_hisaab`) with integer-paise storage and versioned draft invalidation:
- When a shopkeeper corrects themselves mid-sentence (*"Anil Sharma ka 500 udhaar likh do... nahi, 800 likh do, aur 2 Maggi kam kar do"*), the draft increments cleanly so stale values can never double-commit.
- Ambiguous names (e.g., *Ramesh Gupta* vs. *Ramesh Verma*) trigger clarification before any write.
- High-value credit entries pause and escalate to the **Owner Approval Queue**, and every commit supports one-tap or spoken compensating **Undo**.

### Phase 2: Debugging Real-World Streaming & Database Issues
Building this end-to-end surfaced several subtle production bugs that shaped the final design:
1. **Firestore Read-After-Write Errors:** Early multi-step commits updating customer balance, product stock, reorder alerts, and audit logs inside `@firestore.transactional` failed when reads ran after writes. Refactoring every transaction helper so all document reads execute strictly before writes eliminated failures under concurrency.
2. **Browser Audio Gaps & Barge-In Stutter:** Scheduling discrete Web Audio `BufferSource` chunks caused audible seams during streaming responses. Replacing that with a custom **`AudioWorklet` 24 kHz ring buffer** (`40 ms` jitter pre-buffer plus instant flush on `interrupted`) gave smooth playback and responsive barge-in.
3. **Mid-Session AI Voice Drift:** During multilingual tests across Hindi and Tamil switches, Gemini Live occasionally shifted voice timbre. Locking `voice_name="Aoede"`, `temperature=0.4`, `enable_affective_dialog=False`, and explicit VAD timing (`silence_duration_ms=500`, `prefix_padding_ms=150`) stabilized the voice across languages.
4. **Chat Auto-Scroll Pulling the Whole Page:** Using `scrollIntoView()` on streamed transcript chunks scrolled ancestor containers and dragged the entire browser page down during AI responses. Switching to `container.scrollTop = container.scrollHeight` scoped scrolling strictly inside the chat panel.

### Phase 3: Production Hardening & Scope Discipline on Google Cloud
To keep the prototype safe for public judging while respecting hackathon cloud credits:
- Deployed decoupled **Cloud Run** services in `asia-south1` (`--timeout=3600` and `--session-affinity` on the backend WebSocket service).
- Added **HS256 JWT role-based authentication** (`OWNER` vs. `OPERATOR`) backed by **Google Cloud Secret Manager**, protecting live AI endpoints and separating staff execution from owner approvals/reversals.
- Kept external customer WhatsApp *hisaab* delivery as an in-app demo receipt (`DemoWhatsAppChannel`) rather than spending hackathon credits on external messaging gateways.
- Excluded local pitch/prototype PDFs containing reviewer credentials via `.gitignore` and rotated Cloud Run Secret Manager credentials cleanly.

---

## 3. What I Measured & Learned (70 Gemini Live Evaluations)

Rather than guessing performance, I built a reproducible benchmark pipeline (`scripts/generate_benchmark_audio.py` and `scripts/run_benchmark.py`) evaluating **35 clean turns** and **35 noisy turns (12 dB SNR background market noise)** across **Hindi (4)**, **Hinglish (21)**, and **Tamil (10)**:

| Condition | Turns | P50 Latency | P95 Latency | Complete Tx Accuracy | Correction Accuracy | Avg Cost / Tx (Est.) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Clean** | 35 | 1,495.4 ms | 1,751.7 ms | **100.0%** | **100.0%** | $0.011233 |
| **Noisy (12 dB SNR)** | 35 | 1,434.5 ms | 1,651.8 ms | **88.6%** | **66.7%** | $0.011093 |

- **By Language (Clean):** Hindi `100.0%`, Hinglish `100.0%`, Tamil `100.0%`.
- **By Language (12 dB Noise):** Hindi `100.0%`, Hinglish `90.5%`, Tamil `80.0%`.
- **Efficiency & Safeguards:** `25` duplicate attempts prevented cleanly (`24` noisy), `17.82 s` average time saved cleanly vs. manual entry baseline, and `71.4%` autonomous completion rate (`11.4%` routed to Owner HITL).

### Key Takeaway
Building Khata Voice solo showed me that reliable agentic voice products depend far less on long prompts and far more on deterministic systems engineering: **reads-before-writes transactions, versioned draft state, ring-buffered Web Audio streaming, role-gated HITL approvals, and honest noise-condition benchmarking** so you know exactly where acoustic tuning is needed next (noisy Tamil recognition).
