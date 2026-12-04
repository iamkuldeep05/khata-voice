from datetime import datetime, timezone
from typing import Any, TypeVar

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import BaseModel

TModel = TypeVar("TModel", bound=BaseModel)

EPOCH_UTC = datetime(1970, 1, 1, tzinfo=timezone.utc)


def normalize_timestamp(value: Any) -> datetime:
    """Normalize Firestore or Python datetimes into timezone-aware UTC datetimes for sorting."""
    if value is None:
        return EPOCH_UTC
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    return EPOCH_UTC


class BaseFirestoreRepo:
    """Shared Firestore helpers avoiding duplicated query/serialization boilerplate."""

    def __init__(self, db: firestore.Client) -> None:
        self.db = db

    def get_model(
        self, collection_name: str, doc_id: str, model_cls: type[TModel]
    ) -> TModel | None:
        snap = self.db.collection(collection_name).document(doc_id).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        return model_cls.model_validate(data)

    def list_by_store(
        self,
        collection_name: str,
        store_id: str,
        model_cls: type[TModel],
        sort_field: str | None = None,
        descending: bool = True,
        limit: int | None = None,
    ) -> list[TModel]:
        query = self.db.collection(collection_name).where(
            filter=FieldFilter("store_id", "==", store_id)
        )
        docs = [model_cls.model_validate(snap.to_dict() or {}) for snap in query.stream()]
        if sort_field:
            docs.sort(
                key=lambda item: normalize_timestamp(getattr(item, sort_field, None))
                if "at" in sort_field
                else (getattr(item, sort_field, "") or ""),
                reverse=descending,
            )
        if limit is not None:
            return docs[:limit]
        return docs

    def upsert_dict(
        self, collection_name: str, doc_id: str, payload: dict[str, Any]
    ) -> None:
        self.db.collection(collection_name).document(doc_id).set(payload)
