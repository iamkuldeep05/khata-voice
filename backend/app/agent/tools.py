import time
import uuid
from datetime import datetime, timezone
from typing import Any

from google.cloud import firestore
from google.genai import types

from app.repositories.customer_repo import CustomerRepository
from app.repositories.inventory_repo import InventoryRepository
from app.repositories.transaction_repo import TransactionRepository
from app.schemas.common import ActionEventType, ActorType
from app.services.approval_service import ApprovalService
from app.services.notifications import DemoWhatsAppChannel
from app.services.transaction_service import DomainError, TransactionService, _write_action_log


TOOL_DECLARATIONS: list[types.FunctionDeclaration] = [
    types.FunctionDeclaration(
        name="search_customer",
        description="Search customers by name, phone, or alias. Always check if multiple customers match before preparing a transaction.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Customer name, alias, or phone fragment."},
            },
            "required": ["query"],
        },
    ),
    types.FunctionDeclaration(
        name="get_customer_balance",
        description="Get a customer's current outstanding balance (in paise and rupees) and credit limit.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "customer_id": {"type": "string", "description": "Unique customer_id from search_customer."},
            },
            "required": ["customer_id"],
        },
    ),
    types.FunctionDeclaration(
        name="search_product",
        description="Search store inventory products by name, Hindi/Hinglish alias, or SKU.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Product name, alias, or SKU."},
            },
            "required": ["query"],
        },
    ),
    types.FunctionDeclaration(
        name="check_inventory",
        description="Check current stock quantity and whether requested deduction is available.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "product_id": {"type": "string", "description": "Unique product_id from search_product."},
                "requested_qty": {"type": "integer", "description": "Positive quantity requested to deduct/sell."},
            },
            "required": ["product_id"],
        },
    ),
    types.FunctionDeclaration(
        name="prepare_transaction",
        description=(
            "Create or update a pending transaction draft (does NOT commit to ledger). "
            "Use negative qty_delta to deduct stock (e.g., -10 for 10 Maggi sold) and positive qty_delta to restock. "
            "Use positive credit_delta_paise for udhaar added (e.g., Rs 800 = 80000 paise) and negative for payment received. "
            "If the user corrects details, pass the existing pending_id to increment version and invalidate prior confirmation."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "customer_id": {"type": ["string", "null"], "description": "Target customer_id, or null for stock-only adjustment."},
                "credit_delta_paise": {"type": "integer", "description": "Credit change in integer paise (1 INR = 100 paise)."},
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "product_id": {"type": "string"},
                            "qty_delta": {"type": "integer", "description": "Negative for stock deduction, positive for restock."},
                        },
                        "required": ["product_id", "qty_delta"],
                    },
                },
                "pending_id": {"type": ["string", "null"], "description": "Existing pending_id when correcting a draft."},
            },
            "required": ["credit_delta_paise", "items"],
        },
    ),
    types.FunctionDeclaration(
        name="confirm_transaction",
        description="Mark a prepared pending transaction as explicitly confirmed by the shopkeeper. Only call AFTER reading back details and receiving explicit user confirmation.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "pending_id": {"type": "string"},
                "version": {"type": "integer"},
            },
            "required": ["pending_id", "version"],
        },
    ),
    types.FunctionDeclaration(
        name="request_approval",
        description="Create a human-in-the-loop owner approval request when confirm_transaction returns REQUIRES_APPROVAL.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "pending_id": {"type": "string"},
                "version": {"type": "integer"},
                "reason": {"type": "string"},
            },
            "required": ["pending_id", "version", "reason"],
        },
    ),
    types.FunctionDeclaration(
        name="execute_transaction",
        description="Atomically commit a CONFIRMED pending transaction to Firestore customer balance, inventory, and ledger.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "pending_id": {"type": "string"},
                "version": {"type": "integer"},
                "idempotency_key": {"type": "string"},
            },
            "required": ["pending_id", "version", "idempotency_key"],
        },
    ),
    types.FunctionDeclaration(
        name="get_transaction_status",
        description="Check authoritative status of a committed or pending transaction in Firestore.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "transaction_id": {"type": ["string", "null"]},
                "pending_id": {"type": ["string", "null"]},
            },
        },
    ),
    types.FunctionDeclaration(
        name="undo_transaction",
        description="Reverse a previously committed transaction using an immutable compensating reversal transaction.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "transaction_id": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["transaction_id", "reason"],
        },
    ),
    types.FunctionDeclaration(
        name="send_whatsapp_hisaab",
        description=(
            "Send a customer's current khata hisaab (outstanding balance and recent transactions) via WhatsApp "
            "using either the customer's saved phone or a phone number spoken by the shopkeeper at runtime."
        ),
        parameters_json_schema={
            "type": "object",
            "properties": {
                "customer_id": {"type": "string", "description": "Unique customer_id from search_customer."},
                "phone_override": {
                    "type": ["string", "null"],
                    "description": "Optional runtime phone number spoken by the shopkeeper (e.g. '9876543210').",
                },
            },
            "required": ["customer_id"],
        },
    ),
]


class ToolExecutor:
    """Controlled dispatcher for the 10 Khata Voice backend tools."""

    def __init__(self, db: firestore.Client, store_id: str, session_id: str) -> None:
        self.db = db
        self.store_id = store_id
        self.session_id = session_id
        self.customers = CustomerRepository(db)
        self.inventory = InventoryRepository(db)
        self.transactions = TransactionRepository(db)
        self.tx_service = TransactionService(db)
        self.approval_service = ApprovalService(db)

    def execute(self, name: str, args: dict[str, Any]) -> tuple[dict[str, Any], float]:
        t0 = time.perf_counter()
        try:
            result = self._dispatch(name, args)
        except DomainError as exc:
            result = exc.to_dict()
        except Exception as exc:
            result = {
                "ok": False,
                "error_code": "INTERNAL_TOOL_ERROR",
                "message": str(exc),
            }
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        _write_action_log(
            None,
            self.db,
            store_id=self.store_id,
            session_id=self.session_id,
            event_type=ActionEventType.TOOL_CALL,
            actor=ActorType.AGENT,
            summary=f"Tool {name} -> {'OK' if result.get('ok') else result.get('error_code', 'FAIL')}",
            metadata={"tool": name, "latency_ms": latency_ms, "ok": bool(result.get("ok"))},
            now=datetime.now(timezone.utc),
        )
        return result, latency_ms

    def record_cancellation(self, tool_call_id: str) -> None:
        _write_action_log(
            None,
            self.db,
            store_id=self.store_id,
            session_id=self.session_id,
            event_type=ActionEventType.TOOL_CANCELED,
            actor=ActorType.SYSTEM,
            summary=f"Canceled pending tool call {tool_call_id} on user interruption.",
            metadata={"tool_call_id": tool_call_id},
            now=datetime.now(timezone.utc),
        )

    def _dispatch(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "search_customer":
            matches = self.customers.list_customers(self.store_id, query=str(args.get("query", "")))
            status = "FOUND" if len(matches) == 1 else ("AMBIGUOUS" if len(matches) > 1 else "NOT_FOUND")
            return {
                "ok": True,
                "status": status,
                "count": len(matches),
                "customers": [
                    {
                        "customer_id": c.customer_id,
                        "name": c.name,
                        "locality": c.locality,
                        "phone_last4": c.phone[-4:],
                        "balance_paise": c.balance_paise,
                        "balance_rupees": round(c.balance_paise / 100, 2),
                        "credit_limit_paise": c.credit_limit_paise,
                    }
                    for c in matches
                ],
            }

        if name == "get_customer_balance":
            cid = str(args.get("customer_id", ""))
            cust = self.customers.get_customer(cid)
            if not cust or cust.store_id != self.store_id:
                raise DomainError("CUSTOMER_NOT_FOUND", f"Customer '{cid}' not found.")
            return {
                "ok": True,
                "customer_id": cust.customer_id,
                "name": cust.name,
                "balance_paise": cust.balance_paise,
                "balance_rupees": round(cust.balance_paise / 100, 2),
                "credit_limit_paise": cust.credit_limit_paise,
                "credit_limit_rupees": round(cust.credit_limit_paise / 100, 2),
                "available_credit_paise": max(0, cust.credit_limit_paise - cust.balance_paise),
            }

        if name == "search_product":
            matches = self.inventory.list_inventory(self.store_id, query=str(args.get("query", "")))
            return {
                "ok": True,
                "count": len(matches),
                "products": [
                    {
                        "product_id": p.product_id,
                        "name": p.name,
                        "sku": p.sku,
                        "unit": p.unit,
                        "unit_price_paise": p.unit_price_paise,
                        "unit_price_rupees": round(p.unit_price_paise / 100, 2),
                        "stock_qty": p.stock_qty,
                        "reorder_threshold": p.reorder_threshold,
                    }
                    for p in matches
                ],
            }

        if name == "check_inventory":
            pid = str(args.get("product_id", ""))
            req = int(args.get("requested_qty") or 0)
            prod = self.inventory.get_product(pid)
            if not prod or prod.store_id != self.store_id:
                raise DomainError("PRODUCT_NOT_FOUND", f"Product '{pid}' not found.")
            return {
                "ok": True,
                "product_id": prod.product_id,
                "name": prod.name,
                "unit": prod.unit,
                "stock_qty": prod.stock_qty,
                "requested_qty": req,
                "sufficient": prod.stock_qty >= req,
                "low_stock": prod.stock_qty <= prod.reorder_threshold,
            }

        if name == "prepare_transaction":
            return self.tx_service.prepare_transaction(
                store_id=self.store_id,
                session_id=self.session_id,
                customer_id=args.get("customer_id"),
                credit_delta_paise=int(args.get("credit_delta_paise") or 0),
                items=list(args.get("items") or []),
                pending_id=args.get("pending_id"),
            )

        if name == "confirm_transaction":
            return self.tx_service.confirm_transaction(
                store_id=self.store_id,
                session_id=self.session_id,
                pending_id=str(args.get("pending_id", "")),
                version=int(args.get("version") or 0),
            )

        if name == "request_approval":
            return self.approval_service.request_approval(
                store_id=self.store_id,
                session_id=self.session_id,
                pending_id=str(args.get("pending_id", "")),
                version=int(args.get("version") or 0),
                reason=str(args.get("reason") or "Credit limit exceeded"),
            )

        if name == "execute_transaction":
            return self.tx_service.execute_transaction(
                store_id=self.store_id,
                session_id=self.session_id,
                pending_id=str(args.get("pending_id", "")),
                version=int(args.get("version") or 0),
                idempotency_key=str(args.get("idempotency_key", "")),
            )

        if name == "get_transaction_status":
            return self.tx_service.get_transaction_status(
                store_id=self.store_id,
                session_id=self.session_id,
                transaction_id=args.get("transaction_id"),
                pending_id=args.get("pending_id"),
            )

        if name == "undo_transaction":
            return self.tx_service.undo_transaction(
                store_id=self.store_id,
                session_id=self.session_id,
                transaction_id=str(args.get("transaction_id", "")),
                reason=str(args.get("reason") or "Shopkeeper requested undo"),
            )

        if name == "send_whatsapp_hisaab":
            cid = str(args.get("customer_id", ""))
            cust = self.customers.get_customer(cid)
            if not cust or cust.store_id != self.store_id:
                raise DomainError("CUSTOMER_NOT_FOUND", f"Customer '{cid}' not found.")

            phone_override = str(args.get("phone_override") or "").strip()
            target_phone = phone_override or (cust.phone or "").strip() or "Registered WhatsApp"

            recent_txs = [
                tx.model_dump(mode="json")
                for tx in self.transactions.list_transactions(
                    self.store_id, customer_id=cid, limit=5
                )
            ]
            channel = DemoWhatsAppChannel()
            return channel.send_customer_hisaab(
                customer_name=cust.name,
                balance_paise=cust.balance_paise,
                credit_limit_paise=cust.credit_limit_paise,
                recipient_phone=target_phone,
                recent_transactions=recent_txs,
            )

        raise DomainError("UNKNOWN_TOOL", f"Tool '{name}' is not in the controlled registry.")


def record_turn_metric(
    db: firestore.Client,
    *,
    store_id: str,
    session_id: str,
    turn_index: int,
    first_audio_latency_ms: float,
    tool_latency_ms: float | None,
    interrupted: bool,
) -> None:
    """Persist per-turn latency metrics to Firestore."""
    metric_id = f"met_{uuid.uuid4().hex[:14]}"
    db.collection("metrics").document(metric_id).set(
        {
            "metric_id": metric_id,
            "store_id": store_id,
            "session_id": session_id,
            "turn_index": turn_index,
            "first_audio_latency_ms": first_audio_latency_ms,
            "tool_latency_ms": tool_latency_ms,
            "interrupted": interrupted,
            "created_at": datetime.now(timezone.utc),
        }
    )
