"""PDF appointment slip generator using open-source fpdf2."""

import os
from pathlib import Path
from typing import Dict
from fpdf import FPDF


def _safe_text(value: str) -> str:
    """Ensure text is Latin-1 compatible for built-in PDF fonts."""
    return (
        str(value or "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace("’", "'")
        .replace("“", '"')
        .replace("”", '"')
        .encode("latin-1", "replace")
        .decode("latin-1")
    )


def generate_appointment_pdf(record: Dict[str, str], output_dir: Path) -> Path:
    """Create a clean hospital appointment confirmation PDF and return its path."""
    output_dir.mkdir(parents=True, exist_ok=True)
    booking_id = record["booking_id"]
    pdf_path = output_dir / f"{booking_id}.pdf"

    hospital_name = _safe_text(os.getenv("HOSPITAL_NAME", "CityCare Hospital"))
    hospital_addr = _safe_text(
        os.getenv("HOSPITAL_ADDRESS", "12 MG Road, Bengaluru, India")
    )
    hospital_phone = _safe_text(os.getenv("HOSPITAL_PHONE", "+91 80 4000 1234"))

    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    # Header banner
    pdf.set_fill_color(15, 118, 110)
    pdf.rect(0, 0, 210, 34, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 20)
    pdf.set_xy(15, 8)
    pdf.cell(0, 10, hospital_name, ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_x(15)
    pdf.cell(0, 6, f"{hospital_addr}  |  {hospital_phone}", ln=True)

    # Title
    pdf.set_text_color(15, 23, 42)
    pdf.set_xy(15, 44)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "Appointment Confirmation Slip", ln=True)

    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(71, 85, 105)
    pdf.set_x(15)
    pdf.cell(
        0,
        6,
        _safe_text(
            f"Booking ID: {booking_id}    |    Booked On: {record.get('created_at', '')}"
        ),
        ln=True,
    )

    pdf.ln(6)
    pdf.set_draw_color(203, 213, 225)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    pdf.ln(8)

    rows = [
        ("Patient Name", record.get("patient_name", "")),
        ("Phone Number", record.get("phone", "")),
        ("Email Address", record.get("email", "")),
        ("Doctor & Dept", record.get("doctor", "")),
        ("Preferred Slot", record.get("preferred_datetime", "")),
        ("Reason / Notes", record.get("reason", "")),
        ("Status", record.get("status", "Confirmed")),
    ]

    for label, value in rows:
        pdf.set_x(15)
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_text_color(51, 65, 85)
        pdf.cell(50, 9, _safe_text(label + ":"), border=0)
        pdf.set_font("Helvetica", "", 11)
        pdf.set_text_color(15, 23, 42)
        pdf.multi_cell(130, 9, _safe_text(value), border=0)

    pdf.ln(8)
    pdf.set_draw_color(203, 213, 225)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    pdf.ln(8)

    pdf.set_x(15)
    pdf.set_font("Helvetica", "I", 9)
    pdf.set_text_color(100, 116, 139)
    pdf.multi_cell(
        180,
        6,
        "Please arrive 10 minutes before your scheduled appointment time and carry a valid photo ID. "
        "This slip was generated automatically by our Voice AI Receptionist.",
    )

    pdf.output(str(pdf_path))
    return pdf_path
