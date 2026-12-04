# Firestore Database Design — Khata Voice

## 1. Configuration & Conventions
- **Database**: `(default)` (Standard edition, region `asia-south1`, project `khata-voice-516709`).
- **Monetary Representation**: All monetary fields use **integer paise** (`_paise` suffix, e.g., `₹500.00 = 50000`).
- **Timestamps**: UTC ISO-8601 / Firestore `SERVER_TIMESTAMP`.
- **Default Demo Store**: `store_id = "store_sharma_kirana"` for single-store prototype routing while remaining schema-ready for multi-store isolation.

## 2. Collections & Document Schemas

### 2.1 `stores`
| Field | Type | Notes |
| :--- | :--- | :--- |
| `store_id` (doc ID) | string | e.g. `store_sharma_kirana` |
| `name` | string | `"Sharma Kirana & General Store"` |
| `owner_user_id` | string | FK -> `users.user_id` |
| `currency` | string | `"INR"` |
| `default_credit_limit_paise` | int | Default `500000` (₹5,000) |
| `pending_ttl_seconds` | int | Default `300` |
| `created_at` | timestamp | Server timestamp |

### 2.2 `users`
| Field | Type | Notes |
| :--- | :--- | :--- |
| `user_id` (doc ID) | string | e.g. `user_owner_1`, `user_staff_1` |
| `store_id` | string | Indexed |
| `name` | string | Display name |
| `role` | string | `"OWNER"` \| `"OPERATOR"` |
| `phone` | string | Optional contact / WhatsApp channel target |
| `is_active` | bool | Default `true` |

### 2.3 `customers`
| Field | Type | Notes |
| :--- | :--- | :--- |
| `customer_id` (doc ID) | string | e.g. `cust_ramesh_01` |
| `store_id` | string | Indexed |
| `name` | string | Full name (e.g. `"Ramesh Gupta"`) |
| `name_lower` | string | Lowercase search key |
| `aliases` | array[string] | Phonetic/Hinglish variants |
| `phone` | string | Synthetic phone (`"+919800000001"`) |
| `locality` | string | Disambiguation hint (e.g. `"Gali No. 3"`) |
| `balance_paise` | int | Current outstanding udhaar (`>= 0`) |
| `credit_limit_paise` | int | Policy ceiling before HITL approval |
| `updated_at` | timestamp | Last balance mutation |

### 2.4 `inventory`
| Field | Type | Notes |
| :--- | :--- | :--- |
| `product_id` (doc ID) | string | e.g. `prod_maggi_70g` |
| `store_id` | string | Indexed |
| `sku` | string | Unique per store |
| `name` | string | `"Maggi Masala Noodles 70g"` |
| `name_lower` | string | Lowercase search key |
| `aliases` | array[string] | `["maggi", "maggie", "मैगी"]` |
| `unit` | string | `"packet"`, `"kg"`, `"litre"`, `"piece"` |
| `unit_price_paise` | int | Unit price in paise |
| `stock_qty` | int | Non-negative integer quantity (`>= 0`) |
| `reorder_threshold` | int | Low-stock alert trigger |
| `updated_at` | timestamp | Last stock mutation |

### 2.5 `pending_transactions`
| Field | Type | Notes |
| :--- | :--- | :--- |
| `pending_id` (doc ID) | string | UUID |
| `store_id` | string | Store scope |
| `session_id` | string | Originating voice session |
| `version` | int | Incremented on every correction (`1, 2, ...`) |
| `idempotency_key` | string | Unique per `(pending_id, version)` |
| `customer_id` | string | Optional if inventory-only |
| `customer_name` | string | Denormalized snapshot |
| `credit_delta_paise` | int | Positive = udhaar added, negative = payment received |
| `items` | array[map] | `[{product_id, product_name, qty_delta, unit_price_paise}]` (`qty_delta < 0` for sale) |
| `status` | string | `AWAITING_CONFIRMATION` \| `CONFIRMED` \| `PENDING_APPROVAL` \| `APPROVED` \| `REJECTED` \| `EXECUTED` \| `SUPERSEDED` \| `EXPIRED` |
| `requires_approval` | bool | True if policy/credit limit breached |
| `approval_id` | string \| null | Linked approval doc |
| `confirmed_at` | timestamp \| null | Cleared whenever `version` increments |
| `executed_tx_id` | string \| null | Set once committed |
| `expires_at` | timestamp | TTL enforcement |
| `created_at` / `updated_at` | timestamp | Audit timestamps |

### 2.6 `transactions` (Immutable Ledger)
| Field | Type | Notes |
| :--- | :--- | :--- |
| `tx_id` (doc ID) | string | UUID |
| `store_id` | string | Indexed |
| `pending_id` | string \| null | Source pending tx |
| `idempotency_key` | string | Unique guard against duplicate commits |
| `type` | string | `"SALE_CREDIT"` \| `"PAYMENT"` \| `"STOCK_ADJUSTMENT"` \| `"REVERSAL"` |
| `customer_id` | string \| null | Linked customer |
| `customer_name` | string \| null | Snapshot |
| `credit_delta_paise` | int | Net balance change |
| `balance_after_paise` | int \| null | Post-tx balance snapshot |
| `items` | array[map] | `[{product_id, product_name, qty_delta, stock_after}]` |
| `status` | string | `"COMMITTED"` \| `"REVERSED"` |
| `reverses_tx_id` | string \| null | Present on `REVERSAL` docs |
| `reversed_by_tx_id` | string \| null | Set on original when reversed |
| `approved_by` | string \| null | Owner user ID if HITL approved |
| `session_id` | string | Originating session |
| `created_at` | timestamp | Immutable creation timestamp |

### 2.7 `approvals`
| Field | Type | Notes |
| :--- | :--- | :--- |
| `approval_id` (doc ID) | string | UUID |
| `store_id` | string | Indexed |
| `pending_id` | string | Target pending tx |
| `pending_version` | int | Exact version approved/rejected |
| `customer_id` | string | Snapshot |
| `customer_name` | string | Snapshot |
| `current_balance_paise` | int | Balance at request time |
| `credit_limit_paise` | int | Limit at request time |
| `requested_credit_paise` | int | Proposed addition |
| `reason` | string | e.g. `"CREDIT_LIMIT_EXCEEDED"` |
| `status` | string | `"PENDING"` \| `"APPROVED"` \| `"REJECTED"` \| `"FAILED_REVALIDATION"` |
| `channel` | string | `"WEB"` \| `"WHATSAPP"` |
| `decided_by` | string \| null | Owner user ID |
| `decision_note` | string \| null | Optional note |
| `created_at` / `decided_at` | timestamp | Audit timestamps |

### 2.8 `action_logs` (Immutable Audit Trail)
| Field | Type | Notes |
| :--- | :--- | :--- |
| `log_id` (doc ID) | string | UUID |
| `store_id` | string | Indexed |
| `session_id` | string \| null | Voice session |
| `event_type` | string | `TOOL_CALL`, `TOOL_CANCELED`, `TX_PREPARED`, `TX_CONFIRMED`, `APPROVAL_REQUESTED`, `APPROVAL_DECIDED`, `TX_COMMITTED`, `TX_REVERSED`, `ALERT_CREATED`, `ERROR` |
| `actor` | string | `"AGENT"` \| `"SHOPKEEPER"` \| `"OWNER"` \| `"SYSTEM"` |
| `summary` | string | Human-readable timeline summary |
| `metadata` | map | Structured IDs, latencies, amounts |
| `created_at` | timestamp | Server timestamp |

### 2.9 `reorder_alerts`
| Field | Type | Notes |
| :--- | :--- | :--- |
| `alert_id` (doc ID) | string | Deterministic `${store_id}_${product_id}` or UUID |
| `store_id` | string | Indexed |
| `product_id` | string | Linked inventory item |
| `product_name` | string | Snapshot |
| `stock_qty` | int | Current stock |
| `reorder_threshold` | int | Configured threshold |
| `status` | string | `"OPEN"` \| `"ACKNOWLEDGED"` \| `"RESOLVED"` |
| `created_at` / `updated_at` | timestamp | Timestamps |

### 2.10 `sessions`
| Field | Type | Notes |
| :--- | :--- | :--- |
| `session_id` (doc ID) | string | UUID |
| `store_id` | string | Store scope |
| `operator_user_id` | string | Active shopkeeper |
| `status` | string | `"ACTIVE"` \| `"CLOSED"` \| `"ERROR"` |
| `active_pending_id` | string \| null | Current draft pointer |
| `last_committed_tx_id` | string \| null | Quick undo target |
| `started_at` / `ended_at` | timestamp | Lifecycle |

### 2.11 `metrics`
| Field | Type | Notes |
| :--- | :--- | :--- |
| `metric_id` (doc ID) | string | UUID |
| `store_id` | string | Store scope |
| `session_id` | string | Session ID |
| `turn_index` | int | Turn number |
| `first_audio_latency_ms` | float | Measured end-of-speech / trigger to first audio byte |
| `tool_latency_ms` | float \| null | Backend tool execution duration |
| `interrupted` | bool | Whether turn was interrupted |
| `created_at` | timestamp | Timestamp |

## 3. Indexes & Atomicity Strategy
- **Composite Indexes**:
  - `transactions`: `(store_id ASC, created_at DESC)` and `(store_id ASC, customer_id ASC, created_at DESC)`
  - `approvals`: `(store_id ASC, status ASC, created_at DESC)`
  - `action_logs`: `(store_id ASC, created_at DESC)`
  - `reorder_alerts`: `(store_id ASC, status ASC, updated_at DESC)`
  - `metrics`: `(store_id ASC, created_at DESC)`
- **Firestore Transaction Rules**:
  1. Read `pending_transactions/{pending_id}`, target `customers/{customer_id}`, and all `inventory/{product_id}` documents *before* any writes.
  2. Re-verify `status`, `version`, `idempotency_key` (`transactions.where("idempotency_key", "==", ...)`), `stock_qty + qty_delta >= 0`, and credit limit / approval status.
  3. Perform all updates (`pending_transactions`, `customers`, `inventory`, `transactions`, `reorder_alerts`, `action_logs`, `sessions`) atomically within the same Firestore transaction block.
