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
4. Never hardcode secrets (use `.env` via `python-dotenv`).
5. After each task, report modified files and how to run tests.
6. Do not touch `agent/` or `frontend/` until scheduled.
7. Never guess credentials or touch services outside this project's `docker-compose`. If something is blocked, stop and ask.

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

When implementing the LiveKit Voice Agent in `agent/`, the agent will execute the following tool functions over HTTP using header `X-Agent-Key: <AGENT_API_KEY>`:

```python
# 1. Doctor Directory
get_doctors() -> list[Doctor]

# 2. Check Available Slots
get_available_slots(doctor_id: int, date: str) -> list[str]  # e.g., ["2027-01-04T09:00:00+05:30", ...]

# 3. Book Appointment
book_appointment(
    doctor_id: int,
    start_time: str,      # ISO 8601 with offset or Asia/Kolkata
    patient_name: str,
    patient_phone: str,   # Any format (e.g., "+91 98261 23456", "९८२६१२३४५६")
    room_name: str | None = None
) -> Appointment

# 4. Lookup Upcoming Appointments
get_upcoming_appointments(phone: str) -> list[Appointment]

# 5. Cancel Appointment
cancel_appointment(appointment_id: int, caller_phone: str) -> Appointment

# 6. Reschedule Appointment
reschedule_appointment(
    appointment_id: int,
    new_start_time: str,
    caller_phone: str,
    doctor_id: int | None = None
) -> Appointment

# 7. Clinic Knowledge / FAQ Lookup
get_clinic_info(topic: str | None = None) -> ClinicInfo | list[ClinicInfo]
# Common topics: "address", "timings", "fees", "services", "documents",
#                "parking", "emergency", "payment-methods", "pharmacy", "insurance"

# 8. Create Escalation / Support Ticket
create_ticket(
    reason: str,
    caller_name: str = "",
    caller_phone: str = "",
    category: str = "HUMAN_REQUESTED", # HUMAN_REQUESTED | EMERGENCY | COMPLAINT | UNANSWERED | OTHER
    priority: str = "NORMAL",          # LOW | NORMAL | URGENT
    room_name: str | None = None
) -> Ticket

# 9. Sync Call Transcript & Summary
sync_call(
    room_name: str,
    caller_phone: str = "",
    ended_at: str | None = None,
    summary: str = "",
    outcome: str = "OTHER",            # BOOKED | RESCHEDULED | CANCELLED | INFO | HANDOFF | EMERGENCY | OTHER
    sentiment: str = "",
    turns: list[dict] = []             # [{"role": "user"|"agent", "text": "...", "total_latency_ms": 450}, ...]
) -> Call
```