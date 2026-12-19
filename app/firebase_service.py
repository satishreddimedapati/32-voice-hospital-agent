"""Firebase Cloud Firestore service for storing and listing hospital appointments."""

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

_firestore_client: Optional[Any] = None
_init_error: str = ""


def _get_firestore_client(base_dir: Path) -> Optional[Any]:
    """Initialize and cache the Firestore client using service account file or JSON env."""
    global _firestore_client, _init_error
    if _firestore_client is not None:
        return _firestore_client

    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
    except ImportError as exc:
        _init_error = f"firebase-admin not installed ({exc})"
        return None

    if not firebase_admin._apps:
        sa_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
        sa_file_env = os.getenv(
            "FIREBASE_SERVICE_ACCOUNT_FILE",
            "credentials/firebase_service_account.json",
        ).strip()
        sa_path = Path(sa_file_env)
        if not sa_path.is_absolute():
            sa_path = base_dir / sa_path

        try:
            if sa_json:
                cred = credentials.Certificate(json.loads(sa_json))
                firebase_admin.initialize_app(cred)
            elif sa_path.exists():
                cred = credentials.Certificate(str(sa_path))
                firebase_admin.initialize_app(cred)
            else:
                _init_error = (
                    f"Firebase service account key not found at {sa_path}. "
                    "Download it from Firebase Console -> Project Settings -> Service accounts."
                )
                return None
        except Exception as exc:
            _init_error = f"Firebase init failed: {exc}"
            return None

    _firestore_client = firestore.client()
    return _firestore_client


def save_appointment_to_firestore(
    record: Dict[str, str], base_dir: Path
) -> Dict[str, object]:
    """Save a confirmed appointment document into Cloud Firestore."""
    client = _get_firestore_client(base_dir)
    if client is None:
        return {
            "saved": False,
            "mode": "not_configured",
            "message": _init_error or "Firebase Firestore not configured yet.",
        }

    collection = os.getenv("FIRESTORE_COLLECTION", "appointments").strip() or "appointments"
    try:
        client.collection(collection).document(record["booking_id"]).set(record)
        return {
            "saved": True,
            "mode": "firestore",
            "message": f"Saved to Firebase Firestore ({collection}/{record['booking_id']}).",
        }
    except Exception as exc:
        return {
            "saved": False,
            "mode": "error",
            "message": f"Firestore save failed ({exc}).",
        }


def list_appointments_from_firestore(
    base_dir: Path, limit: int = 50
) -> Dict[str, object]:
    """Fetch recent appointments from Firestore, or fall back to local JSON."""
    client = _get_firestore_client(base_dir)
    if client is not None:
        collection = os.getenv("FIRESTORE_COLLECTION", "appointments").strip() or "appointments"
        try:
            docs = (
                client.collection(collection)
                .order_by("created_at", direction="DESCENDING")
                .limit(limit)
                .stream()
            )
            items: List[Dict[str, Any]] = [doc.to_dict() for doc in docs]
            return {"source": "firestore", "appointments": items}
        except Exception as exc:
            return {"source": "firestore_error", "error": str(exc), "appointments": []}

    local_path = base_dir / "data" / "appointments.json"
    if local_path.exists():
        try:
            data = json.loads(local_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return {
                    "source": "local_backup",
                    "appointments": list(reversed(data[-limit:])),
                }
        except Exception:
            pass
    return {"source": "local_backup", "appointments": []}
