from rest_framework import serializers

from clinic.models import (
    Appointment,
    Call,
    CallTurn,
    ClinicInfo,
    Doctor,
    Patient,
    Ticket,
)


class DoctorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Doctor
        fields = ["id", "name", "specialty", "slot_minutes", "is_active"]


class PatientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Patient
        fields = ["id", "name", "phone"]


class AppointmentSerializer(serializers.ModelSerializer):
    doctor = DoctorSerializer(read_only=True)
    patient = PatientSerializer(read_only=True)

    class Meta:
        model = Appointment
        fields = [
            "id",
            "doctor",
            "patient",
            "start_time",
            "end_time",
            "status",
            "call",
            "created_at",
        ]


class ClinicInfoSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClinicInfo
        fields = ["id", "topic", "answer_text"]


class CallTurnSerializer(serializers.ModelSerializer):
    class Meta:
        model = CallTurn
        fields = [
            "id",
            "role",
            "text",
            "created_at",
            "stt_ms",
            "llm_ttft_ms",
            "tts_ttfb_ms",
            "total_latency_ms",
        ]
        read_only_fields = ["id", "created_at"]


class CallSerializer(serializers.ModelSerializer):
    turns = CallTurnSerializer(many=True, read_only=True)

    class Meta:
        model = Call
        fields = [
            "id",
            "room_name",
            "caller_phone",
            "started_at",
            "ended_at",
            "summary",
            "outcome",
            "sentiment",
            "turns",
        ]


class TicketSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ticket
        fields = [
            "id",
            "call",
            "caller_name",
            "caller_phone",
            "reason",
            "category",
            "priority",
            "status",
            "assigned_to",
            "staff_notes",
            "created_at",
            "closed_at",
        ]
        read_only_fields = ["id", "created_at"]
