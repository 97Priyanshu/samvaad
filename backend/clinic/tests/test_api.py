import datetime
import os
from zoneinfo import ZoneInfo
from django.contrib.auth import get_user_model
from django.utils import timezone
import pytest
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from clinic.models import (
    Appointment,
    Call,
    ClinicInfo,
    Doctor,
    DoctorWorkingHours,
    Patient,
    Ticket,
)

User = get_user_model()
KOLKATA_TZ = ZoneInfo("Asia/Kolkata")
VALID_AGENT_KEY = os.getenv("AGENT_API_KEY", "test-agent-key-12345")


@pytest.fixture
def agent_client(monkeypatch):
    monkeypatch.setenv("AGENT_API_KEY", VALID_AGENT_KEY)
    client = APIClient()
    client.credentials(HTTP_X_AGENT_KEY=VALID_AGENT_KEY)
    return client


@pytest.fixture
def staff_client():
    user = User.objects.create_superuser(
        username="admin_user",
        email="admin@clinic.com",
        password="adminpassword123",
    )
    token = Token.objects.create(user=user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
    return client, user


@pytest.fixture
def doctor_with_hours():
    doctor = Doctor.objects.create(
        name="Dr. Sunita Kapoor",
        specialty="General Physician",
        slot_minutes=20,
        is_active=True,
    )
    # Monday: 09:00 - 11:00
    DoctorWorkingHours.objects.create(
        doctor=doctor,
        weekday=0,
        start_time=datetime.time(9, 0),
        end_time=datetime.time(11, 0),
    )
    return doctor


@pytest.mark.django_db
class TestAgentPermissions:
    def test_missing_agent_key_forbidden(self):
        client = APIClient()
        response = client.get("/api/doctors/")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_invalid_agent_key_forbidden(self, monkeypatch):
        monkeypatch.setenv("AGENT_API_KEY", VALID_AGENT_KEY)
        client = APIClient()
        client.credentials(HTTP_X_AGENT_KEY="wrong-key")
        response = client.get("/api/doctors/")
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

    def test_valid_agent_key_allowed(self, agent_client):
        response = agent_client.get("/api/doctors/")
        assert response.status_code == status.HTTP_200_OK


@pytest.mark.django_db
class TestDoctorAndSlotEndpoints:
    def test_get_doctors(self, agent_client, doctor_with_hours):
        Doctor.objects.create(
            name="Dr. Inactive",
            specialty="Dentistry",
            is_active=False,
        )
        response = agent_client.get("/api/doctors/")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert len(data) == 1
        assert data[0]["name"] == "Dr. Sunita Kapoor"

    def test_get_slots_success(self, agent_client, doctor_with_hours):
        # 2027-01-04 is Monday
        response = agent_client.get(
            f"/api/slots/?doctor={doctor_with_hours.id}&date=2027-01-04"
        )
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["doctor_id"] == doctor_with_hours.id
        assert len(data["slots"]) == 6  # 09:00, 09:20, 09:40, 10:00, 10:20, 10:40

    def test_get_slots_missing_params(self, agent_client):
        response = agent_client.get("/api/slots/")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json()["error"] == "missing_params"

    def test_get_slots_doctor_not_found(self, agent_client):
        response = agent_client.get("/api/slots/?doctor=9999&date=2027-01-04")
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["error"] == "doctor_not_found"

    def test_get_slots_invalid_date(self, agent_client, doctor_with_hours):
        response = agent_client.get(
            f"/api/slots/?doctor={doctor_with_hours.id}&date=invalid-date"
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json()["error"] == "invalid_date"


@pytest.mark.django_db
class TestAppointmentEndpoints:
    def test_book_appointment_success(self, agent_client, doctor_with_hours):
        slot = "2027-01-04T09:20:00+05:30"
        payload = {
            "doctor_id": doctor_with_hours.id,
            "start_time": slot,
            "patient_name": "Manish Kumar",
            "patient_phone": "+91 98765 43210",
        }
        response = agent_client.post("/api/appointments/", data=payload, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        data = response.json()
        assert data["status"] == "BOOKED"
        assert data["doctor"]["name"] == "Dr. Sunita Kapoor"
        assert data["patient"]["phone"] == "9876543210"

    def test_book_appointment_double_booking_conflict(self, agent_client, doctor_with_hours):
        slot = "2027-01-04T09:20:00+05:30"
        payload = {
            "doctor_id": doctor_with_hours.id,
            "start_time": slot,
            "patient_name": "First Patient",
            "patient_phone": "9876543210",
        }
        res1 = agent_client.post("/api/appointments/", data=payload, format="json")
        assert res1.status_code == status.HTTP_201_CREATED

        # Second booking attempt for same slot
        payload["patient_name"] = "Second Patient"
        payload["patient_phone"] = "9826123456"
        res2 = agent_client.post("/api/appointments/", data=payload, format="json")
        assert res2.status_code == status.HTTP_409_CONFLICT
        assert res2.json()["error"] == "slot_unavailable"

    def test_get_upcoming_appointments(self, agent_client, doctor_with_hours):
        slot = "2027-01-04T09:40:00+05:30"
        agent_client.post(
            "/api/appointments/",
            data={
                "doctor_id": doctor_with_hours.id,
                "start_time": slot,
                "patient_name": "Neha Sharma",
                "patient_phone": "098261-23456",
            },
            format="json",
        )

        response = agent_client.get("/api/appointments/?phone=9826123456")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert len(data) == 1
        assert data[0]["patient"]["name"] == "Neha Sharma"

    def test_cancel_appointment_success(self, agent_client, doctor_with_hours):
        slot = "2027-01-04T09:00:00+05:30"
        res = agent_client.post(
            "/api/appointments/",
            data={
                "doctor_id": doctor_with_hours.id,
                "start_time": slot,
                "patient_name": "Alok",
                "patient_phone": "9826123456",
            },
            format="json",
        )
        appt_id = res.json()["id"]

        cancel_res = agent_client.post(
            f"/api/appointments/{appt_id}/cancel/",
            data={"caller_phone": "+91 98261 23456"},
            format="json",
        )
        assert cancel_res.status_code == status.HTTP_200_OK
        assert cancel_res.json()["status"] == "CANCELLED"

    def test_cancel_appointment_wrong_phone_forbidden(self, agent_client, doctor_with_hours):
        slot = "2027-01-04T09:00:00+05:30"
        res = agent_client.post(
            "/api/appointments/",
            data={
                "doctor_id": doctor_with_hours.id,
                "start_time": slot,
                "patient_name": "Alok",
                "patient_phone": "9826123456",
            },
            format="json",
        )
        appt_id = res.json()["id"]

        cancel_res = agent_client.post(
            f"/api/appointments/{appt_id}/cancel/",
            data={"caller_phone": "9999999999"},
            format="json",
        )
        assert cancel_res.status_code == status.HTTP_403_FORBIDDEN
        assert cancel_res.json()["error"] == "phone_mismatch"

    def test_reschedule_appointment_success(self, agent_client, doctor_with_hours):
        slot1 = "2027-01-04T09:00:00+05:30"
        slot2 = "2027-01-04T09:40:00+05:30"
        res = agent_client.post(
            "/api/appointments/",
            data={
                "doctor_id": doctor_with_hours.id,
                "start_time": slot1,
                "patient_name": "Alok",
                "patient_phone": "9826123456",
            },
            format="json",
        )
        appt_id = res.json()["id"]

        reschedule_res = agent_client.post(
            f"/api/appointments/{appt_id}/reschedule/",
            data={"new_start_time": slot2, "caller_phone": "098261-23456"},
            format="json",
        )
        assert reschedule_res.status_code == status.HTTP_200_OK
        new_data = reschedule_res.json()
        assert new_data["status"] == "BOOKED"
        assert new_data["start_time"].startswith("2027-01-04T09:40")


@pytest.mark.django_db
class TestClinicInfoAndCallsEndpoints:
    def test_get_clinic_info_topic(self, agent_client):
        ClinicInfo.objects.create(
            topic="consultation-fee",
            answer_text="General consultation is Rs 500.",
        )
        response = agent_client.get("/api/clinic-info/?topic=consultation-fee")
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["answer_text"] == "General consultation is Rs 500."

    def test_get_clinic_info_not_found(self, agent_client):
        response = agent_client.get("/api/clinic-info/?topic=missing-topic")
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["error"] == "topic_not_found"

    def test_upsert_call_with_turns(self, agent_client):
        payload = {
            "room_name": "room-voice-001",
            "caller_phone": "+91 98261 23456",
            "outcome": "BOOKED",
            "sentiment": "positive",
            "turns": [
                {
                    "role": "user",
                    "text": "Namaste, doctor se milna hai",
                    "stt_ms": 150,
                    "total_latency_ms": 600,
                },
                {
                    "role": "agent",
                    "text": "Namaste! Main aapki appointment book kar sakti hoon.",
                    "llm_ttft_ms": 200,
                    "tts_ttfb_ms": 120,
                    "total_latency_ms": 500,
                },
            ],
        }
        res1 = agent_client.post("/api/calls/", data=payload, format="json")
        assert res1.status_code == status.HTTP_201_CREATED
        data = res1.json()
        assert data["room_name"] == "room-voice-001"
        assert len(data["turns"]) == 2

        # Second POST updates call outcome
        payload2 = {
            "room_name": "room-voice-001",
            "summary": "Patient booked an appointment for Monday.",
        }
        res2 = agent_client.post("/api/calls/", data=payload2, format="json")
        assert res2.status_code == status.HTTP_200_OK
        data2 = res2.json()
        assert data2["summary"] == "Patient booked an appointment for Monday."


@pytest.mark.django_db
class TestTicketsAndStaffEndpoints:
    def test_post_ticket_agent(self, agent_client):
        payload = {
            "caller_name": "Geeta",
            "caller_phone": "+91 98261 23456",
            "reason": "Agent did not understand blood test inquiry",
            "category": "HUMAN_REQUESTED",
            "priority": "URGENT",
        }
        response = agent_client.post("/api/tickets/", data=payload, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.json()["caller_phone"] == "9826123456"

    def test_staff_auth_token_and_endpoints(self, staff_client):
        client, user = staff_client

        # Obtain token via POST /api/auth/token/
        anon_client = APIClient()
        token_res = anon_client.post(
            "/api/auth/token/",
            data={"username": "admin_user", "password": "adminpassword123"},
            format="json",
        )
        assert token_res.status_code == status.HTTP_200_OK
        token_key = token_res.json()["token"]
        assert token_key is not None

        # Create sample call and ticket
        Call.objects.create(room_name="room-call-staff-test")
        ticket = Ticket.objects.create(
            reason="Follow-up required",
            category=Ticket.Category.COMPLAINT,
        )

        # GET /api/calls/ (Staff only)
        calls_res = client.get("/api/calls/")
        assert calls_res.status_code == status.HTTP_200_OK
        assert len(calls_res.json()) >= 1

        # GET /api/tickets/ (Staff only)
        tickets_res = client.get("/api/tickets/")
        assert tickets_res.status_code == status.HTTP_200_OK
        assert len(tickets_res.json()) >= 1

        # PATCH /api/tickets/<id>/ (Staff only)
        patch_res = client.patch(
            f"/api/tickets/{ticket.id}/",
            data={"status": "CLOSED", "staff_notes": "Resolved with patient."},
            format="json",
        )
        assert patch_res.status_code == status.HTTP_200_OK
        ticket.refresh_from_db()
        assert ticket.status == Ticket.Status.CLOSED
        assert ticket.closed_at is not None

    def test_staff_endpoints_forbidden_without_auth(self):
        client = APIClient()
        res_calls = client.get("/api/calls/")
        assert res_calls.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )

        res_tickets = client.get("/api/tickets/")
        assert res_tickets.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )


@pytest.mark.django_db
class TestLiveKitTokenEndpoint:
    def test_livekit_token_creates_call_and_returns_shape(self):
        client = APIClient()
        response = client.post("/api/livekit-token/", data={}, format="json")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()

        # 1. Verify shape: token, url, and room
        assert "token" in data
        assert "url" in data
        assert "room" in data

        assert isinstance(data["token"], str) and len(data["token"]) > 20
        assert data["token"].startswith("ey")
        assert isinstance(data["url"], str) and len(data["url"]) > 0
        assert isinstance(data["room"], str) and data["room"].startswith("call-")

        # 2. Verify Call row was created in DB
        call = Call.objects.filter(room_name=data["room"]).first()
        assert call is not None
        assert call.room_name == data["room"]

    def test_livekit_token_subsequent_calls_generate_unique_rooms(self):
        client = APIClient()
        res1 = client.post("/api/livekit-token/", data={}, format="json")
        res2 = client.post("/api/livekit-token/", data={}, format="json")

        assert res1.status_code == status.HTTP_200_OK
        assert res2.status_code == status.HTTP_200_OK

        room1 = res1.json()["room"]
        room2 = res2.json()["room"]
        assert room1 != room2
        assert Call.objects.filter(room_name=room1).exists()
        assert Call.objects.filter(room_name=room2).exists()

