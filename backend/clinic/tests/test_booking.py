import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo
import pytest

from clinic.models import Appointment, Doctor, DoctorWorkingHours, Patient
from clinic.services.booking import (
    AppointmentNotBooked,
    AppointmentNotFound,
    DoctorInactive,
    DoctorNotFound,
    InvalidSlot,
    PhoneMismatch,
    SlotUnavailable,
    book_appointment,
    cancel_appointment,
    reschedule_appointment,
)
from clinic.services.phone import InvalidPhone

KOLKATA_TZ = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def active_doctor():
    doctor = Doctor.objects.create(
        name="Dr. Anita Desai",
        specialty="Pediatrics",
        slot_minutes=20,
        is_active=True,
    )
    # Monday (weekday 0): 09:00 - 11:00
    DoctorWorkingHours.objects.create(
        doctor=doctor,
        weekday=0,
        start_time=datetime.time(9, 0),
        end_time=datetime.time(11, 0),
    )
    return doctor


@pytest.mark.django_db
class TestBookingService:
    def test_book_appointment_success(self, active_doctor):
        # 2027-01-04 is a Monday
        slot = datetime.datetime(2027, 1, 4, 9, 20, tzinfo=KOLKATA_TZ)

        appt = book_appointment(
            doctor_id=active_doctor.id,
            start_time=slot,
            patient_name="Rohan Mehra",
            patient_phone="+91 98261 23456",
        )

        assert appt.id is not None
        assert appt.doctor == active_doctor
        assert appt.start_time == slot
        assert appt.end_time == datetime.datetime(2027, 1, 4, 9, 40, tzinfo=KOLKATA_TZ)
        assert appt.status == Appointment.Status.BOOKED

        # Patient created with normalized phone
        patient = Patient.objects.get(phone="9826123456")
        assert patient.name == "Rohan Mehra"
        assert appt.patient == patient

    def test_double_booking_raises_slot_unavailable(self, active_doctor):
        slot = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)

        # First booking succeeds
        book_appointment(
            doctor_id=active_doctor.id,
            start_time=slot,
            patient_name="Patient One",
            patient_phone="9826123456",
        )

        # Second booking for the same slot raises SlotUnavailable
        with pytest.raises(SlotUnavailable):
            book_appointment(
                doctor_id=active_doctor.id,
                start_time=slot,
                patient_name="Patient Two",
                patient_phone="9876543210",
            )

    def test_booking_slot_off_grid_raises_invalid_slot(self, active_doctor):
        # 09:10 is not on the 20-min grid starting at 09:00
        off_grid_slot = datetime.datetime(2027, 1, 4, 9, 10, tzinfo=KOLKATA_TZ)

        with pytest.raises(InvalidSlot):
            book_appointment(
                doctor_id=active_doctor.id,
                start_time=off_grid_slot,
                patient_name="Patient Three",
                patient_phone="9826123456",
            )

    def test_booking_slot_outside_working_hours_raises_invalid_slot(self, active_doctor):
        # 11:00 is when working hours end, so 11:00-11:20 is outside hours
        outside_slot = datetime.datetime(2027, 1, 4, 11, 0, tzinfo=KOLKATA_TZ)

        with pytest.raises(InvalidSlot):
            book_appointment(
                doctor_id=active_doctor.id,
                start_time=outside_slot,
                patient_name="Patient Four",
                patient_phone="9826123456",
            )

    def test_booking_past_slot_raises_invalid_slot(self, active_doctor):
        # Mock current time to be after 09:30 on the appointment day
        mock_now = datetime.datetime(2027, 1, 4, 10, 0, tzinfo=KOLKATA_TZ)
        past_slot = datetime.datetime(2027, 1, 4, 9, 20, tzinfo=KOLKATA_TZ)

        with patch("django.utils.timezone.now", return_value=mock_now):
            with pytest.raises(InvalidSlot):
                book_appointment(
                    doctor_id=active_doctor.id,
                    start_time=past_slot,
                    patient_name="Patient Five",
                    patient_phone="9826123456",
                )

    def test_booking_inactive_doctor_raises_doctor_inactive(self, active_doctor):
        active_doctor.is_active = False
        active_doctor.save()

        slot = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)
        with pytest.raises(DoctorInactive):
            book_appointment(
                doctor_id=active_doctor.id,
                start_time=slot,
                patient_name="Patient Six",
                patient_phone="9826123456",
            )

    def test_booking_nonexistent_doctor_raises_doctor_not_found(self):
        slot = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)
        with pytest.raises(DoctorNotFound):
            book_appointment(
                doctor_id=999999,
                start_time=slot,
                patient_name="Patient Seven",
                patient_phone="9826123456",
            )

    def test_booking_invalid_phone_raises_invalid_phone(self, active_doctor):
        slot = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)
        with pytest.raises(InvalidPhone):
            book_appointment(
                doctor_id=active_doctor.id,
                start_time=slot,
                patient_name="Patient Eight",
                patient_phone="12345",
            )


@pytest.mark.django_db
class TestCancellationService:
    def test_cancel_appointment_success(self, active_doctor):
        slot = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)
        appt = book_appointment(
            doctor_id=active_doctor.id,
            start_time=slot,
            patient_name="Vikas",
            patient_phone="+91 98261 23456",
        )

        # Cancel with format variant (e.g. 098261-23456)
        cancelled_appt = cancel_appointment(
            appointment_id=appt.id,
            caller_phone="098261-23456",
        )
        assert cancelled_appt.status == Appointment.Status.CANCELLED
        appt.refresh_from_db()
        assert appt.status == Appointment.Status.CANCELLED

    def test_cancel_appointment_wrong_phone_raises_phone_mismatch(self, active_doctor):
        slot = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)
        appt = book_appointment(
            doctor_id=active_doctor.id,
            start_time=slot,
            patient_name="Vikas",
            patient_phone="9826123456",
        )

        with pytest.raises(PhoneMismatch):
            cancel_appointment(
                appointment_id=appt.id,
                caller_phone="9999999999",
            )

        appt.refresh_from_db()
        assert appt.status == Appointment.Status.BOOKED

    def test_cancel_already_cancelled_appointment_raises_error(self, active_doctor):
        slot = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)
        appt = book_appointment(
            doctor_id=active_doctor.id,
            start_time=slot,
            patient_name="Vikas",
            patient_phone="9826123456",
        )
        cancel_appointment(appt.id, "9826123456")

        with pytest.raises(AppointmentNotBooked):
            cancel_appointment(appt.id, "9826123456")

    def test_cancel_nonexistent_appointment_raises_not_found(self):
        with pytest.raises(AppointmentNotFound):
            cancel_appointment(999999, "9826123456")


@pytest.mark.django_db
class TestRescheduleService:
    def test_reschedule_appointment_success(self, active_doctor):
        slot1 = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)
        slot2 = datetime.datetime(2027, 1, 4, 9, 40, tzinfo=KOLKATA_TZ)

        appt1 = book_appointment(
            doctor_id=active_doctor.id,
            start_time=slot1,
            patient_name="Kavita",
            patient_phone="+91 98261 23456",
        )

        # Reschedule using Devanagari caller phone numerals
        new_appt = reschedule_appointment(
            appointment_id=appt1.id,
            new_start_time=slot2,
            caller_phone="९८२६१२३४५६",
        )

        assert new_appt.id != appt1.id
        assert new_appt.start_time == slot2
        assert new_appt.status == Appointment.Status.BOOKED

        appt1.refresh_from_db()
        assert appt1.status == Appointment.Status.CANCELLED

    def test_reschedule_wrong_phone_raises_phone_mismatch(self, active_doctor):
        slot1 = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)
        slot2 = datetime.datetime(2027, 1, 4, 9, 40, tzinfo=KOLKATA_TZ)

        appt1 = book_appointment(
            doctor_id=active_doctor.id,
            start_time=slot1,
            patient_name="Kavita",
            patient_phone="9826123456",
        )

        with pytest.raises(PhoneMismatch):
            reschedule_appointment(
                appointment_id=appt1.id,
                new_start_time=slot2,
                caller_phone="9123456789",
            )

        appt1.refresh_from_db()
        assert appt1.status == Appointment.Status.BOOKED

    def test_reschedule_atomic_rollback_on_unavailable_slot(self, active_doctor):
        # Patient A books 09:00
        slot1 = datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ)
        appt_a = book_appointment(
            doctor_id=active_doctor.id,
            start_time=slot1,
            patient_name="Patient A",
            patient_phone="9826123456",
        )

        # Patient B books 09:20
        slot2 = datetime.datetime(2027, 1, 4, 9, 20, tzinfo=KOLKATA_TZ)
        book_appointment(
            doctor_id=active_doctor.id,
            start_time=slot2,
            patient_name="Patient B",
            patient_phone="9876543210",
        )

        # Patient A attempts to reschedule to 09:20 (already booked by Patient B)
        with pytest.raises(SlotUnavailable):
            reschedule_appointment(
                appointment_id=appt_a.id,
                new_start_time=slot2,
                caller_phone="9826123456",
            )

        # Verify atomicity: appt_a must still be BOOKED!
        appt_a.refresh_from_db()
        assert appt_a.status == Appointment.Status.BOOKED
