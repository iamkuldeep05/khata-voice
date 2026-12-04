from app.repositories.base import BaseFirestoreRepo
from app.schemas.domain import CustomerDoc


class CustomerRepository(BaseFirestoreRepo):
    """Data access for customers collection."""

    def get_customer(self, customer_id: str) -> CustomerDoc | None:
        return self.get_model("customers", customer_id, CustomerDoc)

    def list_customers(self, store_id: str, query: str | None = None) -> list[CustomerDoc]:
        customers = self.list_by_store(
            "customers", store_id, CustomerDoc, sort_field="name_lower", descending=False
        )
        if not query or not query.strip():
            return customers

        q = query.strip().lower()
        tokens = [t for t in q.split() if t]
        matches: list[CustomerDoc] = []
        for cust in customers:
            haystack = " ".join(
                [cust.name_lower, cust.phone.lower(), cust.locality.lower(), *[a.lower() for a in cust.aliases]]
            )
            if q in haystack or all(tok in haystack for tok in tokens):
                matches.append(cust)
        return matches
