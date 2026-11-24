from django.urls import path
from rest_framework.authtoken.views import obtain_auth_token

from . import views

urlpatterns = [
    # Health check (lightweight uptime ping, no DB, no auth)
    path("health/", views.health_check, name="health_check"),
    # Auth & LiveKit Token
    path("auth/token/", obtain_auth_token, name="api_token_auth"),
    path("livekit-token/", views.LiveKitTokenView.as_view(), name="livekit_token"),
    # Doctors & Slots
    path("doctors/", views.DoctorListView.as_view(), name="doctor_list"),
    path("slots/", views.SlotListView.as_view(), name="slot_list"),
    # Appointments
    path("appointments/", views.AppointmentListCreateView.as_view(), name="appointment_list_create"),
    path(
        "appointments/<int:pk>/cancel/",
        views.AppointmentCancelView.as_view(),
        name="appointment_cancel",
    ),
    path(
        "appointments/<int:pk>/reschedule/",
        views.AppointmentRescheduleView.as_view(),
        name="appointment_reschedule",
    ),
    # Clinic Info
    path("clinic-info/", views.ClinicInfoView.as_view(), name="clinic_info"),
    # Calls (Agent POST upsert, Staff GET list)
    path("calls/", views.CallListUpsertView.as_view(), name="call_list_upsert"),
    # Tickets (Agent POST create, Staff GET list)
    path("tickets/", views.TicketListCreateView.as_view(), name="ticket_list_create"),
    # Tickets (Staff PATCH update)
    path("tickets/<int:pk>/", views.TicketDetailView.as_view(), name="ticket_detail"),
]
