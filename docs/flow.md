# Operational Workflows — Khata Voice

## 1. Normal Combined Credit + Inventory Flow (with Read-Back & Confirmation)

```mermaid
flowchart TD
    A[Shopkeeper: 'Ramesh Sharma ka 500 udhaar aur 5 Maggi likh do'] --> B[search_customer + search_product]
    B --> C[check_inventory & get_customer_balance]
    C --> D[prepare_transaction -> pending_id + version=1]
    D --> E[Agent spoken read-back in Hindi/Hinglish]
    E --> F{Shopkeeper confirms?}
    F -->|Yes: 'Haan, pakka kar do'| G[confirm_transaction]
    G --> H{Credit limit / policy OK?}
    H -->|Yes| I[execute_transaction - Atomic Firestore Tx]
    I --> J[Update customer balance + stock + ledger + audit + low-stock check]
    J --> K[Spoken receipt + Dashboard refresh]
```

## 2. Mid-Sentence & Post-Readback Correction Flow

Example: *"Ramesh ka 500 udhaar likh do... nahi, 800 kar do aur 10 Maggi stock se kam kar do."*

1. **Mid-utterance correction**: Gemini Live processes natural speech and calls `prepare_transaction` with the corrected parameters (`amount_paise = 80000`, `items = [{Maggi, -10}]`).
2. **Post-draft correction**: If the shopkeeper corrects *after* a `pending_id` (e.g., `version = 1`) was already prepared or even confirmed:
   - Calling `prepare_transaction` with `pending_id` (or superseding the active session draft) **increments `version` to `2`**, sets `status = AWAITING_CONFIRMATION`, and **clears `confirmed_at` / `confirmed_by`**.
   - Any attempt to call `execute_transaction` with stale `version = 1` fails validation (`STALE_VERSION`).
   - Agent performs a fresh read-back for `version = 2` and requires fresh explicit confirmation.

## 3. Exception Flows

### 3.1 Duplicate Customer Name
1. `search_customer("Ramesh")` returns 2+ matches (e.g., *Ramesh Kirana (98xx12)*, *Ramesh Tailor (98xx45)*).
2. Tool returns `status = "AMBIGUOUS"` with candidate list.
3. Agent asks in Hindi/Hinglish which Ramesh is meant before calling `prepare_transaction`.

### 3.2 Negative Inventory Prevention
1. `check_inventory` / `prepare_transaction` sees `requested_qty > current_stock`.
2. Backend rejects preparation with `INSUFFICIENT_STOCK` (`available_qty`, `requested_qty`).
3. Agent informs shopkeeper of available stock and asks how to proceed.

### 3.3 Barge-In Interruption & Cancelled Tool Calls
1. Shopkeeper speaks while Gemini is playing audio -> Gemini emits `server_content.interrupted = true`.
2. Backend sends `{"type": "interrupted"}` over WebSocket; frontend immediately clears queued PCM buffers.
3. If Gemini emits `tool_call_cancellation` for unexecuted calls, backend skips them and records `TOOL_CANCELED` in `action_logs`.
4. **Safety guarantee**: If `execute_transaction` already committed before interruption, it is **not** silently rolled back; `get_transaction_status` reports `COMMITTED` and the user can invoke undo.

## 4. Human-in-the-Loop (HITL) Approval Flow

```mermaid
sequenceDiagram
    participant S as Shopkeeper (Voice)
    participant B as Backend Services
    participant O as Owner (Dashboard / Optional WhatsApp)

    S->>B: confirm_transaction(pending_id, version)
    B->>B: Detect balance + amount > credit_limit
    B-->>S: Status = REQUIRES_APPROVAL (do NOT execute)
    S->>B: request_approval(pending_id, version, reason)
    B-->>O: Approval appears in Dashboard Queue (status=PENDING)
    Note over S: Agent tells shopkeeper approval is requested from owner

    alt Owner Approves
        O->>B: POST /api/v1/approvals/{approval_id}/approve
        B->>B: Revalidate stock >= qty & pending not expired/superseded
        alt Revalidation passes
            B->>B: Atomic execute_transaction (credit + stock + ledger + audit)
            B-->>S: WS event approval_resolved (APPROVED & COMMITTED)
        else Revalidation fails (e.g., stock ran out)
            B-->>O: 409 Conflict (condition changed)
            B-->>S: WS event approval_resolved (FAILED_REVALIDATION)
        end
    else Owner Rejects
        O->>B: POST /api/v1/approvals/{approval_id}/reject
        B-->>S: WS event approval_resolved (REJECTED)
    end
```

## 5. Undo / Compensating Transaction Flow
1. Shopkeeper says: *"Pichla transaction wapas le lo"* / *"Undo last transaction"* (or clicks Undo in Dashboard).
2. Agent resolves `transaction_id` (from latest session transaction or `get_transaction_status`) and confirms undo intent if ambiguous.
3. `undo_transaction(transaction_id, reason)` runs an atomic Firestore transaction:
   - Verifies original transaction exists, `status == "COMMITTED"`, and `reversed_by_tx_id is None`.
   - Creates a **new** compensating document in `transactions` (`type = "REVERSAL"`, `reverses_tx_id = transaction_id`).
   - Reverses customer `balance_paise` delta (`-credit_delta_paise`) and inventory `stock_qty` delta (`-qty_delta`).
   - Marks original transaction `status = "REVERSED"`, `reversed_by_tx_id = reversal_tx_id`.
   - Re-evaluates `reorder_alerts` and appends immutable `action_logs` entries.
4. Original transaction document is preserved permanently for auditability.
