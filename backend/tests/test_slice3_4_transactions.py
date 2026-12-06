from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.agent.tools import ToolExecutor
from app.core.firestore import get_firestore_client
from app.main import app
from app.services.seed_service import seed_demo_store
from app.services.transaction_service import DomainError, TransactionService


class _FakeSnapshot:
    def __init__(self, doc_id: str, data: dict | None) -> None:
        self.id = doc_id
        self._data = deepcopy(data)

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict | None:
        return deepcopy(self._data)


class _FakeDocRef:
    def __init__(self, store: dict[str, dict], doc_id: str) -> None:
        self._store = store
        self._doc_id = doc_id

    def get(self, transaction=None) -> _FakeSnapshot:
        if transaction is not None and getattr(transaction, "_ops", None):
            raise RuntimeError("Attempted read after write in a transaction.")
        return _FakeSnapshot(self._doc_id, self._store.get(self._doc_id))

    def set(self, payload: dict) -> None:
        self._store[self._doc_id] = deepcopy(payload)

    def update(self, fields: dict) -> None:
        if self._doc_id not in self._store:
            raise KeyError(self._doc_id)
        self._store[self._doc_id].update(deepcopy(fields))


class _FakeQuery:
    def __init__(self, store: dict[str, dict], filters: list[tuple[str, str, object]]) -> None:
        self._store = store
        self._filters = filters

    def where(self, *, filter) -> "_FakeQuery":
        return _FakeQuery(
            self._store,
            [*self._filters, (filter.field_path, filter.op_string, filter.value)],
        )

    def stream(self):
        for doc_id, data in self._store.items():
            if all(op == "==" and data.get(field) == val for field, op, val in self._filters):
                yield _FakeSnapshot(doc_id, data)


class _FakeCollection:
    def __init__(self, store: dict[str, dict]) -> None:
        self._store = store

    def document(self, doc_id: str) -> _FakeDocRef:
        return _FakeDocRef(self._store, doc_id)

    def where(self, *, filter) -> _FakeQuery:
        return _FakeQuery(self._store, [(filter.field_path, filter.op_string, filter.value)])


class _FakeWriteBatch:
    def __init__(self) -> None:
        self._ops: list[tuple[_FakeDocRef, dict]] = []

    def set(self, doc_ref: _FakeDocRef, payload: dict) -> None:
        self._ops.append((doc_ref, payload))

    def commit(self) -> None:
        for doc_ref, payload in self._ops:
            doc_ref.set(payload)


class _FakeTransaction:
    """Supports Firestore Transaction API over the in-memory store."""

    def __init__(self) -> None:
        self._read_only = False
        self._max_attempts = 1
        self._id = b"fake-tx"
        self._ops: list[tuple[str, _FakeDocRef, dict]] = []

    def _begin(self, retry_id=None) -> None:
        pass

    def _commit(self) -> list:
        for op, doc_ref, payload in self._ops:
            if op == "set":
                doc_ref.set(payload)
            elif op == "update":
                doc_ref.update(payload)
        return []

    def _rollback(self) -> None:
        self._ops.clear()

    def _clean_up(self) -> None:
        pass

    def set(self, doc_ref: _FakeDocRef, payload: dict) -> None:
        self._ops.append(("set", doc_ref, deepcopy(payload)))

    def update(self, doc_ref: _FakeDocRef, fields: dict) -> None:
        self._ops.append(("update", doc_ref, deepcopy(fields)))


class InMemoryFirestore:
    def __init__(self) -> None:
        self._collections: dict[str, dict[str, dict]] = {}

    def collection(self, name: str) -> _FakeCollection:
        return _FakeCollection(self._collections.setdefault(name, {}))

    def batch(self) -> _FakeWriteBatch:
        return _FakeWriteBatch()

    def transaction(self) -> _FakeTransaction:
        return _FakeTransaction()


def _seeded_db() -> InMemoryFirestore:
    db = InMemoryFirestore()
    seed_demo_store(db)
    return db


def test_duplicate_customer_and_negative_stock_guards() -> None:
    db = _seeded_db()
    executor = ToolExecutor(db, "store_sharma_kirana", "sess-1")

    # Ambiguous customer search ("Ramesh" -> 2 matches)
    res_cust, _ = executor.execute("search_customer", {"query": "Ramesh"})
    assert res_cust["ok"] is True
    assert res_cust["status"] == "AMBIGUOUS"
    assert res_cust["count"] == 2

    # Negative stock prevention (Maggi has 48 in seed)
    res_prep, _ = executor.execute(
        "prepare_transaction",
        {
            "customer_id": "cust_ramesh_gupta",
            "credit_delta_paise": 50000,
            "items": [{"product_id": "prod_maggi_70g", "qty_delta": -100}],
        },
    )
    assert res_prep["ok"] is False
    assert res_prep["error_code"] == "INSUFFICIENT_STOCK"


def test_correction_invalidation_confirmation_gate_idempotency_and_undo() -> None:
    db = _seeded_db()
    executor = ToolExecutor(db, "store_sharma_kirana", "sess-corr")

    # Step 1: Initial draft (500 Rs udhaar, 5 Maggi)
    p1, _ = executor.execute(
        "prepare_transaction",
        {
            "customer_id": "cust_ramesh_gupta",
            "credit_delta_paise": 50000,
            "items": [{"product_id": "prod_maggi_70g", "qty_delta": -5}],
        },
    )
    assert p1["ok"] is True
    assert p1["version"] == 1
    pending_id = p1["pending_id"]

    # Attempting execution without confirmation must fail
    exec_unconfirmed, _ = executor.execute(
        "execute_transaction",
        {
            "pending_id": pending_id,
            "version": 1,
            "idempotency_key": p1["idempotency_key"],
        },
    )
    assert exec_unconfirmed["ok"] is False
    assert exec_unconfirmed["error_code"] == "CONFIRMATION_REQUIRED"

    # Confirm v1, then user corrects ("nahi, 800 kar do aur 10 Maggi")
    c1, _ = executor.execute("confirm_transaction", {"pending_id": pending_id, "version": 1})
    assert c1["ok"] is True

    p2, _ = executor.execute(
        "prepare_transaction",
        {
            "customer_id": "cust_ramesh_gupta",
            "credit_delta_paise": 80000,
            "items": [{"product_id": "prod_maggi_70g", "qty_delta": -35}],
            "pending_id": pending_id,
        },
    )
    assert p2["ok"] is True
    assert p2["version"] == 2
    assert p2["pending_tx"]["confirmed_at"] is None

    # Old version v1 cannot be executed after correction
    stale_exec, _ = executor.execute(
        "execute_transaction",
        {
            "pending_id": pending_id,
            "version": 1,
            "idempotency_key": p1["idempotency_key"],
        },
    )
    assert stale_exec["ok"] is False
    assert stale_exec["error_code"] == "STALE_VERSION"

    # Confirm v2 & execute atomically
    c2, _ = executor.execute("confirm_transaction", {"pending_id": pending_id, "version": 2})
    assert c2["ok"] is True
    assert c2["status"] == "CONFIRMED"

    e1, _ = executor.execute(
        "execute_transaction",
        {
            "pending_id": pending_id,
            "version": 2,
            "idempotency_key": p2["idempotency_key"],
        },
    )
    assert e1["ok"] is True
    assert e1["duplicate_prevented"] is False
    tx_id = e1["transaction"]["tx_id"]

    # Ramesh Gupta: 120000 + 80000 = 200000; Maggi: 48 - 35 = 13 (<= reorder_threshold 15 -> alert!)
    assert db.collection("customers").document("cust_ramesh_gupta").get().to_dict()["balance_paise"] == 200000
    assert db.collection("inventory").document("prod_maggi_70g").get().to_dict()["stock_qty"] == 13
    assert "Maggi Masala Noodles 70g" in e1["alerts_created"]

    # Idempotency: second execute with same key prevents duplicate mutation
    e2, _ = executor.execute(
        "execute_transaction",
        {
            "pending_id": pending_id,
            "version": 2,
            "idempotency_key": p2["idempotency_key"],
        },
    )
    assert e2["ok"] is True
    assert e2["duplicate_prevented"] is True
    assert db.collection("customers").document("cust_ramesh_gupta").get().to_dict()["balance_paise"] == 200000

    # Undo via compensating transaction
    u1, _ = executor.execute(
        "undo_transaction",
        {"transaction_id": tx_id, "reason": "Wrong customer"},
    )
    assert u1["ok"] is True
    assert db.collection("customers").document("cust_ramesh_gupta").get().to_dict()["balance_paise"] == 120000
    assert db.collection("inventory").document("prod_maggi_70g").get().to_dict()["stock_qty"] == 48
    assert db.collection("transactions").document(tx_id).get().to_dict()["status"] == "REVERSED"

    # Double undo blocked
    u2, _ = executor.execute("undo_transaction", {"transaction_id": tx_id, "reason": "Repeat"})
    assert u2["ok"] is False
    assert u2["error_code"] == "ALREADY_REVERSED"


def test_hitl_approval_flow_approve_reject_and_revalidation() -> None:
    db = _seeded_db()
    app.dependency_overrides[get_firestore_client] = lambda: db

    try:
        client = TestClient(app)
        staff_token = client.post(
            "/api/v1/auth/login",
            json={"username": "staff", "password": "staff123"},
        ).json()["access_token"]
        owner_token = client.post(
            "/api/v1/auth/login",
            json={"username": "owner", "password": "owner123"},
        ).json()["access_token"]
        staff_headers = {"Authorization": f"Bearer {staff_token}"}
        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        executor = ToolExecutor(db, "store_sharma_kirana", "sess-hitl")

        # Ramesh Verma has balance 420000, limit 450000 -> +80000 breaches limit!
        prep, _ = executor.execute(
            "prepare_transaction",
            {
                "customer_id": "cust_ramesh_verma",
                "credit_delta_paise": 80000,
                "items": [{"product_id": "prod_tata_salt_1kg", "qty_delta": -2}],
            },
        )
        assert prep["ok"] is True
        assert prep["requires_approval"] is True

        conf, _ = executor.execute(
            "confirm_transaction",
            {"pending_id": prep["pending_id"], "version": prep["version"]},
        )
        assert conf["ok"] is True
        assert conf["status"] == "REQUIRES_APPROVAL"

        # Direct execution without owner approval must fail
        blocked, _ = executor.execute(
            "execute_transaction",
            {
                "pending_id": prep["pending_id"],
                "version": prep["version"],
                "idempotency_key": prep["idempotency_key"],
            },
        )
        assert blocked["ok"] is False
        assert blocked["error_code"] == "CONFIRMATION_REQUIRED"

        # Create approval request
        req, _ = executor.execute(
            "request_approval",
            {
                "pending_id": prep["pending_id"],
                "version": prep["version"],
                "reason": "Credit limit exceeded",
            },
        )
        assert req["ok"] is True
        approval_id = req["approval"]["approval_id"]

        # Operator cannot approve credit-limit breaches (403)
        forbidden_resp = client.post(
            f"/api/v1/approvals/{approval_id}/approve",
            json={"note": "Self approve attempt"},
            headers=staff_headers,
        )
        assert forbidden_resp.status_code == 403

        # Approve via REST API -> revalidates & executes atomically
        approve_resp = client.post(
            f"/api/v1/approvals/{approval_id}/approve",
            json={"decided_by": "user_owner_1", "note": "Regular customer"},
            headers=owner_headers,
        )
        assert approve_resp.status_code == 200
        assert approve_resp.json()["approval"]["status"] == "APPROVED"
        assert db.collection("customers").document("cust_ramesh_verma").get().to_dict()["balance_paise"] == 500000
        assert db.collection("inventory").document("prod_tata_salt_1kg").get().to_dict()["stock_qty"] == 28

        # Second request where stock drops before owner approves -> 409 FAILED_REVALIDATION
        prep2, _ = executor.execute(
            "prepare_transaction",
            {
                "customer_id": "cust_ramesh_verma",
                "credit_delta_paise": 50000,
                "items": [{"product_id": "prod_tata_salt_1kg", "qty_delta": -20}],
            },
        )
        executor.execute(
            "confirm_transaction",
            {"pending_id": prep2["pending_id"], "version": prep2["version"]},
        )
        req2, _ = executor.execute(
            "request_approval",
            {
                "pending_id": prep2["pending_id"],
                "version": prep2["version"],
                "reason": "Credit limit exceeded",
            },
        )
        # Simulate concurrent sale exhausting Tata Salt down to 5 before owner approves
        db.collection("inventory").document("prod_tata_salt_1kg").update({"stock_qty": 5})

        fail_resp = client.post(
            f"/api/v1/approvals/{req2['approval']['approval_id']}/approve",
            json={"decided_by": "user_owner_1"},
            headers=owner_headers,
        )
        assert fail_resp.status_code == 409
        assert (
            db.collection("approvals")
            .document(req2["approval"]["approval_id"])
            .get()
            .to_dict()["status"]
            == "FAILED_REVALIDATION"
        )

        # Reject path
        prep3, _ = executor.execute(
            "prepare_transaction",
            {
                "customer_id": "cust_ramesh_verma",
                "credit_delta_paise": 50000,
                "items": [],
            },
        )
        executor.execute(
            "confirm_transaction",
            {"pending_id": prep3["pending_id"], "version": prep3["version"]},
        )
        req3, _ = executor.execute(
            "request_approval",
            {
                "pending_id": prep3["pending_id"],
                "version": prep3["version"],
                "reason": "Credit limit exceeded",
            },
        )
        rej_resp = client.post(
            f"/api/v1/approvals/{req3['approval']['approval_id']}/reject",
            json={"decided_by": "user_owner_1", "note": "Clear old dues first"},
            headers=owner_headers,
        )
        assert rej_resp.status_code == 200
        assert rej_resp.json()["approval"]["status"] == "REJECTED"
    finally:
        app.dependency_overrides.clear()


def test_ws_tool_call_and_cancellation_safety() -> None:
    import asyncio
    from app.agent import live_session as ls

    db = _seeded_db()

    class ToolFakeSession:
        def __init__(self) -> None:
            self.sent_responses: list = []
            self._turns = [
                [
                    SimpleNamespace(
                        data=None,
                        server_content=None,
                        tool_call_cancellation=SimpleNamespace(ids=["tc-canceled"]),
                        tool_call=SimpleNamespace(
                            function_calls=[
                                SimpleNamespace(
                                    id="tc-canceled",
                                    name="prepare_transaction",
                                    args={
                                        "customer_id": "cust_ramesh_gupta",
                                        "credit_delta_paise": 50000,
                                        "items": [],
                                    },
                                ),
                                SimpleNamespace(
                                    id="tc-search",
                                    name="search_customer",
                                    args={"query": "Suresh"},
                                ),
                            ]
                        ),
                    ),
                    SimpleNamespace(
                        data=b"\x01\x00",
                        server_content=SimpleNamespace(
                            input_transcription=None,
                            output_transcription=SimpleNamespace(
                                text="Suresh Patel mil gaye.", finished=True
                            ),
                            interrupted=False,
                            turn_complete=True,
                        ),
                        tool_call=None,
                        tool_call_cancellation=None,
                    ),
                ]
            ]

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def send_realtime_input(self, **kwargs):
            pass

        async def send_tool_response(self, *, function_responses):
            self.sent_responses.extend(function_responses)

        async def receive(self):
            if not self._turns:
                await asyncio.sleep(5.0)
                return
            for msg in self._turns.pop(0):
                await asyncio.sleep(0.005)
                yield msg

    fake_sess = ToolFakeSession()
    fake_client = SimpleNamespace(
        aio=SimpleNamespace(live=SimpleNamespace(connect=lambda **kwargs: fake_sess))
    )

    with (
        patch.object(ls, "create_genai_client", return_value=fake_client),
        patch.object(ls, "get_firestore_client", return_value=db),
    ):
        client = TestClient(app)
        token = client.post(
            "/api/v1/auth/login",
            json={"username": "staff", "password": "staff123"},
        ).json()["access_token"]
        with client.websocket_connect(f"/ws/voice/ws-tool-test?token={token}") as ws:
            events: list[dict] = []
            while not any(e.get("type") == "turn_complete" for e in events):
                msg = ws.receive()
                if msg.get("text"):
                    events.append(json.loads(msg["text"]))

            # Only tc-search executed; tc-canceled was skipped
            assert len(fake_sess.sent_responses) == 1
            assert fake_sess.sent_responses[0].name == "search_customer"
            assert fake_sess.sent_responses[0].response["count"] == 1
            assert any(
                e.get("type") == "tool_event" and e.get("status") == "canceled"
                for e in events
            )
            assert any(
                e.get("type") == "tool_event"
                and e.get("tool") == "search_customer"
                and e.get("status") == "completed"
                for e in events
            )
            ws.send_text(json.dumps({"type": "stop"}))
            import time
            time.sleep(0.05)


def test_send_whatsapp_hisaab_demo_mode_anil_and_override() -> None:
    db = _seeded_db()
    executor = ToolExecutor(db, "store_sharma_kirana", "sess-hisaab")

    # Search "Anil ji" -> finds Anil Sharma
    search_res, _ = executor.execute("search_customer", {"query": "Anil ji"})
    assert search_res["ok"] is True
    assert search_res["count"] == 1
    assert search_res["customers"][0]["customer_id"] == "cust_anil_sharma"

    # Uses customer's saved phone from Firestore when no override given
    res1, _ = executor.execute(
        "send_whatsapp_hisaab",
        {"customer_id": "cust_anil_sharma"},
    )
    assert res1["ok"] is True
    assert res1["channel"] == "WHATSAPP_DEMO"
    assert res1["sent_to"] == "+919800000106"
    assert res1["balance_paise"] == 95000
    assert "Anil Sharma" in res1["display_message"]

    # Uses runtime phone_override when shopkeeper speaks a phone number
    res2, _ = executor.execute(
        "send_whatsapp_hisaab",
        {"customer_id": "cust_suresh_patel", "phone_override": "9876543210"},
    )
    assert res2["ok"] is True
    assert res2["sent_to"] == "9876543210"
    assert res2["balance_paise"] == 85000



