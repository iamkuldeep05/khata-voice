from functools import lru_cache

from google.cloud import firestore

from app.core.config import get_settings


@lru_cache(maxsize=1)
def get_firestore_client() -> firestore.Client:
    """Return a cached Firestore client using Application Default Credentials."""
    settings = get_settings()
    return firestore.Client(
        project=settings.google_cloud_project,
        database=settings.firestore_database,
    )
