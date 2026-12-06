from datetime import datetime, timezone

from google.cloud import firestore

from app.schemas.api import SeedResponse
from app.schemas.common import (
    ActionEventType,
    ActorType,
    AlertStatus,
    DEFAULT_STORE_ID,
    TransactionStatus,
    TransactionType,
    UserRole,
)


def seed_demo_store(
    db: firestore.Client,
    store_id: str = DEFAULT_STORE_ID,
    force: bool = False,
) -> SeedResponse:
    """Idempotently populate synthetic Indian kirana demo data into Firestore."""
    store_ref = db.collection("stores").document(store_id)
    if store_ref.get().exists and not force:
        return SeedResponse(
            store_id=store_id,
            seeded=False,
            already_existed=True,
            counts={},
        )

    now = datetime.now(timezone.utc)
    batch = db.batch()

    batch.set(
        store_ref,
        {
            "store_id": store_id,
            "name": "Sharma Kirana & General Store",
            "owner_user_id": "user_owner_1",
            "currency": "INR",
            "default_credit_limit_paise": 500000,
            "pending_ttl_seconds": 300,
            "created_at": now,
        },
    )

    users = [
        {
            "user_id": "user_owner_1",
            "store_id": store_id,
            "name": "Rajesh Sharma",
            "role": UserRole.OWNER.value,
            "phone": "+919800000001",
            "is_active": True,
        },
        {
            "user_id": "user_staff_1",
            "store_id": store_id,
            "name": "Vikram Kumar",
            "role": UserRole.OPERATOR.value,
            "phone": "+919800000002",
            "is_active": True,
        },
    ]
    for user in users:
        batch.set(db.collection("users").document(user["user_id"]), user)

    customers = [
        {
            "customer_id": "cust_ramesh_gupta",
            "store_id": store_id,
            "name": "Ramesh Gupta",
            "name_lower": "ramesh gupta",
            "aliases": ["ramesh", "ramesh ji", "ramesh gupta", "gali 3 ramesh", "ரமேஷ்", "ரமேஷ் குப்தா"],
            "phone": "+919800000101",
            "locality": "Gali No. 3",
            "balance_paise": 120000,
            "credit_limit_paise": 300000,
            "updated_at": now,
        },
        {
            "customer_id": "cust_ramesh_verma",
            "store_id": store_id,
            "name": "Ramesh Verma",
            "name_lower": "ramesh verma",
            "aliases": ["ramesh", "ramesh verma", "tailor ramesh", "ரமேஷ் வர்மா"],
            "phone": "+919800000102",
            "locality": "Main Bazaar",
            "balance_paise": 420000,
            "credit_limit_paise": 450000,
            "updated_at": now,
        },
        {
            "customer_id": "cust_suresh_patel",
            "store_id": store_id,
            "name": "Suresh Patel",
            "name_lower": "suresh patel",
            "aliases": ["suresh", "suresh patel", "suresh ji", "சுரேஷ்", "சுரேஷ் படேல்"],
            "phone": "+919800000103",
            "locality": "Station Road",
            "balance_paise": 85000,
            "credit_limit_paise": 500000,
            "updated_at": now,
        },
        {
            "customer_id": "cust_anita_devi",
            "store_id": store_id,
            "name": "Anita Devi",
            "name_lower": "anita devi",
            "aliases": ["anita", "anita ji", "anita devi", "அனிதா", "அனிதா தேவி"],
            "phone": "+919800000104",
            "locality": "Sector 4",
            "balance_paise": 45000,
            "credit_limit_paise": 250000,
            "updated_at": now,
        },
        {
            "customer_id": "cust_mukesh_yadav",
            "store_id": store_id,
            "name": "Mukesh Yadav",
            "name_lower": "mukesh yadav",
            "aliases": ["mukesh", "mukesh yadav", "முகேஷ்", "முகேஷ் யாதவ்"],
            "phone": "+919800000105",
            "locality": "Subzi Mandi",
            "balance_paise": 0,
            "credit_limit_paise": 400000,
            "updated_at": now,
        },
        {
            "customer_id": "cust_anil_sharma",
            "store_id": store_id,
            "name": "Anil Sharma",
            "name_lower": "anil sharma",
            "aliases": ["anil", "anil ji", "anil sharma", "அனில்"],
            "phone": "+919800000106",
            "locality": "Patel Nagar",
            "balance_paise": 95000,
            "credit_limit_paise": 300000,
            "updated_at": now,
        },
    ]
    for customer in customers:
        batch.set(db.collection("customers").document(customer["customer_id"]), customer)

    inventory = [
        {
            "product_id": "prod_maggi_70g",
            "store_id": store_id,
            "sku": "MAGGI-70G",
            "name": "Maggi Masala Noodles 70g",
            "name_lower": "maggi masala noodles 70g",
            "aliases": ["maggi", "maggie", "noodles", "मैगी", "மேகி"],
            "unit": "packet",
            "unit_price_paise": 1400,
            "stock_qty": 48,
            "reorder_threshold": 15,
            "updated_at": now,
        },
        {
            "product_id": "prod_tata_salt_1kg",
            "store_id": store_id,
            "sku": "TATASALT-1KG",
            "name": "Tata Salt 1kg",
            "name_lower": "tata salt 1kg",
            "aliases": ["tata salt", "namak", "salt", "नमक", "uppu", "tata uppu", "உப்பு"],
            "unit": "packet",
            "unit_price_paise": 2800,
            "stock_qty": 30,
            "reorder_threshold": 10,
            "updated_at": now,
        },
        {
            "product_id": "prod_aashirvaad_atta_5kg",
            "store_id": store_id,
            "sku": "ATTA-5KG",
            "name": "Aashirvaad Atta 5kg",
            "name_lower": "aashirvaad atta 5kg",
            "aliases": ["atta", "aashirvaad", "aata", "आटा", "maavu", "kothumai maavu", "மாவு"],
            "unit": "bag",
            "unit_price_paise": 24500,
            "stock_qty": 12,
            "reorder_threshold": 5,
            "updated_at": now,
        },
        {
            "product_id": "prod_amul_butter_100g",
            "store_id": store_id,
            "sku": "AMULBUTTER-100G",
            "name": "Amul Butter 100g",
            "name_lower": "amul butter 100g",
            "aliases": ["amul butter", "butter", "makkhan", "मक्खन", "vennai", "வெண்ணெய்"],
            "unit": "packet",
            "unit_price_paise": 5800,
            "stock_qty": 8,
            "reorder_threshold": 10,
            "updated_at": now,
        },
        {
            "product_id": "prod_parle_g_80g",
            "store_id": store_id,
            "sku": "PARLEG-80G",
            "name": "Parle-G Biscuit 80g",
            "name_lower": "parle-g biscuit 80g",
            "aliases": ["parle g", "parle-g", "biscuit", "बिस्कुट", "பிஸ்கட்"],
            "unit": "packet",
            "unit_price_paise": 1000,
            "stock_qty": 60,
            "reorder_threshold": 20,
            "updated_at": now,
        },
        {
            "product_id": "prod_fortune_oil_1l",
            "store_id": store_id,
            "sku": "FORTUNEOIL-1L",
            "name": "Fortune Sunflower Oil 1L",
            "name_lower": "fortune sunflower oil 1l",
            "aliases": ["fortune oil", "tel", "oil", "तेल", "ennai", "எண்ணெய்"],
            "unit": "pouch",
            "unit_price_paise": 14500,
            "stock_qty": 18,
            "reorder_threshold": 8,
            "updated_at": now,
        },
        {
            "product_id": "prod_toor_dal_1kg",
            "store_id": store_id,
            "sku": "TOORDAL-1KG",
            "name": "Toor Dal 1kg",
            "name_lower": "toor dal 1kg",
            "aliases": ["toor dal", "dal", "arhar dal", "दाल", "paruppu", "thuvaram paruppu", "பருப்பு"],
            "unit": "kg",
            "unit_price_paise": 16000,
            "stock_qty": 14,
            "reorder_threshold": 6,
            "updated_at": now,
        },
        {
            "product_id": "prod_amul_milk_1l",
            "store_id": store_id,
            "sku": "AMULMILK-1L",
            "name": "Amul Taaza Milk 1L",
            "name_lower": "amul taaza milk 1l",
            "aliases": ["milk", "doodh", "amul milk", "दूध", "paal", "பால்"],
            "unit": "carton",
            "unit_price_paise": 7200,
            "stock_qty": 6,
            "reorder_threshold": 10,
            "updated_at": now,
        },
    ]
    for item in inventory:
        batch.set(db.collection("inventory").document(item["product_id"]), item)

    alerts = [
        {
            "alert_id": f"{store_id}_prod_amul_butter_100g",
            "store_id": store_id,
            "product_id": "prod_amul_butter_100g",
            "product_name": "Amul Butter 100g",
            "stock_qty": 8,
            "reorder_threshold": 10,
            "status": AlertStatus.OPEN.value,
            "created_at": now,
            "updated_at": now,
        },
        {
            "alert_id": f"{store_id}_prod_amul_milk_1l",
            "store_id": store_id,
            "product_id": "prod_amul_milk_1l",
            "product_name": "Amul Taaza Milk 1L",
            "stock_qty": 6,
            "reorder_threshold": 10,
            "status": AlertStatus.OPEN.value,
            "created_at": now,
            "updated_at": now,
        },
    ]
    for alert in alerts:
        batch.set(db.collection("reorder_alerts").document(alert["alert_id"]), alert)

    opening_txs = [
        {
            "tx_id": "tx_seed_ramesh_gupta_001",
            "store_id": store_id,
            "pending_id": None,
            "idempotency_key": "seed-tx-001",
            "type": TransactionType.SALE_CREDIT.value,
            "customer_id": "cust_ramesh_gupta",
            "customer_name": "Ramesh Gupta",
            "credit_delta_paise": 120000,
            "balance_after_paise": 120000,
            "items": [],
            "status": TransactionStatus.COMMITTED.value,
            "reverses_tx_id": None,
            "reversed_by_tx_id": None,
            "approved_by": None,
            "session_id": "seed",
            "created_at": now,
        },
        {
            "tx_id": "tx_seed_suresh_patel_002",
            "store_id": store_id,
            "pending_id": None,
            "idempotency_key": "seed-tx-002",
            "type": TransactionType.SALE_CREDIT.value,
            "customer_id": "cust_suresh_patel",
            "customer_name": "Suresh Patel",
            "credit_delta_paise": 85000,
            "balance_after_paise": 85000,
            "items": [],
            "status": TransactionStatus.COMMITTED.value,
            "reverses_tx_id": None,
            "reversed_by_tx_id": None,
            "approved_by": None,
            "session_id": "seed",
            "created_at": now,
        },
    ]
    for tx in opening_txs:
        batch.set(db.collection("transactions").document(tx["tx_id"]), tx)

    batch.set(
        db.collection("action_logs").document("log_seed_initial"),
        {
            "log_id": "log_seed_initial",
            "store_id": store_id,
            "session_id": "seed",
            "event_type": ActionEventType.SEED.value,
            "actor": ActorType.SYSTEM.value,
            "summary": "Initialized synthetic Sharma Kirana demo store, customers, and inventory.",
            "metadata": {"customers": len(customers), "inventory": len(inventory)},
            "created_at": now,
        },
    )

    batch.commit()

    return SeedResponse(
        store_id=store_id,
        seeded=True,
        already_existed=False,
        counts={
            "users": len(users),
            "customers": len(customers),
            "inventory": len(inventory),
            "reorder_alerts": len(alerts),
            "transactions": len(opening_txs),
        },
    )
