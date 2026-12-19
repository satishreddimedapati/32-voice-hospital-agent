"""Twilio Voice (TwiML) webhook handler for diverted mobile phone calls."""

from datetime import datetime
import os
from pathlib import Path
from typing import Any, Dict, List
import uuid
from xml.sax.saxutils import escape

from app.email_service import send_confirmation_email
from app.firebase_service import save_appointment_to_firestore
from app.llm_service import BOOKING_FIELDS, generate_receptionist_reply
from app.pdf_service import generate_appointment_pdf
from app.sheets_service import append_appointment_to_sheet

# In-memory call state keyed by Twilio CallSid
_CALL_SESSIONS: Dict[str, Dict[str, Any]] = {}


def _get_or_create_session(call_sid: str, caller_phone: str = "") -> Dict[str, Any]:
    if call_sid not in _CALL_SESSIONS:
        cleaned_phone = caller_phone.strip()
        booking = {k: "" for k in BOOKING_FIELDS}
        if cleaned_phone:
            booking["phone"] = cleaned_phone
        _CALL_SESSIONS[call_sid] = {
            "messages": [],
            "booking": booking,
            "confirmed": False,
        }
    return _CALL_SESSIONS[call_sid]


def _twiml_gather(
    say_text: str,
    action_url: str = "/api/voice/respond",
    speech_lang: str = "en-IN",
    voice: str = "Polly.Aditi",
) -> str:
    safe_say = escape(say_text)
    safe_action = escape(action_url)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f'  <Gather input="speech" action="{safe_action}" method="POST" '
        f'language="{escape(speech_lang)}" speechTimeout="auto" timeout="6">\n'
        f'    <Say voice="{escape(voice)}" language="{escape(speech_lang)}">{safe_say}</Say>\n'
        "  </Gather>\n"
        f'  <Say voice="{escape(voice)}" language="{escape(speech_lang)}">'
        "I did not catch that. Please try calling again. Goodbye."
        "</Say>\n"
        "  <Hangup/>\n"
        "</Response>"
    )


def _twiml_hangup(
    say_text: str,
    speech_lang: str = "en-IN",
    voice: str = "Polly.Aditi",
) -> str:
    safe_say = escape(say_text)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f'  <Say voice="{escape(voice)}" language="{escape(speech_lang)}">{safe_say}</Say>\n'
        "  <Hangup/>\n"
        "</Response>"
    )


def handle_incoming_call(call_sid: str, caller_phone: str = "") -> str:
    """Greet the diverted caller and start listening for their request."""
    hospital_name = os.getenv("HOSPITAL_NAME", "CityCare Hospital").strip()
    speech_lang = os.getenv("VOICE_SPEECH_LANG", "en-IN").strip() or "en-IN"
    tts_voice = os.getenv("VOICE_TTS_NAME", "Polly.Aditi").strip() or "Polly.Aditi"

    session = _get_or_create_session(call_sid, caller_phone)
    greeting = (
        f"Hello! Welcome to {hospital_name}. "
        "I am Aria, your AI receptionist. How can I help you today?"
    )
    session["messages"].append({"role": "assistant", "content": greeting})
    return _twiml_gather(greeting, speech_lang=speech_lang, voice=tts_voice)


async def handle_call_speech(
    call_sid: str,
    speech_result: str,
    caller_phone: str,
    base_dir: Path,
    pdf_dir: Path,
) -> str:
    """Process caller speech via Groq AI, book when ready, and return TwiML."""
    speech_lang = os.getenv("VOICE_SPEECH_LANG", "en-IN").strip() or "en-IN"
    tts_voice = os.getenv("VOICE_TTS_NAME", "Polly.Aditi").strip() or "Polly.Aditi"

    session = _get_or_create_session(call_sid, caller_phone)
    user_text = speech_result.strip()

    if not user_text:
        reprompt = "Sorry, I could not hear you clearly. Could you please repeat that?"
        return _twiml_gather(reprompt, speech_lang=speech_lang, voice=tts_voice)

    messages: List[Dict[str, str]] = session["messages"]
    messages.append({"role": "user", "content": user_text})

    result = await generate_receptionist_reply(messages, session["booking"])
    session["booking"] = result["booking"]
    reply = result["reply"]
    messages.append({"role": "assistant", "content": reply})

    if result.get("ready_to_confirm") and not session["confirmed"]:
        session["confirmed"] = True
        now = datetime.now()
        booking_id = f"CC-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"
        b = session["booking"]
        record = {
            "booking_id": booking_id,
            "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "patient_name": b["patient_name"].strip(),
            "phone": b["phone"].strip(),
            "email": b["email"].strip(),
            "doctor": b["doctor"].strip(),
            "preferred_datetime": b["preferred_datetime"].strip(),
            "reason": b["reason"].strip(),
            "status": "Confirmed (Phone Call)",
        }

        save_appointment_to_firestore(record, base_dir)
        append_appointment_to_sheet(record, base_dir)
        pdf_path = generate_appointment_pdf(record, pdf_dir)
        email_status = send_confirmation_email(record, pdf_path)

        email_note = (
            "Your PDF appointment slip has been emailed to you."
            if email_status.get("sent")
            else "Your appointment is saved."
        )
        final_msg = (
            f"Your appointment with {record['doctor']} at {record['preferred_datetime']} "
            f"is confirmed! Your booking ID is {booking_id}. {email_note} Thank you for calling!"
        )
        _CALL_SESSIONS.pop(call_sid, None)
        return _twiml_hangup(final_msg, speech_lang=speech_lang, voice=tts_voice)

    return _twiml_gather(reply, speech_lang=speech_lang, voice=tts_voice)
