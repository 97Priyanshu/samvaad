import datetime
from zoneinfo import ZoneInfo
from django.db import IntegrityError, transaction
from django.utils import timezone

from clinic.models import Appointment, Call, Doctor, Patient
from clinic.services.phone import normalize_phone

KOLKATA_TZ = ZoneInfo("Asia/Kolkata")


class BookingError(Exception):
    """Base exception for booking-related errors."""
    pass


class DoctorNotFound(BookingError):
    """Raised when a doctor is not found."""
    pass


class DoctorInactive(BookingError):
    """Raised when a doctor is not active."""
    pass


class InvalidSlot(BookingError):
    """Raised when a slot is in the past, outside working hours, or off the slot grid."""
    pass


class SlotUnavailable(BookingError):
    """Raised when a slot is already booked."""
    pass


class AppointmentNotFound(BookingError):
    """Raised when an appointment is not found."""
    pass


class AppointmentNotBooked(BookingError):
    """Raised when trying to cancel or reschedule an appointment that is not BOOKED."""
    pass


class PhoneMismatch(BookingError):
    """Raised when caller phone does not match the appointment patient phone."""
    pass


def _parse_and_localize_slot(start_time: datetime.datetime | str) -> datetime.datetime:
    """Parse and ensure start_time is an aware datetime in Asia/Kolkata without microseconds."""
    if isinstance(start_time, str):
        start_time = datetime.datetime.fromisoformat(start_time)
    if timezone.is_naive(start_time):
        start_time = timezone.make_aware(start_time, KOLKATA_TZ)
    else:
        start_time = start_time.astimezone(KOLKATA_TZ)
    return start_time.replace(microsecond=0)


def book_appointment(
    doctor_id: int,
    start_time: datetime.datetime | str,
    patient_name: str,
    patient_phone: str,
    call: Call | None = None,
) -> Appointment:
    """
    Book an appointment for a patient with a doctor.

    - Runs inside transaction.atomic()
    - Locks the doctor row with select_for_update()
    - Validates slot is on the doctor's slot grid, inside working hours, in the future and not booked
    - get_or_creates the Patient by normalized phone
    - Creates the Appointment, converting IntegrityError into SlotUnavailable
    """
    normalized_phone = normalize_phone(patient_phone)
    slot_start = _parse_and_localize_slot(start_time)

    with transaction.atomic():
        try:
            doctor = Doctor.objects.select_for_update().get(id=doctor_id)
        except Doctor.DoesNotExist:
            raise DoctorNotFound(f"Doctor with id {doctor_id} not found.")

        if not doctor.is_active:
            raise DoctorInactive(f"Doctor Dr. {doctor.name} is currently inactive.")

        # 1. Validate slot is in the future
        now_kolkata = timezone.now().astimezone(KOLKATA_TZ)
        if slot_start <= now_kolkata:
            raise InvalidSlot(f"Slot {slot_start.isoformat()} is in the past.")

        # 2. Validate slot is on the doctor's slot grid inside working hours
        slot_minutes = doctor.slot_minutes if doctor.slot_minutes and doctor.slot_minutes > 0 else 20
        slot_delta = datetime.timedelta(minutes=slot_minutes)
        slot_end = slot_start + slot_delta

        target_date = slot_start.date()
        weekday = target_date.weekday()
        working_hours = doctor.working_hours.filter(weekday=weekday).order_by("start_time")

        valid_grid_slots: list[datetime.datetime] = []
        for wh in working_hours:
            cur = datetime.datetime.combine(target_date, wh.start_time, tzinfo=KOLKATA_TZ)
            end = datetime.datetime.combine(target_date, wh.end_time, tzinfo=KOLKATA_TZ)
            while cur + slot_delta <= end:
                valid_grid_slots.append(cur)
                cur += slot_delta

        if slot_start not in valid_grid_slots:
            raise InvalidSlot(
                f"Slot {slot_start.strftime('%H:%M')} on {target_date} is outside working hours "
                f"or not on Dr. {doctor.name}'s {slot_minutes}-minute slot grid."
            )

        # 3. Validate slot is not already booked
        is_booked = Appointment.objects.filter(
            doctor=doctor,
            status=Appointment.Status.BOOKED,
            start_time__lt=slot_end,
            end_time__gt=slot_start,
        ).exists()
        if is_booked:
            raise SlotUnavailable(f"Slot {slot_start.isoformat()} is already booked.")

        # 4. get_or_create the Patient by phone
        clean_name = patient_name.strip() if patient_name else ""
        patient, _ = Patient.objects.get_or_create(
            phone=normalized_phone,
            defaults={"name": clean_name},
        )
        if clean_name and patient.name != clean_name:
            patient.name = clean_name
            patient.save(update_fields=["name"])

        # 5. Create the Appointment with IntegrityError converted to SlotUnavailable
        try:
            with transaction.atomic():
                appointment = Appointment.objects.create(
                    doctor=doctor,
                    patient=patient,
                    start_time=slot_start,
                    end_time=slot_end,
                    status=Appointment.Status.BOOKED,
                    call=call,
                )
        except IntegrityError as exc:
            raise SlotUnavailable(
                f"Slot {slot_start.isoformat()} is already booked."
            ) from exc

        return appointment


@transaction.atomic
def cancel_appointment(appointment_id: int, caller_phone: str) -> Appointment:
    """
    Cancel an existing appointment.

    - Verifies the caller's phone matches the appointment's patient phone.
    - Updates appointment status to CANCELLED.
    """
    normalized_caller = normalize_phone(caller_phone)

    try:
        appointment = (
            Appointment.objects.select_for_update()
            .select_related("patient", "doctor")
            .get(id=appointment_id)
        )
    except Appointment.DoesNotExist:
        raise AppointmentNotFound(f"Appointment with id {appointment_id} not found.")

    if appointment.status != Appointment.Status.BOOKED:
        raise AppointmentNotBooked(
            f"Cannot cancel appointment {appointment_id} with status '{appointment.status}'."
        )

    normalized_patient = normalize_phone(appointment.patient.phone)
    if normalized_caller != normalized_patient:
        raise PhoneMismatch("Caller phone does not match appointment patient phone.")

    appointment.status = Appointment.Status.CANCELLED
    appointment.save(update_fields=["status"])
    return appointment


@transaction.atomic
def reschedule_appointment(
    appointment_id: int,
    new_start_time: datetime.datetime | str,
    caller_phone: str,
    doctor_id: int | None = None,
    call: Call | None = None,
) -> Appointment:
    """
    Reschedule an existing appointment to a new slot.

    - Verifies caller's phone matches the appointment's patient phone.
    - Atomic: old appointment is cancelled only if the new booking succeeds.
    """
    normalized_caller = normalize_phone(caller_phone)

    try:
        old_appointment = (
            Appointment.objects.select_for_update()
            .select_related("patient", "doctor")
            .get(id=appointment_id)
        )
    except Appointment.DoesNotExist:
        raise AppointmentNotFound(f"Appointment with id {appointment_id} not found.")

    if old_appointment.status != Appointment.Status.BOOKED:
        raise AppointmentNotBooked(
            f"Cannot reschedule appointment {appointment_id} with status '{old_appointment.status}'."
        )

    normalized_patient = normalize_phone(old_appointment.patient.phone)
    if normalized_caller != normalized_patient:
        raise PhoneMismatch("Caller phone does not match appointment patient phone.")

    target_doctor_id = doctor_id if doctor_id is not None else old_appointment.doctor_id

    # 1. Cancel the old appointment
    old_appointment.status = Appointment.Status.CANCELLED
    old_appointment.save(update_fields=["status"])

    # 2. Book the new appointment (if this raises an exception, the atomic transaction rolls back)
    new_appointment = book_appointment(
        doctor_id=target_doctor_id,
        start_time=new_start_time,
        patient_name=old_appointment.patient.name,
        patient_phone=normalized_caller,
        call=call or old_appointment.call,
    )

    return new_appointment
