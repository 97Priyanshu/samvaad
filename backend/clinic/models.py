from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class Doctor(models.Model):
    name = models.CharField(max_length=150)
    specialty = models.CharField(max_length=150)
    slot_minutes = models.PositiveIntegerField(default=20)
    is_active = models.BooleanField(default=True, db_index=True)

    def __str__(self):
        return f"Dr. {self.name} ({self.specialty})"


class DoctorWorkingHours(models.Model):
    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    doctor = models.ForeignKey(
        Doctor, on_delete=models.CASCADE, related_name="working_hours"
    )
    weekday = models.IntegerField(
        choices=Weekday.choices,
        validators=[MinValueValidator(0), MaxValueValidator(6)],
    )
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        verbose_name = "Doctor Working Hours"
        verbose_name_plural = "Doctor Working Hours"
        ordering = ["doctor", "weekday", "start_time"]
        indexes = [
            models.Index(fields=["doctor", "weekday"]),
        ]

    def __str__(self):
        return f"{self.doctor.name} - {self.get_weekday_display()} ({self.start_time.strftime('%H:%M')} - {self.end_time.strftime('%H:%M')})"


class Patient(models.Model):
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=32, unique=True, db_index=True)

    def __str__(self):
        return f"{self.name} ({self.phone})"


class Call(models.Model):
    class Outcome(models.TextChoices):
        BOOKED = "BOOKED", "Booked"
        RESCHEDULED = "RESCHEDULED", "Rescheduled"
        CANCELLED = "CANCELLED", "Cancelled"
        INFO = "INFO", "Info"
        HANDOFF = "HANDOFF", "Handoff"
        EMERGENCY = "EMERGENCY", "Emergency"
        OTHER = "OTHER", "Other"

    room_name = models.CharField(max_length=255, unique=True)
    caller_phone = models.CharField(max_length=32, blank=True, default="")
    started_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)
    summary = models.TextField(blank=True, default="")
    outcome = models.CharField(
        max_length=32,
        choices=Outcome.choices,
        default=Outcome.OTHER,
    )
    sentiment = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["-started_at"]),
        ]

    def __str__(self):
        return f"Call {self.room_name} ({self.outcome})"


class Appointment(models.Model):
    class Status(models.TextChoices):
        BOOKED = "BOOKED", "Booked"
        CANCELLED = "CANCELLED", "Cancelled"
        COMPLETED = "COMPLETED", "Completed"
        NO_SHOW = "NO_SHOW", "No Show"

    doctor = models.ForeignKey(
        Doctor, on_delete=models.CASCADE, related_name="appointments"
    )
    patient = models.ForeignKey(
        Patient, on_delete=models.CASCADE, related_name="appointments"
    )
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.BOOKED,
    )
    call = models.ForeignKey(
        Call,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="appointments",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_time"]
        constraints = [
            models.UniqueConstraint(
                fields=["doctor", "start_time"],
                condition=models.Q(status="BOOKED"),
                name="unique_doctor_start_time_booked",
            )
        ]
        indexes = [
            models.Index(fields=["doctor", "status", "start_time"]),
            models.Index(fields=["patient", "status", "start_time"]),
        ]

    def __str__(self):
        return f"{self.doctor.name} - {self.patient.name} at {self.start_time} ({self.status})"


class ClinicInfo(models.Model):
    topic = models.SlugField(max_length=150, unique=True)
    answer_text = models.TextField()

    class Meta:
        verbose_name = "Clinic Info"
        verbose_name_plural = "Clinic Info"
        ordering = ["topic"]

    def __str__(self):
        return self.topic


class CallTurn(models.Model):
    class Role(models.TextChoices):
        USER = "user", "User"
        AGENT = "agent", "Agent"
        TOOL = "tool", "Tool"

    call = models.ForeignKey(
        Call, on_delete=models.CASCADE, related_name="turns"
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    stt_ms = models.IntegerField(null=True, blank=True)
    llm_ttft_ms = models.IntegerField(null=True, blank=True)
    tts_ttfb_ms = models.IntegerField(null=True, blank=True)
    total_latency_ms = models.IntegerField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Turn {self.id} ({self.role}) - {self.call.room_name}"


class Ticket(models.Model):
    class Category(models.TextChoices):
        HUMAN_REQUESTED = "HUMAN_REQUESTED", "Human Requested"
        EMERGENCY = "EMERGENCY", "Emergency"
        COMPLAINT = "COMPLAINT", "Complaint"
        UNANSWERED = "UNANSWERED", "Unanswered"
        OTHER = "OTHER", "Other"

    class Priority(models.TextChoices):
        LOW = "LOW", "Low"
        NORMAL = "NORMAL", "Normal"
        URGENT = "URGENT", "Urgent"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        IN_PROGRESS = "IN_PROGRESS", "In Progress"
        CLOSED = "CLOSED", "Closed"

    call = models.ForeignKey(
        Call,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tickets",
    )
    caller_name = models.CharField(max_length=150, blank=True, default="")
    caller_phone = models.CharField(max_length=32, blank=True, default="")
    reason = models.TextField()
    category = models.CharField(
        max_length=32,
        choices=Category.choices,
        default=Category.OTHER,
    )
    priority = models.CharField(
        max_length=20,
        choices=Priority.choices,
        default=Priority.NORMAL,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.OPEN,
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_tickets",
    )
    staff_notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "priority", "-created_at"]),
        ]

    def __str__(self):
        return f"Ticket #{self.id} - {self.category} ({self.status})"
