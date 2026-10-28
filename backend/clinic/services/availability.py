import datetime
from zoneinfo import ZoneInfo
from django.utils import timezone

from clinic.models import Appointment, Doctor

KOLKATA_TZ = ZoneInfo("Asia/Kolkata")


def get_available_slots(
    doctor: Doctor, target_date: datetime.date | datetime.datetime | str
) -> list[datetime.datetime]:
    """
    Generate available appointment slot start times for a given doctor on a specific date.

    - Returns empty list if doctor is inactive.
    - Generates slots from doctor's DoctorWorkingHours for that weekday in steps of slot_minutes.
    - Removes slots already BOOKED.
    - Removes slots in the past when the date is today.
    - Returns timezone-aware datetimes in Asia/Kolkata.
    """
    if not doctor.is_active:
        return []

    if isinstance(target_date, str):
        target_date = datetime.date.fromisoformat(target_date)
    elif isinstance(target_date, datetime.datetime):
        target_date = target_date.astimezone(KOLKATA_TZ).date()

    now_kolkata = timezone.now().astimezone(KOLKATA_TZ)
    today_kolkata = now_kolkata.date()

    if target_date < today_kolkata:
        return []

    weekday = target_date.weekday()
    working_hours_list = doctor.working_hours.filter(weekday=weekday).order_by("start_time")

    if not working_hours_list.exists():
        return []

    slot_minutes = doctor.slot_minutes if doctor.slot_minutes and doctor.slot_minutes > 0 else 20
    slot_delta = datetime.timedelta(minutes=slot_minutes)

    day_start = datetime.datetime.combine(target_date, datetime.time.min, tzinfo=KOLKATA_TZ)
    day_end = datetime.datetime.combine(target_date, datetime.time.max, tzinfo=KOLKATA_TZ)

    booked_appointments = list(
        doctor.appointments.filter(
            status=Appointment.Status.BOOKED,
            start_time__lt=day_end,
            end_time__gt=day_start,
        )
    )

    available_slots: list[datetime.datetime] = []

    for wh in working_hours_list:
        current_dt = datetime.datetime.combine(target_date, wh.start_time, tzinfo=KOLKATA_TZ)
        end_dt = datetime.datetime.combine(target_date, wh.end_time, tzinfo=KOLKATA_TZ)

        while current_dt + slot_delta <= end_dt:
            slot_start = current_dt
            slot_end = current_dt + slot_delta

            # If date is today, remove past slots
            if target_date == today_kolkata and slot_start <= now_kolkata:
                current_dt += slot_delta
                continue

            # Check if slot conflicts with any BOOKED appointment
            is_booked = any(
                appt.start_time < slot_end and appt.end_time > slot_start
                for appt in booked_appointments
            )

            if not is_booked:
                available_slots.append(slot_start)

            current_dt += slot_delta

    return available_slots
