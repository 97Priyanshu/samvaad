# Samvaad - Project Context & Architecture

I'm building "Samvaad", a Hindi/Hinglish voice receptionist for a clinic.

## Repository Structure
- `backend/`: Django 6 + Django REST Framework + PostgreSQL + Celery/Redis
- `agent/`: LiveKit Agents worker (Python, planned)
- `frontend/`: React + Vite (planned)

## Environment & Development Setup
- Virtual environment: `backend/.venv` (Windows, PowerShell)
- Django project: `config`, app: `clinic`
- Database & Redis: Managed via `docker-compose.yml` (`db` on host port `5433:5432`, `redis` on `6379`)
- Settings & Secrets: Loaded from `backend/.env` via `python-dotenv`

## Core Development Rules
1. Keep code simple, readable, and idiomatic.
2. Put business logic in `clinic/services/` (never in views).
3. Write pytest tests for every feature in `clinic/tests/`.
4. Never hardcode, print, or guess secrets or credentials (use `.env` via `python-dotenv`).
5. Never modify `.env` files unless explicitly asked.
6. Work on one step at a time and report the files changed.
7. After each task, report modified files and how to run tests.
8. Do not touch `agent/` or `frontend/` until scheduled.
9. Never guess credentials or touch services outside this project's `docker-compose`. If something is blocked, stop and ask.

---

## Final API Endpoint Reference

All endpoints are mounted under `/api/`.

### 1. Public Endpoints
| Method | Endpoint | Description | Auth / Throttle |
|---|---|---|---|
| `POST` | `/api/livekit-token/` | Generates a `call-<uuid>` room, creates a `Call` row, and returns `{token, url, room}`. | Public (Throttled: 30/min) |
| `POST` | `/api/auth/token/` | DRF token auth endpoint for staff credentials (`username`, `password`). Returns `{token}`. | Public |

### 2. Agent-Facing Endpoints
**Authentication**: Requires header `X-Agent-Key: <AGENT_API_KEY>` from `.env`.

| Method | Endpoint | Payload / Query Params | Description |
|---|---|---|---|
| `GET` | `/api/doctors/` | None | Returns active doctors (`id`, `name`, `specialty`, `slot_minutes`, `is_active`). |
| `GET` | `/api/slots/` | `?doctor=<id_or_name>&date=<YYYY-MM-DD>` | Generates available slots within doctor's working hours, excluding booked slots and past slots for today. |
| `POST` | `/api/appointments/` | `{"doctor_id": int, "start_time": ISO, "patient_name": str, "patient_phone": str, "room_name": str?}` | Books an appointment. Normalized phone via `normalize_phone`. Converts DB conflict to `409` (`slot_unavailable`). |
| `GET` | `/api/appointments/` | `?phone=<caller_phone>` | Returns upcoming `BOOKED` appointments for the normalized phone number. |
| `POST` | `/api/appointments/<id>/cancel/` | `{"caller_phone": str}` | Verifies caller phone matches patient phone, sets status to `CANCELLED`. |
| `POST` | `/api/appointments/<id>/reschedule/` | `{"new_start_time": ISO, "caller_phone": str, "doctor_id": int?}` | Atomically cancels old appointment only if new booking succeeds. |
| `GET` | `/api/clinic-info/` | `?topic=<slug>` (optional) | Returns clinic knowledge in Hinglish/Hindi (`address`, `timings`, `fees`, `emergency`, etc.). |
| `POST` | `/api/tickets/` | `{"reason": str, "caller_name": str?, "caller_phone": str?, "category": str?, "priority": str?, "room_name": str?}` | Creates a staff ticket (e.g., human assistance requested, emergency, complaint). |
| `POST` | `/api/calls/` | `{"room_name": str, "caller_phone": str?, "summary": str?, "outcome": str?, "sentiment": str?, "turns": [...]}` | Upserts call by `room_name` and appends conversation turns with latency metrics. |

### 3. Staff Endpoints
**Authentication**: Requires `Authorization: Token <key>` (User must have `is_staff=True`).

| Method | Endpoint | Payload | Description |
|---|---|---|---|
| `GET` | `/api/calls/` | None | Lists all recorded calls with nested turns. |
| `GET` | `/api/tickets/` | None | Lists all clinic tickets. |
| `PATCH` | `/api/tickets/<id>/` | `{"status": "IN_PROGRESS"\|"CLOSED", "staff_notes": str?, ...}` | Updates ticket status, staff notes, and auto-sets `closed_at` on closing. |

---

## Agent Tool Contract (LiveKit Voice Worker)

When implementing the LiveKit Voice Agent in `agent/`, the agent executes tool functions using an asynchronous backend client (`ClinicClient` from `agent/clinic_client.py` backed by `httpx.AsyncClient`). The client is async, never blocks the asyncio event loop, and should be created once per call and reused across tool invocations. All requests authenticate over HTTP using header `X-Agent-Key: <AGENT_API_KEY>`:

```python
# 1. Doctor Directory
async def get_doctors() -> list[Doctor]

# 2. Check Available Slots
async def get_available_slots(doctor_id: int, date: str) -> list[str]  # e.g., ["2027-01-04T09:00:00+05:30", ...]

# 3. Book Appointment
async def book_appointment(
    doctor_id: int,
    start_time: str,      # ISO 8601 with offset or Asia/Kolkata
    patient_name: str,
    patient_phone: str,   # Any format (e.g., "+91 98261 23456", "९८२६१२३४५६")
    room_name: str | None = None
) -> Appointment

# 4. Lookup Upcoming Appointments
async def get_upcoming_appointments(phone: str) -> list[Appointment]

# 5. Cancel Appointment
async def cancel_appointment(appointment_id: int, caller_phone: str) -> Appointment

# 6. Reschedule Appointment
async def reschedule_appointment(
    appointment_id: int,
    new_start_time: str,
    caller_phone: str,
    doctor_id: int | None = None
) -> Appointment

# 7. Clinic Knowledge / FAQ Lookup
async def get_clinic_info(topic: str | None = None) -> ClinicInfo | list[ClinicInfo]
# Common topics: "address", "timings", "fees", "services", "documents",
#                "parking", "emergency", "payment-methods", "pharmacy", "insurance"

# 8. Create Escalation / Support Ticket
async def create_ticket(
    reason: str,
    caller_name: str = "",
    caller_phone: str = "",
    category: str = "HUMAN_REQUESTED", # HUMAN_REQUESTED | EMERGENCY | COMPLAINT | UNANSWERED | OTHER
    priority: str = "NORMAL",          # LOW | NORMAL | URGENT
    room_name: str | None = None
) -> Ticket

# 9. Sync Call Transcript & Summary
async def sync_call(
    room_name: str,
    caller_phone: str = "",
    ended_at: str | None = None,
    summary: str = "",
    outcome: str = "OTHER",            # BOOKED | RESCHEDULED | CANCELLED | INFO | HANDOFF | EMERGENCY | OTHER
    sentiment: str = "",
    turns: list[dict] = []             # [{"role": "user"|"agent", "text": "...", "total_latency_ms": 450}, ...]
) -> Call
```

---

## Phase 2 Status

### Progress & Next Steps
- **Done**:
  - Phase 2 step 1: Agent scaffold (`agent/main.py`, `agent/README.md`, basic worker setup).
  - Phase 2 step 1.5: Strongly typed settings in `agent/config.py` with fail-fast validation.
  - LLM latency tuning: Model selection (`gemini-3.5-flash-lite`), thinking level configuration (`GEMINI_THINKING_LEVEL=low`), max tokens (`GEMINI_MAX_OUTPUT_TOKENS=150`), and worker `prewarm` hook in `agent/main.py` eliminating ~1.3 s cold-start latency.
  - Phase 2 step 2: Backend HTTP client in `agent/clinic_client.py` (asynchronous `httpx.AsyncClient` covering all 9 endpoints, live-call timeouts, retry policies, exception mapping, privacy masking, unit tests with MockTransport). The client is async and should be created once per call and reused.
- **Next**:
  - Phase 2 step 3: Agent tool functions and LiveKit receptionist integration.

### Providers & Configuration
- **STT**: Sarvam AI (`saaras:v4`, `hi-IN`, `flush_signal=True`)
- **TTS**: Sarvam AI Bulbul (`bulbul:v3`, speaker `shubh`)
- **LLM**: Gemini `gemini-3.5-flash-lite` with `GEMINI_THINKING_LEVEL=low` and `GEMINI_MAX_OUTPUT_TOKENS=150`
- **Turn Detection & Endpointing**:
  - `MIN_ENDPOINTING_DELAY=0.07` is intentional (Sarvam's LiveKit guide recommends it with `turn_detection="stt"`); do not change it without testing by voice.

### Latency Benchmark Results
Benchmarked using `agent/scripts/llm_latency_bench.py`:
- `gemini-3.5-flash-lite`: Succeeded 5/5 with a median first-token time of about 0.95–1.0 s.
- `gemini-3.1-flash-lite` and `gemini-3.5-flash`: Unreliable (503s/timeouts) when tested.

### How to Run
- **Environment**: Windows 11, PowerShell
- **Execution Commands**:
  ```powershell
  cd agent
  .\.venv\Scripts\Activate.ps1
  pytest
  python main.py console --text   # Note: text mode garbles typed Hindi, so test Hindi by voice
  python main.py console          # Test with audio (microphone & speakers)
  ```

### Known Issues
- Occasional LLM latency spikes (one 4.8 s seen).
- Agent currently answers off-topic questions (persona prompt pending).
- Console mode shows a deprecation notice from upstream LiveKit.

### Core Development Rules
- Never print or guess secrets or credentials.
- Never modify `.env` files unless explicitly asked.
- Do not touch services outside this project's `docker-compose`.
- Work on one step at a time and report the files changed.
