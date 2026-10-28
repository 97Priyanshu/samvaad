from django.contrib import admin
from .models import (
    Appointment,
    Call,
    CallTurn,
    ClinicInfo,
    Doctor,
    DoctorWorkingHours,
    Patient,
    Ticket,
)


@admin.register(Doctor)
class DoctorAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "specialty", "slot_minutes", "is_active")
    list_filter = ("is_active", "specialty")
    search_fields = ("name", "specialty")


@admin.register(DoctorWorkingHours)
class DoctorWorkingHoursAdmin(admin.ModelAdmin):
    list_display = ("id", "doctor", "weekday", "start_time", "end_time")
    list_filter = ("weekday", "doctor")
    search_fields = ("doctor__name",)
    list_select_related = ("doctor",)


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "phone")
    search_fields = ("name", "phone")


class CallTurnInline(admin.TabularInline):
    model = CallTurn
    extra = 0
    readonly_fields = ("created_at",)
    fields = (
        "role",
        "text",
        "stt_ms",
        "llm_ttft_ms",
        "tts_ttfb_ms",
        "total_latency_ms",
        "created_at",
    )
    can_delete = True


@admin.register(Call)
class CallAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "room_name",
        "caller_phone",
        "outcome",
        "sentiment",
        "started_at",
        "ended_at",
    )
    list_filter = ("outcome", "started_at")
    search_fields = ("room_name", "caller_phone", "summary")
    inlines = [CallTurnInline]


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "doctor",
        "patient",
        "start_time",
        "end_time",
        "status",
        "call",
        "created_at",
    )
    list_filter = ("status", "doctor", "start_time")
    search_fields = ("doctor__name", "patient__name", "patient__phone")
    list_select_related = ("doctor", "patient", "call")


@admin.register(ClinicInfo)
class ClinicInfoAdmin(admin.ModelAdmin):
    list_display = ("id", "topic", "answer_text")
    search_fields = ("topic", "answer_text")


@admin.register(CallTurn)
class CallTurnAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "call",
        "role",
        "created_at",
        "stt_ms",
        "llm_ttft_ms",
        "tts_ttfb_ms",
        "total_latency_ms",
    )
    list_filter = ("role", "created_at")
    search_fields = ("call__room_name", "text")
    list_select_related = ("call",)


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "category",
        "priority",
        "status",
        "caller_name",
        "caller_phone",
        "assigned_to",
        "created_at",
        "closed_at",
    )
    list_filter = ("status", "priority", "category", "created_at", "assigned_to")
    search_fields = ("caller_name", "caller_phone", "reason", "staff_notes")
    list_editable = ("status", "priority")
    list_select_related = ("call", "assigned_to")
