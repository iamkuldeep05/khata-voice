from fastapi import APIRouter, Depends, HTTPException, Query
from google.cloud import firestore

from app.agent.session_registry import session_registry
from app.core.auth import AuthUser, get_current_user, require_owner
from app.core.config import Settings, get_settings
from app.core.firestore import get_firestore_client
from app.schemas.api import (
    ActionLogsListResponse,
    AlertsListResponse,
    ApprovalDecisionRequest,
    ApprovalsListResponse,
    CustomerLedgerResponse,
    CustomersListResponse,
    DashboardOverviewResponse,
    InventoryListResponse,
    MetricsListResponse,
    SeedResponse,
    TransactionsListResponse,
    UndoRequest,
)
from app.schemas.common import ActorType, AlertStatus, ApprovalStatus, DEFAULT_STORE_ID
from app.schemas.domain import ReorderAlertDoc
from app.services.approval_service import ApprovalService
from app.services.dashboard_service import DashboardService
from app.services.seed_service import seed_demo_store
from app.services.transaction_service import DomainError, TransactionService

router = APIRouter(
    prefix="/api/v1",
    tags=["dashboard"],
    dependencies=[Depends(get_current_user)],
)


def get_dashboard_service(
    db: firestore.Client = Depends(get_firestore_client),
) -> DashboardService:
    return DashboardService(db)


@router.get("/dashboard/overview", response_model=DashboardOverviewResponse)
def get_dashboard_overview(
    store_id: str = Query(default=DEFAULT_STORE_ID),
    service: DashboardService = Depends(get_dashboard_service),
) -> DashboardOverviewResponse:
    return service.get_overview(store_id)


@router.get("/customers", response_model=CustomersListResponse)
def list_customers(
    store_id: str = Query(default=DEFAULT_STORE_ID),
    q: str | None = Query(default=None),
    service: DashboardService = Depends(get_dashboard_service),
) -> CustomersListResponse:
    return service.list_customers(store_id, q=q)


@router.get("/customers/{customer_id}/ledger", response_model=CustomerLedgerResponse)
def get_customer_ledger(
    customer_id: str,
    store_id: str = Query(default=DEFAULT_STORE_ID),
    service: DashboardService = Depends(get_dashboard_service),
) -> CustomerLedgerResponse:
    ledger = service.get_customer_ledger(store_id, customer_id)
    if ledger is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return ledger


@router.get("/inventory", response_model=InventoryListResponse)
def list_inventory(
    store_id: str = Query(default=DEFAULT_STORE_ID),
    q: str | None = Query(default=None),
    service: DashboardService = Depends(get_dashboard_service),
) -> InventoryListResponse:
    return service.list_inventory(store_id, q=q)


@router.get("/alerts", response_model=AlertsListResponse)
def list_alerts(
    store_id: str = Query(default=DEFAULT_STORE_ID),
    status: AlertStatus | None = Query(default=None),
    service: DashboardService = Depends(get_dashboard_service),
) -> AlertsListResponse:
    return service.list_alerts(store_id, status=status)


@router.post("/alerts/{alert_id}/acknowledge", response_model=ReorderAlertDoc)
def acknowledge_alert(
    alert_id: str,
    store_id: str = Query(default=DEFAULT_STORE_ID),
    service: DashboardService = Depends(get_dashboard_service),
) -> ReorderAlertDoc:
    updated = service.acknowledge_alert(store_id, alert_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="Reorder alert not found")
    return updated


@router.get("/transactions", response_model=TransactionsListResponse)
def list_transactions(
    store_id: str = Query(default=DEFAULT_STORE_ID),
    limit: int = Query(default=50, ge=1, le=200),
    service: DashboardService = Depends(get_dashboard_service),
) -> TransactionsListResponse:
    return service.list_transactions(store_id, limit=limit)


@router.get("/approvals", response_model=ApprovalsListResponse)
def list_approvals(
    store_id: str = Query(default=DEFAULT_STORE_ID),
    status: ApprovalStatus | None = Query(default=None),
    service: DashboardService = Depends(get_dashboard_service),
) -> ApprovalsListResponse:
    return service.list_approvals(store_id, status=status)


@router.get("/action-logs", response_model=ActionLogsListResponse)
def list_action_logs(
    store_id: str = Query(default=DEFAULT_STORE_ID),
    limit: int = Query(default=100, ge=1, le=300),
    service: DashboardService = Depends(get_dashboard_service),
) -> ActionLogsListResponse:
    return service.list_action_logs(store_id, limit=limit)


@router.get("/metrics", response_model=MetricsListResponse)
def list_metrics(
    store_id: str = Query(default=DEFAULT_STORE_ID),
    limit: int = Query(default=100, ge=1, le=300),
    service: DashboardService = Depends(get_dashboard_service),
) -> MetricsListResponse:
    return service.list_metrics(store_id, limit=limit)


@router.post("/dev/seed", response_model=SeedResponse)
def run_dev_seed(
    store_id: str = Query(default=DEFAULT_STORE_ID),
    force: bool = Query(default=False),
    _owner: AuthUser = Depends(require_owner),
    settings: Settings = Depends(get_settings),
    db: firestore.Client = Depends(get_firestore_client),
) -> SeedResponse:
    if not settings.enable_dev_seed:
        raise HTTPException(status_code=403, detail="Dev seed endpoint is disabled")
    return seed_demo_store(db=db, store_id=store_id, force=force)


def _raise_http_from_domain(exc: DomainError) -> HTTPException:
    status_map = {
        "TX_NOT_FOUND": 404,
        "APPROVAL_NOT_FOUND": 404,
        "PENDING_NOT_FOUND": 404,
        "CUSTOMER_NOT_FOUND": 404,
        "PRODUCT_NOT_FOUND": 404,
        "FAILED_REVALIDATION": 409,
        "ALREADY_REVERSED": 409,
        "ALREADY_DECIDED": 409,
        "INSUFFICIENT_STOCK": 409,
    }
    return HTTPException(
        status_code=status_map.get(exc.code, 400),
        detail=exc.message,
    )


@router.post("/transactions/{tx_id}/undo")
def undo_transaction_endpoint(
    tx_id: str,
    body: UndoRequest,
    store_id: str = Query(default=DEFAULT_STORE_ID),
    db: firestore.Client = Depends(get_firestore_client),
) -> dict:
    service = TransactionService(db)
    try:
        return service.undo_transaction(
            store_id=store_id,
            session_id=None,
            transaction_id=tx_id,
            reason=body.reason,
            actor=ActorType.OWNER,
        )
    except DomainError as exc:
        raise _raise_http_from_domain(exc) from exc


@router.post("/approvals/{approval_id}/approve")
async def approve_request_endpoint(
    approval_id: str,
    body: ApprovalDecisionRequest,
    store_id: str = Query(default=DEFAULT_STORE_ID),
    owner: AuthUser = Depends(require_owner),
    db: firestore.Client = Depends(get_firestore_client),
) -> dict:
    service = ApprovalService(db)
    try:
        result = service.approve(
            store_id=store_id,
            approval_id=approval_id,
            decided_by=owner.user_id,
            note=body.note,
        )
    except DomainError as exc:
        raise _raise_http_from_domain(exc) from exc

    tx = result["transaction"]
    await session_registry.notify_approval_resolution(
        result.get("session_id"),
        {
            "type": "approval_resolved",
            "status": "APPROVED",
            "approval": result["approval"],
            "transaction": tx,
            "spoken_notice": (
                f"Owner ne {result['approval']['customer_name']} ka udhaar approve kar diya hai "
                f"aur transaction {tx['tx_id']} save ho gaya hai."
            ),
        },
    )
    return result


@router.post("/approvals/{approval_id}/reject")
async def reject_request_endpoint(
    approval_id: str,
    body: ApprovalDecisionRequest,
    store_id: str = Query(default=DEFAULT_STORE_ID),
    owner: AuthUser = Depends(require_owner),
    db: firestore.Client = Depends(get_firestore_client),
) -> dict:
    service = ApprovalService(db)
    try:
        result = service.reject(
            store_id=store_id,
            approval_id=approval_id,
            decided_by=owner.user_id,
            note=body.note,
        )
    except DomainError as exc:
        raise _raise_http_from_domain(exc) from exc

    await session_registry.notify_approval_resolution(
        result.get("session_id"),
        {
            "type": "approval_resolved",
            "status": "REJECTED",
            "approval": result["approval"],
            "spoken_notice": (
                f"Owner ne {result['approval']['customer_name']} ki credit request reject kar di hai. "
                f"Reason: {body.note or 'Credit limit exceeded'}."
            ),
        },
    )
    return result

