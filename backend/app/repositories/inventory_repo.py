from datetime import datetime, timezone

from app.repositories.base import BaseFirestoreRepo
from app.schemas.common import AlertStatus
from app.schemas.domain import InventoryItemDoc, ReorderAlertDoc


class InventoryRepository(BaseFirestoreRepo):
    """Data access for inventory and reorder_alerts collections."""

    def get_product(self, product_id: str) -> InventoryItemDoc | None:
        return self.get_model("inventory", product_id, InventoryItemDoc)

    def list_inventory(self, store_id: str, query: str | None = None) -> list[InventoryItemDoc]:
        items = self.list_by_store(
            "inventory", store_id, InventoryItemDoc, sort_field="name_lower", descending=False
        )
        if not query or not query.strip():
            return items

        q = query.strip().lower()
        tokens = [t for t in q.split() if t]
        matches: list[InventoryItemDoc] = []
        for item in items:
            haystack = " ".join(
                [item.name_lower, item.sku.lower(), *[a.lower() for a in item.aliases]]
            )
            if q in haystack or all(tok in haystack for tok in tokens):
                matches.append(item)
        return matches

    def list_alerts(
        self, store_id: str, status: AlertStatus | None = None
    ) -> list[ReorderAlertDoc]:
        alerts = self.list_by_store(
            "reorder_alerts", store_id, ReorderAlertDoc, sort_field="updated_at", descending=True
        )
        if status is None:
            return alerts
        return [a for a in alerts if a.status == status]

    def get_alert(self, alert_id: str) -> ReorderAlertDoc | None:
        return self.get_model("reorder_alerts", alert_id, ReorderAlertDoc)

    def acknowledge_alert(self, alert_id: str) -> ReorderAlertDoc | None:
        alert = self.get_alert(alert_id)
        if alert is None:
            return None
        now = datetime.now(timezone.utc)
        self.db.collection("reorder_alerts").document(alert_id).update(
            {"status": AlertStatus.ACKNOWLEDGED.value, "updated_at": now}
        )
        return alert.model_copy(
            update={"status": AlertStatus.ACKNOWLEDGED, "updated_at": now}
        )
