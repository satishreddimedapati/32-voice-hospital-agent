"""FastAPI server for the 100% Free Voice AI Hospital Appointment Agent."""

from datetime import datetime
import os
from pathlib import Path
import re
from typing import Dict, List
from urllib.parse import parse_qs
import uuid

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

from app.doctors import DOCTORS
from app.email_service import send_confirmation_email
from app.firebase_service import (
    list_appointments_from_firestore,
    save_appointment_to_firestore,
)
from app.llm_service import BOOKING_FIELDS, generate_receptionist_reply
from app.pdf_service import generate_appointment_pdf
from app.sheets_service import append_appointment_to_sheet
from app.voice_call_service import handle_call_speech, handle_incoming_call

STATIC_DIR = BASE_DIR / "static"
PDF_DIR = BASE_DIR / "generated_pdfs"

app = FastAPI(title="Voice AI Hospital Appointment Agent")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: List[ChatMessage] = Field(default_factory=list)
    booking: Dict[str, str] = Field(default_factory=dict)


class ConfirmRequest(BaseModel):
    patient_name: str
    phone: str
    email: str
    doctor: str
    preferred_datetime: str
    reason: str


@app.get("/health")
async def health_check() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/")
async def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/style.css")
async def serve_css() -> FileResponse:
    return FileResponse(STATIC_DIR / "style.css", media_type="text/css")


@app.get("/app.js")
async def serve_js() -> FileResponse:
    return FileResponse(STATIC_DIR / "app.js", media_type="application/javascript")


@app.get("/api/config")
async def get_config() -> Dict[str, object]:
    provider = os.getenv("LLM_PROVIDER", "groq").strip().lower()
    has_groq = bool(os.getenv("GROQ_API_KEY", "").strip())
    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip())

    active_mode = "demo"
    if provider == "gemini" and has_gemini:
        active_mode = "gemini"
    elif has_groq:
        active_mode = "groq"
    elif has_gemini:
        active_mode = "gemini"

    return {
        "hospital_name": os.getenv("HOSPITAL_NAME", "CityCare Hospital"),
        "llm_mode": active_mode,
        "doctors": DOCTORS,
    }


@app.post("/api/chat")
async def chat_endpoint(payload: ChatRequest) -> Dict[str, object]:
    msg_dicts = [{"role": m.role, "content": m.content} for m in payload.messages]
    result = await generate_receptionist_reply(msg_dicts, payload.booking)
    return result


@app.post("/api/confirm")
async def confirm_endpoint(payload: ConfirmRequest) -> Dict[str, object]:
    data = payload.model_dump()
    missing = [k for k in BOOKING_FIELDS if not str(data.get(k, "")).strip()]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required booking fields: {', '.join(missing)}",
        )

    now = datetime.now()
    booking_id = f"CC-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"
    record = {
        "booking_id": booking_id,
        "created_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "patient_name": data["patient_name"].strip(),
        "phone": data["phone"].strip(),
        "email": data["email"].strip(),
        "doctor": data["doctor"].strip(),
        "preferred_datetime": data["preferred_datetime"].strip(),
        "reason": data["reason"].strip(),
        "status": "Confirmed",
    }

    firestore_status = save_appointment_to_firestore(record, BASE_DIR)
    sheet_status = append_appointment_to_sheet(record, BASE_DIR)
    pdf_path = generate_appointment_pdf(record, PDF_DIR)
    email_status = send_confirmation_email(record, pdf_path)

    return {
        "booking_id": booking_id,
        "pdf_url": f"/api/pdf/{booking_id}",
        "firestore_status": firestore_status,
        "sheet_status": sheet_status,
        "email_status": email_status,
        "record": record,
    }


@app.get("/api/appointments")
async def list_appointments(limit: int = 50) -> Dict[str, object]:
    return list_appointments_from_firestore(BASE_DIR, limit=limit)


@app.post("/api/voice/incoming")
async def voice_incoming(request: Request) -> Response:
    raw = (await request.body()).decode("utf-8", errors="ignore")
    form = parse_qs(raw)
    call_sid = (form.get("CallSid") or [f"call-{uuid.uuid4().hex[:8]}"])[0]
    caller_phone = (form.get("From") or [""])[0]
    twiml = handle_incoming_call(call_sid=call_sid, caller_phone=caller_phone)
    return Response(content=twiml, media_type="application/xml")


@app.post("/api/voice/respond")
async def voice_respond(request: Request) -> Response:
    raw = (await request.body()).decode("utf-8", errors="ignore")
    form = parse_qs(raw)
    call_sid = (form.get("CallSid") or [f"call-{uuid.uuid4().hex[:8]}"])[0]
    speech_result = (form.get("SpeechResult") or [""])[0]
    caller_phone = (form.get("From") or [""])[0]
    twiml = await handle_call_speech(
        call_sid=call_sid,
        speech_result=speech_result,
        caller_phone=caller_phone,
        base_dir=BASE_DIR,
        pdf_dir=PDF_DIR,
    )
    return Response(content=twiml, media_type="application/xml")


@app.get("/api/pdf/{booking_id}")
async def download_pdf(booking_id: str) -> FileResponse:
    if not re.fullmatch(r"CC-\d{8}-[A-F0-9]{4}", booking_id):
        raise HTTPException(status_code=400, detail="Invalid booking ID format.")
    pdf_path = PDF_DIR / f"{booking_id}.pdf"
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="Appointment PDF not found.")
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        filename=f"{booking_id}.pdf",
    )
