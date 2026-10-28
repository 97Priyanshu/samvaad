import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo
import pytest

from clinic.models import Appointment, Doctor, DoctorWorkingHours, Patient
from clinic.services.availability import KOLKATA_TZ, get_available_slots


@pytest.fixture
def doctor():
    return Doctor.objects.create(
        name="Dr. Sameer Joshi",
        specialty="General Medicine",
        slot_minutes=20,
        is_active=True,
    )


@pytest.fixture
def patient():
    return Patient.objects.create(
        name="Sunita Rao",
        phone="+919876500001",
    )


@pytest.mark.django_db
class TestAvailabilityService:
    def test_normal_day(self, doctor):
        # 2027-01-04 is a Monday (weekday 0)
        monday_date = datetime.date(2027, 1, 4)
        assert monday_date.weekday() == 0

        # Working hours 09:00 - 10:00 (slot_minutes=20 -> 3 slots: 09:00, 09:20, 09:40)
        DoctorWorkingHours.objects.create(
            doctor=doctor,
            weekday=0,
            start_time=datetime.time(9, 0),
            end_time=datetime.time(10, 0),
        )

        slots = get_available_slots(doctor, monday_date)

        assert len(slots) == 3
        expected_slots = [
            datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ),
            datetime.datetime(2027, 1, 4, 9, 20, tzinfo=KOLKATA_TZ),
            datetime.datetime(2027, 1, 4, 9, 40, tzinfo=KOLKATA_TZ),
        ]
        assert slots == expected_slots
        assert all(str(s.tzinfo) == "Asia/Kolkata" for s in slots)

    def test_day_off(self, doctor):
        # Doctor only works on Monday (0)
        DoctorWorkingHours.objects.create(
            doctor=doctor,
            weekday=0,
            start_time=datetime.time(9, 0),
            end_time=datetime.time(17, 0),
        )

        # 2027-01-05 is a Tuesday (weekday 1)
        tuesday_date = datetime.date(2027, 1, 5)
        assert tuesday_date.weekday() == 1

        slots = get_available_slots(doctor, tuesday_date)
        assert slots == []

    def test_booked_slot_removed(self, doctor, patient):
        monday_date = datetime.date(2027, 1, 4)
        DoctorWorkingHours.objects.create(
            doctor=doctor,
            weekday=0,
            start_time=datetime.time(9, 0),
            end_time=datetime.time(10, 0),
        )

        # Book the 09:20 slot
        Appointment.objects.create(
            doctor=doctor,
            patient=patient,
            start_time=datetime.datetime(2027, 1, 4, 9, 20, tzinfo=KOLKATA_TZ),
            end_time=datetime.datetime(2027, 1, 4, 9, 40, tzinfo=KOLKATA_TZ),
            status=Appointment.Status.BOOKED,
        )

        # A cancelled appointment at 09:40 should NOT block the slot
        Appointment.objects.create(
            doctor=doctor,
            patient=patient,
            start_time=datetime.datetime(2027, 1, 4, 9, 40, tzinfo=KOLKATA_TZ),
            end_time=datetime.datetime(2027, 1, 4, 10, 0, tzinfo=KOLKATA_TZ),
            status=Appointment.Status.CANCELLED,
        )

        slots = get_available_slots(doctor, monday_date)

        # 09:20 is booked, so only 09:00 and 09:40 should remain
        assert len(slots) == 2
        assert slots == [
            datetime.datetime(2027, 1, 4, 9, 0, tzinfo=KOLKATA_TZ),
            datetime.datetime(2027, 1, 4, 9, 40, tzinfo=KOLKATA_TZ),
        ]

    def test_past_slots_removed_today(self, doctor):
        # Let 'today' be Monday 2027-01-04 at 10:15 AM Kolkata time
        mock_now = datetime.datetime(2027, 1, 4, 10, 15, tzinfo=KOLKATA_TZ)
        today_date = mock_now.date()

        doctor.slot_minutes = 30
        doctor.save()

        # Working hours 09:00 to 12:00 (slots: 09:00, 09:30, 10:00, 10:30, 11:00, 11:30)
        DoctorWorkingHours.objects.create(
            doctor=doctor,
            weekday=0,
            start_time=datetime.time(9, 0),
            end_time=datetime.time(12, 0),
        )

        with patch("django.utils.timezone.now", return_value=mock_now):
            slots = get_available_slots(doctor, today_date)

        # 09:00, 09:30, and 10:00 are in the past; only 10:30, 11:00, 11:30 should be returned
        expected_slots = [
            datetime.datetime(2027, 1, 4, 10, 30, tzinfo=KOLKATA_TZ),
            datetime.datetime(2027, 1, 4, 11, 0, tzinfo=KOLKATA_TZ),
            datetime.datetime(2027, 1, 4, 11, 30, tzinfo=KOLKATA_TZ),
        ]
        assert slots == expected_slots

    def test_inactive_doctor(self, doctor):
        doctor.is_active = False
        doctor.save()

        monday_date = datetime.date(2027, 1, 4)
        DoctorWorkingHours.objects.create(
            doctor=doctor,
            weekday=0,
            start_time=datetime.time(9, 0),
            end_time=datetime.time(17, 0),
        )

        slots = get_available_slots(doctor, monday_date)
        assert slots == []

    def test_iso_string_date_input(self, doctor):
        DoctorWorkingHours.objects.create(
            doctor=doctor,
            weekday=0,
            start_time=datetime.time(9, 0),
            end_time=datetime.time(9, 40),
        )
        slots = get_available_slots(doctor, "2027-01-04")
        assert len(slots) == 2
