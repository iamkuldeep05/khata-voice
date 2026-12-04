from app.repositories.base import BaseFirestoreRepo
from app.schemas.domain import PendingTransactionDoc, TransactionDoc


class TransactionRepository(BaseFirestoreRepo):
    """Data access for transactions and pending_transactions collections."""

    def get_transaction(self, tx_id: str) -> TransactionDoc | None:
        return self.get_model("transactions", tx_id, TransactionDoc)

    def get_pending(self, pending_id: str) -> PendingTransactionDoc | None:
        return self.get_model("pending_transactions", pending_id, PendingTransactionDoc)

    def list_transactions(
        self, store_id: str, customer_id: str | None = None, limit: int = 50
    ) -> list[TransactionDoc]:
        txs = self.list_by_store(
            "transactions", store_id, TransactionDoc, sort_field="created_at", descending=True
        )
        if customer_id:
            txs = [tx for tx in txs if tx.customer_id == customer_id]
        return txs[:limit]
