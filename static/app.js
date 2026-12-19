const DEFAULT_REMOTE_API = "https://three2-voice-hospital-agent.onrender.com";

const API_BASE = (() => {
  const param = new URLSearchParams(window.location.search).get("api");
  if (param) {
    const cleaned = param.replace(/\/+$/, "");
    localStorage.setItem("API_BASE", cleaned);
    return cleaned;
  }
  const saved = localStorage.getItem("API_BASE") || window.API_BASE_URL;
  if (saved) return saved.replace(/\/+$/, "");
  const host = window.location.hostname;
  if (host.endsWith("web.app") || host.endsWith("firebaseapp.com")) {
    return DEFAULT_REMOTE_API;
  }
  return "";
})();

function apiUrl(path) {
  return `${API_BASE}${path}`;
}

const BOOKING_KEYS = [
  "patient_name",
  "phone",
  "email",
  "doctor",
  "preferred_datetime",
  "reason",
];

const state = {
  callActive: false,
  isListening: false,
  isConfirmed: false,
  messages: [],
  booking: {
    patient_name: "",
    phone: "",
    email: "",
    doctor: "",
    preferred_datetime: "",
    reason: "",
  },
  recognition: null,
  speechBuffer: "",
  interimText: "",
  silenceTimer: null,
};

const els = {
  hospitalName: document.getElementById("hospitalName"),
  modeBadge: document.getElementById("modeBadge"),
  callBtn: document.getElementById("callBtn"),
  statusDot: document.getElementById("statusDot"),
  statusText: document.getElementById("statusText"),
  langSelect: document.getElementById("langSelect"),
  autoListenToggle: document.getElementById("autoListenToggle"),
  transcript: document.getElementById("transcript"),
  chatForm: document.getElementById("chatForm"),
  micBtn: document.getElementById("micBtn"),
  textInput: document.getElementById("textInput"),
  confirmBtn: document.getElementById("confirmBtn"),
  resetBtn: document.getElementById("resetBtn"),
  confirmationBox: document.getElementById("confirmationBox"),
  confirmedId: document.getElementById("confirmedId"),
  confirmStatuses: document.getElementById("confirmStatuses"),
  downloadPdfBtn: document.getElementById("downloadPdfBtn"),
  doctorsList: document.getElementById("doctorsList"),
};

function showToast(message, type = "success", durationMs = 7000) {
  let container = document.getElementById("toastContainer");
  if (!container) {
    container = document.createElement("div");
    container.id = "toastContainer";
    container.className = "toast-container";
    document.body.appendChild(container);
  }

  const toast = document.createElement("div");
  toast.className = `toast ${type === "error" ? "toast-error" : "toast-success"}`;
  toast.setAttribute("role", "status");

  const textSpan = document.createElement("span");
  textSpan.textContent = message;

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "toast-close";
  closeBtn.setAttribute("aria-label", "Close notification");
  closeBtn.textContent = "×";
  closeBtn.addEventListener("click", () => toast.remove());

  toast.appendChild(textSpan);
  toast.appendChild(closeBtn);
  container.appendChild(toast);

  setTimeout(() => {
    toast.remove();
  }, durationMs);
}

function setStatus(mode, text) {
  els.statusDot.className = `status-dot ${mode}`;
  els.statusText.textContent = text;
}

function appendMessage(role, content) {
  const empty = els.transcript.querySelector(".empty-state");
  if (empty) empty.remove();

  const div = document.createElement("div");
  div.className = `msg ${role}`;
  const label = role === "assistant" ? "Aria (AI Receptionist)" : "You";
  div.innerHTML = `<span class="msg-role">${label}</span>${escapeHtml(content)}`;
  els.transcript.appendChild(div);
  els.transcript.scrollTop = els.transcript.scrollHeight;
}

function escapeHtml(str) {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function syncBookingInputs() {
  let allFilled = true;
  for (const key of BOOKING_KEYS) {
    const input = document.getElementById(`f_${key}`);
    if (input) {
      input.value = state.booking[key] || "";
    }
    if (!state.booking[key]?.trim()) {
      allFilled = false;
    }
  }
  els.confirmBtn.disabled = !allFilled || state.isConfirmed;
}

function bindManualFieldEdits() {
  for (const key of BOOKING_KEYS) {
    const input = document.getElementById(`f_${key}`);
    input?.addEventListener("input", () => {
      state.booking[key] = input.value.trim();
      const allFilled = BOOKING_KEYS.every((k) => state.booking[k]?.trim());
      els.confirmBtn.disabled = !allFilled || state.isConfirmed;
    });
  }
}

function speakText(text, onDone) {
  if (!("speechSynthesis" in window) || !text) {
    if (onDone) onDone();
    return;
  }

  let finished = false;
  let safetyTimer = null;
  const finish = () => {
    if (finished) return;
    finished = true;
    if (safetyTimer) clearTimeout(safetyTimer);
    if (onDone) onDone();
  };

  try {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    const targetLang = els.langSelect?.value || "en-IN";
    utterance.lang = targetLang;
    utterance.rate = 1.02;
    utterance.pitch = 1.0;

    const voices = window.speechSynthesis.getVoices();
    if (voices.length > 0) {
      const exact = voices.find((v) =>
        v.lang.toLowerCase().startsWith(targetLang.toLowerCase())
      );
      const fallbackEn = voices.find((v) => v.lang.toLowerCase().startsWith("en"));
      if (exact) utterance.voice = exact;
      else if (fallbackEn) utterance.voice = fallbackEn;
    }

    setStatus("speaking", "Aria is speaking...");
    utterance.onend = finish;
    utterance.onerror = finish;

    // Chrome/Edge speechSynthesis can occasionally drop onend; ensure call never stalls
    const estMs = Math.min(18000, Math.max(4000, text.length * 85));
    safetyTimer = setTimeout(() => {
      if (!window.speechSynthesis.speaking) {
        finish();
      }
    }, estMs);

    window.speechSynthesis.speak(utterance);
    if (window.speechSynthesis.paused) {
      window.speechSynthesis.resume();
    }
  } catch {
    finish();
  }
}

function initSpeechRecognition() {
  const SpeechRecognition =
    window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    els.micBtn.disabled = true;
    els.micBtn.title = "Speech recognition requires Chrome or Edge";
    return null;
  }

  const recognition = new SpeechRecognition();
  recognition.lang = els.langSelect?.value || "en-IN";
  recognition.continuous = true;
  recognition.interimResults = true;
  recognition.maxAlternatives = 1;

  function flushSpeechBuffer() {
    if (state.silenceTimer) {
      clearTimeout(state.silenceTimer);
      state.silenceTimer = null;
    }
    const fullText = `${state.speechBuffer} ${state.interimText}`.trim();
    state.speechBuffer = "";
    state.interimText = "";
    if (fullText) {
      handleUserMessage(fullText);
    }
  }

  recognition.onstart = () => {
    state.isListening = true;
    state.speechBuffer = "";
    state.interimText = "";
    els.micBtn.classList.add("listening");
    els.micBtn.textContent = "Stop";
    setStatus("listening", "Listening... speak freely (pause 2s when done)");
  };

  recognition.onresult = (event) => {
    let interim = "";
    for (let i = event.resultIndex; i < event.results.length; i++) {
      const piece = event.results[i][0].transcript;
      if (event.results[i].isFinal) {
        state.speechBuffer += ` ${piece}`;
      } else {
        interim += piece;
      }
    }
    state.interimText = interim;
    const preview = `${state.speechBuffer} ${state.interimText}`.trim();
    if (preview) {
      setStatus("listening", `Hearing: "${preview}"`);
    }

    if (state.silenceTimer) clearTimeout(state.silenceTimer);
    state.silenceTimer = setTimeout(() => {
      flushSpeechBuffer();
    }, 2200);
  };

  recognition.onerror = (event) => {
    state.isListening = false;
    if (state.silenceTimer) clearTimeout(state.silenceTimer);
    els.micBtn.classList.remove("listening");
    els.micBtn.textContent = "Mic";
    if (event.error !== "no-speech" && event.error !== "aborted") {
      setStatus("idle", `Mic error: ${event.error}. You can also type below.`);
    } else if (state.callActive) {
      setStatus("idle", "Tap Mic to speak or type below");
    }
  };

  recognition.onend = () => {
    state.isListening = false;
    els.micBtn.classList.remove("listening");
    els.micBtn.textContent = "Mic";
    if (state.speechBuffer.trim() || state.interimText.trim()) {
      flushSpeechBuffer();
    }
  };

  return recognition;
}

function startListening() {
  if (!state.recognition || state.isListening) return;
  try {
    state.recognition.lang = els.langSelect?.value || "en-IN";
    state.recognition.start();
  } catch {
    // Ignore if already started
  }
}

function stopListening() {
  if (state.silenceTimer) {
    clearTimeout(state.silenceTimer);
    state.silenceTimer = null;
  }
  if (state.recognition && state.isListening) {
    state.recognition.stop();
  }
}

async function handleUserMessage(text) {
  if (!text.trim()) return;

  stopListening();
  appendMessage("user", text);
  state.messages.push({ role: "user", content: text });
  setStatus("thinking", "Aria is thinking...");

  try {
    const res = await fetch(apiUrl("/api/chat"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        messages: state.messages,
        booking: state.booking,
      }),
    });
    const data = await res.json();

    state.booking = data.booking || state.booking;
    syncBookingInputs();

    if (data.provider === "demo-fallback") {
      els.modeBadge.textContent = "AI: Fallback Mode";
      els.modeBadge.classList.remove("badge-ok");
    }

    const reply = data.reply || "Could you please repeat that?";
    state.messages.push({ role: "assistant", content: reply });
    appendMessage("assistant", reply);

    if (data.ready_to_confirm && !state.isConfirmed) {
      speakText(reply, () => {
        confirmAppointment();
      });
      return;
    }

    speakText(reply, () => {
      if (state.callActive && els.autoListenToggle.checked && !state.isConfirmed) {
        startListening();
      } else {
        setStatus("idle", "Tap Mic to speak or type below");
      }
    });
  } catch (err) {
    setStatus("idle", "Connection error. Please try again.");
    appendMessage("assistant", "Sorry, I had trouble reaching the server.");
  }
}

async function confirmAppointment() {
  if (state.isConfirmed) return;
  setStatus("thinking", "Updating Google Sheet, generating PDF & emailing...");
  els.confirmBtn.disabled = true;

  try {
    const res = await fetch(apiUrl("/api/confirm"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(state.booking),
    });

    if (!res.ok) {
      const errData = await res.json();
      throw new Error(errData.detail || "Confirmation failed");
    }

    const data = await res.json();
    state.isConfirmed = true;

    els.confirmedId.textContent = data.booking_id;
    els.downloadPdfBtn.href = apiUrl(data.pdf_url);

    const statuses = [
      ...(data.firestore_status
        ? [`Database: ${data.firestore_status.message}`]
        : []),
      `Sheet: ${data.sheet_status.message}`,
      `Email: ${data.email_status.message}`,
      "PDF: Ready for download below.",
    ];
    els.confirmStatuses.innerHTML = statuses
      .map((s) => `<li>${escapeHtml(s)}</li>`)
      .join("");
    els.confirmationBox.classList.remove("hidden");

    if (data.email_status?.sent) {
      showToast(`Email sent: ${data.email_status.message}`, "success");
    } else {
      const reason = data.email_status?.message || "Unknown email error";
      showToast(`Email not sent: ${reason}`, "error", 9000);
    }

    const doneMsg = `Your appointment is confirmed! Your booking ID is ${data.booking_id}. Your PDF slip is ready to download.`;
    appendMessage("assistant", doneMsg);
    speakText(doneMsg, () => {
      setStatus("idle", "Appointment confirmed!");
    });
  } catch (err) {
    els.confirmBtn.disabled = false;
    setStatus("idle", `Error: ${err.message}`);
  }
}

function startCall() {
  state.callActive = true;
  els.callBtn.classList.add("active");
  els.callBtn.textContent = "End Call";

  const greeting = `Hello! Welcome to ${els.hospitalName.textContent}. I'm Aria, your AI receptionist. How can I help you today?`;
  if (state.messages.length === 0) {
    state.messages.push({ role: "assistant", content: greeting });
    appendMessage("assistant", greeting);
  }

  speakText(greeting, () => {
    if (state.callActive && els.autoListenToggle.checked) {
      startListening();
    } else {
      setStatus("idle", "Tap Mic to speak");
    }
  });
}

function endCall() {
  state.callActive = false;
  stopListening();
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
  els.callBtn.classList.remove("active");
  els.callBtn.textContent = "Call Hospital Reception";
  setStatus("idle", "Call ended");
}

function resetSession() {
  endCall();
  state.messages = [];
  state.isConfirmed = false;
  for (const k of BOOKING_KEYS) state.booking[k] = "";
  syncBookingInputs();
  els.confirmationBox.classList.add("hidden");
  els.transcript.innerHTML = `
    <div class="empty-state">
      <p>Click <strong>Call Hospital Reception</strong> above to begin a voice call, or type a message below.</p>
    </div>`;
  setStatus("idle", 'Tap "Call Hospital Reception" to start');
}

async function loadConfig() {
  try {
    const res = await fetch(apiUrl("/api/config"));
    const cfg = await res.json();
    els.hospitalName.textContent = cfg.hospital_name || "CityCare Hospital";

    const modeMap = {
      groq: "AI: Groq (Free)",
      gemini: "AI: Gemini Flash (Free)",
      demo: "AI: Demo Mode (Add API Key in .env)",
    };
    els.modeBadge.textContent = modeMap[cfg.llm_mode] || "AI Ready";
    if (cfg.llm_mode !== "demo") {
      els.modeBadge.classList.add("badge-ok");
    }

    els.doctorsList.innerHTML = (cfg.doctors || [])
      .map(
        (d) =>
          `<li><strong>${escapeHtml(d.name)} — ${escapeHtml(d.department)}</strong><span>${escapeHtml(d.availability)}</span></li>`
      )
      .join("");
  } catch {
    els.modeBadge.textContent = "Offline";
  }
}

els.callBtn.addEventListener("click", () => {
  if (state.callActive) endCall();
  else startCall();
});

els.micBtn.addEventListener("click", () => {
  if (state.isListening) stopListening();
  else startListening();
});

els.chatForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const val = els.textInput.value.trim();
  if (!val) return;
  els.textInput.value = "";
  await handleUserMessage(val);
});

els.confirmBtn.addEventListener("click", confirmAppointment);
els.resetBtn.addEventListener("click", resetSession);

state.recognition = initSpeechRecognition();
bindManualFieldEdits();
syncBookingInputs();
loadConfig();
