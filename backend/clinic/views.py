import datetime
from django.http import JsonResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from clinic.models import (
    Appointment,
    Call,
    CallTurn,
    ClinicInfo,
    Doctor,
    Ticket,
)
from clinic.permissions import HasAgentKey
from clinic.serializers import (
    AppointmentSerializer,
    CallSerializer,
    ClinicInfoSerializer,
    DoctorSerializer,
    TicketSerializer,
)
from clinic.services.availability import get_available_slots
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
from clinic.services.phone import InvalidPhone, normalize_phone


class DoctorListView(APIView):
    permission_classes = [HasAgentKey]

    def get(self, request):
        doctors = Doctor.objects.filter(is_active=True).order_by("name")
        return Response(DoctorSerializer(doctors, many=True).data, status=status.HTTP_200_OK)


class SlotListView(APIView):
    permission_classes = [HasAgentKey]

    def get(self, request):
        doctor_param = request.query_params.get("doctor")
        date_param = request.query_params.get("date")

        if not doctor_param or not date_param:
            return Response(
                {
                    "error": "missing_params",
                    "detail": "doctor and date query parameters are required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            if doctor_param.isdigit():
                doctor = Doctor.objects.get(id=int(doctor_param))
            else:
                doctor = Doctor.objects.get(name__iexact=doctor_param.strip())
        except Doctor.DoesNotExist:
            return Response(
                {"error": "doctor_not_found", "detail": f"Doctor '{doctor_param}' not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            target_date = datetime.date.fromisoformat(date_param)
        except ValueError:
            return Response(
                {"error": "invalid_date", "detail": "Invalid date format. Use YYYY-MM-DD."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        slots = get_available_slots(doctor, target_date)
        return Response(
            {
                "doctor_id": doctor.id,
                "doctor_name": doctor.name,
                "date": date_param,
                "slots": [s.isoformat() for s in slots],
            },
            status=status.HTTP_200_OK,
        )


class AppointmentListCreateView(APIView):
    permission_classes = [HasAgentKey]

    def get(self, request):
        phone_param = request.query_params.get("phone")
        if not phone_param:
            return Response(
                {"error": "missing_phone", "detail": "phone query parameter is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            normalized = normalize_phone(phone_param)
        except InvalidPhone as exc:
            return Response(
                {"error": "invalid_phone", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        upcoming_appts = (
            Appointment.objects.filter(
                patient__phone=normalized,
                start_time__gte=now,
                status=Appointment.Status.BOOKED,
            )
            .select_related("doctor", "patient", "call")
            .order_by("start_time")
        )
        return Response(
            AppointmentSerializer(upcoming_appts, many=True).data,
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        doctor_id = request.data.get("doctor_id")
        start_time = request.data.get("start_time")
        patient_name = request.data.get("patient_name")
        patient_phone = request.data.get("patient_phone")
        call_id = request.data.get("call_id")
        room_name = request.data.get("room_name")

        if not all([doctor_id, start_time, patient_name, patient_phone]):
            return Response(
                {
                    "error": "missing_fields",
                    "detail": "doctor_id, start_time, patient_name, and patient_phone are required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        call = None
        if call_id:
            call = Call.objects.filter(id=call_id).first()
        elif room_name:
            call = Call.objects.filter(room_name=room_name).first()

        try:
            appt = book_appointment(
                doctor_id=doctor_id,
                start_time=start_time,
                patient_name=patient_name,
                patient_phone=patient_phone,
                call=call,
            )
        except SlotUnavailable as exc:
            return Response(
                {"error": "slot_unavailable", "detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        except InvalidSlot as exc:
            return Response(
                {"error": "invalid_slot", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except DoctorNotFound as exc:
            return Response(
                {"error": "doctor_not_found", "detail": str(exc)},
                status=status.HTTP_404_NOT_FOUND,
            )
        except DoctorInactive as exc:
            return Response(
                {"error": "doctor_inactive", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except InvalidPhone as exc:
            return Response(
                {"error": "invalid_phone", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(AppointmentSerializer(appt).data, status=status.HTTP_201_CREATED)


class AppointmentCancelView(APIView):
    permission_classes = [HasAgentKey]

    def post(self, request, pk):
        caller_phone = request.data.get("caller_phone")
        if not caller_phone:
            return Response(
                {"error": "missing_caller_phone", "detail": "caller_phone is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            appt = cancel_appointment(appointment_id=pk, caller_phone=caller_phone)
        except AppointmentNotFound as exc:
            return Response(
                {"error": "appointment_not_found", "detail": str(exc)},
                status=status.HTTP_404_NOT_FOUND,
            )
        except AppointmentNotBooked as exc:
            return Response(
                {"error": "appointment_not_booked", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except PhoneMismatch as exc:
            return Response(
                {"error": "phone_mismatch", "detail": str(exc)},
                status=status.HTTP_403_FORBIDDEN,
            )
        except InvalidPhone as exc:
            return Response(
                {"error": "invalid_phone", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(AppointmentSerializer(appt).data, status=status.HTTP_200_OK)


class AppointmentRescheduleView(APIView):
    permission_classes = [HasAgentKey]

    def post(self, request, pk):
        new_start_time = request.data.get("new_start_time")
        caller_phone = request.data.get("caller_phone")
        doctor_id = request.data.get("doctor_id")

        if not new_start_time or not caller_phone:
            return Response(
                {
                    "error": "missing_fields",
                    "detail": "new_start_time and caller_phone are required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            new_appt = reschedule_appointment(
                appointment_id=pk,
                new_start_time=new_start_time,
                caller_phone=caller_phone,
                doctor_id=doctor_id,
            )
        except AppointmentNotFound as exc:
            return Response(
                {"error": "appointment_not_found", "detail": str(exc)},
                status=status.HTTP_404_NOT_FOUND,
            )
        except AppointmentNotBooked as exc:
            return Response(
                {"error": "appointment_not_booked", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except PhoneMismatch as exc:
            return Response(
                {"error": "phone_mismatch", "detail": str(exc)},
                status=status.HTTP_403_FORBIDDEN,
            )
        except SlotUnavailable as exc:
            return Response(
                {"error": "slot_unavailable", "detail": str(exc)},
                status=status.HTTP_409_CONFLICT,
            )
        except InvalidSlot as exc:
            return Response(
                {"error": "invalid_slot", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except DoctorNotFound as exc:
            return Response(
                {"error": "doctor_not_found", "detail": str(exc)},
                status=status.HTTP_404_NOT_FOUND,
            )
        except DoctorInactive as exc:
            return Response(
                {"error": "doctor_inactive", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except InvalidPhone as exc:
            return Response(
                {"error": "invalid_phone", "detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(AppointmentSerializer(new_appt).data, status=status.HTTP_200_OK)


class ClinicInfoView(APIView):
    permission_classes = [HasAgentKey]

    def get(self, request):
        topic = request.query_params.get("topic")
        if topic:
            info = ClinicInfo.objects.filter(topic=topic.strip()).first()
            if not info:
                return Response(
                    {"error": "topic_not_found", "detail": f"Clinic info for topic '{topic}' not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            return Response(ClinicInfoSerializer(info).data, status=status.HTTP_200_OK)

        infos = ClinicInfo.objects.all().order_by("topic")
        return Response(ClinicInfoSerializer(infos, many=True).data, status=status.HTTP_200_OK)


class CallListUpsertView(APIView):
    def get_permissions(self):
        if self.request.method == "GET":
            return [IsAdminUser()]
        return [HasAgentKey()]

    def get(self, request):
        calls = Call.objects.prefetch_related("turns").all().order_by("-started_at")
        return Response(CallSerializer(calls, many=True).data, status=status.HTTP_200_OK)

    def post(self, request):
        room_name = request.data.get("room_name")
        if not room_name:
            return Response(
                {"error": "missing_room_name", "detail": "room_name is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        defaults = {}
        if "caller_phone" in request.data:
            phone_val = request.data.get("caller_phone", "")
            try:
                defaults["caller_phone"] = normalize_phone(phone_val)
            except Exception:
                defaults["caller_phone"] = phone_val
        if "started_at" in request.data:
            defaults["started_at"] = request.data["started_at"]
        if "ended_at" in request.data:
            defaults["ended_at"] = request.data["ended_at"]
        if "summary" in request.data:
            defaults["summary"] = request.data["summary"]
        if "outcome" in request.data:
            defaults["outcome"] = request.data["outcome"]
        if "sentiment" in request.data:
            defaults["sentiment"] = request.data["sentiment"]

        call, created = Call.objects.get_or_create(room_name=room_name, defaults=defaults)
        if not created and defaults:
            for attr, val in defaults.items():
                setattr(call, attr, val)
            call.save()

        # Append turns if provided
        turns_data = request.data.get("turns", [])
        if isinstance(turns_data, list):
            for turn in turns_data:
                CallTurn.objects.create(
                    call=call,
                    role=turn.get("role", CallTurn.Role.USER),
                    text=turn.get("text", ""),
                    stt_ms=turn.get("stt_ms"),
                    llm_ttft_ms=turn.get("llm_ttft_ms"),
                    tts_ttfb_ms=turn.get("tts_ttfb_ms"),
                    total_latency_ms=turn.get("total_latency_ms"),
                )

        status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return Response(CallSerializer(call).data, status=status_code)


class TicketListCreateView(APIView):
    def get_permissions(self):
        if self.request.method == "GET":
            return [IsAdminUser()]
        return [HasAgentKey()]

    def get(self, request):
        tickets = (
            Ticket.objects.select_related("call", "assigned_to")
            .all()
            .order_by("-created_at")
        )
        return Response(TicketSerializer(tickets, many=True).data, status=status.HTTP_200_OK)

    def post(self, request):
        reason = request.data.get("reason")
        if not reason:
            return Response(
                {"error": "missing_reason", "detail": "reason is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        caller_name = request.data.get("caller_name", "")
        caller_phone = request.data.get("caller_phone", "")
        if caller_phone:
            try:
                caller_phone = normalize_phone(caller_phone)
            except Exception:
                pass

        category = request.data.get("category", Ticket.Category.OTHER)
        priority = request.data.get("priority", Ticket.Priority.NORMAL)

        call = None
        call_id = request.data.get("call_id")
        room_name = request.data.get("room_name")
        if call_id:
            call = Call.objects.filter(id=call_id).first()
        elif room_name:
            call = Call.objects.filter(room_name=room_name).first()

        ticket = Ticket.objects.create(
            call=call,
            caller_name=caller_name,
            caller_phone=caller_phone,
            reason=reason,
            category=category,
            priority=priority,
            status=Ticket.Status.OPEN,
        )
        return Response(TicketSerializer(ticket).data, status=status.HTTP_201_CREATED)


class TicketDetailView(APIView):
    permission_classes = [IsAdminUser]

    def patch(self, request, pk):
        try:
            ticket = Ticket.objects.get(id=pk)
        except Ticket.DoesNotExist:
            return Response(
                {"error": "ticket_not_found", "detail": f"Ticket with id {pk} not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = TicketSerializer(ticket, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        # Set closed_at if closing ticket
        new_status = request.data.get("status")
        if new_status == Ticket.Status.CLOSED and not ticket.closed_at and "closed_at" not in request.data:
            serializer.save(closed_at=timezone.now())
        else:
            serializer.save()

        return Response(serializer.data, status=status.HTTP_200_OK)


class LiveKitTokenThrottle(AnonRateThrottle):
    scope = "livekit_token"
    rate = "30/minute"


class LiveKitTokenView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LiveKitTokenThrottle]

    def post(self, request):
        from clinic.services.livekit import (
            LiveKitConfigError,
            create_livekit_room_token,
        )

        participant_identity = (
            request.data.get("identity") if isinstance(request.data, dict) else None
        )
        participant_name = (
            request.data.get("name") if isinstance(request.data, dict) else None
        )

        try:
            data = create_livekit_room_token(
                participant_identity=participant_identity,
                participant_name=participant_name,
            )
        except LiveKitConfigError as exc:
            return Response(
                {"error": "livekit_config_error", "detail": str(exc)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(data, status=status.HTTP_200_OK)


def health_check(request):
    """
    Lightweight GET /api/health/ endpoint that does not touch the database.
    Used for uptime pinging (e.g. Render spin-up or external pingers).
    """
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    return JsonResponse({"status": "ok"})


