import uuid
from datetime import datetime, timezone
from typing import Any

from google.cloud import firestore

from app.schemas.common import (
    ActionEventType,
    ActorType,
    ApprovalStatus,
    PendingTransactionStatus,
)
from app.schemas.domain import ApprovalDoc
from app.services.transaction_service import DomainError, TransactionService, _write_action_log


class ApprovalService:
    """Manages human-in-the-loop (HITL) owner approval requests and post-approval revalidation."""

    def __init__(self, db: firestore.Client) -> None:
        self.db = db
        self.tx_service = TransactionService(db)

    def request_approval(
        self,
        *,
        store_id: str,
        session_id: str,
        pending_id: str,
        version: int,
        reason: str,
        channel: str = "WEB",
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        pending_ref = self.db.collection("pending_transactions").document(pending_id)
        pending_snap = pending_ref.get()
        if not pending_snap.exists:
            raise DomainError("PENDING_NOT_FOUND", f"Pending transaction '{pending_id}' not found.")

        pdata = pending_snap.to_dict() or {}
        if pdata.get("store_id") != store_id:
            raise DomainError("STORE_MISMATCH", "Pending transaction belongs to another store.")
        if int(pdata.get("version", 0)) != int(version):
            raise DomainError("STALE_VERSION", "Pending transaction version changed; confirm latest version first.")
        if pdata.get("status") not in {
            PendingTransactionStatus.AWAITING_CONFIRMATION.value,
            PendingTransactionStatus.CONFIRMED.value,
            PendingTransactionStatus.PENDING_APPROVAL.value,
        }:
            raise DomainError("INVALID_STATE", f"Cannot request approval when status is '{pdata.get('status')}'.")

        existing_id = pdata.get("approval_id")
        if existing_id:
            existing_snap = self.db.collection("approvals").document(existing_id).get()
            if existing_snap.exists and (existing_snap.to_dict() or {}).get("status") == ApprovalStatus.PENDING.value:
                return {
                    "ok": True,
                    "already_pending": True,
                    "approval": ApprovalDoc.model_validate(existing_snap.to_dict() or {}).model_dump(mode="json"),
                }

        customer_id = pdata.get("customer_id")
        if not customer_id:
            raise DomainError("CUSTOMER_REQUIRED", "Customer is required for credit approval.")
        cust_snap = self.db.collection("customers").document(customer_id).get()
        if not cust_snap.exists:
            raise DomainError("CUSTOMER_NOT_FOUND", f"Customer '{customer_id}' not found.")
        cust = cust_snap.to_dict() or {}

        approval_id = f"appr_{uuid.uuid4().hex[:14]}"
        payload = {
            "approval_id": approval_id,
            "store_id": store_id,
            "pending_id": pending_id,
            "pending_version": int(version),
            "customer_id": customer_id,
            "customer_name": cust["name"],
            "current_balance_paise": int(cust["balance_paise"]),
            "credit_limit_paise": int(cust["credit_limit_paise"]),
            "requested_credit_paise": int(pdata.get("credit_delta_paise", 0)),
            "reason": reason,
            "status": ApprovalStatus.PENDING.value,
            "channel": channel,
            "decided_by": None,
            "decision_note": None,
            "created_at": now,
            "decided_at": None,
        }
        self.db.collection("approvals").document(approval_id).set(payload)
        pending_ref.update(
            {
                "status": PendingTransactionStatus.PENDING_APPROVAL.value,
                "requires_approval": True,
                "approval_id": approval_id,
                "updated_at": now,
            }
        )
        _write_action_log(
            None,
            self.db,
            store_id=store_id,
            session_id=session_id,
            event_type=ActionEventType.APPROVAL_REQUESTED,
            actor=ActorType.AGENT,
            summary=f"Requested owner approval {approval_id} for {cust['name']} ({reason})",
            metadata={"approval_id": approval_id, "pending_id": pending_id, "version": version},
            now=now,
        )
        return {
            "ok": True,
            "already_pending": False,
            "approval": ApprovalDoc.model_validate(payload).model_dump(mode="json"),
        }

    def approve(
        self,
        *,
        store_id: str,
        approval_id: str,
        decided_by: str,
        note: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        appr_ref = self.db.collection("approvals").document(approval_id)
        appr_snap = appr_ref.get()
        if not appr_snap.exists:
            raise DomainError("APPROVAL_NOT_FOUND", f"Approval '{approval_id}' not found.")

        appr = appr_snap.to_dict() or {}
        if appr.get("store_id") != store_id:
            raise DomainError("STORE_MISMATCH", "Approval belongs to another store.")
        if appr.get("status") != ApprovalStatus.PENDING.value:
            raise DomainError("ALREADY_DECIDED", f"Approval is already '{appr.get('status')}'.")

        pending_id = appr["pending_id"]
        version = int(appr["pending_version"])
        pending_snap = self.db.collection("pending_transactions").document(pending_id).get()
        if not pending_snap.exists:
            appr_ref.update(
                {
                    "status": ApprovalStatus.FAILED_REVALIDATION.value,
                    "decided_by": decided_by,
                    "decision_note": "Pending transaction missing",
                    "decided_at": now,
                }
            )
            raise DomainError("FAILED_REVALIDATION", "Pending transaction no longer exists.")

        pdata = pending_snap.to_dict() or {}
        if int(pdata.get("version", 0)) != version or pdata.get("status") != PendingTransactionStatus.PENDING_APPROVAL.value:
            appr_ref.update(
                {
                    "status": ApprovalStatus.FAILED_REVALIDATION.value,
                    "decided_by": decided_by,
                    "decision_note": "Pending transaction was superseded or modified",
                    "decided_at": now,
                }
            )
            raise DomainError("FAILED_REVALIDATION", "Pending transaction was modified or superseded before approval.")

        # Revalidate stock & execute atomically
        try:
            exec_result = self.tx_service.execute_transaction(
                store_id=store_id,
                session_id=pdata.get("session_id") or "dashboard",
                pending_id=pending_id,
                version=version,
                idempotency_key=pdata["idempotency_key"],
                approved_by=decided_by,
            )
        except DomainError as exc:
            appr_ref.update(
                {
                    "status": ApprovalStatus.FAILED_REVALIDATION.value,
                    "decided_by": decided_by,
                    "decision_note": exc.message,
                    "decided_at": now,
                }
            )
            _write_action_log(
                None,
                self.db,
                store_id=store_id,
                session_id=pdata.get("session_id"),
                event_type=ActionEventType.APPROVAL_DECIDED,
                actor=ActorType.OWNER,
                summary=f"Approval {approval_id} failed revalidation: {exc.message}",
                metadata={"approval_id": approval_id, "error_code": exc.code},
                now=now,
            )
            raise DomainError("FAILED_REVALIDATION", exc.message, {"cause_code": exc.code})

        appr_ref.update(
            {
                "status": ApprovalStatus.APPROVED.value,
                "decided_by": decided_by,
                "decision_note": note,
                "decided_at": now,
            }
        )
        _write_action_log(
            None,
            self.db,
            store_id=store_id,
            session_id=pdata.get("session_id"),
            event_type=ActionEventType.APPROVAL_DECIDED,
            actor=ActorType.OWNER,
            summary=f"Owner {decided_by} approved {approval_id} for {appr['customer_name']}",
            metadata={"approval_id": approval_id, "tx_id": exec_result["transaction"]["tx_id"]},
            now=now,
        )

        updated_appr = ApprovalDoc.model_validate(appr_ref.get().to_dict() or {}).model_dump(mode="json")
        return {
            "ok": True,
            "approval": updated_appr,
            "transaction": exec_result["transaction"],
            "session_id": pdata.get("session_id"),
        }

    def reject(
        self,
        *,
        store_id: str,
        approval_id: str,
        decided_by: str,
        note: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        appr_ref = self.db.collection("approvals").document(approval_id)
        appr_snap = appr_ref.get()
        if not appr_snap.exists:
            raise DomainError("APPROVAL_NOT_FOUND", f"Approval '{approval_id}' not found.")

        appr = appr_snap.to_dict() or {}
        if appr.get("store_id") != store_id:
            raise DomainError("STORE_MISMATCH", "Approval belongs to another store.")
        if appr.get("status") != ApprovalStatus.PENDING.value:
            raise DomainError("ALREADY_DECIDED", f"Approval is already '{appr.get('status')}'.")

        pending_id = appr["pending_id"]
        pending_ref = self.db.collection("pending_transactions").document(pending_id)
        pending_snap = pending_ref.get()
        session_id = (pending_snap.to_dict() or {}).get("session_id") if pending_snap.exists else None

        appr_ref.update(
            {
                "status": ApprovalStatus.REJECTED.value,
                "decided_by": decided_by,
                "decision_note": note,
                "decided_at": now,
            }
        )
        if pending_snap.exists and (pending_snap.to_dict() or {}).get("status") == PendingTransactionStatus.PENDING_APPROVAL.value:
            pending_ref.update(
                {
                    "status": PendingTransactionStatus.REJECTED.value,
                    "updated_at": now,
                }
            )
        _write_action_log(
            None,
            self.db,
            store_id=store_id,
            session_id=session_id,
            event_type=ActionEventType.APPROVAL_DECIDED,
            actor=ActorType.OWNER,
            summary=f"Owner {decided_by} rejected {approval_id} ({note or 'No reason provided'})",
            metadata={"approval_id": approval_id, "pending_id": pending_id},
            now=now,
        )

        updated_appr = ApprovalDoc.model_validate(appr_ref.get().to_dict() or {}).model_dump(mode="json")
        return {
            "ok": True,
            "approval": updated_appr,
            "session_id": session_id,
        }
