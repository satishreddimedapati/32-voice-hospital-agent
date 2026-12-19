"""Free-tier LLM service supporting Groq (Llama) and Google Gemini Flash."""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Dict, List
import httpx

from app.doctors import format_doctors_for_prompt

LOG_FILE = Path(__file__).resolve().parent.parent / "logs" / "ai_chat.log"

BOOKING_FIELDS = (
    "patient_name",
    "phone",
    "email",
    "doctor",
    "preferred_datetime",
    "reason",
)


def _build_system_prompt(current_booking: Dict[str, Any]) -> str:
    hospital_name = os.getenv("HOSPITAL_NAME", "CityCare Hospital")
    doctors_text = format_doctors_for_prompt()
    return f"""You are Aria, a warm, polite, and concise AI hospital receptionist for {hospital_name}.
You are speaking on a voice call with a patient (many callers speak Indian English, Telugu-accented English, or Telugu), so:
- Keep replies natural, short (1 to 3 sentences), and easy to listen to. Do not use markdown formatting, bullet points, or emojis in your spoken reply.
- Be forgiving of speech-to-text accent/phonetic variations (e.g., Indian names, Telugu words, or numbers spoken with spaces).
- If the patient shares multiple details in one sentence, extract ALL of them at once into "booking".

Available Doctors:
{doctors_text}

Your job:
1. Greet the patient and understand their symptoms or which doctor/department they need.
2. Split and extract ALL details from the patient's message at once into "booking":
   - Example: "book appointment for general doctor by 1 pm" -> set "doctor": "Dr. Aarav Sharma (General Medicine)" AND "preferred_datetime": "1:00 PM". Do NOT put "book appointment for general doctor by 1 pm" into "reason".
   - Only set "reason" to actual medical symptoms or visit reason (e.g. "fever", "headache", "tooth pain", "routine checkup").
3. NEVER ask again for any field that is already non-empty in "Current known booking details".
4. Collect ONLY the missing fields among the 6 required booking details (1 or 2 questions at a time, never overwhelm):
   - doctor (Doctor name and department)
   - reason (Brief reason or symptoms — if the patient already chose a doctor/time without sharing symptoms, ask for their symptoms/reason first!)
   - preferred_datetime (Preferred date and time)
   - patient_name (Full name)
   - phone (Phone number)
   - email (Email address for sending the PDF slip)
5. Once all 6 details are filled, read back a short summary and ask: "Shall I confirm this appointment?" No more extra questions!
6. If the patient confirms (says yes, confirm, book it, ok, please, etc.) AND all 6 fields are present, set "ready_to_confirm": true.

Current known booking details:
{json.dumps(current_booking, indent=2)}

IMPORTANT: Respond ONLY with valid JSON in this exact structure:
{{
  "reply": "Your natural spoken response to the patient.",
  "booking": {{
    "patient_name": "...",
    "phone": "...",
    "email": "...",
    "doctor": "...",
    "preferred_datetime": "...",
    "reason": "..."
  }},
  "ready_to_confirm": false
}}
Keep existing non-empty fields in "booking" unless the patient corrects them. Use "" for any field not yet provided."""


def _extract_json(text: str) -> Dict[str, Any]:
    """Parse JSON from LLM output, stripping markdown fences if present."""
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_match = re.search(r"(\{.*\})", cleaned, re.DOTALL)
        if brace_match:
            cleaned = brace_match.group(1)
    return json.loads(cleaned)


def _merge_booking(
    current: Dict[str, str], incoming: Dict[str, Any]
) -> Dict[str, str]:
    merged = {k: str(current.get(k, "") or "").strip() for k in BOOKING_FIELDS}
    if isinstance(incoming, dict):
        for k in BOOKING_FIELDS:
            val = str(incoming.get(k, "") or "").strip()
            if val:
                merged[k] = val
    return merged


GROQ_FALLBACK_MODELS = (
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
)


async def _call_groq(
    messages: List[Dict[str, str]], system_prompt: str
) -> Dict[str, Any]:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    configured = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
    models_to_try = [configured] + [
        m for m in GROQ_FALLBACK_MODELS if m != configured
    ]

    async with httpx.AsyncClient(timeout=25.0) as client:
        last_exc: Exception | None = None
        for model in models_to_try:
            payload = {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt}, *messages],
                "temperature": 0.3,
                "response_format": {"type": "json_object"},
            }
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            if resp.status_code == 404:
                last_exc = httpx.HTTPStatusError(
                    f"Model {model} not found", request=resp.request, response=resp
                )
                continue
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = _extract_json(content)
            parsed["_model"] = model
            return parsed
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("No Groq models available")


async def _call_gemini(
    messages: List[Dict[str, str]], system_prompt: str
) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    contents = []
    for msg in messages:
        role = "user" if msg["role"] == "user" else "model"
        contents.append({"role": role, "parts": [{"text": msg["content"]}]})

    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {
            "temperature": 0.3,
            "responseMimeType": "application/json",
        },
    }
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        content = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = _extract_json(content)
        parsed["_model"] = model
        return parsed


def _demo_fallback(
    messages: List[Dict[str, str]], current_booking: Dict[str, str]
) -> Dict[str, Any]:
    """Simple rule-based fallback when no free API key is configured yet."""
    booking = dict(current_booking)
    text = messages[-1]["content"].strip() if messages else ""
    lower = text.lower()
    prev_assistant = ""
    if len(messages) >= 2 and messages[-2]["role"] == "assistant":
        prev_assistant = messages[-2]["content"].lower()

    symptom_words = (
        "tooth", "teeth", "gum", "pain", "ache", "fever", "cold", "cough",
        "headache", "chest", "bp", "pressure", "checkup", "stomach", "throat",
        "పంటి", "పళ్ళు", "జలుబు", "జ్వరం", "దగ్గు", "తలనొప్పి", "నొప్పి",
    )
    has_symptom_word = any(w in lower for w in symptom_words)

    if not booking.get("doctor"):
        if any(w in lower for w in ("tooth", "teeth", "dental", "dentist", "gum", "పంటి", "పళ్ళు", "దంత")):
            booking["doctor"] = "Dr. Priya Nair (Dental)"
            if has_symptom_word:
                booking["reason"] = booking.get("reason") or text
        elif any(w in lower for w in ("child", "kid", "baby", "pediatric", "పిల్లల", "బాబు", "పాప")):
            booking["doctor"] = "Dr. Rohan Verma (Pediatrics)"
            if has_symptom_word:
                booking["reason"] = booking.get("reason") or text
        elif any(w in lower for w in ("heart", "chest", "cardio", "bp", "pressure", "గుండె", "ఛాతీ", "బీపీ")):
            booking["doctor"] = "Dr. Meera Iyer (Cardiology)"
            if has_symptom_word:
                booking["reason"] = booking.get("reason") or text
        elif any(w in lower for w in ("fever", "cold", "cough", "general", "doctor", "checkup", "జనరల్", "మెడిసిన్", "జలుబు", "జ్వరం", "దగ్గు", "తలనొప్పి")):
            booking["doctor"] = "Dr. Aarav Sharma (General Medicine)"
            if has_symptom_word:
                booking["reason"] = booking.get("reason") or text

    if not booking.get("preferred_datetime"):
        dt_match = re.search(
            r"\b(?:(?:today|tomorrow|mon|tue|wed|thu|fri|sat|sun)[a-z]*\s+)?(?:(?:morning|afternoon|evening)\s+)?\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?|am|pm)\b",
            text,
            flags=re.I,
        )
        if dt_match:
            booking["preferred_datetime"] = dt_match.group(0).strip()

    email_match = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    if email_match:
        booking["email"] = email_match.group(0)

    phone_match = re.search(r"\b(?:\+?\d[\d\s-]{8,13}\d)\b", text)
    if phone_match:
        booking["phone"] = re.sub(r"\s+", "", phone_match.group(0))

    if text and booking.get("doctor"):
        if not booking.get("patient_name") and (
            "full name" in prev_assistant or "your name" in prev_assistant
        ):
            cleaned_name = re.sub(
                r"^(?:my name is|i am|this is|name is)\s+", "", text, flags=re.I
            ).strip()
            if cleaned_name and not email_match and not phone_match:
                booking["patient_name"] = cleaned_name
        elif not booking.get("preferred_datetime") and (
            "date and time" in prev_assistant or "prefer" in prev_assistant
        ):
            booking["preferred_datetime"] = text
        elif not booking.get("reason") and (
            "reason" in prev_assistant or "symptoms" in prev_assistant
        ):
            booking["reason"] = text

    if not booking.get("doctor"):
        return {
            "reply": "Welcome to CityCare Hospital! Please tell me your symptoms or which department you need, such as General Medicine, Dental, Pediatrics, or Cardiology.",
            "booking": booking,
            "ready_to_confirm": False,
        }
    if not booking.get("reason"):
        time_note = (
            f" at {booking['preferred_datetime']}"
            if booking.get("preferred_datetime")
            else ""
        )
        return {
            "reply": f"I can connect you with {booking['doctor']}{time_note}. What symptoms or reason are you visiting for?",
            "booking": booking,
            "ready_to_confirm": False,
        }
    if not booking.get("patient_name"):
        return {
            "reply": f"Got it. May I have your full name?",
            "booking": booking,
            "ready_to_confirm": False,
        }
    if not booking.get("phone"):
        return {
            "reply": f"Thank you, {booking['patient_name']}. What is your phone number?",
            "booking": booking,
            "ready_to_confirm": False,
        }
    if not booking.get("email"):
        return {
            "reply": "Got it. What email address should I send your PDF appointment slip to?",
            "booking": booking,
            "ready_to_confirm": False,
        }
    if not booking.get("preferred_datetime"):
        return {
            "reply": "What date and time would you prefer for your visit?",
            "booking": booking,
            "ready_to_confirm": False,
        }
    if not booking.get("reason"):
        return {
            "reply": "Could you briefly share the reason or symptoms for your visit?",
            "booking": booking,
            "ready_to_confirm": False,
        }

    if any(w in lower for w in ("yes", "confirm", "book", "sure", "ok", "proceed")):
        return {
            "reply": "Confirming your appointment now. Please hold for a moment.",
            "booking": booking,
            "ready_to_confirm": True,
        }

    return {
        "reply": (
            f"I have {booking['patient_name']} booked with {booking['doctor']} "
            f"at {booking['preferred_datetime']}. Shall I confirm this appointment?"
        ),
        "booking": booking,
        "ready_to_confirm": False,
    }


def _write_chat_log(
    user_text: str,
    reply: str,
    provider: str,
    model: str,
    latency_ms: int,
    booking: Dict[str, str],
    ready_to_confirm: bool,
    error: str = "",
) -> None:
    """Append a console-style AI interaction log entry to logs/ai_chat.log and stdout."""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    status = "AI_OK" if provider in ("groq", "gemini") else f"FALLBACK ({provider})"
    header = (
        f"[{ts}] STATUS={status} | PROVIDER={provider} | MODEL={model or 'none'} "
        f"| LATENCY={latency_ms}ms | READY={ready_to_confirm}"
    )
    lines = [
        header,
        f"  USER   : {user_text}",
        f"  AI     : {reply}",
        f"  BOOKING: {json.dumps(booking, ensure_ascii=False)}",
    ]
    if error:
        lines.append(f"  ERROR  : {error}")
    lines.append("-" * 78)
    entry = "\n".join(lines)

    print(entry, flush=True)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(entry + "\n")
    except Exception as log_exc:
        print(f"[LOG WRITE ERROR] {log_exc}", flush=True)


async def generate_receptionist_reply(
    messages: List[Dict[str, str]],
    current_booking: Dict[str, str],
) -> Dict[str, Any]:
    """Route conversation turn to Groq, Gemini Flash, or Demo fallback."""
    provider = os.getenv("LLM_PROVIDER", "groq").strip().lower()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    system_prompt = _build_system_prompt(current_booking)

    used_provider = "demo"
    used_model = "rule-based"
    error_msg = ""
    raw_result: Dict[str, Any]
    started = time.perf_counter()

    try:
        if provider == "gemini" and gemini_key:
            used_provider = "gemini"
            raw_result = await _call_gemini(messages, system_prompt)
            used_model = str(raw_result.get("_model", os.getenv("GEMINI_MODEL", "gemini-2.5-flash")))
        elif groq_key:
            used_provider = "groq"
            raw_result = await _call_groq(messages, system_prompt)
            used_model = str(raw_result.get("_model", os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")))
        elif gemini_key:
            used_provider = "gemini"
            raw_result = await _call_gemini(messages, system_prompt)
            used_model = str(raw_result.get("_model", os.getenv("GEMINI_MODEL", "gemini-2.5-flash")))
        else:
            raw_result = _demo_fallback(messages, current_booking)
    except Exception as exc:
        error_msg = str(exc)
        raw_result = _demo_fallback(messages, current_booking)
        raw_result["error"] = error_msg
        used_provider = "demo-fallback"
        used_model = "rule-based"

    latency_ms = int((time.perf_counter() - started) * 1000)
    merged_booking = _merge_booking(current_booking, raw_result.get("booking", {}))
    all_filled = all(bool(merged_booking.get(k)) for k in BOOKING_FIELDS)
    ready_to_confirm = bool(raw_result.get("ready_to_confirm")) and all_filled
    reply = str(raw_result.get("reply", "How can I help you today?")).strip()
    user_text = messages[-1]["content"].strip() if messages else ""

    _write_chat_log(
        user_text=user_text,
        reply=reply,
        provider=used_provider,
        model=used_model,
        latency_ms=latency_ms,
        booking=merged_booking,
        ready_to_confirm=ready_to_confirm,
        error=error_msg,
    )

    return {
        "reply": reply,
        "booking": merged_booking,
        "ready_to_confirm": ready_to_confirm,
        "provider": used_provider,
        "model": used_model,
    }
