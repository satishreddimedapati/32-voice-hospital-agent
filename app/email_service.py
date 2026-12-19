"""Free Gmail SMTP email sender for PDF appointment confirmations."""

import base64
from email.message import EmailMessage
import os
from pathlib import Path
import smtplib
from typing import Dict

import httpx


def send_confirmation_email(
    record: Dict[str, str], pdf_path: Path
) -> Dict[str, object]:
    """Email the generated PDF slip to the patient using free Gmail SMTP."""
    recipient = str(record.get("email", "")).strip()
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASSWORD", "").replace(" ", "").strip()
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587").strip() or "587")
    hospital_name = os.getenv("HOSPITAL_NAME", "CityCare Hospital").strip()

    if not recipient:
        return {"sent": False, "message": "No patient email provided."}

    body = (
        f"Hello {record.get('patient_name', 'Patient')},\n\n"
        f"Your appointment at {hospital_name} is confirmed!\n\n"
        f"Booking ID: {record['booking_id']}\n"
        f"Doctor: {record.get('doctor', '')}\n"
        f"Date & Time: {record.get('preferred_datetime', '')}\n"
        f"Reason: {record.get('reason', '')}\n\n"
        "Please find your PDF appointment confirmation slip attached.\n\n"
        f"Regards,\n{hospital_name} Reception"
    )

    webhook_url = os.getenv("EMAIL_WEBHOOK_URL", "").strip()
    if webhook_url:
        try:
            pdf_bytes = pdf_path.read_bytes()
            resp = httpx.post(
                webhook_url,
                json={
                    "to": recipient,
                    "subject": f"{hospital_name} - Appointment Confirmed ({record['booking_id']})",
                    "body": body,
                    "filename": pdf_path.name,
                    "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii"),
                },
                follow_redirects=True,
                timeout=20.0,
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("ok"):
                return {
                    "sent": True,
                    "message": f"Confirmation PDF emailed to {recipient}.",
                }
            return {
                "sent": False,
                "message": f"Email webhook error ({data.get('error', 'unknown')}); PDF is still available for download.",
            }
        except Exception as exc:
            return {
                "sent": False,
                "message": f"Email webhook failed ({exc}); PDF is still available for download.",
            }

    if not smtp_user or not smtp_pass:
        return {
            "sent": False,
            "message": "Gmail SMTP not configured yet; PDF is available for direct download.",
        }

    msg = EmailMessage()
    msg["Subject"] = (
        f"{hospital_name} - Appointment Confirmed ({record['booking_id']})"
    )
    msg["From"] = smtp_user
    msg["To"] = recipient
    msg.set_content(body)

    pdf_bytes = pdf_path.read_bytes()
    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=pdf_path.name,
    )

    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15) as server:
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
        return {"sent": True, "message": f"Confirmation PDF emailed to {recipient}."}
    except smtplib.SMTPAuthenticationError:
        return {
            "sent": False,
            "message": "Email failed (Gmail rejected username/app password — check that SMTP_PASSWORD is the full 16-character App Password); PDF is still available for download.",
        }
    except Exception as exc:
        detail = str(exc)
        if "Connection unexpectedly closed" in detail and len(smtp_pass) != 16:
            detail = f"Gmail closed connection (SMTP_PASSWORD has {len(smtp_pass)} chars; Gmail App Passwords must be 16 chars)"
        elif "Network is unreachable" in detail or "101" in detail:
            detail = "Render free tier blocks outbound SMTP; set EMAIL_WEBHOOK_URL (Google Apps Script HTTPS) to send emails from Render"
        return {
            "sent": False,
            "message": f"Email failed ({detail}); PDF is still available for download.",
        }
