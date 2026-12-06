from pydantic import BaseModel

from app.schemas.domain import (
    ActionLogDoc,
    ApprovalDoc,
    CustomerDoc,
    InventoryItemDoc,
    MetricDoc,
    ReorderAlertDoc,
    TransactionDoc,
)


class DashboardOverviewResponse(BaseModel):
    store_id: str
    store_name: str | None = None
    seeded: bool
    total_customers: int
    total_outstanding_credit_paise: int
    today_tx_count: int
    today_credit_volume_paise: int
    total_inventory_items: int
    open_low_stock_alerts: int
    pending_approvals_count: int
    p50_latency_ms: float | None = None
    p95_latency_ms: float | None = None


class CustomerLedgerResponse(BaseModel):
    customer: CustomerDoc
    transactions: list[TransactionDoc]


class SeedResponse(BaseModel):
    store_id: str
    seeded: bool
    already_existed: bool
    counts: dict[str, int]


class CustomersListResponse(BaseModel):
    items: list[CustomerDoc]
    total: int


class InventoryListResponse(BaseModel):
    items: list[InventoryItemDoc]
    total: int


class AlertsListResponse(BaseModel):
    items: list[ReorderAlertDoc]
    total: int


class TransactionsListResponse(BaseModel):
    items: list[TransactionDoc]
    total: int


class ApprovalsListResponse(BaseModel):
    items: list[ApprovalDoc]
    total: int


class ActionLogsListResponse(BaseModel):
    items: list[ActionLogDoc]
    total: int


class MetricsListResponse(BaseModel):
    items: list[MetricDoc]
    p50_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    total: int


class UndoRequest(BaseModel):
    reason: str = "Shopkeeper requested undo"


class ApprovalDecisionRequest(BaseModel):
    decided_by: str = "user_owner_1"
    note: str | None = None


