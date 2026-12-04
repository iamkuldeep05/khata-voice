from typing import Any, Callable, TypeVar

from google.cloud import firestore

TResult = TypeVar("TResult")


def run_in_transaction(
    db: firestore.Client,
    fn: Callable[[Any], TResult],
) -> TResult:
    """Execute fn(transaction) atomically using Firestore transactional retry."""
    transaction = db.transaction()

    @firestore.transactional
    def _wrapped(tx: Any) -> TResult:
        return fn(tx)

    return _wrapped(transaction)
