# 100% Free Voice AI Hospital Appointment Agent

A beginner-friendly, **₹0 / $0** browser-based Voice AI Hospital Receptionist built with **FastAPI**, **Browser Web Speech API (STT + TTS)**, **Groq / Gemini Flash (Free Tier)**, **Google Sheets**, **FPDF2**, and **Gmail SMTP**.

## Features
- **Zero-cost Voice Call UI**: Click **Call Hospital Reception** in Chrome/Edge—Aria greets you by voice, listens via your microphone, and replies naturally.
- **Live Booking Summary Card**: Patient Name, Phone, Email, Doctor, Date/Time, and Reason update in real time.
- **Automatic Google Sheet Sync**: Appends confirmed appointments to your Doctor's Google Sheet (plus automatic local backup in `data/appointments.json`).
- **PDF Appointment Slip**: Generates a clean PDF slip in `generated_pdfs/` with a one-click browser download button.
- **Free Gmail Delivery**: Emails the PDF confirmation directly to the patient.

---

## Quick Start (5 Minutes)

### 1. Create Virtual Environment & Install Packages
```powershell
cd C:\Users\satis\projects\32-voice-hospital-agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure Free API Keys
Copy `.env.example` to `.env`:
```powershell
copy .env.example .env
```
- **Free AI Brain (pick one):**
  - **Groq (Recommended)**: Get a free key at https://console.groq.com/keys and set `GROQ_API_KEY=...`
  - **Gemini Flash**: Get a free key at https://aistudio.google.com/apikey, set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY=...`
  - *(Note: Even without an API key, the app runs in **Demo Mode** so you can test the full voice/PDF/UI flow immediately!)*
- **Google Sheets (Free):**
  1. Create a free project in Google Cloud Console and enable **Google Sheets API** & **Google Drive API**.
  2. Create a **Service Account** -> download its JSON key -> save it as `credentials/google_service_account.json`.
  3. Create a Google Sheet, share it (Editor access) with the Service Account email, and copy its Sheet ID into `GOOGLE_SHEET_ID` in `.env`.
- **Gmail SMTP (Free):**
  1. Enable 2-Step Verification on your Gmail account.
  2. Create an App Password at https://myaccount.google.com/apppasswords.
  3. Set `SMTP_USER` and `SMTP_PASSWORD` in `.env`.

### 3. Run the App
```powershell
uvicorn app.main:app --reload --port 8000
```
Open **http://localhost:8000** in **Chrome** or **Edge** and click **Call Hospital Reception**!
