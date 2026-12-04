import math
from datetime import datetime, timezone

from google.cloud import firestore

from app.repositories.approval_repo import ApprovalRepository
from app.repositories.audit_repo import AuditRepository
from app.repositories.customer_repo import CustomerRepository
from app.repositories.inventory_repo import InventoryRepository
from app.repositories.store_repo import StoreRepository
from app.repositories.transaction_repo import TransactionRepository
from app.schemas.api import (
    ActionLogsListResponse,
    AlertsListResponse,
    ApprovalsListResponse,
    CustomerLedgerResponse,
    CustomersListResponse,
    DashboardOverviewResponse,
    InventoryListResponse,
    MetricsListResponse,
    TransactionsListResponse,
)
from app.schemas.common import AlertStatus, ApprovalStatus, TransactionStatus
from app.schemas.domain import ReorderAlertDoc


def compute_percentile(values: list[float], pct: float) -> float | None:
    """Compute linear-interpolated percentile in ms from a non-empty list."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 1)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return round(ordered[lower], 1)
    frac = rank - lower
    interpolated = ordered[lower] + (ordered[upper] - ordered[lower]) * frac
    return round(interpolated, 1)


class DashboardService:
    """Read-only dashboard aggregation and alert acknowledgment service."""

    def __init__(self, db: firestore.Client) -> None:
        self.stores = StoreRepository(db)
        self.customers = CustomerRepository(db)
        self.inventory = InventoryRepository(db)
        self.transactions = TransactionRepository(db)
        self.approvals = ApprovalRepository(db)
        self.audit = AuditRepository(db)

    def get_overview(self, store_id: str) -> DashboardOverviewResponse:
        store = self.stores.get_store(store_id)
        customers = self.customers.list_customers(store_id)
        inventory = self.inventory.list_inventory(store_id)
        open_alerts = self.inventory.list_alerts(store_id, status=AlertStatus.OPEN)
        pending_approvals = self.approvals.list_approvals(
            store_id, status=ApprovalStatus.PENDING
        )
        txs = self.transactions.list_transactions(store_id, limit=200)
        metrics = self.audit.list_metrics(store_id, limit=200)

        today_utc = datetime.now(timezone.utc).date()
        today_committed = [
            tx
            for tx in txs
            if tx.status == TransactionStatus.COMMITTED
            and tx.created_at is not None
            and tx.created_at.astimezone(timezone.utc).date() == today_utc
        ]
        today_credit_volume = sum(
            max(0, tx.credit_delta_paise) for tx in today_committed
        )
        latencies = [m.first_audio_latency_ms for m in metrics]

        return DashboardOverviewResponse(
            store_id=store_id,
            store_name=store.name if store else None,
            seeded=store is not None,
            total_customers=len(customers),
            total_outstanding_credit_paise=sum(c.balance_paise for c in customers),
            today_tx_count=len(today_committed),
            today_credit_volume_paise=today_credit_volume,
            total_inventory_items=len(inventory),
            open_low_stock_alerts=len(open_alerts),
            pending_approvals_count=len(pending_approvals),
            p50_latency_ms=compute_percentile(latencies, 50.0),
            p95_latency_ms=compute_percentile(latencies, 95.0),
        )

    def list_customers(
        self, store_id: str, q: str | None = None
    ) -> CustomersListResponse:
        items = self.customers.list_customers(store_id, query=q)
        return CustomersListResponse(items=items, total=len(items))

    def get_customer_ledger(
        self, store_id: str, customer_id: str
    ) -> CustomerLedgerResponse | None:
        customer = self.customers.get_customer(customer_id)
        if customer is None or customer.store_id != store_id:
            return None
        txs = self.transactions.list_transactions(
            store_id, customer_id=customer_id, limit=100
        )
        return CustomerLedgerResponse(customer=customer, transactions=txs)

    def list_inventory(
        self, store_id: str, q: str | None = None
    ) -> InventoryListResponse:
        items = self.inventory.list_inventory(store_id, query=q)
        return InventoryListResponse(items=items, total=len(items))

    def list_alerts(
        self, store_id: str, status: AlertStatus | None = None
    ) -> AlertsListResponse:
        items = self.inventory.list_alerts(store_id, status=status)
        return AlertsListResponse(items=items, total=len(items))

    def acknowledge_alert(
        self, store_id: str, alert_id: str
    ) -> ReorderAlertDoc | None:
        alert = self.inventory.get_alert(alert_id)
        if alert is None or alert.store_id != store_id:
            return None
        return self.inventory.acknowledge_alert(alert_id)

    def list_transactions(
        self, store_id: str, limit: int = 50
    ) -> TransactionsListResponse:
        items = self.transactions.list_transactions(store_id, limit=limit)
        return TransactionsListResponse(items=items, total=len(items))

    def list_approvals(
        self, store_id: str, status: ApprovalStatus | None = None
    ) -> ApprovalsListResponse:
        items = self.approvals.list_approvals(store_id, status=status)
        return ApprovalsListResponse(items=items, total=len(items))

    def list_action_logs(
        self, store_id: str, limit: int = 100
    ) -> ActionLogsListResponse:
        items = self.audit.list_action_logs(store_id, limit=limit)
        return ActionLogsListResponse(items=items, total=len(items))

    def list_metrics(self, store_id: str, limit: int = 100) -> MetricsListResponse:
        items = self.audit.list_metrics(store_id, limit=limit)
        latencies = [m.first_audio_latency_ms for m in items]
        return MetricsListResponse(
            items=items,
            p50_latency_ms=compute_percentile(latencies, 50.0),
            p95_latency_ms=compute_percentile(latencies, 95.0),
            total=len(items),
        )
