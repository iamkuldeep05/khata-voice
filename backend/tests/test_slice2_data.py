from copy import deepcopy
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api.rest_routes import get_dashboard_service
from app.core.firestore import get_firestore_client
from app.main import app
from app.services.dashboard_service import DashboardService, compute_percentile
from app.services.seed_service import seed_demo_store


class FakeSnapshot:
    def __init__(self, doc_id: str, data: dict | None) -> None:
        self.id = doc_id
        self._data = deepcopy(data)

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict | None:
        return deepcopy(self._data)


class FakeDocumentRef:
    def __init__(self, store: dict[str, dict], doc_id: str) -> None:
        self._store = store
        self._doc_id = doc_id

    def get(self) -> FakeSnapshot:
        return FakeSnapshot(self._doc_id, self._store.get(self._doc_id))

    def set(self, payload: dict) -> None:
        self._store[self._doc_id] = deepcopy(payload)

    def update(self, fields: dict) -> None:
        if self._doc_id not in self._store:
            raise KeyError(self._doc_id)
        self._store[self._doc_id].update(deepcopy(fields))


class FakeQuery:
    def __init__(self, store: dict[str, dict], filters: list[tuple[str, str, object]]) -> None:
        self._store = store
        self._filters = filters

    def where(self, *, filter) -> "FakeQuery":
        return FakeQuery(
            self._store,
            [*self._filters, (filter.field_path, filter.op_string, filter.value)],
        )

    def stream(self):
        for doc_id, data in self._store.items():
            matched = True
            for field, op, val in self._filters:
                if op == "==" and data.get(field) != val:
                    matched = False
                    break
            if matched:
                yield FakeSnapshot(doc_id, data)


class FakeCollectionRef:
    def __init__(self, store: dict[str, dict]) -> None:
        self._store = store

    def document(self, doc_id: str) -> FakeDocumentRef:
        return FakeDocumentRef(self._store, doc_id)

    def where(self, *, filter) -> FakeQuery:
        return FakeQuery(self._store, [(filter.field_path, filter.op_string, filter.value)])


class FakeWriteBatch:
    def __init__(self) -> None:
        self._ops: list[tuple[FakeDocumentRef, dict]] = []

    def set(self, doc_ref: FakeDocumentRef, payload: dict) -> None:
        self._ops.append((doc_ref, payload))

    def commit(self) -> None:
        for doc_ref, payload in self._ops:
            doc_ref.set(payload)


class FakeFirestoreClient:
    def __init__(self) -> None:
        self._collections: dict[str, dict[str, dict]] = {}

    def collection(self, name: str) -> FakeCollectionRef:
        bucket = self._collections.setdefault(name, {})
        return FakeCollectionRef(bucket)

    def batch(self) -> FakeWriteBatch:
        return FakeWriteBatch()


def test_compute_percentile() -> None:
    assert compute_percentile([], 50.0) is None
    assert compute_percentile([420.0], 95.0) == 420.0
    assert compute_percentile([100.0, 200.0, 300.0, 400.0], 50.0) == 250.0
    assert compute_percentile([100.0, 200.0, 300.0, 400.0], 95.0) == 385.0


def test_seed_and_dashboard_rest_endpoints() -> None:
    fake_db = FakeFirestoreClient()

    app.dependency_overrides[get_firestore_client] = lambda: fake_db
    app.dependency_overrides[get_dashboard_service] = lambda: DashboardService(fake_db)

    try:
        client = TestClient(app)

        # Before seeding
        overview_empty = client.get("/api/v1/dashboard/overview")
        assert overview_empty.status_code == 200
        assert overview_empty.json()["seeded"] is False
        assert overview_empty.json()["total_customers"] == 0

        # Seed idempotently
        seed_1 = client.post("/api/v1/dev/seed")
        assert seed_1.status_code == 200
        assert seed_1.json()["seeded"] is True
        assert seed_1.json()["already_existed"] is False
        assert seed_1.json()["counts"]["customers"] == 5
        assert seed_1.json()["counts"]["inventory"] == 8

        seed_2 = client.post("/api/v1/dev/seed")
        assert seed_2.status_code == 200
        assert seed_2.json()["seeded"] is False
        assert seed_2.json()["already_existed"] is True

        # Overview populated with real data
        overview = client.get("/api/v1/dashboard/overview")
        assert overview.status_code == 200
        ov = overview.json()
        assert ov["seeded"] is True
        assert ov["store_name"] == "Sharma Kirana & General Store"
        assert ov["total_customers"] == 5
        assert ov["total_outstanding_credit_paise"] == 670000  # 120000+420000+85000+45000+0
        assert ov["total_inventory_items"] == 8
        assert ov["open_low_stock_alerts"] == 2

        # Duplicate Ramesh search returns both Ramesh records
        ramesh_resp = client.get("/api/v1/customers?q=ramesh")
        assert ramesh_resp.status_code == 200
        assert ramesh_resp.json()["total"] == 2

        # Customer ledger
        ledger_resp = client.get("/api/v1/customers/cust_ramesh_gupta/ledger")
        assert ledger_resp.status_code == 200
        assert ledger_resp.json()["customer"]["name"] == "Ramesh Gupta"
        assert len(ledger_resp.json()["transactions"]) == 1

        # Inventory search by Hindi/Hinglish alias
        maggi_resp = client.get("/api/v1/inventory?q=maggi")
        assert maggi_resp.status_code == 200
        assert maggi_resp.json()["total"] == 1
        assert maggi_resp.json()["items"][0]["stock_qty"] == 48

        # Alerts list & acknowledge
        alerts_resp = client.get("/api/v1/alerts?status=OPEN")
        assert alerts_resp.status_code == 200
        assert alerts_resp.json()["total"] == 2
        alert_id = alerts_resp.json()["items"][0]["alert_id"]

        ack_resp = client.post(f"/api/v1/alerts/{alert_id}/acknowledge")
        assert ack_resp.status_code == 200
        assert ack_resp.json()["status"] == "ACKNOWLEDGED"

        alerts_open_after = client.get("/api/v1/alerts?status=OPEN")
        assert alerts_open_after.json()["total"] == 1

        # Action logs
        logs_resp = client.get("/api/v1/action-logs")
        assert logs_resp.status_code == 200
        assert logs_resp.json()["total"] == 1
    finally:
        app.dependency_overrides.clear()
