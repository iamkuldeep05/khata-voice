import os
from pathlib import Path

from dotenv import load_dotenv
from google.cloud import firestore

load_dotenv(
    Path(__file__).resolve().parents[1] / "backend" / ".env"
)

db = firestore.Client(
    project=os.environ["GOOGLE_CLOUD_PROJECT"],
    database=os.getenv("FIRESTORE_DATABASE", "(default)")
)

doc = db.collection("system_checks").document()

try:
    doc.set({
        "service": "khata-voice",
        "status": "connected",
        "timestamp": firestore.SERVER_TIMESTAMP,
    })

    print("SUCCESS: Firestore write")

    snapshot = doc.get()

    assert snapshot.exists
    assert snapshot.to_dict()["status"] == "connected"

    print("SUCCESS: Firestore read")
    print(snapshot.to_dict())

finally:
    doc.delete()

print("SUCCESS: Firestore test document deleted")
