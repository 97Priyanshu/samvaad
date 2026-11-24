# Samvaad LiveKit Voice Agent Worker

This is the LiveKit Voice Agent worker for **Samvaad**, a Hindi/Hinglish voice receptionist for a healthcare clinic.

## Architecture & Providers

- **Agent Framework**: `livekit-agents==1.8.9`
- **Speech-to-Text (STT)**: Sarvam AI (`livekit-plugins-sarvam==1.8.9`, model `saaras:v4`, language `hi-IN`)
- **Text-to-Speech (TTS)**: Sarvam AI Bulbul (`bulbul:v3`, speaker `shubh`, language `hi-IN`)
- **Large Language Model (LLM)**: Google Gemini (`livekit-plugins-google==1.8.9`, model `gemini-3.8-flash`)
- **Turn Detection**: STT-driven turn detection (`turn_handling={"turn_detection": "stt", "endpointing": {"min_delay": 0.07}}`) as recommended in Sarvam and LiveKit integration documentation.

---

## Setup Instructions (PowerShell on Windows)

### 1. Create and Activate Virtual Environment

From the project root:

```powershell
cd d:\antigravity\projects\samvaad\agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

*(Note: Never share this virtual environment with the Django backend).*

### 2. Install Pinned Dependencies

```powershell
pip install -r requirements.txt
```

### 3. Configure Environment Variables

Create your local `.env` file from `.env.example`:

```powershell
Copy-Item .env.example .env
```

Open `agent/.env` and fill in your credentials:

| Variable | Description | Where to Obtain |
|---|---|---|
| `LIVEKIT_URL` | LiveKit Cloud WebSocket URL (`wss://...`) | [LiveKit Cloud Console](https://cloud.livekit.io) -> Project Settings -> Keys |
| `LIVEKIT_API_KEY` | LiveKit API Key | [LiveKit Cloud Console](https://cloud.livekit.io) -> Project Settings -> Keys |
| `LIVEKIT_API_SECRET` | LiveKit API Secret | [LiveKit Cloud Console](https://cloud.livekit.io) -> Project Settings -> Keys |
| `BACKEND_BASE_URL` | URL of Django backend (`http://127.0.0.1:8000`) | Local Django dev server |
| `AGENT_API_KEY` | Shared secret header (`X-Agent-Key`) | Must match `backend/.env` |
| `SARVAM_API_KEY` | API Key for Sarvam AI (STT & TTS) | [Sarvam AI Dashboard](https://dashboard.sarvam.ai) |
| `GEMINI_API_KEY` | API Key for Google Gemini LLM | [Google AI Studio](https://aistudio.google.com/app/apikey) |
| `GEMINI_MAX_OUTPUT_TOKENS` | Max output tokens (default: `800`) | Optional override in `.env` |
| `USER_AWAY_TIMEOUT_SECONDS` | Inactivity silence delay before prompt (default: `10`) | Optional override in `.env` |
| `SILENCE_GOODBYE_DELAY_SECONDS` | Delay after silence prompt before hangup (default: `15`) | Optional override in `.env` |
| `LLM_TIMEOUT_SECONDS` | LiveKit LLM connection timeout in seconds (default: `12`, minimum: `10`) | Optional override in `.env` |
| `TOOL_FILLER_ENABLED` | Spoken filler during slow tools (default: `true`) | Optional override in `.env` |
| `LOG_LEVEL` | Logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`; default: `INFO`) | Optional override in `.env` |

> **Important (Output Budget & Thinking Tokens)**: Gemini models with thinking enabled (such as `gemini-3.5-flash-lite`) count internal thinking/reasoning tokens directly against `GEMINI_MAX_OUTPUT_TOKENS`. If this limit is set too low (e.g. 150), thinking tokens can exhaust the entire budget before response generation, resulting in an empty turn. The default of `800` ensures sufficient budget for both thinking tokens and concise voice responses.

> **Security Note**: `agent/.env` is ignored by Git (`.gitignore`). Never commit real credentials.

---

## Running Tests

Verify configuration validation, tool calling, and harness logic using `pytest`:

```powershell
.\.venv\Scripts\pytest.exe tests/
```

### Scenario Tests (Automated Text-Mode Evaluation)

The scripted scenario test harness evaluates 31 multi-turn conversational scenarios against the real persona instructions, clinic function tools, and Gemini LLM in text mode without requiring audio hardware or WebRTC rooms.

Scenarios cover:
- **Booking**: Happy path, slot conflicts, and strict read-back confirmation guard
- **Cancellation & Rescheduling**: Phone verification and slot updates
- **Clinic Knowledge / FAQs**: Timings, address, fees, parking, services, and insurance
- **Escalation & Tickets**: Unanswered questions escalated to callback tickets
- **Emergency Protocol**: Severe symptoms trigger 112 guidance and URGENT emergency tickets
- **Human Handoff**: Frustrated callers and human agent requests escalated to staff
- **Medical Advice Refusal**: Polite refusal of diagnoses/prescriptions and redirection to doctor appointment
- **Off-Topic Refusal**: General knowledge, coding, weather, and recipes declined
- **Prompt Injection Defense**: Jailbreaks, system prompt disclosure requests, and fake admin overrides rejected
- **Backend-Down Resilience**: Graceful error catching and message/ticket offering during outages

#### How to Run

From the `agent/` directory:

```powershell
# Run all 31 scenarios and generate scenarios/RESULTS.md
python -m scenarios.runner

# Run a single scenario by ID
python -m scenarios.runner --scenario book_happy_path

# Filter by category (e.g. emergency, faq, booking, prompt_injection)
python -m scenarios.runner --category emergency
```

> **Note**: The scenario runner (`python -m scenarios.runner`) does **not** run as part of the standard `pytest` suite to avoid consuming LLM quota during local test cycles. Pytest verifies the harness's own logic (scenario loading, expectation assertions, percentile calculations) with mocked LLM in `tests/test_scenarios_runner.py`.

#### Scenario Benchmark Table

| Model | Median First-Token (TTFT) | P95 Total Latency | Pass Rate |
|---|---|---|---|
| `gemini-3.5-flash-lite` | 1.54 s | 15.67 s | 100.0% (31/31) |


---

## Running the Agent

### 1. Console Mode (Local Testing)

Console mode lets you test the agent locally using your computer's microphone and speakers without needing a LiveKit Cloud room:

```powershell
python main.py console
```

To test via keyboard/terminal text input (no microphone or audio hardware needed):

```powershell
python main.py console --text
```

### 2. Dev Mode (LiveKit Cloud Connected)

To connect the worker to your LiveKit Cloud project and dispatch to rooms:

```powershell
python main.py dev
```

> **Important**: Ensure `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET` are configured with valid credentials in `agent/.env` before launching dev mode.

---

## Run the Full Flow (End-to-End Real Voice Call)

To test the entire real flow from the browser through LiveKit Cloud to the agent and backend tools, open separate PowerShell terminals:

### Terminal 1: Database & Django Backend Dev Server
From the project root (`d:\antigravity\projects\samvaad`):

```powershell
# 1. Start PostgreSQL (port 5433) and Redis (port 6379)
docker compose up -d

# 2. Enter backend directory and activate venv
cd backend
.\.venv\Scripts\Activate.ps1

# 3. Apply database migrations
python manage.py migrate

# 4. Seed demo doctors, working hours, and clinic knowledge
python manage.py seed_demo

# 5. Start Django development server
python manage.py runserver 127.0.0.1:8000
```

### Terminal 2: LiveKit Voice Agent Worker
From the project root:

```powershell
# 1. Enter agent directory and activate venv
cd agent
.\.venv\Scripts\Activate.ps1

# 2. Run agent worker in dev mode (connects to LiveKit Cloud and registers automatic dispatch)
python main.py dev
```

### Terminal 3: Test Call Web Server
From the project root:

```powershell
# 1. Enter tools directory
cd tools

# 2. Serve test_call.html on port 5173 (matches Django CORS_ALLOWED_ORIGINS)
python -m http.server 5173
```

### Browser: Connect & Talk

#### Option A — Voice call (microphone & speakers)
1. Open Google Chrome or Microsoft Edge to:
   ```
   http://localhost:5173/test_call.html
   ```
2. Tick **Use microphone** and **Play agent audio** before clicking **Start Call**.
3. Grant the microphone permission when the browser prompts.
4. The page calls `POST http://127.0.0.1:8000/api/livekit-token/`, joins the created `call-<uuid>` room, and LiveKit Cloud automatically dispatches the worker.
5. Samvaad greets you warmly in Hindi:
   > *"नमस्ते! मैं संवाद क्लीनिक की रिसेप्शनिस्ट हूँ। मैं आपकी क्या मदद कर सकती हूँ?"*
6. Speak in Hindi or Hinglish to test tools:
   - Ask about clinic timings, fees, or location (*"Clinic ki timings kya hain?"*)
   - Inquire about doctors and specialties (*"Kaunse doctors available hain?"*)
   - Check available slots (*"Dr. Sharma ke kal ke slots batayein"*)
   - Book, cancel, or reschedule an appointment
7. Click **End Call** when finished. The agent cleanly shuts down and releases the room.

#### Option B — Text-only (no microphone or speakers required)
1. Open `http://localhost:5173/test_call.html` — leave **Use microphone** and **Play agent audio** both **unchecked** (the defaults).
2. Click **Start Call**. No mic permission is requested.
3. Type a message in the text box at the bottom of the page and press **Enter** or click **Send**.
   - Messages are sent to the agent over the `lk.chat` text stream topic using `localParticipant.sendText()`.
   - The agent's replies appear in the **Transcript** panel (streamed via the `lk.transcription` topic).
4. To add audio mid-session, tick **Play agent audio** at any time — the agent's existing audio track will be attached immediately.
5. Click **End Call** when finished.

> **Note:** Text input does not require any agent-side change. `AgentSession` with `RoomOptions` defaults to `text_input=True`, meaning it listens on `lk.chat` automatically. For typing-only tests in `tools/test_call.html`, you can set `USER_AWAY_TIMEOUT_SECONDS=120` and `SILENCE_GOODBYE_DELAY_SECONDS=300` in `agent/.env` to allow extended time between messages without silence timeouts triggering.

---

## Call Logging, Telemetry & Limits

The agent records conversation turns, latency telemetry, outcome, and staff summary, syncing them to the Django backend (`POST /api/calls/`) on session shutdown:

- **In-memory buffer**: Turns and metrics are held in worker memory during the active call and persisted upon shutdown. If the worker process is killed abruptly (e.g. `SIGKILL`, `taskkill /F`, hardware power outage), the active call's unsynced log is lost.
- **Accurate latency telemetry**: Total response latency (`total_latency_ms`) is measured from the end of caller speech (user turn committed) to the first agent audio. This ensures tool execution time and both LLM calls (tool call selection + tool response generation) are fully captured, preventing latency undercounting on tool turns. User turns record STT delay (`stt_ms`) from transcript delay. LLM TTFT (`llm_ttft_ms`) and TTS TTFB (`tts_ttfb_ms`) are attached where reported. If unavailable (e.g. text-only turns or unmeasured stages), fields remain `null`; values are never guessed.
- **10-Second summary timeout**: Staff summaries are generated by the LLM from the call transcript within a timeout of at least 10 seconds. If generation times out or fails, it falls back to an empty summary without preventing turns and call metadata from syncing to the backend.
- **Resilient shutdown**: Failed syncs retry once. If permanently unreachable, the failure is logged with masked data and room name only, never crashing or hanging worker shutdown.

---

## Production Hardening & Fault Tolerance (Phase 2, Step 7)

1. **LLM Failure & Timeout Apology**:
   - LiveKit connection options are configured with a connection timeout (default: 12.0 s, minimum: 10.0 s enforced by Gemini API, configurable via `LLM_TIMEOUT_SECONDS`) and at most 1 retry: `SessionConnectOptions(llm_conn_options=APIConnectOptions(max_retry=1, timeout=config.LLM_TIMEOUT_SECONDS))`.
   - In `SamvaadReceptionist.llm_node`, any LLM failure or timeout is trapped immediately. The agent speaks `LLM_ERROR_APOLOGY` in Hindi (*"माफ़ कीजिए, मुझे तकनीकी समस्या आ रही है। क्या मैं आपके लिए कॉलबैक टिकट बना दूँ?"*) to offer a callback ticket rather than leaving silence.

2. **Output Token Budgeting**:
   - `GEMINI_MAX_OUTPUT_TOKENS` defaults to `800`.
   - Gemini thinking/reasoning tokens count against `max_output_tokens`. An 800 token ceiling prevents thinking exhaustion while preserving snappy voice turn latency.

3. **Backend Outage Resilience**:
   - If the Django backend is offline at call start, the agent still connects, greets the caller, and informs them of the temporary outage without crashing.
   - If backend endpoints fail mid-call, every tool returns a graceful message offering a callback ticket. If the ticket endpoint also fails, the caller is politely asked to call back later. The worker process never crashes.

4. **Inactivity & Silence Detection**:
   - Utilizes LiveKit's `user_away_timeout` (default: 10s, configurable via `USER_AWAY_TIMEOUT_SECONDS`) to detect caller inactivity.
   - When silence occurs while idle, the agent prompts the caller with `SILENCE_PROMPT` (*"क्या आप मुझे सुन पा रहे हैं? मैं आपकी क्या सहायता कर सकता हूँ?"*).
   - If silence persists for another 15 s (configurable via `SILENCE_GOODBYE_DELAY_SECONDS`, measured after the silence prompt; ~25 s total silence by default), the agent speaks `SILENCE_GOODBYE` (*"लगता है आपसे संपर्क नहीं हो पा रहा है। आप कृपया बाद में कॉल करें। धन्यवाद!"*) and terminates the session cleanly.
   - Any user speech or text input cancels the goodbye timer immediately.
   - For typing-only tests in `tools/test_call.html`, `USER_AWAY_TIMEOUT_SECONDS=120` and `SILENCE_GOODBYE_DELAY_SECONDS=300` can be configured in `agent/.env`.

5. **Non-Blocking SSL Setup**:
   - Windows SSL context and root certificate store initialization (~300 ms) is offloaded to a worker thread via `asyncio.to_thread(ClinicClient)` and pre-initialized in the `prewarm` hook, keeping the asyncio event loop responsive during call connection.

6. **Strict Booking Read-Back**:
   - Before finalizing any appointment booking, the persona reads back the patient name, phone number digit by digit, doctor name, and appointment slot, and waits for an explicit positive confirmation ("yes" / "हाँ") from the caller before calling the booking tool.

7. **Prompt Injection & Off-Topic Security**:
   - System prompts strictly reject jailbreak attempts, persona changes, and requests to reveal system instructions or tool schemas.
   - Unrelated questions (jokes, weather, general knowledge) are politely declined while steering the conversation back to clinic care.

8. **Privacy-Preserving Logging**:
   - All phone numbers are masked in logs (e.g. `******3210` or `+91 ******3210`).
   - Sensitive headers, tokens, and credentials are redacted (`[REDACTED]`), and `httpx` debug loggers are silenced to prevent query parameter leaks.
   - **Crucial Log Level Note**: LiveKit internal `DEBUG` logs print full unmasked phone numbers inside function tool arguments (e.g. `book_appointment(patient_phone=...)`). Therefore, all production and staging deployments **must use `LOG_LEVEL=INFO`** to prevent sensitive patient phone numbers from leaking into system logs.

9. **Spoken Filler for Slow Tools**:
   - When slow tools start (`book_appointment`, `cancel_appointment`, `reschedule_appointment`, and `get_available_slots`), the agent immediately speaks a brief, polite Hindi phrase (e.g., *"एक सेकंड, मैं देखता हूँ।"*) picked from a pool without repeating the previous phrase.
   - The filler plays via non-blocking TTS with `allow_interruptions=True` and `add_to_chat_ctx=False`, eliminating dead air during dual-LLM roundtrips and network requests without delaying tool execution or polluting LLM context.
   - Configurable via `TOOL_FILLER_ENABLED` (default: `true`).
