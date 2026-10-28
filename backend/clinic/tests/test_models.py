import datetime
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
import pytest

from clinic.models import (
    Appointment,
    Call,
    CallTurn,
    ClinicInfo,
    Doctor,
    DoctorWorkingHours,
    Patient,
    Ticket,
)

User = get_user_model()


@pytest.mark.django_db
class TestDoctorModels:
    def test_create_doctor(self):
        doctor = Doctor.objects.create(
            name="Aarav Sharma",
            specialty="Cardiology",
        )
        assert doctor.name == "Aarav Sharma"
        assert doctor.specialty == "Cardiology"
        assert doctor.slot_minutes == 20
        assert doctor.is_active is True
        assert str(doctor) == "Dr. Aarav Sharma (Cardiology)"

    def test_create_doctor_working_hours(self):
        doctor = Doctor.objects.create(
            name="Priya Patel",
            specialty="Dermatology",
        )
        working_hours = DoctorWorkingHours.objects.create(
            doctor=doctor,
            weekday=DoctorWorkingHours.Weekday.MONDAY,
            start_time=datetime.time(9, 0),
            end_time=datetime.time(17, 0),
        )
        assert working_hours.doctor == doctor
        assert working_hours.weekday == 0
        assert "Priya Patel - Monday" in str(working_hours)


@pytest.mark.django_db
class TestPatientModel:
    def test_create_patient(self):
        patient = Patient.objects.create(
            name="Rahul Verma",
            phone="+919876543210",
        )
        assert patient.name == "Rahul Verma"
        assert patient.phone == "+919876543210"
        assert str(patient) == "Rahul Verma (+919876543210)"

    def test_patient_phone_unique(self):
        Patient.objects.create(
            name="Patient One",
            phone="+919876543211",
        )
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Patient.objects.create(
                    name="Patient Two",
                    phone="+919876543211",
                )


@pytest.mark.django_db
class TestCallAndTurnModels:
    def test_create_call_and_turns(self):
        call = Call.objects.create(
            room_name="room-test-101",
            caller_phone="+919876543212",
            outcome=Call.Outcome.BOOKED,
            sentiment="positive",
        )
        assert call.room_name == "room-test-101"
        assert call.outcome == Call.Outcome.BOOKED
        assert "Call room-test-101" in str(call)

        turn = CallTurn.objects.create(
            call=call,
            role=CallTurn.Role.USER,
            text="Mujhe doctor se appointment chahiye",
            stt_ms=120,
            llm_ttft_ms=250,
            tts_ttfb_ms=180,
            total_latency_ms=550,
        )
        assert turn.call == call
        assert turn.role == CallTurn.Role.USER
        assert turn.total_latency_ms == 550
        assert f"Turn {turn.id} (user)" in str(turn)


@pytest.mark.django_db
class TestAppointmentModel:
    def test_create_appointment_and_partial_unique_constraint(self):
        doctor = Doctor.objects.create(name="Dr. Gupta", specialty="Orthopedics")
        patient1 = Patient.objects.create(name="Suresh", phone="+919999900001")
        patient2 = Patient.objects.create(name="Ramesh", phone="+919999900002")

        start = timezone.now().replace(minute=0, second=0, microsecond=0)
        end = start + datetime.timedelta(minutes=20)

        # First appointment booked
        appt1 = Appointment.objects.create(
            doctor=doctor,
            patient=patient1,
            start_time=start,
            end_time=end,
            status=Appointment.Status.BOOKED,
        )
        assert appt1.status == Appointment.Status.BOOKED

        # Second appointment booked at same doctor and same start_time should fail
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                Appointment.objects.create(
                    doctor=doctor,
                    patient=patient2,
                    start_time=start,
                    end_time=end,
                    status=Appointment.Status.BOOKED,
                )

        # But another appointment at same doctor and start_time with status CANCELLED should succeed
        appt_cancelled = Appointment.objects.create(
            doctor=doctor,
            patient=patient2,
            start_time=start,
            end_time=end,
            status=Appointment.Status.CANCELLED,
        )
        assert appt_cancelled.status == Appointment.Status.CANCELLED


@pytest.mark.django_db
class TestClinicInfoAndTicketModels:
    def test_clinic_info_unique_slug(self):
        info1 = ClinicInfo.objects.create(
            topic="timings",
            answer_text="Clinic is open 9 AM to 8 PM Monday to Saturday.",
        )
        assert str(info1) == "timings"

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                ClinicInfo.objects.create(
                    topic="timings",
                    answer_text="Duplicate slug",
                )

    def test_ticket_creation(self):
        call = Call.objects.create(room_name="room-ticket-1")
        staff = User.objects.create_user(username="staff1", password="password123")

        ticket = Ticket.objects.create(
            call=call,
            caller_name="Anjali",
            caller_phone="+919111122222",
            reason="Wants to speak with human receptionist",
            category=Ticket.Category.HUMAN_REQUESTED,
            priority=Ticket.Priority.URGENT,
            status=Ticket.Status.OPEN,
            assigned_to=staff,
            staff_notes="Follow up by 2 PM",
        )
        assert ticket.category == Ticket.Category.HUMAN_REQUESTED
        assert ticket.priority == Ticket.Priority.URGENT
        assert ticket.status == Ticket.Status.OPEN
        assert ticket.assigned_to == staff
        assert f"Ticket #{ticket.id}" in str(ticket)
