# API & WebSocket Contracts — Khata Voice

Base HTTP URL (local): `http://127.0.0.1:8000`
Base WebSocket URL (local): `ws://127.0.0.1:8000`

## 1. WebSocket Contract: `WS /ws/voice/{session_id}?token=<jwt>`

Requires a valid Bearer JWT issued by `POST /api/v1/auth/login` (passed via `token` query param or `Authorization: Bearer <token>` header). Unauthenticated connections are closed with code `4401`.

### 1.1 Audio Binary Frames
- **Client → Server**: Raw binary frame containing mono, signed 16-bit little-endian PCM at `16,000 Hz` (`audio/pcm;rate=16000`).
- **Server → Client**: Raw binary frame containing mono, signed 16-bit little-endian PCM at `24,000 Hz`.

### 1.2 Client → Server JSON Text Frames
```json
{ "type": "start", "store_id": "store_sharma_kirana" }
{ "type": "text_input", "text": "Ramesh ka 500 udhaar likh do" }
{ "type": "audio_stream_end" }
{ "type": "ping", "ts": 1733300000000 }
```

### 1.3 Server → Client JSON Text Frames
```json
{ "type": "session_status", "session_id": "...", "status": "connecting|connected|reconnecting|closed|error", "detail": "..." }
{ "type": "input_transcript", "text": "...", "finished": true }
{ "type": "output_transcript", "text": "...", "finished": false }
{ "type": "interrupted", "reason": "user_barge_in" }
{ "type": "turn_complete", "turn_index": 1 }
{ "type": "latency", "turn_index": 1, "first_audio_ms": 420.5 }
{ "type": "tool_event", "tool": "prepare_transaction", "status": "started|completed|canceled|error", "payload": {} }
{ "type": "pending_tx", "pending_tx": {} }
{ "type": "state_sync", "scope": "transactions|approvals|inventory|customers" }
{ "type": "error", "code": "GEMINI_ERROR", "message": "..." }
{ "type": "pong", "ts": 1733300000000 }
```

## 2. REST Endpoints (`/api/v1`)

### Health & Authentication
- `GET /health` → `{"status": "ok", "service": "khata-voice", "model": "gemini-3.8-live"}`
- `POST /api/v1/auth/login` → Body `{"username": "owner", "password": "..."}` → returns `{"access_token": "...", "user": {...}}`
- `GET /api/v1/auth/me` → Returns current authenticated user & role (`OWNER` or `OPERATOR`)

All `/api/v1/*` operational endpoints require `Authorization: Bearer <token>`. Approval decisions (`/approvals/*/approve`, `/approvals/*/reject`) and `/dev/seed` require the `OWNER` role.

### Dashboard Overview
- `GET /api/v1/dashboard/overview?store_id=store_sharma_kirana`
  - Returns total outstanding credit (`paise`), today's transaction count & credit volume, open low-stock alert count, pending approvals count, and P50/P95 voice latency (`ms`).

### Customers & Ledger
- `GET /api/v1/customers?store_id=...&q=...`
- `GET /api/v1/customers/{customer_id}/ledger?store_id=...`

### Inventory & Reorder Alerts
- `GET /api/v1/inventory?store_id=...&q=...`
- `GET /api/v1/alerts?store_id=...&status=OPEN`
- `POST /api/v1/alerts/{alert_id}/acknowledge`

### Transactions & Undo
- `GET /api/v1/transactions?store_id=...&limit=50`
- `POST /api/v1/transactions/{tx_id}/undo`
  - Body: `{"reason": "Owner/shopkeeper requested undo"}`
  - Returns compensating reversal transaction.

### Approvals (HITL)
- `GET /api/v1/approvals?store_id=...&status=PENDING`
- `POST /api/v1/approvals/{approval_id}/approve`
  - Body: `{"decided_by": "user_owner_1", "note": "Approved for regular customer"}`
  - Revalidates stock & pending version, then executes atomic transaction.
- `POST /api/v1/approvals/{approval_id}/reject`
  - Body: `{"decided_by": "user_owner_1", "note": "Clear previous balance first"}`

### Action Timeline & Metrics
- `GET /api/v1/action-logs?store_id=...&limit=100`
- `GET /api/v1/metrics?store_id=...&limit=100`

### Demo Seed (Protected by dev/demo flag)
- `POST /api/v1/dev/seed` (idempotent synthetic kirana dataset loader for `store_sharma_kirana`)

## 3. Controlled Agent Tool Contracts (10 Tools)
1. `search_customer(query: str)`
2. `get_customer_balance(customer_id: str)`
3. `search_product(query: str)`
4. `check_inventory(product_id: str, requested_qty: int = 0)`
5. `prepare_transaction(customer_id: str | None, credit_delta_paise: int, items: list[{product_id, qty_delta}], pending_id: str | None = None)`
6. `confirm_transaction(pending_id: str, version: int)`
7. `request_approval(pending_id: str, version: int, reason: str)`
8. `execute_transaction(pending_id: str, version: int, idempotency_key: str)`
9. `get_transaction_status(transaction_id: str | None = None, pending_id: str | None = None)`
10. `undo_transaction(transaction_id: str, reason: str)`
11. `send_whatsapp_hisaab(customer_id: str, phone_override: str | None = None)`
