from app.repositories.base import BaseFirestoreRepo
from app.schemas.domain import StoreDoc, UserDoc


class StoreRepository(BaseFirestoreRepo):
    """Data access for stores and users collections."""

    def get_store(self, store_id: str) -> StoreDoc | None:
        return self.get_model("stores", store_id, StoreDoc)

    def list_users(self, store_id: str) -> list[UserDoc]:
        return self.list_by_store("users", store_id, UserDoc, sort_field="name", descending=False)
