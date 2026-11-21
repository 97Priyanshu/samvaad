"""Typed asynchronous HTTP client for the Samvaad backend API.

Provides strongly-typed access to the 9 agent-facing endpoints:
1. Doctors directory: get_doctors()
2. Available slots: get_available_slots()
3. Book appointment: book_appointment()
4. Lookup upcoming appointments: get_upcoming_appointments()
5. Cancel appointment: cancel_appointment()
6. Reschedule appointment: reschedule_appointment()
7. Clinic info / FAQs: get_clinic_info()
8. Support ticket creation: create_ticket()
9. Call transcript & turn sync: sync_call()

Designed for live voice calls on an asyncio event loop with:
- Non-blocking httpx.AsyncClient operations
- Short connect/read timeouts (5s connect / 8s read)
- Idempotent GET retry once on connection error
- Strict NO-RETRY on POST requests (preventing double booking / duplicate tickets)
- Automatic X-Agent-Key header propagation
- Phone number and API key masking in all logs
- Standard exception mapping to SlotUnavailable, ValidationFailed, NotFound,
  PermissionDenied, and BackendUnavailable
"""

from __future__ import annotations

import logging
from typing import Any, overload

import httpx
from pydantic import BaseModel, ConfigDict, Field

# Suppress verbose httpx/httpcore internal request logs to prevent query param or header leaks
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger("samvaad.clinic_client")

# Default explicit short timeouts for live voice call responsiveness
CONNECT_TIMEOUT_SECONDS: float = 5.0
READ_TIMEOUT_SECONDS: float = 8.0
WRITE_TIMEOUT_SECONDS: float = 5.0
POOL_TIMEOUT_SECONDS: float = 5.0

DEFAULT_TIMEOUT = httpx.Timeout(
    connect=CONNECT_TIMEOUT_SECONDS,
    read=READ_TIMEOUT_SECONDS,
    write=WRITE_TIMEOUT_SECONDS,
    pool=POOL_TIMEOUT_SECONDS,
)


def mask_phone(phone: str | None) -> str:
    """Mask all but the last 4 digits of a phone number for privacy and logs.

    Examples:
        '9876543210' -> '******3210'
        '+91 98765 43210' -> '+91 ******3210'
        '1234' -> '****'
        '' -> ''
    """
    if not phone:
        return ""
    digits = [c for c in phone if c.isdigit()]
    if len(digits) <= 4:
        return "****"
    last_four = "".join(digits[-4:])
    has_plus = phone.strip().startswith("+")
    digits_str = "".join(digits)
    if has_plus and digits_str.startswith("91") and len(digits) >= 12:
        return f"+91 ******{last_four}"
    return f"******{last_four}"


def _sanitize_for_logging(data: Any) -> Any:
    """Recursively sanitize phone numbers and sensitive credential keys in data structures."""
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            k_lower = str(k).lower()
            if "key" in k_lower or "token" in k_lower or "secret" in k_lower:
                sanitized[k] = "[REDACTED]"
            elif "phone" in k_lower and isinstance(v, str):
                sanitized[k] = mask_phone(v)
            else:
                sanitized[k] = _sanitize_for_logging(v)
        return sanitized
    elif isinstance(data, list):
        return [_sanitize_for_logging(item) for item in data]
    return data


# ============================================================================
# Exceptions
# ============================================================================


class ClinicClientError(Exception):
    """Base exception for all clinic client errors."""


class ClinicAPIError(ClinicClientError):
    """Exception raised when the clinic backend returns an HTTP 4xx response."""

    def __init__(
        self,
        message: str,
        status_code: int,
        error_code: str | None = None,
        response_data: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.response_data = response_data


class SlotUnavailable(ClinicAPIError):
    """Raised on HTTP 409 Conflict when a requested appointment slot is already taken."""


class ValidationFailed(ClinicAPIError):
    """Raised on HTTP 400 Bad Request when request parameters fail validation.

    Carries the backend's explicit error message.
    """


class NotFound(ClinicAPIError):
    """Raised on HTTP 404 Not Found when a resource (doctor, appointment, clinic info topic) does not exist."""


class PermissionDenied(ClinicAPIError):
    """Raised on HTTP 403 Forbidden or 401 Unauthorized (e.g., caller phone mismatch or invalid agent key)."""


class BackendUnavailable(ClinicClientError):
    """Raised when the backend is unreachable, times out, or returns an HTTP 5xx error."""

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        original_exc: Exception | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.original_exc = original_exc


# ============================================================================
# Strongly-Typed Domain Schemas
# ============================================================================


class BaseSchema(BaseModel):
    """Base schema with extra field tolerance and dict-like attribute access."""

    model_config = ConfigDict(extra="ignore")

    def __getitem__(self, item: str) -> Any:
        try:
            return getattr(self, item)
        except AttributeError:
            raise KeyError(item)


class Doctor(BaseSchema):
    """Doctor details returned by /api/doctors/."""

    id: int
    name: str
    specialty: str
    slot_minutes: int = 15
    is_active: bool = True


class Patient(BaseSchema):
    """Patient details associated with appointments."""

    id: int
    name: str
    phone: str

    def __repr__(self) -> str:
        return f"Patient(id={self.id}, name='{self.name}', phone='{mask_phone(self.phone)}')"


class Appointment(BaseSchema):
    """Appointment object returned by /api/appointments/."""

    id: int
    doctor: Doctor
    patient: Patient
    start_time: str
    end_time: str
    status: str  # BOOKED | CANCELLED | COMPLETED | NO_SHOW
    call: int | None = None
    created_at: str = ""

    def __repr__(self) -> str:
        return (
            f"Appointment(id={self.id}, doctor_name='{self.doctor.name}', "
            f"patient_name='{self.patient.name}', patient_phone='{mask_phone(self.patient.phone)}', "
            f"start_time='{self.start_time}', status='{self.status}')"
        )


class SlotsResponse(BaseSchema):
    """Available slots response wrapper from /api/slots/."""

    doctor_id: int
    doctor_name: str
    date: str
    slots: list[str] = Field(default_factory=list)


class ClinicInfo(BaseSchema):
    """Clinic FAQ topic and answer from /api/clinic-info/."""

    id: int
    topic: str
    answer_text: str


class CallTurn(BaseSchema):
    """Single conversational turn metrics in a call."""

    id: int | None = None
    role: str  # user | agent
    text: str
    created_at: str | None = None
    stt_ms: int | None = None
    llm_ttft_ms: int | None = None
    tts_ttfb_ms: int | None = None
    total_latency_ms: int | None = None


class Call(BaseSchema):
    """Call transcript and summary record from /api/calls/."""

    id: int
    room_name: str
    caller_phone: str = ""
    started_at: str | None = None
    ended_at: str | None = None
    summary: str = ""
    outcome: str = "OTHER"
    sentiment: str = ""
    turns: list[CallTurn] = Field(default_factory=list)

    def __repr__(self) -> str:
        return (
            f"Call(id={self.id}, room_name='{self.room_name}', "
            f"caller_phone='{mask_phone(self.caller_phone)}', outcome='{self.outcome}', "
            f"turns={len(self.turns)})"
        )


class Ticket(BaseSchema):
    """Staff escalation ticket from /api/tickets/."""

    id: int
    call: int | None = None
    caller_name: str = ""
    caller_phone: str = ""
    reason: str
    category: str = "OTHER"
    priority: str = "NORMAL"
    status: str = "OPEN"
    assigned_to: int | None = None
    staff_notes: str = ""
    created_at: str = ""
    closed_at: str | None = None

    def __repr__(self) -> str:
        return (
            f"Ticket(id={self.id}, caller_name='{self.caller_name}', "
            f"caller_phone='{mask_phone(self.caller_phone)}', reason='{self.reason}', "
            f"category='{self.category}', priority='{self.priority}', status='{self.status}')"
        )


# ============================================================================
# Clinic Client
# ============================================================================


class ClinicClient:
    """Typed HTTP client for the Samvaad Django REST backend.

    Attributes:
        base_url: The root URL of the backend (e.g., 'http://127.0.0.1:8000').
        timeout: Configured httpx.Timeout instance (5s connect / 8s read default).
    """

    def __init__(
        self,
        base_url: str | None = None,
        agent_api_key: str | None = None,
        timeout: httpx.Timeout | None = None,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialize the client.

        If base_url or agent_api_key are omitted, they are loaded from agent/config.py.
        """
        if base_url is None or agent_api_key is None:
            from config import get_config

            cfg = get_config()
            if base_url is None:
                base_url = cfg.BACKEND_BASE_URL
            if agent_api_key is None:
                agent_api_key = cfg.AGENT_API_KEY

        self.base_url = base_url.rstrip("/")
        self._agent_api_key = agent_api_key
        self.timeout = timeout or DEFAULT_TIMEOUT

        if client is not None:
            self._client = client
            self._owns_client = False
        else:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
                transport=transport,
                headers={"X-Agent-Key": self._agent_api_key, "Accept": "application/json"},
            )
            self._owns_client = True

    def __repr__(self) -> str:
        return f"ClinicClient(base_url='{self.base_url}', agent_api_key='***')"

    async def aclose(self) -> None:
        """Close the underlying async HTTP client session."""
        if self._owns_client:
            await self._client.aclose()

    def close(self) -> None:
        """Close the underlying HTTP client session synchronously if outside an event loop."""
        import asyncio

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            loop.create_task(self.aclose())
        else:
            asyncio.run(self.aclose())

    async def __aenter__(self) -> ClinicClient:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.aclose()

    # ------------------------------------------------------------------------
    # Internal Request & Response Handling
    # ------------------------------------------------------------------------

    def _extract_error_detail(self, response: httpx.Response) -> tuple[str, str | None, Any]:
        """Extract (message, error_code, raw_data) from backend error response."""
        try:
            data = response.json()
            if isinstance(data, dict):
                error_code = data.get("error")
                detail = data.get("detail")
                if detail is not None:
                    return str(detail), str(error_code) if error_code else None, data
                # Check for DRF serializer field validation errors e.g. {"field": ["msg"]}
                field_errors: list[str] = []
                for field, err in data.items():
                    if isinstance(err, list):
                        field_errors.append(f"{field}: {', '.join(str(e) for e in err)}")
                    else:
                        field_errors.append(f"{field}: {err}")
                if field_errors:
                    return "; ".join(field_errors), str(error_code) if error_code else None, data
                return str(data), str(error_code) if error_code else None, data
            elif isinstance(data, list):
                return ", ".join(str(x) for x in data), None, data
            return str(data), None, data
        except Exception:
            text = response.text.strip()
            return text or f"HTTP {response.status_code}", None, None

    def _handle_response(self, response: httpx.Response) -> Any:
        """Process HTTP response and map non-2xx status codes to domain exceptions."""
        if response.status_code in (200, 201):
            if response.content:
                return response.json()
            return None

        message, error_code, data = self._extract_error_detail(response)

        if response.status_code == 409:
            raise SlotUnavailable(
                message=message,
                status_code=409,
                error_code=error_code,
                response_data=data,
            )
        elif response.status_code == 400:
            raise ValidationFailed(
                message=message,
                status_code=400,
                error_code=error_code,
                response_data=data,
            )
        elif response.status_code == 404:
            raise NotFound(
                message=message,
                status_code=404,
                error_code=error_code,
                response_data=data,
            )
        elif response.status_code in (401, 403):
            raise PermissionDenied(
                message=message,
                status_code=response.status_code,
                error_code=error_code,
                response_data=data,
            )
        elif 500 <= response.status_code < 600:
            raise BackendUnavailable(
                message=f"Backend error ({response.status_code}): {message}",
                status_code=response.status_code,
            )
        else:
            raise ClinicAPIError(
                message=f"Unexpected HTTP {response.status_code}: {message}",
                status_code=response.status_code,
                error_code=error_code,
                response_data=data,
            )

    async def _send_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        """Send HTTP request with short timeouts, idempotent GET retry, and strict no-retry on POST.

        Headers always include X-Agent-Key. All log records sanitize credentials and phone numbers.
        """
        clean_path = path.lstrip("/")
        url = f"{self.base_url}/{clean_path}"

        logger.debug(
            "Sending %s %s (params=%s, payload=%s)",
            method.upper(),
            f"/{clean_path}",
            _sanitize_for_logging(params),
            _sanitize_for_logging(json),
        )

        is_get = method.upper() == "GET"
        max_attempts = 2 if is_get else 1

        for attempt in range(1, max_attempts + 1):
            try:
                response = await self._client.request(
                    method=method,
                    url=url,
                    params=params,
                    json=json,
                    headers={"X-Agent-Key": self._agent_api_key},
                )
                return self._handle_response(response)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.NetworkError) as exc:
                if is_get and attempt < max_attempts:
                    logger.warning(
                        "Connection error on GET /%s (attempt %d/%d), retrying once: %s",
                        clean_path,
                        attempt,
                        max_attempts,
                        exc,
                    )
                    continue
                raise BackendUnavailable(
                    f"Failed to connect to backend at /{clean_path}: {exc}",
                    original_exc=exc,
                ) from exc
            except httpx.TimeoutException as exc:
                raise BackendUnavailable(
                    f"Backend request timed out ({method} /{clean_path}): {exc}",
                    original_exc=exc,
                ) from exc
            except httpx.RequestError as exc:
                raise BackendUnavailable(
                    f"HTTP request error ({method} /{clean_path}): {exc}",
                    original_exc=exc,
                ) from exc

    # ------------------------------------------------------------------------
    # 1. Doctor Directory
    # ------------------------------------------------------------------------

    async def get_doctors(self) -> list[Doctor]:
        """Fetch all active doctors from the clinic."""
        logger.info("Fetching active doctors")
        data = await self._send_request("GET", "/api/doctors/")
        return [Doctor.model_validate(item) for item in data]

    # ------------------------------------------------------------------------
    # 2. Check Available Slots
    # ------------------------------------------------------------------------

    async def get_available_slots(self, doctor_id: int | str, date: str) -> list[str]:
        """Fetch available ISO appointment slots for a doctor on a specific date (YYYY-MM-DD)."""
        logger.info("Fetching available slots for doctor=%s, date=%s", doctor_id, date)
        data = await self._send_request(
            "GET",
            "/api/slots/",
            params={"doctor": str(doctor_id), "date": str(date)},
        )
        if isinstance(data, dict):
            return [str(s) for s in data.get("slots", [])]
        elif isinstance(data, list):
            return [str(s) for s in data]
        return []

    async def get_slots_detail(self, doctor_id: int | str, date: str) -> SlotsResponse:
        """Fetch available slots along with doctor and date metadata."""
        logger.info("Fetching slot details for doctor=%s, date=%s", doctor_id, date)
        data = await self._send_request(
            "GET",
            "/api/slots/",
            params={"doctor": str(doctor_id), "date": str(date)},
        )
        return SlotsResponse.model_validate(data)

    # Alias matching conversational references
    get_slots = get_available_slots

    # ------------------------------------------------------------------------
    # 3. Book Appointment
    # ------------------------------------------------------------------------

    async def book_appointment(
        self,
        doctor_id: int,
        start_time: str,
        patient_name: str,
        patient_phone: str,
        room_name: str | None = None,
        call_id: int | None = None,
    ) -> Appointment:
        """Book an appointment for a patient.

        Raises:
            SlotUnavailable: If the slot is already booked (HTTP 409).
            ValidationFailed: If slot is invalid, inactive, or phone is malformed (HTTP 400).
            NotFound: If the doctor does not exist (HTTP 404).
            BackendUnavailable: If backend is unreachable or timed out.
        """
        logger.info(
            "Booking appointment for doctor_id=%s, patient_name='%s', patient_phone='%s', start_time='%s'",
            doctor_id,
            patient_name,
            mask_phone(patient_phone),
            start_time,
        )
        payload: dict[str, Any] = {
            "doctor_id": doctor_id,
            "start_time": start_time,
            "patient_name": patient_name,
            "patient_phone": patient_phone,
        }
        if room_name:
            payload["room_name"] = room_name
        if call_id is not None:
            payload["call_id"] = call_id

        data = await self._send_request("POST", "/api/appointments/", json=payload)
        return Appointment.model_validate(data)

    # Alias matching task instructions
    create_appointment = book_appointment

    # ------------------------------------------------------------------------
    # 4. Lookup Upcoming Appointments
    # ------------------------------------------------------------------------

    async def get_upcoming_appointments(self, phone: str) -> list[Appointment]:
        """Look up all upcoming BOOKED appointments for a given phone number."""
        logger.info("Looking up upcoming appointments for phone='%s'", mask_phone(phone))
        data = await self._send_request("GET", "/api/appointments/", params={"phone": phone})
        return [Appointment.model_validate(item) for item in data]

    # Alias
    list_appointments = get_upcoming_appointments

    # ------------------------------------------------------------------------
    # 5. Cancel Appointment
    # ------------------------------------------------------------------------

    async def cancel_appointment(self, appointment_id: int, caller_phone: str) -> Appointment:
        """Cancel an existing appointment after verifying the caller's phone.

        Raises:
            NotFound: If appointment_id does not exist (HTTP 404).
            PermissionDenied: If caller_phone does not match the patient's phone (HTTP 403).
            ValidationFailed: If appointment is not in BOOKED status (HTTP 400).
            BackendUnavailable: If backend is unreachable or timed out.
        """
        logger.info(
            "Cancelling appointment id=%s for caller_phone='%s'",
            appointment_id,
            mask_phone(caller_phone),
        )
        payload = {"caller_phone": caller_phone}
        data = await self._send_request(
            "POST",
            f"/api/appointments/{appointment_id}/cancel/",
            json=payload,
        )
        return Appointment.model_validate(data)

    # ------------------------------------------------------------------------
    # 6. Reschedule Appointment
    # ------------------------------------------------------------------------

    async def reschedule_appointment(
        self,
        appointment_id: int,
        new_start_time: str,
        caller_phone: str,
        doctor_id: int | None = None,
    ) -> Appointment:
        """Reschedule an existing appointment to a new slot.

        Raises:
            SlotUnavailable: If the target slot is unavailable (HTTP 409).
            NotFound: If the appointment or doctor is not found (HTTP 404).
            PermissionDenied: If caller_phone does not match the patient's phone (HTTP 403).
            ValidationFailed: If target slot or phone is invalid (HTTP 400).
            BackendUnavailable: If backend is unreachable or timed out.
        """
        logger.info(
            "Rescheduling appointment id=%s to '%s' for caller_phone='%s'",
            appointment_id,
            new_start_time,
            mask_phone(caller_phone),
        )
        payload: dict[str, Any] = {
            "new_start_time": new_start_time,
            "caller_phone": caller_phone,
        }
        if doctor_id is not None:
            payload["doctor_id"] = doctor_id

        data = await self._send_request(
            "POST",
            f"/api/appointments/{appointment_id}/reschedule/",
            json=payload,
        )
        return Appointment.model_validate(data)

    # ------------------------------------------------------------------------
    # 7. Clinic Knowledge / FAQ Lookup
    # ------------------------------------------------------------------------

    @overload
    async def get_clinic_info(self, topic: str) -> ClinicInfo: ...

    @overload
    async def get_clinic_info(self, topic: None = None) -> list[ClinicInfo]: ...

    async def get_clinic_info(self, topic: str | None = None) -> ClinicInfo | list[ClinicInfo]:
        """Fetch clinic information by topic slug or retrieve all knowledge topics.

        Raises:
            NotFound: If the requested topic is not found (HTTP 404).
        """
        logger.info("Fetching clinic info for topic=%s", topic or "ALL")
        params = {"topic": topic.strip()} if topic and topic.strip() else None
        data = await self._send_request("GET", "/api/clinic-info/", params=params)
        if isinstance(data, list):
            return [ClinicInfo.model_validate(item) for item in data]
        return ClinicInfo.model_validate(data)

    # ------------------------------------------------------------------------
    # 8. Create Escalation / Support Ticket
    # ------------------------------------------------------------------------

    async def create_ticket(
        self,
        reason: str,
        caller_name: str = "",
        caller_phone: str = "",
        category: str = "HUMAN_REQUESTED",
        priority: str = "NORMAL",
        room_name: str | None = None,
        call_id: int | None = None,
    ) -> Ticket:
        """Create a staff support or escalation ticket.

        Categories: HUMAN_REQUESTED | EMERGENCY | COMPLAINT | UNANSWERED | OTHER
        Priorities: LOW | NORMAL | URGENT
        """
        logger.info(
            "Creating ticket: reason='%s', category=%s, priority=%s, caller_phone='%s'",
            reason,
            category,
            priority,
            mask_phone(caller_phone),
        )
        payload: dict[str, Any] = {
            "reason": reason,
            "caller_name": caller_name,
            "caller_phone": caller_phone,
            "category": category,
            "priority": priority,
        }
        if room_name:
            payload["room_name"] = room_name
        if call_id is not None:
            payload["call_id"] = call_id

        data = await self._send_request("POST", "/api/tickets/", json=payload)
        return Ticket.model_validate(data)

    # ------------------------------------------------------------------------
    # 9. Sync Call Transcript & Summary
    # ------------------------------------------------------------------------

    async def sync_call(
        self,
        room_name: str,
        caller_phone: str = "",
        started_at: str | None = None,
        ended_at: str | None = None,
        summary: str = "",
        outcome: str = "OTHER",
        sentiment: str = "",
        turns: list[dict[str, Any] | CallTurn] | None = None,
    ) -> Call:
        """Upsert a call record and append conversation turns with latency telemetry."""
        logger.info(
            "Syncing call: room_name='%s', caller_phone='%s', outcome=%s, turns=%d",
            room_name,
            mask_phone(caller_phone),
            outcome,
            len(turns) if turns else 0,
        )
        turns_payload: list[dict[str, Any]] = []
        if turns:
            for turn in turns:
                if isinstance(turn, CallTurn):
                    turns_payload.append(turn.model_dump(exclude_none=True))
                elif isinstance(turn, dict):
                    turns_payload.append(turn)

        payload: dict[str, Any] = {
            "room_name": room_name,
            "caller_phone": caller_phone,
            "summary": summary,
            "outcome": outcome,
            "sentiment": sentiment,
            "turns": turns_payload,
        }
        if started_at is not None:
            payload["started_at"] = started_at
        if ended_at is not None:
            payload["ended_at"] = ended_at

        data = await self._send_request("POST", "/api/calls/", json=payload)
        return Call.model_validate(data)

