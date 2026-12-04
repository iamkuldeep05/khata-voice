import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from app.core.transactions import run_in_transaction
from app.schemas.common import (
    ActionEventType,
    ActorType,
    AlertStatus,
    PendingTransactionStatus,
    TransactionStatus,
    TransactionType,
)
from app.schemas.domain import PendingTransactionDoc, TransactionDoc


class DomainError(Exception):
    """Deterministic business validation error returned to tools and APIs."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error_code": self.code,
            "message": self.message,
            **self.details,
        }


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _read_alert_snapshot(
    tx: Any,
    db: firestore.Client,
    store_id: str,
    product_id: str,
) -> tuple[Any, Any]:
    """Read reorder_alerts document during the Firestore transaction read phase."""
    alert_id = f"{store_id}_{product_id}"
    alert_ref = db.collection("reorder_alerts").document(alert_id)
    return alert_ref, alert_ref.get(transaction=tx)


def _apply_reorder_alert(
    tx: Any,
    alert_ref: Any,
    alert_snap: Any,
    store_id: str,
    product: dict[str, Any],
    new_stock: int,
    now: datetime,
) -> dict[str, Any] | None:
    """Update or resolve reorder_alerts during the Firestore transaction write phase."""
    product_id = product["product_id"]
    threshold = int(product["reorder_threshold"])
    alert_id = f"{store_id}_{product_id}"

    if new_stock <= threshold:
        existing = alert_snap.to_dict() if alert_snap.exists else {}
        created_at = existing.get("created_at") or now
        payload = {
            "alert_id": alert_id,
            "store_id": store_id,
            "product_id": product_id,
            "product_name": product["name"],
            "stock_qty": new_stock,
            "reorder_threshold": threshold,
            "status": AlertStatus.OPEN.value,
            "created_at": created_at,
            "updated_at": now,
        }
        tx.set(alert_ref, payload)
        return payload

    if alert_snap.exists and (alert_snap.to_dict() or {}).get("status") != AlertStatus.RESOLVED.value:
        tx.update(
            alert_ref,
            {
                "stock_qty": new_stock,
                "status": AlertStatus.RESOLVED.value,
                "updated_at": now,
            },
        )
    return None


def _write_action_log(
    tx: Any,
    db: firestore.Client,
    *,
    store_id: str,
    session_id: str | None,
    event_type: ActionEventType,
    actor: ActorType,
    summary: str,
    metadata: dict[str, Any],
    now: datetime,
) -> None:
    log_id = f"log_{uuid.uuid4().hex[:16]}"
    ref = db.collection("action_logs").document(log_id)
    payload = {
        "log_id": log_id,
        "store_id": store_id,
        "session_id": session_id,
        "event_type": event_type.value,
        "actor": actor.value,
        "summary": summary,
        "metadata": metadata,
        "created_at": now,
    }
    if tx is None:
        ref.set(payload)
    else:
        tx.set(ref, payload)


class TransactionService:
    """Enforces pending state machine, confirmation, idempotency, atomicity, and undo."""

    def __init__(self, db: firestore.Client) -> None:
        self.db = db

    def prepare_transaction(
        self,
        *,
        store_id: str,
        session_id: str,
        customer_id: str | None = None,
        credit_delta_paise: int = 0,
        items: list[dict[str, Any]] | None = None,
        pending_id: str | None = None,
    ) -> dict[str, Any]:
        items = items or []
        if credit_delta_paise == 0 and not items:
            raise DomainError(
                "EMPTY_TRANSACTION",
                "Specify a non-zero credit amount or at least one inventory item.",
            )
        if credit_delta_paise != 0 and not customer_id:
            raise DomainError(
                "CUSTOMER_REQUIRED",
                "Customer must be identified before recording credit or payment.",
            )

        now = datetime.now(timezone.utc)
        store_snap = self.db.collection("stores").document(store_id).get()
        ttl_seconds = 300
        if store_snap.exists:
            ttl_seconds = int((store_snap.to_dict() or {}).get("pending_ttl_seconds", 300))

        customer_data: dict[str, Any] | None = None
        if customer_id:
            cust_snap = self.db.collection("customers").document(customer_id).get()
            if not cust_snap.exists or (cust_snap.to_dict() or {}).get("store_id") != store_id:
                raise DomainError("CUSTOMER_NOT_FOUND", f"Customer '{customer_id}' not found.")
            customer_data = cust_snap.to_dict() or {}
            projected_balance = int(customer_data["balance_paise"]) + int(credit_delta_paise)
            if projected_balance < 0:
                raise DomainError(
                    "INVALID_CREDIT_AMOUNT",
                    f"Payment exceeds current outstanding balance of Rs {int(customer_data['balance_paise']) / 100:.2f}.",
                    {"current_balance_paise": int(customer_data["balance_paise"])},
                )

        # Merge duplicate product_ids cleanly and validate stock
        merged_qty: dict[str, int] = {}
        for raw_item in items:
            pid = str(raw_item.get("product_id") or "").strip()
            qty_delta = int(raw_item.get("qty_delta") or 0)
            if not pid or qty_delta == 0:
                raise DomainError("INVALID_ITEM", "Each item needs a product_id and non-zero qty_delta.")
            merged_qty[pid] = merged_qty.get(pid, 0) + qty_delta

        prepared_items: list[dict[str, Any]] = []
        for pid, qty_delta in merged_qty.items():
            if qty_delta == 0:
                continue
            prod_snap = self.db.collection("inventory").document(pid).get()
            if not prod_snap.exists or (prod_snap.to_dict() or {}).get("store_id") != store_id:
                raise DomainError("PRODUCT_NOT_FOUND", f"Product '{pid}' not found.")
            prod = prod_snap.to_dict() or {}
            available = int(prod["stock_qty"])
            if available + qty_delta < 0:
                raise DomainError(
                    "INSUFFICIENT_STOCK",
                    f"Only {available} {prod['unit']} of {prod['name']} available in stock.",
                    {
                        "product_id": pid,
                        "product_name": prod["name"],
                        "available_qty": available,
                        "requested_qty": abs(qty_delta),
                    },
                )
            prepared_items.append(
                {
                    "product_id": pid,
                    "product_name": prod["name"],
                    "qty_delta": qty_delta,
                    "unit_price_paise": int(prod["unit_price_paise"]),
                    "current_stock": available,
                    "projected_stock": available + qty_delta,
                    "unit": prod["unit"],
                }
            )

        requires_approval = False
        approval_reason = None
        if customer_data and credit_delta_paise > 0:
            projected = int(customer_data["balance_paise"]) + int(credit_delta_paise)
            limit = int(customer_data["credit_limit_paise"])
            if projected > limit:
                requires_approval = True
                approval_reason = (
                    f"Projected balance Rs {projected / 100:.0f} exceeds credit limit Rs {limit / 100:.0f}"
                )

        # Versioning & invalidation of any prior confirmation on correction
        session_ref = self.db.collection("sessions").document(session_id)
        session_snap = session_ref.get()
        active_pending_id = (
            (session_snap.to_dict() or {}).get("active_pending_id")
            if session_snap.exists
            else None
        )

        target_pending_id = pending_id
        version = 1
        created_at = now

        if target_pending_id:
            prev_ref = self.db.collection("pending_transactions").document(target_pending_id)
            prev_snap = prev_ref.get()
            if prev_snap.exists:
                prev_data = prev_snap.to_dict() or {}
                if prev_data.get("status") == PendingTransactionStatus.EXECUTED.value:
                    target_pending_id = None
                else:
                    version = int(prev_data.get("version", 1)) + 1
                    created_at = prev_data.get("created_at") or now

        if not target_pending_id:
            target_pending_id = f"pend_{uuid.uuid4().hex[:14]}"
            if active_pending_id and active_pending_id != target_pending_id:
                old_ref = self.db.collection("pending_transactions").document(active_pending_id)
                old_snap = old_ref.get()
                if old_snap.exists:
                    old_status = (old_snap.to_dict() or {}).get("status")
                    if old_status in {
                        PendingTransactionStatus.AWAITING_CONFIRMATION.value,
                        PendingTransactionStatus.CONFIRMED.value,
                        PendingTransactionStatus.PENDING_APPROVAL.value,
                    }:
                        old_ref.update(
                            {
                                "status": PendingTransactionStatus.SUPERSEDED.value,
                                "confirmed_at": None,
                                "updated_at": now,
                            }
                        )

        idempotency_key = f"{target_pending_id}:v{version}"
        stored_items = [
            {
                "product_id": it["product_id"],
                "product_name": it["product_name"],
                "qty_delta": it["qty_delta"],
                "unit_price_paise": it["unit_price_paise"],
            }
            for it in prepared_items
        ]
        pending_payload = {
            "pending_id": target_pending_id,
            "store_id": store_id,
            "session_id": session_id,
            "version": version,
            "idempotency_key": idempotency_key,
            "customer_id": customer_id,
            "customer_name": customer_data["name"] if customer_data else None,
            "credit_delta_paise": int(credit_delta_paise),
            "items": stored_items,
            "status": PendingTransactionStatus.AWAITING_CONFIRMATION.value,
            "requires_approval": requires_approval,
            "approval_id": None,
            "confirmed_at": None,
            "executed_tx_id": None,
            "expires_at": now + timedelta(seconds=ttl_seconds),
            "created_at": created_at,
            "updated_at": now,
        }
        self.db.collection("pending_transactions").document(target_pending_id).set(pending_payload)

        if session_snap.exists:
            session_ref.update({"active_pending_id": target_pending_id})

        _write_action_log(
            None,
            self.db,
            store_id=store_id,
            session_id=session_id,
            event_type=ActionEventType.TX_PREPARED,
            actor=ActorType.AGENT,
            summary=(
                f"Prepared {target_pending_id} v{version}"
                + (f" for {customer_data['name']}" if customer_data else "")
                + (f" (Rs {credit_delta_paise / 100:.0f})" if credit_delta_paise else "")
            ),
            metadata={"pending_id": target_pending_id, "version": version},
            now=now,
        )

        return {
            "ok": True,
            "pending_id": target_pending_id,
            "version": version,
            "idempotency_key": idempotency_key,
            "status": PendingTransactionStatus.AWAITING_CONFIRMATION.value,
            "customer_id": customer_id,
            "customer_name": customer_data["name"] if customer_data else None,
            "current_balance_paise": int(customer_data["balance_paise"]) if customer_data else None,
            "projected_balance_paise": (
                int(customer_data["balance_paise"]) + int(credit_delta_paise)
                if customer_data
                else None
            ),
            "credit_delta_paise": int(credit_delta_paise),
            "credit_delta_rupees": round(credit_delta_paise / 100, 2),
            "items": prepared_items,
            "requires_approval": requires_approval,
            "approval_reason": approval_reason,
            "pending_tx": PendingTransactionDoc.model_validate(pending_payload).model_dump(mode="json"),
        }

    def confirm_transaction(
        self,
        *,
        store_id: str,
        session_id: str,
        pending_id: str,
        version: int,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        pending_ref = self.db.collection("pending_transactions").document(pending_id)
        snap = pending_ref.get()
        if not snap.exists:
            raise DomainError("PENDING_NOT_FOUND", f"Pending transaction '{pending_id}' not found.")

        data = snap.to_dict() or {}
        if data.get("store_id") != store_id:
            raise DomainError("STORE_MISMATCH", "Pending transaction belongs to another store.")

        if int(data.get("version", 0)) != int(version):
            raise DomainError(
                "STALE_VERSION",
                f"Draft was updated to version {data.get('version')}; read back the latest draft before confirming.",
                {"current_version": data.get("version")},
            )

        expires_at = _ensure_utc(data.get("expires_at"))
        if expires_at and now > expires_at:
            pending_ref.update({"status": PendingTransactionStatus.EXPIRED.value, "updated_at": now})
            raise DomainError("PENDING_EXPIRED", "Pending transaction expired. Please prepare it again.")

        status = data.get("status")
        if status == PendingTransactionStatus.EXECUTED.value:
            return {
                "ok": True,
                "status": "ALREADY_EXECUTED",
                "pending_id": pending_id,
                "version": version,
                "executed_tx_id": data.get("executed_tx_id"),
            }
        if status in {
            PendingTransactionStatus.SUPERSEDED.value,
            PendingTransactionStatus.REJECTED.value,
            PendingTransactionStatus.EXPIRED.value,
        }:
            raise DomainError("INVALID_STATE", f"Pending transaction is '{status}' and cannot be confirmed.")

        # Re-evaluate credit limit breach dynamically
        requires_approval = False
        breach_details: dict[str, Any] = {}
        customer_id = data.get("customer_id")
        credit_delta = int(data.get("credit_delta_paise", 0))
        if customer_id and credit_delta > 0:
            cust_snap = self.db.collection("customers").document(customer_id).get()
            if not cust_snap.exists:
                raise DomainError("CUSTOMER_NOT_FOUND", f"Customer '{customer_id}' not found.")
            cust = cust_snap.to_dict() or {}
            projected = int(cust["balance_paise"]) + credit_delta
            limit = int(cust["credit_limit_paise"])
            if projected > limit:
                requires_approval = True
                breach_details = {
                    "current_balance_paise": int(cust["balance_paise"]),
                    "credit_limit_paise": limit,
                    "projected_balance_paise": projected,
                }

        next_status = (
            PendingTransactionStatus.PENDING_APPROVAL.value
            if requires_approval
            else PendingTransactionStatus.CONFIRMED.value
        )
        pending_ref.update(
            {
                "status": next_status,
                "requires_approval": requires_approval,
                "confirmed_at": now,
                "updated_at": now,
            }
        )

        _write_action_log(
            None,
            self.db,
            store_id=store_id,
            session_id=session_id,
            event_type=ActionEventType.TX_CONFIRMED,
            actor=ActorType.SHOPKEEPER,
            summary=f"Confirmed {pending_id} v{version} -> {next_status}",
            metadata={"pending_id": pending_id, "version": version, "requires_approval": requires_approval},
            now=now,
        )

        return {
            "ok": True,
            "pending_id": pending_id,
            "version": version,
            "idempotency_key": data["idempotency_key"],
            "status": "REQUIRES_APPROVAL" if requires_approval else "CONFIRMED",
            "requires_approval": requires_approval,
            **breach_details,
        }

    def execute_transaction(
        self,
        *,
        store_id: str,
        session_id: str,
        pending_id: str,
        version: int,
        idempotency_key: str,
        approved_by: str | None = None,
    ) -> dict[str, Any]:
        # Fast idempotency check prior to opening write transaction
        existing_q = (
            self.db.collection("transactions")
            .where(filter=FieldFilter("idempotency_key", "==", idempotency_key))
            .stream()
        )
        for snap in existing_q:
            tx_data = snap.to_dict() or {}
            if tx_data.get("store_id") == store_id:
                return {
                    "ok": True,
                    "duplicate_prevented": True,
                    "transaction": TransactionDoc.model_validate(tx_data).model_dump(mode="json"),
                }

        now = datetime.now(timezone.utc)

        def _tx_body(tx: Any) -> dict[str, Any]:
            pending_ref = self.db.collection("pending_transactions").document(pending_id)
            pending_snap = pending_ref.get(transaction=tx)
            if not pending_snap.exists:
                raise DomainError("PENDING_NOT_FOUND", f"Pending transaction '{pending_id}' not found.")

            pdata = pending_snap.to_dict() or {}
            if pdata.get("store_id") != store_id:
                raise DomainError("STORE_MISMATCH", "Pending transaction belongs to another store.")

            if pdata.get("executed_tx_id"):
                old_tx_snap = (
                    self.db.collection("transactions")
                    .document(pdata["executed_tx_id"])
                    .get(transaction=tx)
                )
                if old_tx_snap.exists:
                    return {
                        "ok": True,
                        "duplicate_prevented": True,
                        "transaction": TransactionDoc.model_validate(
                            old_tx_snap.to_dict() or {}
                        ).model_dump(mode="json"),
                    }

            if int(pdata.get("version", 0)) != int(version):
                raise DomainError(
                    "STALE_VERSION",
                    f"Cannot execute stale version {version}; latest is {pdata.get('version')}.",
                )
            if pdata.get("idempotency_key") != idempotency_key:
                raise DomainError("INVALID_IDEMPOTENCY_KEY", "Idempotency key does not match pending version.")

            expires_at = _ensure_utc(pdata.get("expires_at"))
            if not approved_by and expires_at and now > expires_at:
                raise DomainError("PENDING_EXPIRED", "Pending transaction expired before execution.")

            pstatus = pdata.get("status")
            if approved_by:
                if pstatus not in {
                    PendingTransactionStatus.PENDING_APPROVAL.value,
                    PendingTransactionStatus.APPROVED.value,
                }:
                    raise DomainError("INVALID_STATE", f"Pending transaction is '{pstatus}', cannot approve-execute.")
            else:
                if pstatus != PendingTransactionStatus.CONFIRMED.value:
                    raise DomainError(
                        "CONFIRMATION_REQUIRED",
                        f"Transaction status is '{pstatus}'. Explicit confirmation is required before execution.",
                    )

            # Read customer & inventory BEFORE any writes
            customer_id = pdata.get("customer_id")
            credit_delta = int(pdata.get("credit_delta_paise", 0))
            cust_ref = None
            cust_data = None
            new_balance: int | None = None

            if customer_id:
                cust_ref = self.db.collection("customers").document(customer_id)
                cust_snap = cust_ref.get(transaction=tx)
                if not cust_snap.exists:
                    raise DomainError("CUSTOMER_NOT_FOUND", f"Customer '{customer_id}' not found.")
                cust_data = cust_snap.to_dict() or {}
                new_balance = int(cust_data["balance_paise"]) + credit_delta
                if new_balance < 0:
                    raise DomainError("INVALID_CREDIT_AMOUNT", "Resulting balance cannot be negative.")
                if not approved_by and credit_delta > 0 and new_balance > int(cust_data["credit_limit_paise"]):
                    raise DomainError(
                        "APPROVAL_REQUIRED",
                        "Credit limit exceeded. Owner approval is required before execution.",
                    )

            prod_updates: list[tuple[Any, dict[str, Any], int, int, Any, Any]] = []
            for item in pdata.get("items", []):
                pid = item["product_id"]
                qty_delta = int(item["qty_delta"])
                prod_ref = self.db.collection("inventory").document(pid)
                prod_snap = prod_ref.get(transaction=tx)
                if not prod_snap.exists:
                    raise DomainError("PRODUCT_NOT_FOUND", f"Product '{pid}' not found.")
                prod = prod_snap.to_dict() or {}
                new_stock = int(prod["stock_qty"]) + qty_delta
                if new_stock < 0:
                    raise DomainError(
                        "INSUFFICIENT_STOCK",
                        f"Insufficient stock for {prod['name']}: available {prod['stock_qty']}, requested {abs(qty_delta)}.",
                    )
                alert_ref, alert_snap = _read_alert_snapshot(tx, self.db, store_id, pid)
                prod_updates.append((prod_ref, prod, qty_delta, new_stock, alert_ref, alert_snap))

            session_ref = self.db.collection("sessions").document(session_id)
            session_snap = session_ref.get(transaction=tx)

            # All reads & validations complete — apply atomic writes
            if cust_ref and cust_data is not None and new_balance is not None:
                tx.update(cust_ref, {"balance_paise": new_balance, "updated_at": now})

            tx_items: list[dict[str, Any]] = []
            alerts_created: list[dict[str, Any]] = []
            for prod_ref, prod, qty_delta, new_stock, alert_ref, alert_snap in prod_updates:
                tx.update(prod_ref, {"stock_qty": new_stock, "updated_at": now})
                tx_items.append(
                    {
                        "product_id": prod["product_id"],
                        "product_name": prod["name"],
                        "qty_delta": qty_delta,
                        "stock_after": new_stock,
                    }
                )
                alert = _apply_reorder_alert(
                    tx, alert_ref, alert_snap, store_id, prod, new_stock, now
                )
                if alert:
                    alerts_created.append(alert)

            if credit_delta > 0:
                tx_type = TransactionType.SALE_CREDIT.value
            elif credit_delta < 0:
                tx_type = TransactionType.PAYMENT.value
            else:
                tx_type = TransactionType.STOCK_ADJUSTMENT.value

            tx_id = f"tx_{uuid.uuid4().hex[:16]}"
            tx_payload = {
                "tx_id": tx_id,
                "store_id": store_id,
                "pending_id": pending_id,
                "idempotency_key": idempotency_key,
                "type": tx_type,
                "customer_id": customer_id,
                "customer_name": cust_data["name"] if cust_data else None,
                "credit_delta_paise": credit_delta,
                "balance_after_paise": new_balance,
                "items": tx_items,
                "status": TransactionStatus.COMMITTED.value,
                "reverses_tx_id": None,
                "reversed_by_tx_id": None,
                "approved_by": approved_by,
                "session_id": session_id,
                "created_at": now,
            }
            tx.set(self.db.collection("transactions").document(tx_id), tx_payload)
            tx.update(
                pending_ref,
                {
                    "status": PendingTransactionStatus.EXECUTED.value,
                    "executed_tx_id": tx_id,
                    "updated_at": now,
                },
            )
            if session_snap.exists:
                tx.update(
                    session_ref,
                    {
                        "last_committed_tx_id": tx_id,
                        "active_pending_id": None,
                    },
                )

            _write_action_log(
                tx,
                self.db,
                store_id=store_id,
                session_id=session_id,
                event_type=ActionEventType.TX_COMMITTED,
                actor=ActorType.OWNER if approved_by else ActorType.AGENT,
                summary=f"Committed {tx_id} ({tx_type})",
                metadata={
                    "tx_id": tx_id,
                    "pending_id": pending_id,
                    "credit_delta_paise": credit_delta,
                    "items_count": len(tx_items),
                    "approved_by": approved_by,
                },
                now=now,
            )
            for alert in alerts_created:
                _write_action_log(
                    tx,
                    self.db,
                    store_id=store_id,
                    session_id=session_id,
                    event_type=ActionEventType.ALERT_CREATED,
                    actor=ActorType.SYSTEM,
                    summary=f"Low-stock alert for {alert['product_name']} (stock: {alert['stock_qty']})",
                    metadata={"alert_id": alert["alert_id"], "product_id": alert["product_id"]},
                    now=now,
                )

            return {
                "ok": True,
                "duplicate_prevented": False,
                "transaction": TransactionDoc.model_validate(tx_payload).model_dump(mode="json"),
                "alerts_created": [a["product_name"] for a in alerts_created],
            }

        return run_in_transaction(self.db, _tx_body)

    def undo_transaction(
        self,
        *,
        store_id: str,
        session_id: str | None,
        transaction_id: str,
        reason: str,
        actor: ActorType = ActorType.SHOPKEEPER,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)

        def _tx_body(tx: Any) -> dict[str, Any]:
            orig_ref = self.db.collection("transactions").document(transaction_id)
            orig_snap = orig_ref.get(transaction=tx)
            if not orig_snap.exists:
                raise DomainError("TX_NOT_FOUND", f"Transaction '{transaction_id}' not found.")

            orig = orig_snap.to_dict() or {}
            if orig.get("store_id") != store_id:
                raise DomainError("STORE_MISMATCH", "Transaction belongs to another store.")
            if orig.get("type") == TransactionType.REVERSAL.value:
                raise DomainError("CANNOT_REVERSE_REVERSAL", "Cannot undo a reversal transaction.")
            if orig.get("status") == TransactionStatus.REVERSED.value or orig.get("reversed_by_tx_id"):
                raise DomainError("ALREADY_REVERSED", f"Transaction '{transaction_id}' was already reversed.")

            customer_id = orig.get("customer_id")
            rev_credit = -int(orig.get("credit_delta_paise", 0))
            cust_ref = None
            cust_data = None
            new_balance: int | None = None

            if customer_id:
                cust_ref = self.db.collection("customers").document(customer_id)
                cust_snap = cust_ref.get(transaction=tx)
                if not cust_snap.exists:
                    raise DomainError("CUSTOMER_NOT_FOUND", f"Customer '{customer_id}' not found.")
                cust_data = cust_snap.to_dict() or {}
                new_balance = int(cust_data["balance_paise"]) + rev_credit
                if new_balance < 0:
                    raise DomainError(
                        "UNDO_BALANCE_CONFLICT",
                        "Cannot reverse payment because customer balance would become negative.",
                    )

            prod_updates: list[tuple[Any, dict[str, Any], int, int, Any, Any]] = []
            for item in orig.get("items", []):
                pid = item["product_id"]
                rev_qty = -int(item["qty_delta"])
                prod_ref = self.db.collection("inventory").document(pid)
                prod_snap = prod_ref.get(transaction=tx)
                if not prod_snap.exists:
                    raise DomainError("PRODUCT_NOT_FOUND", f"Product '{pid}' not found.")
                prod = prod_snap.to_dict() or {}
                new_stock = int(prod["stock_qty"]) + rev_qty
                if new_stock < 0:
                    raise DomainError(
                        "UNDO_STOCK_CONFLICT",
                        f"Cannot reverse restock for {prod['name']}: stock would become negative.",
                    )
                alert_ref, alert_snap = _read_alert_snapshot(tx, self.db, store_id, pid)
                prod_updates.append((prod_ref, prod, rev_qty, new_stock, alert_ref, alert_snap))

            # Apply compensating transaction atomically (all reads complete)
            if cust_ref and cust_data is not None and new_balance is not None:
                tx.update(cust_ref, {"balance_paise": new_balance, "updated_at": now})

            rev_items: list[dict[str, Any]] = []
            for prod_ref, prod, rev_qty, new_stock, alert_ref, alert_snap in prod_updates:
                tx.update(prod_ref, {"stock_qty": new_stock, "updated_at": now})
                rev_items.append(
                    {
                        "product_id": prod["product_id"],
                        "product_name": prod["name"],
                        "qty_delta": rev_qty,
                        "stock_after": new_stock,
                    }
                )
                _apply_reorder_alert(
                    tx, alert_ref, alert_snap, store_id, prod, new_stock, now
                )

            rev_tx_id = f"tx_rev_{uuid.uuid4().hex[:14]}"
            rev_payload = {
                "tx_id": rev_tx_id,
                "store_id": store_id,
                "pending_id": orig.get("pending_id"),
                "idempotency_key": f"undo:{transaction_id}",
                "type": TransactionType.REVERSAL.value,
                "customer_id": customer_id,
                "customer_name": orig.get("customer_name"),
                "credit_delta_paise": rev_credit,
                "balance_after_paise": new_balance,
                "items": rev_items,
                "status": TransactionStatus.COMMITTED.value,
                "reverses_tx_id": transaction_id,
                "reversed_by_tx_id": None,
                "approved_by": None,
                "session_id": session_id or orig.get("session_id") or "dashboard",
                "created_at": now,
            }
            tx.set(self.db.collection("transactions").document(rev_tx_id), rev_payload)
            tx.update(
                orig_ref,
                {
                    "status": TransactionStatus.REVERSED.value,
                    "reversed_by_tx_id": rev_tx_id,
                },
            )
            _write_action_log(
                tx,
                self.db,
                store_id=store_id,
                session_id=session_id,
                event_type=ActionEventType.TX_REVERSED,
                actor=actor,
                summary=f"Reversed {transaction_id} via {rev_tx_id}: {reason}",
                metadata={"original_tx_id": transaction_id, "reversal_tx_id": rev_tx_id, "reason": reason},
                now=now,
            )

            return {
                "ok": True,
                "original_tx_id": transaction_id,
                "reversal_transaction": TransactionDoc.model_validate(rev_payload).model_dump(mode="json"),
            }

        return run_in_transaction(self.db, _tx_body)

    def get_transaction_status(
        self,
        *,
        store_id: str,
        session_id: str,
        transaction_id: str | None = None,
        pending_id: str | None = None,
    ) -> dict[str, Any]:
        if transaction_id:
            snap = self.db.collection("transactions").document(transaction_id).get()
            if not snap.exists or (snap.to_dict() or {}).get("store_id") != store_id:
                raise DomainError("TX_NOT_FOUND", f"Transaction '{transaction_id}' not found.")
            return {
                "ok": True,
                "kind": "transaction",
                "transaction": TransactionDoc.model_validate(snap.to_dict() or {}).model_dump(mode="json"),
            }

        if pending_id:
            snap = self.db.collection("pending_transactions").document(pending_id).get()
            if not snap.exists or (snap.to_dict() or {}).get("store_id") != store_id:
                raise DomainError("PENDING_NOT_FOUND", f"Pending transaction '{pending_id}' not found.")
            return {
                "ok": True,
                "kind": "pending_transaction",
                "pending_tx": PendingTransactionDoc.model_validate(snap.to_dict() or {}).model_dump(mode="json"),
            }

        # Fallback: inspect current session pointers
        sess_snap = self.db.collection("sessions").document(session_id).get()
        if sess_snap.exists:
            sdata = sess_snap.to_dict() or {}
            if sdata.get("last_committed_tx_id"):
                return self.get_transaction_status(
                    store_id=store_id,
                    session_id=session_id,
                    transaction_id=sdata["last_committed_tx_id"],
                )
            if sdata.get("active_pending_id"):
                return self.get_transaction_status(
                    store_id=store_id,
                    session_id=session_id,
                    pending_id=sdata["active_pending_id"],
                )

        return {"ok": True, "kind": "none", "message": "No active or recent transaction in this session."}
