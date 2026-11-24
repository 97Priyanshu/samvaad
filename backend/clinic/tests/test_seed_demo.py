from django.contrib.auth import get_user_model
from django.core.management import call_command
import pytest

from clinic.models import ClinicInfo, Doctor, DoctorWorkingHours, Patient

User = get_user_model()


@pytest.mark.django_db
class TestSeedDemoCommand:
    def test_seed_demo_creates_data_idempotently(self):
        # 1. Run seed_demo
        call_command("seed_demo")

        # Verify doctors
        doctors = Doctor.objects.all()
        assert doctors.count() >= 3
        doctor_names = {d.name for d in doctors}
        assert "Rajesh Sharma" in doctor_names
        assert "Priya Nair" in doctor_names
        assert "Amit Patel" in doctor_names

        # Verify Monday-Saturday working hours exist for Rajesh Sharma
        doc = Doctor.objects.get(name="Rajesh Sharma")
        weekdays = set(doc.working_hours.values_list("weekday", flat=True))
        assert weekdays == {0, 1, 2, 3, 4, 5}

        # Verify 10-12 ClinicInfo entries exist in Hinglish/Hindi
        clinic_infos = ClinicInfo.objects.all()
        assert clinic_infos.count() >= 10
        topics = set(clinic_infos.values_list("topic", flat=True))
        assert "address" in topics
        assert "timings" in topics
        assert "fees" in topics
        assert "services" in topics
        assert "emergency" in topics

        # Verify staff superuser exists
        assert User.objects.filter(is_superuser=True).exists()

        # Verify fake demo patients exist
        demo_patients = Patient.objects.filter(phone__startswith="+91999990000")
        assert demo_patients.count() == 3
        patient_names = {p.name for p in demo_patients}
        assert "Demo Patient One" in patient_names
        assert "Demo Patient Two" in patient_names
        assert "Demo Patient Three" in patient_names

        # 2. Run seed_demo a second time to ensure it is safe and idempotent
        call_command("seed_demo")

        # Counts should remain identical
        assert Doctor.objects.filter(name__in=["Rajesh Sharma", "Priya Nair", "Amit Patel"]).count() == 3
        assert ClinicInfo.objects.filter(topic__in=topics).count() == len(topics)
        assert Patient.objects.filter(phone__startswith="+91999990000").count() == 3

    def test_seed_superuser_respects_django_superuser_env(self, monkeypatch):
        # Clear existing users
        User.objects.all().delete()
        monkeypatch.setenv("DJANGO_SUPERUSER_USERNAME", "custom_staff")
        monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", "custom_pass_123")
        monkeypatch.setenv("DJANGO_SUPERUSER_EMAIL", "custom_staff@clinic.local")

        call_command("seed_demo")

        user = User.objects.get(username="custom_staff")
        assert user.is_superuser is True
        assert user.email == "custom_staff@clinic.local"
        assert user.check_password("custom_pass_123")
