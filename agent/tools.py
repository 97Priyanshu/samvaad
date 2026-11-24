"""Function tools for the Samvaad Voice Receptionist Agent.

Provides strongly-typed tools decorated with @function_tool for LiveKit Agents (v1.8.9+):
1. get_doctors: Active doctors and specialties directory
2. get_available_slots: Available appointment slots for a doctor on a date
3. book_appointment: Books an appointment after caller confirmation
4. get_upcoming_appointments: Looks up upcoming appointments for a phone number
5. cancel_appointment: Cancels an appointment after caller confirmation
6. reschedule_appointment: Reschedules an appointment after caller confirmation
7. get_clinic_info: Clinic FAQs and knowledge (address, timings, fees, etc.)
8. create_ticket: Creates a staff escalation or callback ticket

Note: sync_call is an internal session lifecycle function, NOT an LLM tool.

Rules enforced:
- Single ClinicClient instance reused across all tool calls in a session.
- Clean docstrings written specifically for LLM understanding.
- Short, voice-friendly outputs (at most 5 slots, formatted time + ISO string).
- Complete exception catching: SlotUnavailable, PermissionDenied, ValidationFailed,
  NotFound, BackendUnavailable. Tools never raise out into the call.
- Read-back confirmation enforcement on write actions (confirmed: bool).
- Room name automatically attached from LiveKit session/job context.
- Phone numbers passed as-is (normalization handled by backend).
- Logging restricted to tool name, duration, and status (no PII or credentials).
"""

from __future__ import annotations

import asyncio
from datetime import datetime
import inspect
import logging
import random
import time
from typing import Any

from livekit.agents import RunContext, function_tool

from clinic_client import (
    BackendUnavailable,
    ClinicClient,
    ClinicClientError,
    NotFound,
    PermissionDenied,
    SlotUnavailable,
    ValidationFailed,
)
from config import get_config

logger = logging.getLogger("samvaad.tools")

# Short Hindi filler phrases spoken immediately when slow tools start to avoid silence
FILLER_PHRASES: tuple[str, ...] = (
    "एक सेकंड, मैं देखता हूँ।",
    "जी, मैं अभी चेक करता हूँ।",
    "एक पल रुकिए, मैं देखता हूँ।",
    "जी, एक सेकंड दीजिए।",
)

_last_filler_phrase: str | None = None


def get_next_filler_phrase(last_phrase: str | None = None) -> str:
    """Pick a short Hindi filler phrase ensuring it does not repeat the previous one."""
    global _last_filler_phrase
    avoid = last_phrase if last_phrase is not None else _last_filler_phrase
    candidates = [p for p in FILLER_PHRASES if p != avoid]
    if not candidates:
        candidates = list(FILLER_PHRASES)
    chosen = random.choice(candidates)
    if last_phrase is None:
        _last_filler_phrase = chosen
    return chosen


def maybe_speak_filler(
    context: RunContext | None = None,
    fallback_agent: Any = None,
) -> str | None:
    """Trigger a non-blocking spoken filler phrase if enabled and not already spoken.

    Ensures filler is:
    - spoken right away when a slow tool starts
    - not spoken twice in the same turn/speech
    - not blocking the tool execution
    - optional via TOOL_FILLER_ENABLED config setting (default true)
    """
    try:
        cfg = get_config()
        if not getattr(cfg, "TOOL_FILLER_ENABLED", True):
            return None
    except Exception:
        pass

    session = None
    if context is not None:
        session = getattr(context, "session", None)
    if session is None and fallback_agent is not None:
        session = getattr(fallback_agent, "session", None)

    if session is None or not hasattr(session, "say"):
        return None

    # Check if filler was already spoken in this speech/turn
    speech_handle = getattr(context, "speech_handle", None) if context is not None else None
    speech_id = getattr(speech_handle, "id", None) if speech_handle is not None else None

    last_speech_id = getattr(session, "_last_filler_speech_id", None)
    if (
        isinstance(speech_id, str)
        and isinstance(last_speech_id, str)
        and last_speech_id == speech_id
    ):
        return None

    if getattr(session, "_filler_spoken_this_turn", None) is True:
        return None

    if context is not None and getattr(context, "_filler_spoken", None) is True:
        return None

    phrase = get_next_filler_phrase()
    try:
        # Mark as spoken before calling say to prevent race conditions
        setattr(session, "_filler_spoken_this_turn", True)
        if isinstance(speech_id, str):
            setattr(session, "_last_filler_speech_id", speech_id)
        if context is not None:
            setattr(context, "_filler_spoken", True)
        setattr(session, "_filler_active", True)

        res = session.say(phrase, allow_interruptions=True, add_to_chat_ctx=False)

        def _on_filler_done(handle: Any = None) -> None:
            setattr(session, "_filler_active", False)

        if hasattr(res, "add_done_callback"):
            res.add_done_callback(_on_filler_done)
        elif inspect.iscoroutine(res):
            async def _wrap_coro() -> None:
                try:
                    await res
                finally:
                    _on_filler_done()

            asyncio.create_task(_wrap_coro())
        else:
            _on_filler_done()

        logger.info("Spoke filler phrase for slow tool: '%s'", phrase)
        return phrase
    except Exception as exc:
        logger.debug("Failed to speak filler (ignored): %s", exc)
        setattr(session, "_filler_active", False)
        return None


def format_slot_time(iso_str: str) -> str:
    """Format an ISO 8601 datetime string into a voice-friendly 12-hour time string.

    Examples:
        '2027-01-04T09:00:00+05:30' -> '9:00 AM'
        '2027-01-04T10:30:00Z' -> '10:30 AM'
    """
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%I:%M %p").lstrip("0")
    except Exception:
        return iso_str


def format_appointment_datetime(iso_str: str) -> str:
    """Format an ISO 8601 datetime into a voice-friendly date and time string."""
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%d %b %Y at %I:%M %p").lstrip("0")
    except Exception:
        return iso_str


def _extract_room_name(context: RunContext | None = None, fallback_agent: Any = None) -> str | None:
    """Safely extract the LiveKit room name from agent instance, RunContext, or JobContext."""
    if fallback_agent is not None:
        val = getattr(fallback_agent, "room_name", None)
        if isinstance(val, str) and val:
            return val

    if context is not None:
        try:
            session = getattr(context, "session", None)
            if session is not None:
                room_io = getattr(session, "room_io", None)
                if room_io is not None and getattr(room_io, "room", None) is not None:
                    name = getattr(room_io.room, "name", None)
                    if isinstance(name, str):
                        return name
                if hasattr(session, "room") and session.room is not None:
                    name = getattr(session.room, "name", None)
                    if isinstance(name, str):
                        return name
        except Exception:
            pass

    try:
        from livekit.agents import get_job_context

        job_ctx = get_job_context(required=False)
        if job_ctx is not None and getattr(job_ctx, "room", None) is not None:
            name = getattr(job_ctx.room, "name", None)
            if isinstance(name, str):
                return name
    except Exception:
        pass

    return None


def _extract_call_logger(context: RunContext | None = None, fallback_agent: Any = None) -> Any:
    """Safely extract the CallLogger instance from agent instance or RunContext."""
    if fallback_agent is not None:
        val = getattr(fallback_agent, "call_logger", None)
        if val is not None:
            return val

    if context is not None:
        try:
            session = getattr(context, "session", None)
            if session is not None:
                val = getattr(session, "call_logger", None)
                if val is not None:
                    return val
        except Exception:
            pass

    return None


class ClinicToolsMixin:
    """Mixin class providing the 8 voice receptionist function tools for an Agent subclass.

    Expects `self.client` to provide an initialized `ClinicClient` instance.
    """

    client: ClinicClient
    call_logger: Any | None = None

    # ------------------------------------------------------------------------
    # 1. Doctor Directory
    # ------------------------------------------------------------------------

    @function_tool
    async def get_doctors(
        self,
        context: RunContext = None,
    ) -> str:
        """Get the list of active doctors and their specialties at Samvaad clinic.

        Use this tool when a caller asks about available doctors, clinic specialties,
        or wants to choose a doctor for an appointment.
        """
        start_time = time.perf_counter()
        tool_name = "get_doctors"
        cl = _extract_call_logger(context, fallback_agent=self)
        try:
            doctors = await self.client.get_doctors()
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.info("Tool %s succeeded in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("get_doctors", success=True)
            if not doctors:
                return "No active doctors are currently registered at the clinic."
            lines = [f"- Dr. {d.name} ({d.specialty}, Doctor ID: {d.id})" for d in doctors]
            return "Active doctors at the clinic:\n" + "\n".join(lines)
        except BackendUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_doctors", success=False)
            return (
                "The clinic system is temporarily unavailable. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket so our staff can assist you?"
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_doctors", success=False)
            return (
                "An unexpected error occurred while retrieving doctors. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket so our staff can assist you?"
            )

    # ------------------------------------------------------------------------
    # 2. Check Available Slots
    # ------------------------------------------------------------------------

    @function_tool
    async def get_available_slots(
        self,
        doctor_id: int,
        date: str,
        context: RunContext = None,
    ) -> str:
        """Fetch available appointment time slots for a specific doctor on a given date.

        Use this tool when a caller wants to know available times or schedule an appointment.

        Args:
            doctor_id: The unique ID of the doctor (obtained from get_doctors).
            date: The appointment date in YYYY-MM-DD format (e.g. '2027-01-04').
        """
        start_time = time.perf_counter()
        tool_name = "get_available_slots"
        maybe_speak_filler(context, fallback_agent=self)
        cl = _extract_call_logger(context, fallback_agent=self)
        try:
            slots = await self.client.get_available_slots(doctor_id=doctor_id, date=date)
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.info("Tool %s succeeded in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("get_available_slots", success=True)
            if not slots:
                return (
                    f"No available slots for Doctor ID {doctor_id} on {date}. "
                    "Please ask the caller to try another date or another doctor."
                )

            # Return at most 5 slots with plain string time and exact ISO value for booking
            formatted = []
            for s in slots[:5]:
                time_str = format_slot_time(s)
                formatted.append(f"- {time_str} (ISO: {s})")

            return (
                f"Available slots on {date} (showing {len(formatted)} of {len(slots)}):\n"
                + "\n".join(formatted)
            )
        except NotFound as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_available_slots", success=False)
            return f"Doctor with ID {doctor_id} was not found. Please verify the doctor ID."
        except ValidationFailed as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_available_slots", success=False)
            return f"Invalid request: {exc.message}"
        except BackendUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_available_slots", success=False)
            return (
                "The clinic system is temporarily unavailable. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket so our staff can assist you?"
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_available_slots", success=False)
            return (
                "An unexpected error occurred while fetching slots. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket?"
            )

    # ------------------------------------------------------------------------
    # 3. Book Appointment
    # ------------------------------------------------------------------------

    @function_tool
    async def book_appointment(
        self,
        doctor_id: int,
        start_time: str,
        patient_name: str,
        patient_phone: str,
        confirmed: bool,
        context: RunContext = None,
    ) -> str:
        """Book a doctor appointment for a patient after caller confirmation.

        CRITICAL: Set confirmed=True ONLY after reading back the full details
        (patient name, phone, doctor, date and time) to the caller and receiving
        their explicit 'yes' or confirmation. If confirmed is False, this tool
        will not book and will ask you to seek confirmation first.

        Args:
            doctor_id: The unique ID of the doctor.
            start_time: The exact ISO 8601 start time string of the slot (must match the ISO value from get_available_slots).
            patient_name: The full name of the patient.
            patient_phone: The patient or caller phone number as spoken by caller.
            confirmed: Must be True ONLY after caller explicitly said yes to the read-back confirmation.
        """
        start_time_perf = time.perf_counter()
        tool_name = "book_appointment"
        cl = _extract_call_logger(context, fallback_agent=self)

        if not confirmed:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.info("Tool %s awaiting caller confirmation in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("book_appointment", success=False, phone=patient_phone)
            return (
                "Appointment not booked. Please read back the details (Patient: "
                f"{patient_name}, Doctor ID: {doctor_id}, Time: {start_time}) to the caller "
                "and ask for explicit confirmation before calling this tool with confirmed=True."
            )

        maybe_speak_filler(context, fallback_agent=self)
        try:
            room_name = _extract_room_name(context, fallback_agent=self)
            appt = await self.client.book_appointment(
                doctor_id=doctor_id,
                start_time=start_time,
                patient_name=patient_name,
                patient_phone=patient_phone,
                room_name=room_name,
            )
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.info("Tool %s succeeded in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("book_appointment", success=True, phone=patient_phone)

            dt_str = format_appointment_datetime(appt.start_time)
            return (
                f"Appointment successfully booked! Appointment ID: {appt.id}, "
                f"Patient: {appt.patient.name}, Doctor: Dr. {appt.doctor.name}, Date/Time: {dt_str}."
            )
        except SlotUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("book_appointment", success=False, phone=patient_phone)
            return (
                "That slot is no longer available. Please offer the caller other available slots "
                "by checking get_available_slots."
            )
        except NotFound as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("book_appointment", success=False, phone=patient_phone)
            return f"Doctor with ID {doctor_id} was not found. Please verify the doctor ID."
        except ValidationFailed as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("book_appointment", success=False, phone=patient_phone)
            return f"Booking failed due to validation error: {exc.message}"
        except PermissionDenied as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("book_appointment", success=False, phone=patient_phone)
            return "Permission denied while booking appointment."
        except BackendUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("book_appointment", success=False, phone=patient_phone)
            return (
                "The clinic system is temporarily unavailable. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket so our staff can assist you with booking?"
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("book_appointment", success=False, phone=patient_phone)
            return (
                "An unexpected error occurred while booking. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket for staff assistance?"
            )

    # ------------------------------------------------------------------------
    # 4. Lookup Upcoming Appointments
    # ------------------------------------------------------------------------

    @function_tool
    async def get_upcoming_appointments(
        self,
        phone: str,
        context: RunContext = None,
    ) -> str:
        """Look up upcoming booked appointments for a patient using their phone number.

        Use this tool when a caller wants to check, cancel, or reschedule an existing appointment.

        Args:
            phone: The caller's phone number as provided by the caller.
        """
        start_time = time.perf_counter()
        tool_name = "get_upcoming_appointments"
        cl = _extract_call_logger(context, fallback_agent=self)
        try:
            appts = await self.client.get_upcoming_appointments(phone=phone)
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.info("Tool %s succeeded in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("get_upcoming_appointments", success=True, phone=phone)
            if not appts:
                return "No upcoming appointments found for this phone number."

            lines = []
            for a in appts[:5]:
                dt_str = format_appointment_datetime(a.start_time)
                lines.append(
                    f"- Appointment ID {a.id}: Dr. {a.doctor.name} ({a.doctor.specialty}), "
                    f"Date/Time: {dt_str}, Patient: {a.patient.name}"
                )

            return f"Upcoming appointments ({len(lines)} found):\n" + "\n".join(lines)
        except ValidationFailed as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_upcoming_appointments", success=False, phone=phone)
            return f"Invalid phone number: {exc.message}"
        except NotFound as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_upcoming_appointments", success=False, phone=phone)
            return "No appointments found."
        except PermissionDenied as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_upcoming_appointments", success=False, phone=phone)
            return "Permission denied while looking up appointments."
        except BackendUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_upcoming_appointments", success=False, phone=phone)
            return (
                "The clinic system is temporarily unavailable. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket so our staff can assist you?"
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_upcoming_appointments", success=False, phone=phone)
            return (
                "An unexpected error occurred while looking up appointments. "
                "Would you like me to create a callback ticket?"
            )

    # ------------------------------------------------------------------------
    # 5. Cancel Appointment
    # ------------------------------------------------------------------------

    @function_tool
    async def cancel_appointment(
        self,
        appointment_id: int,
        caller_phone: str,
        confirmed: bool,
        context: RunContext = None,
    ) -> str:
        """Cancel an existing appointment after verifying the caller's phone number.

        CRITICAL: Set confirmed=True ONLY after reading back the appointment ID
        and details to the caller and receiving their explicit 'yes' or confirmation.
        If confirmed is False, this tool will not cancel and will ask you to seek
        confirmation first.

        Args:
            appointment_id: The ID of the appointment to cancel.
            caller_phone: The caller's phone number to verify authorization.
            confirmed: Must be True ONLY after caller explicitly said yes to the cancellation confirmation.
        """
        start_time_perf = time.perf_counter()
        tool_name = "cancel_appointment"
        cl = _extract_call_logger(context, fallback_agent=self)

        if not confirmed:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.info("Tool %s awaiting caller confirmation in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("cancel_appointment", success=False, phone=caller_phone)
            return (
                f"Appointment {appointment_id} not cancelled. Please read back the details of "
                f"appointment {appointment_id} to the caller and ask for explicit confirmation "
                "before calling this tool with confirmed=True."
            )

        maybe_speak_filler(context, fallback_agent=self)
        try:
            appt = await self.client.cancel_appointment(
                appointment_id=appointment_id,
                caller_phone=caller_phone,
            )
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.info("Tool %s succeeded in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("cancel_appointment", success=True, phone=caller_phone)
            return f"Appointment {appointment_id} has been successfully cancelled."
        except NotFound as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("cancel_appointment", success=False, phone=caller_phone)
            return f"Appointment with ID {appointment_id} was not found."
        except PermissionDenied as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("cancel_appointment", success=False, phone=caller_phone)
            return (
                "Cancellation failed: The caller phone number did not match the phone number "
                "registered for this appointment."
            )
        except ValidationFailed as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("cancel_appointment", success=False, phone=caller_phone)
            return f"Cancellation failed: {exc.message}"
        except BackendUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("cancel_appointment", success=False, phone=caller_phone)
            return (
                "The clinic system is temporarily unavailable. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket so our staff can cancel this for you?"
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("cancel_appointment", success=False, phone=caller_phone)
            return (
                "An unexpected error occurred while cancelling the appointment. "
                "Would you like me to create a callback ticket?"
            )

    # ------------------------------------------------------------------------
    # 6. Reschedule Appointment
    # ------------------------------------------------------------------------

    @function_tool
    async def reschedule_appointment(
        self,
        appointment_id: int,
        new_start_time: str,
        caller_phone: str,
        confirmed: bool,
        doctor_id: int | None = None,
        context: RunContext = None,
    ) -> str:
        """Reschedule an existing appointment to a new date and time slot.

        CRITICAL: Set confirmed=True ONLY after reading back the new slot details
        to the caller and receiving their explicit 'yes' or confirmation.
        If confirmed is False, this tool will not reschedule and will ask you to seek
        confirmation first.

        Args:
            appointment_id: The ID of the appointment to reschedule.
            new_start_time: The exact ISO 8601 start time for the new slot (from get_available_slots).
            caller_phone: The caller's phone number to verify authorization.
            confirmed: Must be True ONLY after caller explicitly said yes to the reschedule confirmation.
            doctor_id: Optional new doctor ID if changing the doctor.
        """
        start_time_perf = time.perf_counter()
        tool_name = "reschedule_appointment"
        cl = _extract_call_logger(context, fallback_agent=self)

        if not confirmed:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.info("Tool %s awaiting caller confirmation in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("reschedule_appointment", success=False, phone=caller_phone)
            return (
                f"Appointment {appointment_id} not rescheduled. Please read back the new details "
                f"(New Time: {new_start_time}) to the caller and ask for explicit confirmation "
                "before calling this tool with confirmed=True."
            )

        maybe_speak_filler(context, fallback_agent=self)
        try:
            appt = await self.client.reschedule_appointment(
                appointment_id=appointment_id,
                new_start_time=new_start_time,
                caller_phone=caller_phone,
                doctor_id=doctor_id,
            )
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.info("Tool %s succeeded in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("reschedule_appointment", success=True, phone=caller_phone)

            dt_str = format_appointment_datetime(appt.start_time)
            return (
                f"Appointment {appointment_id} has been successfully rescheduled to {dt_str} "
                f"with Dr. {appt.doctor.name}."
            )
        except SlotUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("reschedule_appointment", success=False, phone=caller_phone)
            return (
                "The requested new slot is already booked and no longer available. "
                "Please offer the caller other available slots."
            )
        except PermissionDenied as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("reschedule_appointment", success=False, phone=caller_phone)
            return (
                "Rescheduling failed: The caller phone number did not match the phone number "
                "on the appointment."
            )
        except NotFound as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("reschedule_appointment", success=False, phone=caller_phone)
            return f"Appointment with ID {appointment_id} was not found."
        except ValidationFailed as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("reschedule_appointment", success=False, phone=caller_phone)
            return f"Rescheduling failed: {exc.message}"
        except BackendUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("reschedule_appointment", success=False, phone=caller_phone)
            return (
                "The clinic system is temporarily unavailable. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket so our staff can assist you with rescheduling?"
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time_perf) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("reschedule_appointment", success=False, phone=caller_phone)
            return (
                "An unexpected error occurred while rescheduling the appointment. "
                "Would you like me to create a callback ticket?"
            )

    # ------------------------------------------------------------------------
    # 7. Clinic Knowledge / FAQ Lookup
    # ------------------------------------------------------------------------

    @function_tool
    async def get_clinic_info(
        self,
        topic: str = "",
        context: RunContext = None,
    ) -> str:
        """Look up clinic information and FAQs.

        Topics include: 'address', 'timings', 'fees', 'services', 'parking',
        'emergency', 'payment-methods', 'pharmacy', 'insurance'.
        Leave topic empty to retrieve general clinic information topics.

        Args:
            topic: The clinic topic slug (e.g., 'address', 'timings', 'fees'). Leave empty for general info.
        """
        start_time = time.perf_counter()
        tool_name = "get_clinic_info"
        cl = _extract_call_logger(context, fallback_agent=self)
        clean_topic = topic.strip() if topic else None
        try:
            info = await self.client.get_clinic_info(topic=clean_topic)
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.info("Tool %s succeeded in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result("get_clinic_info", success=True)
            if isinstance(info, list):
                if not info:
                    return "No clinic information is currently available."
                lines = [f"- {item.topic}: {item.answer_text}" for item in info[:5]]
                return "Clinic information:\n" + "\n".join(lines)
            else:
                return f"{info.topic.title()}: {info.answer_text}"
        except NotFound as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_clinic_info", success=False)
            return (
                f"Information on '{topic}' was not found. You can ask about address, timings, "
                "fees, services, parking, emergency, payment methods, pharmacy, or insurance."
            )
        except ValidationFailed as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_clinic_info", success=False)
            return f"Could not retrieve clinic information: {exc.message}"
        except BackendUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_clinic_info", success=False)
            return (
                "The clinic information service is temporarily unavailable. I apologize for the inconvenience. "
                "Would you like me to create a callback ticket so our staff can assist you?"
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result("get_clinic_info", success=False)
            return (
                "An unexpected error occurred while retrieving clinic information. "
                "Would you like me to create a callback ticket?"
            )

    # ------------------------------------------------------------------------
    # 8. Create Escalation / Support Ticket
    # ------------------------------------------------------------------------

    @function_tool
    async def create_ticket(
        self,
        reason: str,
        caller_name: str = "",
        caller_phone: str = "",
        category: str = "HUMAN_REQUESTED",
        priority: str = "NORMAL",
        context: RunContext = None,
    ) -> str:
        """Create a staff escalation or callback ticket.

        Use this tool when the caller requests a human staff member, in case of
        a medical emergency, when a complaint is voiced, or when an error occurs.

        Args:
            reason: Why the ticket is being created (e.g. caller requested human, emergency, complaint).
            caller_name: Name of the caller or patient, if known.
            caller_phone: Phone number of the caller, if known.
            category: Category: HUMAN_REQUESTED, EMERGENCY, COMPLAINT, UNANSWERED, or OTHER.
            priority: Priority level: LOW, NORMAL, or URGENT.
        """
        start_time = time.perf_counter()
        tool_name = "create_ticket"
        cl = _extract_call_logger(context, fallback_agent=self)
        try:
            room_name = _extract_room_name(context, fallback_agent=self)
            ticket = await self.client.create_ticket(
                reason=reason,
                caller_name=caller_name,
                caller_phone=caller_phone,
                category=category,
                priority=priority,
                room_name=room_name,
            )
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.info("Tool %s succeeded in %.1f ms", tool_name, duration_ms)
            if cl is not None:
                cl.record_tool_result(
                    "create_ticket",
                    success=True,
                    phone=caller_phone,
                    category=category,
                    priority=priority,
                )
            return (
                f"Support ticket #{ticket.id} created successfully. Our clinic staff will follow up shortly."
            )
        except ValidationFailed as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result(
                    "create_ticket",
                    success=False,
                    phone=caller_phone,
                    category=category,
                    priority=priority,
                )
            return f"Failed to create ticket: {exc.message}"
        except BackendUnavailable as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result(
                    "create_ticket",
                    success=False,
                    phone=caller_phone,
                    category=category,
                    priority=priority,
                )
            return (
                "The ticket system is temporarily unavailable. I apologize for the inconvenience. "
                "Please call back or reach out to clinic staff directly."
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.warning("Tool %s failed in %.1f ms: %s", tool_name, duration_ms, type(exc).__name__)
            if cl is not None:
                cl.record_tool_result(
                    "create_ticket",
                    success=False,
                    phone=caller_phone,
                    category=category,
                    priority=priority,
                )
            return (
                "An unexpected error occurred while creating a ticket. "
                "Please call back or reach out to clinic staff directly."
            )


class ClinicTools(ClinicToolsMixin):
    """Standalone container for clinic tools with an attached or lazily initialized ClinicClient."""

    def __init__(
        self,
        client: ClinicClient | None = None,
        call_logger: Any | None = None,
    ) -> None:
        self._client = client
        self.call_logger = call_logger

    @property
    def client(self) -> ClinicClient:
        if self._client is None:
            self._client = ClinicClient()
        return self._client

    @client.setter
    def client(self, value: ClinicClient) -> None:
        self._client = value

    @property
    def client(self) -> ClinicClient:
        if self._client is None:
            self._client = ClinicClient()
        return self._client

    @client.setter
    def client(self, value: ClinicClient) -> None:
        self._client = value


__all__ = [
    "ClinicTools",
    "ClinicToolsMixin",
    "FILLER_PHRASES",
    "format_appointment_datetime",
    "format_slot_time",
    "get_next_filler_phrase",
    "maybe_speak_filler",
]

