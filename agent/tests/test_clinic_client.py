"""Tests for agent/clinic_client.py using httpx.MockTransport and anyio."""

from __future__ import annotations

import logging
from typing import Any
import pytest
import httpx

from clinic_client import (
    Appointment,
    BackendUnavailable,
    Call,
    CallTurn,
    ClinicAPIError,
    ClinicClient,
    ClinicClientError,
    ClinicInfo,
    Doctor,
    NotFound,
    Patient,
    PermissionDenied,
    SlotUnavailable,
    SlotsResponse,
    Ticket,
    ValidationFailed,
    mask_phone,
)

pytestmark = pytest.mark.anyio

TEST_BASE_URL = "http://testserver"
TEST_API_KEY = "test-agent-api-key-98765"


@pytest.fixture
async def mock_router():
    """Stateful HTTP mock router using httpx.MockTransport with async client."""
    routes: dict[tuple[str, str], Any] = {}
    recorded_requests: list[httpx.Request] = []

    def set_route(method: str, path: str, response: httpx.Response | Exception | list[Any]):
        routes[(method.upper(), path)] = response

    def handler(request: httpx.Request) -> httpx.Response:
        recorded_requests.append(request)
        key = (request.method.upper(), request.url.path)

        if key not in routes:
            return httpx.Response(404, json={"error": "not_found", "detail": f"No mock for {key}"})

        resp_or_exc = routes[key]

        # Support sequence of responses / exceptions for testing retry behavior
        if isinstance(resp_or_exc, list):
            current = resp_or_exc.pop(0)
        else:
            current = resp_or_exc

        if isinstance(current, Exception):
            raise current
        return current

    transport = httpx.MockTransport(handler)
    async with ClinicClient(
        base_url=TEST_BASE_URL,
        agent_api_key=TEST_API_KEY,
        transport=transport,
    ) as client:
        yield client, set_route, recorded_requests


# ============================================================================
# Header Verification
# ============================================================================


async def test_agent_key_header_is_sent_on_all_requests(mock_router):
    client, set_route, recorded_requests = mock_router
    set_route("GET", "/api/doctors/", httpx.Response(200, json=[]))

    await client.get_doctors()

    assert len(recorded_requests) == 1
    req = recorded_requests[0]
    assert req.headers["x-agent-key"] == TEST_API_KEY


# ============================================================================
# Success Tests for All 9 Endpoints
# ============================================================================


async def test_get_doctors_success(mock_router):
    client, set_route, recorded_requests = mock_router
    payload = [
        {
            "id": 1,
            "name": "Dr. Sunita Kapoor",
            "specialty": "General Physician",
            "slot_minutes": 20,
            "is_active": True,
        },
        {
            "id": 2,
            "name": "Dr. Rajesh Sharma",
            "specialty": "Pediatrics",
            "slot_minutes": 15,
            "is_active": True,
        },
    ]
    set_route("GET", "/api/doctors/", httpx.Response(200, json=payload))

    doctors = await client.get_doctors()

    assert len(doctors) == 2
    assert isinstance(doctors[0], Doctor)
    assert doctors[0].id == 1
    assert doctors[0].name == "Dr. Sunita Kapoor"
    assert doctors[0].specialty == "General Physician"
    assert doctors[0]["slot_minutes"] == 20
    assert recorded_requests[0].url.path == "/api/doctors/"


async def test_get_available_slots_success(mock_router):
    client, set_route, recorded_requests = mock_router
    payload = {
        "doctor_id": 1,
        "doctor_name": "Dr. Sunita Kapoor",
        "date": "2027-01-04",
        "slots": [
            "2027-01-04T09:00:00+05:30",
            "2027-01-04T09:20:00+05:30",
            "2027-01-04T09:40:00+05:30",
        ],
    }
    set_route("GET", "/api/slots/", httpx.Response(200, json=payload))

    slots = await client.get_available_slots(doctor_id=1, date="2027-01-04")

    assert len(slots) == 3
    assert slots[0] == "2027-01-04T09:00:00+05:30"
    req = recorded_requests[0]
    assert req.url.params["doctor"] == "1"
    assert req.url.params["date"] == "2027-01-04"

    # Also test get_slots_detail
    detail = await client.get_slots_detail(doctor_id=1, date="2027-01-04")
    assert isinstance(detail, SlotsResponse)
    assert detail.doctor_name == "Dr. Sunita Kapoor"
    assert len(detail.slots) == 3


async def test_book_appointment_success(mock_router):
    client, set_route, recorded_requests = mock_router
    payload = {
        "id": 101,
        "doctor": {
            "id": 1,
            "name": "Dr. Sunita Kapoor",
            "specialty": "General Physician",
            "slot_minutes": 20,
            "is_active": True,
        },
        "patient": {"id": 5, "name": "Manish Kumar", "phone": "9876543210"},
        "start_time": "2027-01-04T09:20:00+05:30",
        "end_time": "2027-01-04T09:40:00+05:30",
        "status": "BOOKED",
        "call": None,
        "created_at": "2027-01-04T08:00:00+05:30",
    }
    set_route("POST", "/api/appointments/", httpx.Response(201, json=payload))

    appt = await client.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T09:20:00+05:30",
        patient_name="Manish Kumar",
        patient_phone="+91 98765 43210",
        room_name="call-room-123",
    )

    assert isinstance(appt, Appointment)
    assert appt.id == 101
    assert appt.status == "BOOKED"
    assert appt.doctor.name == "Dr. Sunita Kapoor"
    assert appt.patient.phone == "9876543210"

    req = recorded_requests[0]
    body = req.read().decode()
    assert '"doctor_id":1' in body or '"doctor_id": 1' in body
    assert "room-123" in body


async def test_get_upcoming_appointments_success(mock_router):
    client, set_route, recorded_requests = mock_router
    payload = [
        {
            "id": 101,
            "doctor": {
                "id": 1,
                "name": "Dr. Sunita Kapoor",
                "specialty": "General Physician",
                "slot_minutes": 20,
                "is_active": True,
            },
            "patient": {"id": 5, "name": "Neha Sharma", "phone": "9826123456"},
            "start_time": "2027-01-04T10:00:00+05:30",
            "end_time": "2027-01-04T10:20:00+05:30",
            "status": "BOOKED",
            "call": None,
            "created_at": "2027-01-01T12:00:00+05:30",
        }
    ]
    set_route("GET", "/api/appointments/", httpx.Response(200, json=payload))

    appts = await client.get_upcoming_appointments("9826123456")

    assert len(appts) == 1
    assert isinstance(appts[0], Appointment)
    assert appts[0].patient.name == "Neha Sharma"
    assert recorded_requests[0].url.params["phone"] == "9826123456"


async def test_cancel_appointment_success(mock_router):
    client, set_route, recorded_requests = mock_router
    payload = {
        "id": 101,
        "doctor": {
            "id": 1,
            "name": "Dr. Sunita Kapoor",
            "specialty": "General Physician",
            "slot_minutes": 20,
            "is_active": True,
        },
        "patient": {"id": 5, "name": "Alok", "phone": "9826123456"},
        "start_time": "2027-01-04T09:00:00+05:30",
        "end_time": "2027-01-04T09:20:00+05:30",
        "status": "CANCELLED",
        "call": None,
        "created_at": "2027-01-01T12:00:00+05:30",
    }
    set_route("POST", "/api/appointments/101/cancel/", httpx.Response(200, json=payload))

    appt = await client.cancel_appointment(appointment_id=101, caller_phone="9826123456")

    assert isinstance(appt, Appointment)
    assert appt.id == 101
    assert appt.status == "CANCELLED"
    assert recorded_requests[0].url.path == "/api/appointments/101/cancel/"


async def test_reschedule_appointment_success(mock_router):
    client, set_route, recorded_requests = mock_router
    payload = {
        "id": 102,
        "doctor": {
            "id": 1,
            "name": "Dr. Sunita Kapoor",
            "specialty": "General Physician",
            "slot_minutes": 20,
            "is_active": True,
        },
        "patient": {"id": 5, "name": "Alok", "phone": "9826123456"},
        "start_time": "2027-01-04T10:00:00+05:30",
        "end_time": "2027-01-04T10:20:00+05:30",
        "status": "BOOKED",
        "call": None,
        "created_at": "2027-01-01T12:00:00+05:30",
    }
    set_route("POST", "/api/appointments/101/reschedule/", httpx.Response(200, json=payload))

    new_appt = await client.reschedule_appointment(
        appointment_id=101,
        new_start_time="2027-01-04T10:00:00+05:30",
        caller_phone="9826123456",
        doctor_id=1,
    )

    assert isinstance(new_appt, Appointment)
    assert new_appt.status == "BOOKED"
    assert new_appt.start_time == "2027-01-04T10:00:00+05:30"
    assert recorded_requests[0].url.path == "/api/appointments/101/reschedule/"


async def test_get_clinic_info_single_topic_and_all(mock_router):
    client, set_route, recorded_requests = mock_router

    # 1. Single topic lookup
    single_payload = {
        "id": 1,
        "topic": "timings",
        "answer_text": "Clinic timings are Monday to Saturday 9:00 AM to 7:00 PM.",
    }
    set_route("GET", "/api/clinic-info/", httpx.Response(200, json=single_payload))

    info = await client.get_clinic_info(topic="timings")
    assert isinstance(info, ClinicInfo)
    assert info.topic == "timings"
    assert "9:00 AM" in info.answer_text
    assert recorded_requests[0].url.params["topic"] == "timings"

    # 2. All topics lookup
    all_payload = [
        {"id": 1, "topic": "timings", "answer_text": "Mon-Sat 9-7"},
        {"id": 2, "topic": "address", "answer_text": "123 Health Ave"},
    ]
    set_route("GET", "/api/clinic-info/", httpx.Response(200, json=all_payload))

    all_infos = await client.get_clinic_info()
    assert isinstance(all_infos, list)
    assert len(all_infos) == 2
    assert all_infos[1].topic == "address"


async def test_create_ticket_success(mock_router):
    client, set_route, recorded_requests = mock_router
    payload = {
        "id": 42,
        "call": None,
        "caller_name": "Ramesh Singh",
        "caller_phone": "9826123456",
        "reason": "Needs to speak with a human receptionist urgently.",
        "category": "HUMAN_REQUESTED",
        "priority": "URGENT",
        "status": "OPEN",
        "assigned_to": None,
        "staff_notes": "",
        "created_at": "2027-01-04T11:00:00+05:30",
        "closed_at": None,
    }
    set_route("POST", "/api/tickets/", httpx.Response(201, json=payload))

    ticket = await client.create_ticket(
        reason="Needs to speak with a human receptionist urgently.",
        caller_name="Ramesh Singh",
        caller_phone="9826123456",
        category="HUMAN_REQUESTED",
        priority="URGENT",
    )

    assert isinstance(ticket, Ticket)
    assert ticket.id == 42
    assert ticket.priority == "URGENT"
    assert ticket.status == "OPEN"
    assert recorded_requests[0].url.path == "/api/tickets/"


async def test_sync_call_with_turns_success(mock_router):
    client, set_route, recorded_requests = mock_router
    payload = {
        "id": 99,
        "room_name": "room-voice-001",
        "caller_phone": "9826123456",
        "started_at": "2027-01-04T12:00:00+05:30",
        "ended_at": "2027-01-04T12:03:00+05:30",
        "summary": "Patient booked an appointment with Dr. Sunita Kapoor.",
        "outcome": "BOOKED",
        "sentiment": "positive",
        "turns": [
            {
                "id": 1,
                "role": "user",
                "text": "Namaste doctor se milna hai",
                "created_at": "2027-01-04T12:00:05+05:30",
                "stt_ms": 150,
                "llm_ttft_ms": None,
                "tts_ttfb_ms": None,
                "total_latency_ms": 150,
            },
            {
                "id": 2,
                "role": "agent",
                "text": "Namaste! Main aapki sahayata kar sakti hoon.",
                "created_at": "2027-01-04T12:00:07+05:30",
                "stt_ms": None,
                "llm_ttft_ms": 220,
                "tts_ttfb_ms": 110,
                "total_latency_ms": 550,
            },
        ],
    }
    set_route("POST", "/api/calls/", httpx.Response(200, json=payload))

    call = await client.sync_call(
        room_name="room-voice-001",
        caller_phone="9826123456",
        started_at="2027-01-04T12:00:00+05:30",
        ended_at="2027-01-04T12:03:00+05:30",
        summary="Patient booked an appointment with Dr. Sunita Kapoor.",
        outcome="BOOKED",
        sentiment="positive",
        turns=[
            {"role": "user", "text": "Namaste doctor se milna hai", "total_latency_ms": 150},
            {"role": "agent", "text": "Namaste! Main aapki sahayata kar sakti hoon.", "total_latency_ms": 550},
        ],
    )

    assert isinstance(call, Call)
    assert call.id == 99
    assert call.outcome == "BOOKED"
    assert len(call.turns) == 2
    assert isinstance(call.turns[1], CallTurn)
    assert call.turns[1].total_latency_ms == 550


# ============================================================================
# Status Code Mapping to Exceptions
# ============================================================================


async def test_409_maps_to_slot_unavailable(mock_router):
    client, set_route, _ = mock_router
    set_route(
        "POST",
        "/api/appointments/",
        httpx.Response(
            409,
            json={"error": "slot_unavailable", "detail": "Slot 2027-01-04 09:20:00 is already booked."},
        ),
    )

    with pytest.raises(SlotUnavailable) as exc_info:
        await client.book_appointment(
            doctor_id=1,
            start_time="2027-01-04T09:20:00+05:30",
            patient_name="Second Patient",
            patient_phone="9826123456",
        )

    exc = exc_info.value
    assert exc.status_code == 409
    assert exc.error_code == "slot_unavailable"
    assert "already booked" in str(exc)
    assert isinstance(exc, ClinicAPIError)
    assert isinstance(exc, ClinicClientError)


async def test_400_maps_to_validation_failed_with_backend_message(mock_router):
    client, set_route, _ = mock_router
    backend_detail = "doctor_id, start_time, patient_name, and patient_phone are required."
    set_route(
        "POST",
        "/api/appointments/",
        httpx.Response(
            400,
            json={"error": "missing_fields", "detail": backend_detail},
        ),
    )

    with pytest.raises(ValidationFailed) as exc_info:
        await client.book_appointment(
            doctor_id=0,
            start_time="",
            patient_name="",
            patient_phone="",
        )

    exc = exc_info.value
    assert exc.status_code == 400
    assert exc.error_code == "missing_fields"
    assert str(exc) == backend_detail


async def test_404_maps_to_not_found(mock_router):
    client, set_route, _ = mock_router
    set_route(
        "GET",
        "/api/slots/",
        httpx.Response(
            404,
            json={"error": "doctor_not_found", "detail": "Doctor '9999' not found."},
        ),
    )

    with pytest.raises(NotFound) as exc_info:
        await client.get_available_slots(doctor_id=9999, date="2027-01-04")

    exc = exc_info.value
    assert exc.status_code == 404
    assert exc.error_code == "doctor_not_found"
    assert "Doctor '9999' not found" in str(exc)


async def test_403_phone_mismatch_maps_to_permission_denied(mock_router):
    client, set_route, _ = mock_router
    set_route(
        "POST",
        "/api/appointments/101/cancel/",
        httpx.Response(
            403,
            json={"error": "phone_mismatch", "detail": "Caller phone does not match appointment patient phone."},
        ),
    )

    with pytest.raises(PermissionDenied) as exc_info:
        await client.cancel_appointment(appointment_id=101, caller_phone="9999999999")

    exc = exc_info.value
    assert exc.status_code == 403
    assert exc.error_code == "phone_mismatch"
    assert "does not match" in str(exc)


async def test_403_invalid_agent_key_maps_to_permission_denied(mock_router):
    client, set_route, _ = mock_router
    set_route(
        "GET",
        "/api/doctors/",
        httpx.Response(
            403,
            json={"detail": "Invalid or missing X-Agent-Key header."},
        ),
    )

    with pytest.raises(PermissionDenied) as exc_info:
        await client.get_doctors()

    assert exc_info.value.status_code == 403
    assert "Invalid or missing X-Agent-Key header" in str(exc_info.value)


async def test_timeout_maps_to_backend_unavailable(mock_router):
    client, set_route, _ = mock_router
    req = httpx.Request("GET", f"{TEST_BASE_URL}/api/doctors/")
    set_route("GET", "/api/doctors/", httpx.ReadTimeout("Read timed out after 8.0s", request=req))

    with pytest.raises(BackendUnavailable) as exc_info:
        await client.get_doctors()

    assert "timed out" in str(exc_info.value)
    assert isinstance(exc_info.value.original_exc, httpx.ReadTimeout)


async def test_500_maps_to_backend_unavailable(mock_router):
    client, set_route, _ = mock_router
    set_route(
        "GET",
        "/api/doctors/",
        httpx.Response(500, json={"error": "server_error", "detail": "Internal database error"}),
    )

    with pytest.raises(BackendUnavailable) as exc_info:
        await client.get_doctors()

    assert exc_info.value.status_code == 500
    assert "Backend error (500)" in str(exc_info.value)


# ============================================================================
# Retry Behavior Tests (GET retried once, POST never retried)
# ============================================================================


async def test_post_is_never_retried_on_connection_error(mock_router):
    """Crucial for double-booking prevention: POSTs must never be retried automatically."""
    client, set_route, recorded_requests = mock_router
    req = httpx.Request("POST", f"{TEST_BASE_URL}/api/appointments/")
    conn_error = httpx.ConnectError("Connection refused by host", request=req)
    set_route("POST", "/api/appointments/", conn_error)

    with pytest.raises(BackendUnavailable) as exc_info:
        await client.book_appointment(
            doctor_id=1,
            start_time="2027-01-04T09:20:00+05:30",
            patient_name="Manish Kumar",
            patient_phone="9876543210",
        )

    # Exactly ONE request was made - NO retry
    assert len(recorded_requests) == 1
    assert "Failed to connect to backend" in str(exc_info.value)


async def test_post_is_never_retried_on_timeout(mock_router):
    client, set_route, recorded_requests = mock_router
    req = httpx.Request("POST", f"{TEST_BASE_URL}/api/tickets/")
    set_route("POST", "/api/tickets/", httpx.ReadTimeout("Read timed out", request=req))

    with pytest.raises(BackendUnavailable):
        await client.create_ticket(reason="Emergency help")

    # Exactly ONE attempt made
    assert len(recorded_requests) == 1


async def test_get_retries_once_on_connection_error_and_succeeds(mock_router):
    """GET requests are idempotent and should retry once on connection error."""
    client, set_route, recorded_requests = mock_router
    req = httpx.Request("GET", f"{TEST_BASE_URL}/api/doctors/")
    first_attempt_exc = httpx.ConnectError("Temporary connection drop", request=req)
    second_attempt_success = httpx.Response(200, json=[{"id": 1, "name": "Dr. Sunita", "specialty": "GP"}])

    set_route("GET", "/api/doctors/", [first_attempt_exc, second_attempt_success])

    doctors = await client.get_doctors()

    assert len(doctors) == 1
    assert doctors[0].name == "Dr. Sunita"
    # Succeeded on the second attempt
    assert len(recorded_requests) == 2


async def test_get_connection_error_fails_after_two_attempts(mock_router):
    client, set_route, recorded_requests = mock_router
    req = httpx.Request("GET", f"{TEST_BASE_URL}/api/doctors/")
    err1 = httpx.ConnectError("Connection dropped attempt 1", request=req)
    err2 = httpx.ConnectError("Connection dropped attempt 2", request=req)

    set_route("GET", "/api/doctors/", [err1, err2])

    with pytest.raises(BackendUnavailable) as exc_info:
        await client.get_doctors()

    assert len(recorded_requests) == 2
    assert "Failed to connect to backend" in str(exc_info.value)


# ============================================================================
# Privacy and Logging Verification
# ============================================================================


async def test_api_key_never_appears_in_logs(mock_router, caplog):
    """Ensure the secret API key is never leaked in log records, repr, or error messages."""
    caplog.set_level(logging.DEBUG)
    client, set_route, _ = mock_router

    # Client repr masks key
    assert TEST_API_KEY not in repr(client)
    assert "***" in repr(client)

    # 1. Success request
    set_route("GET", "/api/doctors/", httpx.Response(200, json=[]))
    await client.get_doctors()

    # 2. 400 validation error
    set_route(
        "POST",
        "/api/appointments/",
        httpx.Response(400, json={"error": "missing_fields", "detail": "Missing fields"}),
    )
    with pytest.raises(ValidationFailed):
        await client.book_appointment(1, "2027-01-04T09:00:00+05:30", "Test", "9876543210")

    # 3. 409 slot unavailable
    set_route(
        "POST",
        "/api/appointments/",
        httpx.Response(409, json={"error": "slot_unavailable", "detail": "Conflict"}),
    )
    with pytest.raises(SlotUnavailable):
        await client.book_appointment(1, "2027-01-04T09:00:00+05:30", "Test", "9876543210")

    # 4. Connection error
    req = httpx.Request("GET", f"{TEST_BASE_URL}/api/slots/")
    set_route("GET", "/api/slots/", httpx.ConnectError("Conn failed", request=req))
    with pytest.raises(BackendUnavailable):
        await client.get_available_slots(1, "2027-01-04")

    # Assert the secret key never appeared in any log output
    assert TEST_API_KEY not in caplog.text


async def test_full_phone_numbers_never_appear_in_logs(mock_router, caplog):
    """Ensure full 10-digit caller and patient phone numbers are always masked in logs."""
    caplog.set_level(logging.DEBUG)
    client, set_route, _ = mock_router

    raw_phone_1 = "9826123456"
    raw_phone_2 = "+91 98765 43210"

    set_route("GET", "/api/appointments/", httpx.Response(200, json=[]))
    await client.get_upcoming_appointments(raw_phone_1)

    set_route(
        "POST",
        "/api/appointments/",
        httpx.Response(
            201,
            json={
                "id": 1,
                "doctor": {"id": 1, "name": "Dr. Sunita", "specialty": "GP"},
                "patient": {"id": 1, "name": "Alok", "phone": "9876543210"},
                "start_time": "2027-01-04T09:00:00+05:30",
                "end_time": "2027-01-04T09:20:00+05:30",
                "status": "BOOKED",
            },
        ),
    )
    await client.book_appointment(1, "2027-01-04T09:00:00+05:30", "Alok", raw_phone_2)

    # Assert that neither full phone string appeared unmasked anywhere in the logs
    assert raw_phone_1 not in caplog.text
    assert "98765 43210" not in caplog.text
    assert "9876543210" not in caplog.text

    # Assert masked phone representation is logged
    assert "3456" in caplog.text
    assert "3210" in caplog.text


def test_mask_phone_utility():
    """Verify phone masking behavior across various input formats."""
    assert mask_phone("9826123456") == "******3456"
    assert mask_phone("+91 98261 23456") == "+91 ******3456"
    assert mask_phone("+919826123456") == "+91 ******3456"
    assert mask_phone("098261-23456") == "******3456"
    assert mask_phone("1234") == "****"
    assert mask_phone("12") == "****"
    assert mask_phone("") == ""
    assert mask_phone(None) == ""


# ============================================================================
# Client Configuration & Lifecycle Tests
# ============================================================================


async def test_client_init_from_config(monkeypatch):
    """Verify that ClinicClient loads BACKEND_BASE_URL and AGENT_API_KEY from config if not provided."""
    monkeypatch.setenv("LIVEKIT_URL", "wss://test.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "lk_key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "lk_secret")
    monkeypatch.setenv("BACKEND_BASE_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv("AGENT_API_KEY", "agent_key_from_env")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam_key")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini_key")

    import config

    config.load_config(reload=True, load_env=False)

    client = ClinicClient()
    assert client.base_url == "http://127.0.0.1:8000"
    assert client._agent_api_key == "agent_key_from_env"
    await client.aclose()


async def test_client_context_manager():
    """Verify async context manager protocol closes client."""
    async with ClinicClient(base_url="http://testserver", agent_api_key="test-key") as client:
        assert client.base_url == "http://testserver"
    assert client._client.is_closed


async def test_client_explicit_aclose():
    """Verify explicit await client.aclose() closes client."""
    client = ClinicClient(base_url="http://testserver", agent_api_key="test-key")
    assert not client._client.is_closed
    await client.aclose()
    assert client._client.is_closed


async def test_client_method_aliases(mock_router):
    """Verify that method aliases (create_appointment, list_appointments, get_slots) work identically."""
    client, set_route, _ = mock_router

    set_route("GET", "/api/slots/", httpx.Response(200, json={"slots": ["2027-01-04T09:00:00+05:30"]}))
    assert await client.get_slots(1, "2027-01-04") == ["2027-01-04T09:00:00+05:30"]

    set_route("GET", "/api/appointments/", httpx.Response(200, json=[]))
    assert await client.list_appointments("9826123456") == []

    set_route(
        "POST",
        "/api/appointments/",
        httpx.Response(
            201,
            json={
                "id": 1,
                "doctor": {"id": 1, "name": "Dr. Sunita", "specialty": "GP"},
                "patient": {"id": 1, "name": "Alok", "phone": "9826123456"},
                "start_time": "2027-01-04T09:00:00+05:30",
                "end_time": "2027-01-04T09:20:00+05:30",
                "status": "BOOKED",
            },
        ),
    )
    appt = await client.create_appointment(1, "2027-01-04T09:00:00+05:30", "Alok", "9826123456")
    assert appt.id == 1
