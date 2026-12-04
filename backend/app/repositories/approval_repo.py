from app.repositories.base import BaseFirestoreRepo
from app.schemas.common import ApprovalStatus
from app.schemas.domain import ApprovalDoc


class ApprovalRepository(BaseFirestoreRepo):
    """Data access for approvals collection."""

    def get_approval(self, approval_id: str) -> ApprovalDoc | None:
        return self.get_model("approvals", approval_id, ApprovalDoc)

    def list_approvals(
        self, store_id: str, status: ApprovalStatus | None = None
    ) -> list[ApprovalDoc]:
        approvals = self.list_by_store(
            "approvals", store_id, ApprovalDoc, sort_field="created_at", descending=True
        )
        if status is None:
            return approvals
        return [a for a in approvals if a.status == status]
