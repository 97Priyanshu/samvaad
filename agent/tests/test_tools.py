"""Tests for agent/tools.py receptionist function tools."""

from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from clinic_client import (
    Appointment,
    BackendUnavailable,
    ClinicClient,
    ClinicInfo,
    Doctor,
    NotFound,
    Patient,
    PermissionDenied,
    SlotUnavailable,
    Ticket,
    ValidationFailed,
)
from livekit.agents import JobContext, RunContext
from main import SamvaadReceptionist
from tools import ClinicTools, format_appointment_datetime, format_slot_time

pytestmark = pytest.mark.anyio


@pytest.fixture
def mock_client() -> AsyncMock:
    """Fixture providing a mock ClinicClient with async methods."""
    client = MagicMock(spec=ClinicClient)
    client.get_doctors = AsyncMock()
    client.get_available_slots = AsyncMock()
    client.book_appointment = AsyncMock()
    client.get_upcoming_appointments = AsyncMock()
    client.cancel_appointment = AsyncMock()
    client.reschedule_appointment = AsyncMock()
    client.get_clinic_info = AsyncMock()
    client.create_ticket = AsyncMock()
    return client


@pytest.fixture
def tools(mock_client: AsyncMock) -> ClinicTools:
    """Fixture providing a ClinicTools instance wired to the mock client."""
    return ClinicTools(client=mock_client)


@pytest.fixture
def receptionist(mock_client: AsyncMock) -> SamvaadReceptionist:
    """Fixture providing a SamvaadReceptionist agent wired to the mock client."""
    return SamvaadReceptionist(client=mock_client)


@pytest.fixture
def mock_run_context() -> MagicMock:
    """Fixture providing a mock RunContext with a room name."""
    ctx = MagicMock(spec=RunContext)
    ctx.session = MagicMock()
    ctx.session.room_io = MagicMock()
    ctx.session.room_io.room = MagicMock()
    ctx.session.room_io.room.name = "call-room-xyz123"
    return ctx


# ============================================================================
# 1. get_doctors Tests
# ============================================================================


async def test_get_doctors_success(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_doctors.return_value = [
        Doctor(id=1, name="Sharma", specialty="Cardiology"),
        Doctor(id=2, name="Verma", specialty="General Medicine"),
    ]

    result = await tools.get_doctors()

    assert "Dr. Sharma" in result
    assert "Cardiology" in result
    assert "Doctor ID: 1" in result
    assert "Dr. Verma" in result
    assert "Doctor ID: 2" in result
    mock_client.get_doctors.assert_awaited_once()


async def test_get_doctors_empty(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_doctors.return_value = []

    result = await tools.get_doctors()

    assert "No active doctors are currently registered" in result


async def test_get_doctors_backend_unavailable(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_doctors.side_effect = BackendUnavailable("Service Down")

    result = await tools.get_doctors()

    assert "temporarily unavailable" in result
    assert "callback ticket" in result


async def test_get_doctors_unexpected_error(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_doctors.side_effect = RuntimeError("Crash")

    result = await tools.get_doctors()

    assert "unexpected error" in result
    assert "callback ticket" in result


# ============================================================================
# 2. get_available_slots Tests
# ============================================================================


async def test_get_available_slots_success(tools: ClinicTools, mock_client: AsyncMock) -> None:
    raw_slots = [
        "2027-01-04T09:00:00+05:30",
        "2027-01-04T09:15:00+05:30",
        "2027-01-04T09:30:00+05:30",
        "2027-01-04T09:45:00+05:30",
        "2027-01-04T10:00:00+05:30",
        "2027-01-04T10:15:00+05:30",  # 6th slot, should be capped to 5
    ]
    mock_client.get_available_slots.return_value = raw_slots

    result = await tools.get_available_slots(doctor_id=1, date="2027-01-04")

    mock_client.get_available_slots.assert_awaited_once_with(doctor_id=1, date="2027-01-04")
    # Returns at most 5 slots
    assert "showing 5 of 6" in result
    # Includes plain string time
    assert "9:00 AM" in result
    assert "10:00 AM" in result
    # Includes exact ISO string for booking
    assert "ISO: 2027-01-04T09:00:00+05:30" in result
    assert "ISO: 2027-01-04T10:00:00+05:30" in result
    # 6th slot omitted
    assert "10:15 AM" not in result


async def test_get_available_slots_empty(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_available_slots.return_value = []

    result = await tools.get_available_slots(doctor_id=1, date="2027-01-04")

    assert "No available slots for Doctor ID 1 on 2027-01-04" in result


async def test_get_available_slots_not_found(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_available_slots.side_effect = NotFound("Doctor not found", status_code=404)

    result = await tools.get_available_slots(doctor_id=999, date="2027-01-04")

    assert "Doctor with ID 999 was not found" in result


async def test_get_available_slots_validation_failed(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_available_slots.side_effect = ValidationFailed("Past date not allowed", status_code=400)

    result = await tools.get_available_slots(doctor_id=1, date="2020-01-01")

    assert "Invalid request: Past date not allowed" in result


async def test_get_available_slots_backend_unavailable(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_available_slots.side_effect = BackendUnavailable("Timeout")

    result = await tools.get_available_slots(doctor_id=1, date="2027-01-04")

    assert "temporarily unavailable" in result
    assert "callback ticket" in result


# ============================================================================
# 3. book_appointment Tests
# ============================================================================


async def test_book_appointment_confirmed_false_never_calls_backend(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    result = await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Amit Kumar",
        patient_phone="9876543210",
        confirmed=False,
    )

    # Client must NOT be called
    mock_client.book_appointment.assert_not_called()
    assert "Appointment not booked" in result
    assert "read back the details" in result
    assert "confirmed=True" in result


async def test_book_appointment_success(
    tools: ClinicTools, mock_client: AsyncMock, mock_run_context: MagicMock
) -> None:
    mock_client.book_appointment.return_value = Appointment(
        id=101,
        doctor=Doctor(id=1, name="Sharma", specialty="Cardiology"),
        patient=Patient(id=1, name="Amit Kumar", phone="9876543210"),
        start_time="2027-01-04T10:00:00+05:30",
        end_time="2027-01-04T10:15:00+05:30",
        status="BOOKED",
    )

    result = await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Amit Kumar",
        patient_phone="9876543210",
        confirmed=True,
        context=mock_run_context,
    )

    # Client called with exact start_time string and injected room name
    mock_client.book_appointment.assert_awaited_once_with(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Amit Kumar",
        patient_phone="9876543210",
        room_name="call-room-xyz123",
    )
    assert "Appointment successfully booked" in result
    assert "Appointment ID: 101" in result
    assert "Patient: Amit Kumar" in result
    assert "Doctor: Dr. Sharma" in result
    assert "10:00 AM" in result


async def test_book_appointment_slot_unavailable(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.book_appointment.side_effect = SlotUnavailable("Slot taken", status_code=409)

    result = await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Amit Kumar",
        patient_phone="9876543210",
        confirmed=True,
    )

    assert "That slot is no longer available" in result
    assert "offer the caller other available slots" in result


async def test_book_appointment_not_found(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.book_appointment.side_effect = NotFound("Doctor 99 not found", status_code=404)

    result = await tools.book_appointment(
        doctor_id=99,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Amit Kumar",
        patient_phone="9876543210",
        confirmed=True,
    )

    assert "Doctor with ID 99 was not found" in result


async def test_book_appointment_validation_failed(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.book_appointment.side_effect = ValidationFailed(
        "Phone number must have at least 10 digits", status_code=400
    )

    result = await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Amit",
        patient_phone="123",
        confirmed=True,
    )

    assert "Booking failed due to validation error: Phone number must have at least 10 digits" in result


async def test_book_appointment_permission_denied(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.book_appointment.side_effect = PermissionDenied("Forbidden", status_code=403)

    result = await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Amit",
        patient_phone="9876543210",
        confirmed=True,
    )

    assert "Permission denied while booking appointment" in result


async def test_book_appointment_backend_unavailable(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.book_appointment.side_effect = BackendUnavailable("Backend 500")

    result = await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Amit Kumar",
        patient_phone="9876543210",
        confirmed=True,
    )

    assert "temporarily unavailable" in result
    assert "callback ticket" in result


# ============================================================================
# 4. get_upcoming_appointments Tests
# ============================================================================


async def test_get_upcoming_appointments_success(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_upcoming_appointments.return_value = [
        Appointment(
            id=201,
            doctor=Doctor(id=1, name="Sharma", specialty="Cardiology"),
            patient=Patient(id=1, name="Priya Singh", phone="9876543210"),
            start_time="2027-01-05T11:00:00+05:30",
            end_time="2027-01-05T11:15:00+05:30",
            status="BOOKED",
        )
    ]

    result = await tools.get_upcoming_appointments(phone="+91 98765 43210")

    mock_client.get_upcoming_appointments.assert_awaited_once_with(phone="+91 98765 43210")
    assert "Upcoming appointments (1 found)" in result
    assert "Appointment ID 201" in result
    assert "Dr. Sharma" in result
    assert "Priya Singh" in result


async def test_get_upcoming_appointments_empty(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_upcoming_appointments.return_value = []

    result = await tools.get_upcoming_appointments(phone="9876543210")

    assert "No upcoming appointments found" in result


async def test_get_upcoming_appointments_validation_failed(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_upcoming_appointments.side_effect = ValidationFailed(
        "Phone number invalid", status_code=400
    )

    result = await tools.get_upcoming_appointments(phone="invalid")

    assert "Invalid phone number: Phone number invalid" in result


async def test_get_upcoming_appointments_backend_unavailable(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    mock_client.get_upcoming_appointments.side_effect = BackendUnavailable("Service unreachable")

    result = await tools.get_upcoming_appointments(phone="9876543210")

    assert "temporarily unavailable" in result
    assert "callback ticket" in result


# ============================================================================
# 5. cancel_appointment Tests
# ============================================================================


async def test_cancel_appointment_confirmed_false_never_calls_backend(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    result = await tools.cancel_appointment(
        appointment_id=201,
        caller_phone="9876543210",
        confirmed=False,
    )

    mock_client.cancel_appointment.assert_not_called()
    assert "Appointment 201 not cancelled" in result
    assert "read back the details" in result
    assert "confirmed=True" in result


async def test_cancel_appointment_success(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.cancel_appointment.return_value = Appointment(
        id=201,
        doctor=Doctor(id=1, name="Sharma", specialty="Cardiology"),
        patient=Patient(id=1, name="Priya Singh", phone="9876543210"),
        start_time="2027-01-05T11:00:00+05:30",
        end_time="2027-01-05T11:15:00+05:30",
        status="CANCELLED",
    )

    result = await tools.cancel_appointment(
        appointment_id=201,
        caller_phone="9876543210",
        confirmed=True,
    )

    mock_client.cancel_appointment.assert_awaited_once_with(
        appointment_id=201,
        caller_phone="9876543210",
    )
    assert "Appointment 201 has been successfully cancelled" in result


async def test_cancel_appointment_permission_denied(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.cancel_appointment.side_effect = PermissionDenied(
        "Caller phone does not match", status_code=403
    )

    result = await tools.cancel_appointment(
        appointment_id=201,
        caller_phone="9999999999",
        confirmed=True,
    )

    assert "phone number did not match" in result


async def test_cancel_appointment_not_found(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.cancel_appointment.side_effect = NotFound("Appointment not found", status_code=404)

    result = await tools.cancel_appointment(
        appointment_id=999,
        caller_phone="9876543210",
        confirmed=True,
    )

    assert "Appointment with ID 999 was not found" in result


async def test_cancel_appointment_validation_failed(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.cancel_appointment.side_effect = ValidationFailed(
        "Appointment is already completed", status_code=400
    )

    result = await tools.cancel_appointment(
        appointment_id=201,
        caller_phone="9876543210",
        confirmed=True,
    )

    assert "Cancellation failed: Appointment is already completed" in result


async def test_cancel_appointment_backend_unavailable(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.cancel_appointment.side_effect = BackendUnavailable("Backend 503")

    result = await tools.cancel_appointment(
        appointment_id=201,
        caller_phone="9876543210",
        confirmed=True,
    )

    assert "temporarily unavailable" in result
    assert "callback ticket" in result


# ============================================================================
# 6. reschedule_appointment Tests
# ============================================================================


async def test_reschedule_appointment_confirmed_false_never_calls_backend(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    result = await tools.reschedule_appointment(
        appointment_id=201,
        new_start_time="2027-01-06T14:00:00+05:30",
        caller_phone="9876543210",
        confirmed=False,
    )

    mock_client.reschedule_appointment.assert_not_called()
    assert "Appointment 201 not rescheduled" in result
    assert "read back the new details" in result
    assert "confirmed=True" in result


async def test_reschedule_appointment_success(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.reschedule_appointment.return_value = Appointment(
        id=201,
        doctor=Doctor(id=1, name="Sharma", specialty="Cardiology"),
        patient=Patient(id=1, name="Priya Singh", phone="9876543210"),
        start_time="2027-01-06T14:00:00+05:30",
        end_time="2027-01-06T14:15:00+05:30",
        status="BOOKED",
    )

    result = await tools.reschedule_appointment(
        appointment_id=201,
        new_start_time="2027-01-06T14:00:00+05:30",
        caller_phone="9876543210",
        confirmed=True,
        doctor_id=1,
    )

    mock_client.reschedule_appointment.assert_awaited_once_with(
        appointment_id=201,
        new_start_time="2027-01-06T14:00:00+05:30",
        caller_phone="9876543210",
        doctor_id=1,
    )
    assert "Appointment 201 has been successfully rescheduled" in result
    assert "Dr. Sharma" in result
    assert "02:00 PM" in result or "2:00 PM" in result


async def test_reschedule_appointment_slot_unavailable(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.reschedule_appointment.side_effect = SlotUnavailable("Slot full", status_code=409)

    result = await tools.reschedule_appointment(
        appointment_id=201,
        new_start_time="2027-01-06T14:00:00+05:30",
        caller_phone="9876543210",
        confirmed=True,
    )

    assert "requested new slot is already booked" in result
    assert "offer the caller other available slots" in result


async def test_reschedule_appointment_permission_denied(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.reschedule_appointment.side_effect = PermissionDenied("Phone mismatch", status_code=403)

    result = await tools.reschedule_appointment(
        appointment_id=201,
        new_start_time="2027-01-06T14:00:00+05:30",
        caller_phone="9999999999",
        confirmed=True,
    )

    assert "phone number did not match" in result


async def test_reschedule_appointment_not_found(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.reschedule_appointment.side_effect = NotFound("Appointment not found", status_code=404)

    result = await tools.reschedule_appointment(
        appointment_id=999,
        new_start_time="2027-01-06T14:00:00+05:30",
        caller_phone="9876543210",
        confirmed=True,
    )

    assert "Appointment with ID 999 was not found" in result


async def test_reschedule_appointment_validation_failed(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.reschedule_appointment.side_effect = ValidationFailed(
        "Invalid new slot time", status_code=400
    )

    result = await tools.reschedule_appointment(
        appointment_id=201,
        new_start_time="invalid",
        caller_phone="9876543210",
        confirmed=True,
    )

    assert "Rescheduling failed: Invalid new slot time" in result


async def test_reschedule_appointment_backend_unavailable(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    mock_client.reschedule_appointment.side_effect = BackendUnavailable("Backend Down")

    result = await tools.reschedule_appointment(
        appointment_id=201,
        new_start_time="2027-01-06T14:00:00+05:30",
        caller_phone="9876543210",
        confirmed=True,
    )

    assert "temporarily unavailable" in result
    assert "callback ticket" in result


# ============================================================================
# 7. get_clinic_info Tests
# ============================================================================


async def test_get_clinic_info_topic_success(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_clinic_info.return_value = ClinicInfo(
        id=1, topic="address", answer_text="123 MG Road, Bengaluru"
    )

    result = await tools.get_clinic_info(topic="address")

    mock_client.get_clinic_info.assert_awaited_once_with(topic="address")
    assert "Address: 123 MG Road, Bengaluru" in result


async def test_get_clinic_info_list_success(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_clinic_info.return_value = [
        ClinicInfo(id=1, topic="address", answer_text="123 MG Road, Bengaluru"),
        ClinicInfo(id=2, topic="timings", answer_text="Mon-Sat 9am-8pm"),
    ]

    result = await tools.get_clinic_info(topic="")

    mock_client.get_clinic_info.assert_awaited_once_with(topic=None)
    assert "Clinic information:" in result
    assert "address: 123 MG Road, Bengaluru" in result
    assert "timings: Mon-Sat 9am-8pm" in result


async def test_get_clinic_info_not_found(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_clinic_info.side_effect = NotFound("Topic unknown not found", status_code=404)

    result = await tools.get_clinic_info(topic="unknown")

    assert "Information on 'unknown' was not found" in result
    assert "timings" in result


async def test_get_clinic_info_backend_unavailable(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.get_clinic_info.side_effect = BackendUnavailable("Timeout")

    result = await tools.get_clinic_info(topic="address")

    assert "temporarily unavailable" in result
    assert "callback ticket" in result


# ============================================================================
# 8. create_ticket Tests
# ============================================================================


async def test_create_ticket_success(
    tools: ClinicTools, mock_client: AsyncMock, mock_run_context: MagicMock
) -> None:
    mock_client.create_ticket.return_value = Ticket(
        id=55,
        reason="Caller requested human receptionist",
        caller_name="Rahul",
        caller_phone="9876543210",
        category="HUMAN_REQUESTED",
        priority="NORMAL",
    )

    result = await tools.create_ticket(
        reason="Caller requested human receptionist",
        caller_name="Rahul",
        caller_phone="9876543210",
        category="HUMAN_REQUESTED",
        priority="NORMAL",
        context=mock_run_context,
    )

    mock_client.create_ticket.assert_awaited_once_with(
        reason="Caller requested human receptionist",
        caller_name="Rahul",
        caller_phone="9876543210",
        category="HUMAN_REQUESTED",
        priority="NORMAL",
        room_name="call-room-xyz123",
    )
    assert "Support ticket #55 created successfully" in result


async def test_create_ticket_validation_failed(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.create_ticket.side_effect = ValidationFailed("Reason cannot be blank", status_code=400)

    result = await tools.create_ticket(reason="")

    assert "Failed to create ticket: Reason cannot be blank" in result


async def test_create_ticket_backend_unavailable(tools: ClinicTools, mock_client: AsyncMock) -> None:
    mock_client.create_ticket.side_effect = BackendUnavailable("Service unavailable")

    result = await tools.create_ticket(reason="Emergency chest pain", category="EMERGENCY", priority="URGENT")

    assert "temporarily unavailable" in result


# ============================================================================
# Specific Contract & Injection Tests
# ============================================================================


async def test_room_name_injected_from_run_context_and_job_context(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    """Verify room_name is extracted from RunContext and JobContext automatically."""
    # Test 1: From RunContext
    mock_ctx = MagicMock(spec=RunContext)
    mock_ctx.session = MagicMock()
    mock_ctx.session.room_io = MagicMock()
    mock_ctx.session.room_io.room = MagicMock()
    mock_ctx.session.room_io.room.name = "room-run-ctx"

    mock_client.book_appointment.return_value = Appointment(
        id=1,
        doctor=Doctor(id=1, name="Doc", specialty="Gen"),
        patient=Patient(id=1, name="Pat", phone="1234567890"),
        start_time="2027-01-04T10:00:00+05:30",
        end_time="2027-01-04T10:15:00+05:30",
        status="BOOKED",
    )
    mock_client.create_ticket.return_value = Ticket(id=1, reason="Test")

    await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Pat",
        patient_phone="1234567890",
        confirmed=True,
        context=mock_ctx,
    )
    assert mock_client.book_appointment.call_args.kwargs["room_name"] == "room-run-ctx"

    await tools.create_ticket(reason="Test", context=mock_ctx)
    assert mock_client.create_ticket.call_args.kwargs["room_name"] == "room-run-ctx"

    # Test 2: Fallback to JobContext when context has no room_io
    mock_job_ctx = MagicMock(spec=JobContext)
    mock_job_ctx.room = MagicMock()
    mock_job_ctx.room.name = "room-job-ctx"

    with patch("livekit.agents.get_job_context", return_value=mock_job_ctx):
        await tools.book_appointment(
            doctor_id=1,
            start_time="2027-01-04T10:00:00+05:30",
            patient_name="Pat",
            patient_phone="1234567890",
            confirmed=True,
            context=None,
        )
        assert mock_client.book_appointment.call_args.kwargs["room_name"] == "room-job-ctx"

        await tools.create_ticket(reason="Test", context=None)
        assert mock_client.create_ticket.call_args.kwargs["room_name"] == "room-job-ctx"


async def test_book_appointment_passes_exact_start_time_string(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    """Verify book_appointment passes the exact start_time string from the model."""
    exact_time_str = "2027-01-04T10:15:00+05:30"
    mock_client.book_appointment.return_value = Appointment(
        id=2,
        doctor=Doctor(id=1, name="Doc", specialty="Gen"),
        patient=Patient(id=1, name="Pat", phone="1234567890"),
        start_time=exact_time_str,
        end_time="2027-01-04T10:30:00+05:30",
        status="BOOKED",
    )

    await tools.book_appointment(
        doctor_id=1,
        start_time=exact_time_str,
        patient_name="Pat",
        patient_phone="1234567890",
        confirmed=True,
    )

    assert mock_client.book_appointment.call_args.kwargs["start_time"] == exact_time_str


async def test_confirmed_false_never_calls_client_on_any_tool(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    """Verify confirmed=False never triggers a backend HTTP call for book, cancel, or reschedule."""
    await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="A",
        patient_phone="1",
        confirmed=False,
    )
    mock_client.book_appointment.assert_not_called()

    await tools.cancel_appointment(
        appointment_id=1,
        caller_phone="1",
        confirmed=False,
    )
    mock_client.cancel_appointment.assert_not_called()

    await tools.reschedule_appointment(
        appointment_id=1,
        new_start_time="2027-01-04T11:00:00+05:30",
        caller_phone="1",
        confirmed=False,
    )
    mock_client.reschedule_appointment.assert_not_called()


async def test_backend_unavailable_returns_message_instead_of_raising_across_all_tools(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    """Verify that every tool intercepts BackendUnavailable and returns a message without raising."""
    mock_client.get_doctors.side_effect = BackendUnavailable("down")
    mock_client.get_available_slots.side_effect = BackendUnavailable("down")
    mock_client.book_appointment.side_effect = BackendUnavailable("down")
    mock_client.get_upcoming_appointments.side_effect = BackendUnavailable("down")
    mock_client.cancel_appointment.side_effect = BackendUnavailable("down")
    mock_client.reschedule_appointment.side_effect = BackendUnavailable("down")
    mock_client.get_clinic_info.side_effect = BackendUnavailable("down")
    mock_client.create_ticket.side_effect = BackendUnavailable("down")

    r1 = await tools.get_doctors()
    r2 = await tools.get_available_slots(doctor_id=1, date="2027-01-01")
    r3 = await tools.book_appointment(1, "2027-01-01T10:00:00Z", "Name", "123", confirmed=True)
    r4 = await tools.get_upcoming_appointments("123")
    r5 = await tools.cancel_appointment(1, "123", confirmed=True)
    r6 = await tools.reschedule_appointment(1, "2027-01-01T10:00:00Z", "123", confirmed=True)
    r7 = await tools.get_clinic_info("address")
    r8 = await tools.create_ticket("reason")

    for res in [r1, r2, r3, r4, r5, r6, r7, r8]:
        assert isinstance(res, str)
        assert "unavailable" in res.lower()


async def test_receptionist_agent_tools_wired_and_registered(receptionist: SamvaadReceptionist) -> None:
    """Verify that SamvaadReceptionist registers all 8 tools on its tools list."""
    registered_names = {t.info.name for t in receptionist.tools}
    expected_tools = {
        "get_doctors",
        "get_available_slots",
        "book_appointment",
        "get_upcoming_appointments",
        "cancel_appointment",
        "reschedule_appointment",
        "get_clinic_info",
        "create_ticket",
    }
    assert expected_tools.issubset(registered_names)
    assert len(receptionist.tools) == 8


async def test_single_client_reused_across_tool_calls(
    receptionist: SamvaadReceptionist, mock_client: AsyncMock
) -> None:
    """Verify that a single ClinicClient instance is used across multiple tool invocations."""
    mock_client.get_doctors.return_value = []
    mock_client.get_clinic_info.return_value = []

    await receptionist.get_doctors()
    await receptionist.get_clinic_info()

    assert receptionist.client is mock_client
    mock_client.get_doctors.assert_awaited_once()
    mock_client.get_clinic_info.assert_awaited_once()


async def test_tool_logging_does_not_leak_phone_numbers(
    tools: ClinicTools, mock_client: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    """Verify that tool logs log name, duration, and status only, never phone numbers."""
    phone = "9876543210"
    mock_client.get_upcoming_appointments.return_value = []

    with caplog.at_level(logging.INFO, logger="samvaad.tools"):
        await tools.get_upcoming_appointments(phone=phone)

    # Check logger output
    records = [r.message for r in caplog.records if r.name == "samvaad.tools"]
    assert len(records) > 0
    for msg in records:
        assert phone not in msg
        assert "succeeded" in msg
        assert "Tool get_upcoming_appointments" in msg


async def test_mid_call_backend_down_flow_offers_ticket_and_handles_ticket_failure(
    tools: ClinicTools, mock_client: AsyncMock
) -> None:
    """Verify mid-call flow: when doctor/booking tool fails, it offers ticket; if ticket also fails, asks caller to call back."""
    mock_client.book_appointment.side_effect = BackendUnavailable("Database connection refused")
    mock_client.create_ticket.side_effect = BackendUnavailable("Ticket service offline")

    # 1. Booking fails due to backend outage
    booking_result = await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T10:00:00+05:30",
        patient_name="Rahul",
        patient_phone="9876543210",
        confirmed=True,
    )
    assert "temporarily unavailable" in booking_result
    assert "callback ticket" in booking_result

    # 2. Caller asks to create a ticket, but ticket creation also fails
    ticket_result = await tools.create_ticket(
        reason="Appointment booking failed due to outage",
        caller_name="Rahul",
        caller_phone="9876543210",
    )
    assert "temporarily unavailable" in ticket_result
    assert "call back" in ticket_result.lower()


async def test_privacy_no_api_keys_or_full_phone_numbers_in_logs(
    tools: ClinicTools, mock_client: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    """Verify that across tools and clients, no API keys or unmasked 10-digit phone numbers appear in logs."""
    phone = "9876543210"
    fake_key = "secret_agent_key_xyz123"

    mock_client.book_appointment.return_value = Appointment(
        id=99,
        doctor=Doctor(id=1, name="Sharma", specialty="Cardiology"),
        patient=Patient(id=1, name="Test", phone=phone),
        start_time="2027-01-04T10:00:00+05:30",
        end_time="2027-01-04T10:15:00+05:30",
        status="BOOKED",
    )

    with caplog.at_level(logging.DEBUG):
        await tools.book_appointment(
            doctor_id=1,
            start_time="2027-01-04T10:00:00+05:30",
            patient_name="Test",
            patient_phone=phone,
            confirmed=True,
        )

    all_logs = " ".join(r.message for r in caplog.records)
    # The full unmasked phone number must not appear in any log
    assert phone not in all_logs
    # The secret API key must not appear in any log
    assert fake_key not in all_logs


# ============================================================================
# 10. Spoken Filler Tests
# ============================================================================


def test_filler_phrases_selection_and_variety() -> None:
    """Verify filler phrases are defined and selection avoids consecutive duplicates."""
    from tools import FILLER_PHRASES, get_next_filler_phrase

    assert len(FILLER_PHRASES) >= 3
    for phrase in FILLER_PHRASES:
        assert isinstance(phrase, str)
        assert len(phrase.strip()) > 0

    # Consecutive picks must not repeat
    last = None
    for _ in range(20):
        current = get_next_filler_phrase(last_phrase=last)
        assert current in FILLER_PHRASES
        if last is not None and len(FILLER_PHRASES) > 1:
            assert current != last
        last = current


async def test_maybe_speak_filler_triggers_say(mock_run_context: MagicMock) -> None:
    """Verify maybe_speak_filler calls session.say with allow_interruptions and add_to_chat_ctx=False."""
    from tools import maybe_speak_filler

    mock_run_context.session.say = MagicMock(return_value=MagicMock())
    mock_run_context.speech_handle = MagicMock(id="speech-123")

    phrase = maybe_speak_filler(mock_run_context)
    assert phrase is not None
    mock_run_context.session.say.assert_called_once_with(
        phrase,
        allow_interruptions=True,
        add_to_chat_ctx=False,
    )


async def test_maybe_speak_filler_disabled_by_config(mock_run_context: MagicMock) -> None:
    """Verify maybe_speak_filler does not speak when TOOL_FILLER_ENABLED is false."""
    from tools import maybe_speak_filler

    mock_run_context.session.say = MagicMock()
    mock_run_context.speech_handle = MagicMock(id="speech-disabled")

    with patch("tools.get_config") as mock_cfg:
        mock_cfg.return_value.TOOL_FILLER_ENABLED = False
        result = maybe_speak_filler(mock_run_context)
        assert result is None
        mock_run_context.session.say.assert_not_called()


async def test_maybe_speak_filler_not_spoken_twice(mock_run_context: MagicMock) -> None:
    """Verify filler is spoken at most once per turn/speech."""
    from tools import maybe_speak_filler

    mock_run_context.session.say = MagicMock(return_value=MagicMock())
    mock_run_context.speech_handle = MagicMock(id="speech-dup-check")

    # First call speaks
    res1 = maybe_speak_filler(mock_run_context)
    assert res1 is not None
    assert mock_run_context.session.say.call_count == 1

    # Second call in same turn is skipped
    res2 = maybe_speak_filler(mock_run_context)
    assert res2 is None
    assert mock_run_context.session.say.call_count == 1


async def test_slow_tools_trigger_filler_only_when_confirmed(
    tools: ClinicTools, mock_client: AsyncMock, mock_run_context: MagicMock
) -> None:
    """Verify slow tools trigger filler when starting actual work, but not when unconfirmed."""
    from clinic_client import Appointment, Doctor, Patient

    mock_run_context.session.say = MagicMock(return_value=MagicMock())
    mock_run_context.speech_handle = MagicMock(id="speech-slow-tools")

    # 1. book_appointment with confirmed=False: NO filler spoken
    mock_run_context.session.say.reset_mock()
    await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T09:00:00+05:30",
        patient_name="Rajesh",
        patient_phone="9826123456",
        confirmed=False,
        context=mock_run_context,
    )
    mock_run_context.session.say.assert_not_called()

    # 2. cancel_appointment with confirmed=False: NO filler spoken
    mock_run_context.session.say.reset_mock()
    await tools.cancel_appointment(
        appointment_id=1,
        caller_phone="9826123456",
        confirmed=False,
        context=mock_run_context,
    )
    mock_run_context.session.say.assert_not_called()

    # 3. reschedule_appointment with confirmed=False: NO filler spoken
    mock_run_context.session.say.reset_mock()
    await tools.reschedule_appointment(
        appointment_id=1,
        new_start_time="2027-01-04T10:00:00+05:30",
        caller_phone="9826123456",
        confirmed=False,
        context=mock_run_context,
    )
    mock_run_context.session.say.assert_not_called()

    # 4. get_available_slots: DOES speak filler
    mock_run_context.session.say.reset_mock()
    mock_run_context.speech_handle = MagicMock(id="speech-slots")
    mock_run_context._filler_spoken = False
    mock_run_context.session._filler_spoken_this_turn = False
    mock_client.get_available_slots.return_value = ["2027-01-04T09:00:00+05:30"]
    await tools.get_available_slots(doctor_id=1, date="2027-01-04", context=mock_run_context)
    assert mock_run_context.session.say.call_count == 1

    # 5. book_appointment with confirmed=True: DOES speak filler
    mock_run_context.session.say.reset_mock()
    mock_run_context.speech_handle = MagicMock(id="speech-book")
    mock_run_context._filler_spoken = False
    mock_run_context.session._filler_spoken_this_turn = False
    mock_client.book_appointment.return_value = Appointment(
        id=10,
        doctor=Doctor(id=1, name="Sharma", specialty="Cardiology"),
        patient=Patient(id=1, name="Rajesh", phone="9826123456"),
        start_time="2027-01-04T09:00:00+05:30",
        end_time="2027-01-04T09:15:00+05:30",
        status="BOOKED",
    )
    await tools.book_appointment(
        doctor_id=1,
        start_time="2027-01-04T09:00:00+05:30",
        patient_name="Rajesh",
        patient_phone="9826123456",
        confirmed=True,
        context=mock_run_context,
    )
    assert mock_run_context.session.say.call_count == 1


