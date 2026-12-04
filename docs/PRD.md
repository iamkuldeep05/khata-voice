# Product Requirements Document (PRD) — Khata Voice

## 1. Functional Requirements & Acceptance Criteria

### 1.1 Real-Time Voice Assistant
- **FR-V1 Bidirectional Streaming**: Stream 16 kHz mono signed 16-bit LE PCM from browser `AudioWorklet` to FastAPI WebSocket and play back 24 kHz mono PCM from Gemini Live (`Aoede` voice).
  - *Acceptance*: Active voice session connects, streams audio continuously across multiple turns, and displays connection state (`disconnected`, `connecting`, `connected`, `reconnecting`, `error`).
- **FR-V2 Hindi / English / Hinglish & Corrections**: Understand natural code-switched utterances including mid-sentence self-corrections (e.g., *"Ramesh ka 500 udhaar likh do... nahi, 800 kar do aur 10 Maggi stock se kam kar do"*).
  - *Acceptance*: `prepare_transaction` reflects only the corrected values (₹800 credit + 10 Maggi stock deduction) and invalidates any earlier draft.
- **FR-V3 Barge-in & Interruption**: Immediately stop playback when the user interrupts mid-response.
  - *Acceptance*: On Gemini `interrupted` event, frontend flushes queued AudioWorklet/WebAudio playback within one render/audio frame and logs interruption event.
- **FR-V4 Transcriptions & Latency**: Display real-time input and output transcriptions and visible turn latency (end-of-speech / turn trigger to first audio byte).
  - *Acceptance*: UI renders user + assistant transcript bubbles and per-turn latency in milliseconds.
- **FR-V5 Graceful Reconnection & Error Handling**: Surface clear error banners and allow one-click reconnect without orphaned sessions.

### 1.2 Customer Credit Management
- **FR-C1 Search & Disambiguation**: Search customers by name/phone/alias. If multiple customers match (e.g., two "Ramesh" records), return all candidates with distinguishing attributes (phone suffix, locality, current balance) and ask the shopkeeper to disambiguate before preparing a transaction.
- **FR-C2 Balance & Credit Limit**: Retrieve current outstanding balance (`balance_paise`) and `credit_limit_paise`.
- **FR-C3 Amount Validation**: Reject zero, negative, or malformed amounts. All money is stored as integer paise.
- **FR-C4 Credit-Limit Breach Detection**: If `balance_paise + new_credit_paise > credit_limit_paise`, require owner approval before execution.

### 1.3 Inventory Management
- **FR-I1 Product Search & Stock Check**: Search products by name/alias/SKU and validate unit and available stock.
- **FR-I2 Stock Mutations & Negative-Stock Guard**: Support stock decrease (sale/issue) and increase (restock). Reject any decrease that would make `stock_qty < 0`.
- **FR-I3 Low-Stock & Reorder Alerts**: Whenever post-transaction `stock_qty <= reorder_threshold`, automatically create/update an active alert in `reorder_alerts`.

### 1.4 Transaction Safety & Undo
- **FR-T1 Pending Transaction State Machine**: `prepare_transaction` creates a `pending_transactions` record with unique `pending_id`, `version`, `idempotency_key`, and `status = AWAITING_CONFIRMATION`.
- **FR-T2 Spoken Read-Back**: Agent reads back customer name, amount, items/quantities, and resulting balance/stock before requesting confirmation.
- **FR-T3 Correction Invalidation**: Modifying a draft increments `version` (or supersedes prior draft as `SUPERSEDED`), clearing any prior confirmation flag.
- **FR-T4 Backend-Validated Confirmation & Execution**: `confirm_transaction` sets `status = CONFIRMED` (or `PENDING_APPROVAL` if policy breached). `execute_transaction` refuses execution unless `status == CONFIRMED`, `version` matches, and idempotency check passes.
- **FR-T5 Atomic Execution**: Combined customer credit update + inventory stock update + ledger/audit/alert writes execute inside a single Firestore `@firestore.transactional` unit.
- **FR-T6 Undo via Compensating Transaction**: `undo_transaction` verifies the target transaction is `COMMITTED` and not already reversed, then atomically writes a compensating `REVERSAL` transaction restoring credit and inventory while marking the original transaction `REVERSED`.

### 1.5 Human-in-the-Loop (HITL) Approval
- **FR-A1 Approval Creation**: `request_approval` creates an `approvals` document (`status = PENDING`) linked to `pending_id` and `version`, and logs an action event.
- **FR-A2 Owner Dashboard Queue**: Owner views pending approvals with customer, current balance, credit limit, requested amount, and breach delta.
- **FR-A3 Approve / Reject & Revalidation**: Approving triggers backend revalidation (stock still sufficient, pending transaction not expired/superseded) before atomic execution; rejecting marks both approval and pending transaction `REJECTED` and notifies the shopkeeper via session event / UI.
- **FR-A4 Optional WhatsApp Channel**: Abstract notification adapter (`NotificationChannel`) so web dashboard works standalone and WhatsApp webhook/messages can plug in cleanly.

### 1.6 Operations Dashboard
Real-time data fetched from backend REST APIs (plus live refresh on WebSocket transaction/approval events):
1. **Business Overview**: Total outstanding credit, daily credit volume, low-stock count, pending approvals count, average voice latency.
2. **Customer Credit & Ledger**: Searchable customer list + individual customer transaction ledger.
3. **Inventory & Reorder Alerts**: Product stock table, low-stock badges, active reorder alerts with acknowledge/restock action.
4. **Transaction History**: Immutable ledger with status (`COMMITTED`, `REVERSED`, `REVERSAL`) and one-click UI Undo (matching voice undo).
5. **Approval Queue**: Pending/resolved approvals with Approve/Reject controls.
6. **Agent Action Timeline**: Chronological trace of tool calls, validations, confirmations, approvals, and commits.
7. **Latency & Performance Metrics**: Live session P50/P95 latency and turn counts from `metrics`.

## 2. Non-Functional Requirements
- **NFR-1 Security**: Use GCP ADC / IAM service accounts; no client-side secrets; strict Pydantic input validation; CORS restricted to configured frontend origin.
- **NFR-2 Reliability**: Idempotency keys on `execute_transaction`; concurrency-safe Firestore transactions; graceful WebSocket close/cleanup of Gemini sessions.
- **NFR-3 UX Quality**: Minimal, high-contrast SaaS interface suitable for desktop and mobile shop counters; zero unnecessary gradients; explicit loading, empty, success, and error states.
