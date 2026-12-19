"""Google Sheets integration (with automatic local JSON backup)."""

import json
import os
from pathlib import Path
from typing import Any, Dict

import gspread
from google.oauth2.service_account import Credentials

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

HEADERS = [
    "Booking ID",
    "Created At",
    "Patient Name",
    "Phone",
    "Email",
    "Doctor & Department",
    "Preferred Date/Time",
    "Reason / Symptoms",
    "Status",
]


def _save_local_backup(record: Dict[str, Any], base_dir: Path) -> str:
    data_dir = base_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    backup_file = data_dir / "appointments.json"

    records = []
    if backup_file.exists():
        try:
            records = json.loads(backup_file.read_text(encoding="utf-8"))
        except Exception:
            records = []

    records.append(record)
    backup_file.write_text(json.dumps(records, indent=2), encoding="utf-8")
    return str(backup_file)


def append_appointment_to_sheet(
    record: Dict[str, Any], base_dir: Path
) -> Dict[str, Any]:
    """Save appointment locally and append a row to Google Sheets if configured."""
    local_path = _save_local_backup(record, base_dir)

    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    sa_json = (
        os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
        or os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    )
    cred_rel = os.getenv(
        "GOOGLE_SERVICE_ACCOUNT_FILE", "credentials/google_service_account.json"
    ).strip()
    cred_path = Path(cred_rel)
    if not cred_path.is_absolute():
        cred_path = base_dir / cred_path

    if not cred_path.exists():
        fb_rel = os.getenv(
            "FIREBASE_SERVICE_ACCOUNT_FILE",
            "credentials/firebase_service_account.json",
        ).strip()
        fb_path = Path(fb_rel)
        if not fb_path.is_absolute():
            fb_path = base_dir / fb_path
        if fb_path.exists():
            cred_path = fb_path

    if not sheet_id or (not sa_json and not cred_path.exists()):
        return {
            "synced": False,
            "mode": "local_backup",
            "message": "Google Sheets not configured yet; saved to local data/appointments.json.",
            "local_path": local_path,
        }

    try:
        if sa_json:
            creds = Credentials.from_service_account_info(
                json.loads(sa_json), scopes=SCOPES
            )
        else:
            creds = Credentials.from_service_account_file(str(cred_path), scopes=SCOPES)
        client = gspread.authorize(creds)
        spreadsheet = client.open_by_key(sheet_id)

        tab_name = os.getenv("GOOGLE_SHEET_TAB", "Appointments").strip() or "Appointments"
        try:
            worksheet = spreadsheet.worksheet(tab_name)
        except gspread.WorksheetNotFound:
            worksheet = spreadsheet.add_worksheet(title=tab_name, rows=1000, cols=10)

        existing = worksheet.get_all_values()
        if not existing:
            worksheet.append_row(HEADERS, value_input_option="USER_ENTERED")

        row = [
            record.get("booking_id", ""),
            record.get("created_at", ""),
            record.get("patient_name", ""),
            record.get("phone", ""),
            record.get("email", ""),
            record.get("doctor", ""),
            record.get("preferred_datetime", ""),
            record.get("reason", ""),
            record.get("status", "Confirmed"),
        ]
        worksheet.append_row(row, value_input_option="USER_ENTERED")
        return {
            "synced": True,
            "mode": "google_sheets",
            "message": f"Added to Google Sheet tab '{tab_name}'.",
            "local_path": local_path,
        }
    except Exception as exc:
        return {
            "synced": False,
            "mode": "local_backup",
            "message": f"Google Sheets sync failed ({exc}); saved locally.",
            "local_path": local_path,
        }
