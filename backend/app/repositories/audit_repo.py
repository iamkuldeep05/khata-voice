from app.repositories.base import BaseFirestoreRepo
from app.schemas.domain import ActionLogDoc, MetricDoc, SessionDoc


class AuditRepository(BaseFirestoreRepo):
    """Data access for action_logs, sessions, and metrics collections."""

    def list_action_logs(self, store_id: str, limit: int = 100) -> list[ActionLogDoc]:
        return self.list_by_store(
            "action_logs",
            store_id,
            ActionLogDoc,
            sort_field="created_at",
            descending=True,
            limit=limit,
        )

    def list_metrics(self, store_id: str, limit: int = 100) -> list[MetricDoc]:
        return self.list_by_store(
            "metrics",
            store_id,
            MetricDoc,
            sort_field="created_at",
            descending=True,
            limit=limit,
        )

    def get_session(self, session_id: str) -> SessionDoc | None:
        return self.get_model("sessions", session_id, SessionDoc)
