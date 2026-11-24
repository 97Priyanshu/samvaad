import datetime
import os
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from clinic.models import ClinicInfo, Doctor, DoctorWorkingHours, Patient

User = get_user_model()


class Command(BaseCommand):
    help = "Seed demo data for Samvaad clinic (idempotent, safe to run repeatedly)."

    def handle(self, *args, **options):
        self.stdout.write("Starting demo data seeding...")

        with transaction.atomic():
            self._seed_superuser()
            self._seed_doctors_and_hours()
            self._seed_clinic_info()
            self._seed_fake_patients()

        self.stdout.write(self.style.SUCCESS("Demo data successfully seeded!"))

    def _seed_superuser(self):
        if not User.objects.filter(is_superuser=True).exists():
            username = (
                os.getenv("DJANGO_SUPERUSER_USERNAME")
                or os.getenv("ADMIN_USERNAME", "admin")
            )
            password = (
                os.getenv("DJANGO_SUPERUSER_PASSWORD")
                or os.getenv("ADMIN_PASSWORD", "admin123")
            )
            email = (
                os.getenv("DJANGO_SUPERUSER_EMAIL")
                or os.getenv("ADMIN_EMAIL", "admin@samvaad.local")
            )
            User.objects.create_superuser(
                username=username,
                email=email,
                password=password,
            )
            self.stdout.write(
                self.style.SUCCESS(f"Created staff superuser: '{username}'")
            )
        else:
            self.stdout.write("Staff superuser already exists, skipping creation.")

    def _seed_doctors_and_hours(self):
        doctors_data = [
            {
                "name": "Rajesh Sharma",
                "specialty": "General Medicine",
                "slot_minutes": 20,
                "is_active": True,
                "hours": [
                    (datetime.time(9, 0), datetime.time(13, 0)),
                    (datetime.time(17, 0), datetime.time(20, 0)),
                ],
            },
            {
                "name": "Priya Nair",
                "specialty": "Pediatrics",
                "slot_minutes": 15,
                "is_active": True,
                "hours": [
                    (datetime.time(10, 0), datetime.time(14, 0)),
                    (datetime.time(16, 0), datetime.time(19, 0)),
                ],
            },
            {
                "name": "Amit Patel",
                "specialty": "Orthopedics",
                "slot_minutes": 30,
                "is_active": True,
                "hours": [
                    (datetime.time(9, 30), datetime.time(13, 30)),
                    (datetime.time(17, 30), datetime.time(20, 30)),
                ],
            },
        ]

        # Monday (0) to Saturday (5)
        weekdays = [0, 1, 2, 3, 4, 5]

        for doc_info in doctors_data:
            doctor, created = Doctor.objects.update_or_create(
                name=doc_info["name"],
                defaults={
                    "specialty": doc_info["specialty"],
                    "slot_minutes": doc_info["slot_minutes"],
                    "is_active": doc_info["is_active"],
                },
            )
            status_text = "Created" if created else "Updated"
            self.stdout.write(f"{status_text} doctor: Dr. {doctor.name} ({doctor.specialty})")

            for weekday in weekdays:
                for start_time, end_time in doc_info["hours"]:
                    DoctorWorkingHours.objects.get_or_create(
                        doctor=doctor,
                        weekday=weekday,
                        start_time=start_time,
                        end_time=end_time,
                    )

    def _seed_clinic_info(self):
        clinic_info_data = [
            {
                "topic": "address",
                "answer_text": "Clinic ka pata: Plot No. 42, Shanti Kunj, Metro Pillar 18 ke paas, Main Road, New Delhi 110001. Landmark: City Mall ke peeche (Sample Fake Address).",
            },
            {
                "topic": "timings",
                "answer_text": "Clinic Somwar se Shanivar subah 9:00 baje se raat 8:00 baje tak khula rehta hai. Ravivar (Sunday) ko clinic band rehta hai.",
            },
            {
                "topic": "fees",
                "answer_text": "General consultation fee doctor ke according Rs. 400 se Rs. 600 tak hai. First follow-up visit 7 dino ke andar bilkul free rehti hai.",
            },
            {
                "topic": "services",
                "answer_text": "Hamare clinic par General Medicine, Pediatrics (Bachhon ke doctor), Orthopedics (Haddiyon ke doctor), Blood Testing Lab, ECG, aur Vaccination ki suvidha uplabdh hai.",
            },
            {
                "topic": "documents",
                "answer_text": "Aap pehle se chal rahi dawaiyon ki parchi (prescription), purani test reports, aur ek valid government photo ID card (Aadhaar/PAN/Driving License) saath lekar aayein.",
            },
            {
                "topic": "parking",
                "answer_text": "Clinic premises ke samne two-wheeler aur four-wheeler dono ke liye free parking uplabdh hai.",
            },
            {
                "topic": "emergency",
                "answer_text": "Kripya dhyan dein: Samvaad voice assistant routine appointments aur general jaankari ke liye hai. Severe emergency, chest pain, saans lene mein takleef ya severe trauma ke mamle mein turant nazdeeki Emergency Room ya 108/112 par call karein.",
            },
            {
                "topic": "payment-methods",
                "answer_text": "Clinic par payment ke liye Cash, UPI (Google Pay, PhonePe, Paytm) aur sabhi major Debit/Credit Cards accept kiye jaate hain.",
            },
            {
                "topic": "cancellation-policy",
                "answer_text": "Aap apni appointment schedule hone se 2 ghante pehle bina kisi charge ke cancel ya reschedule kar sakte hain.",
            },
            {
                "topic": "pharmacy",
                "answer_text": "Clinic ke ground floor par hi 24x7 medical store aur pharmacy uplabdh hai jahan sabhi zaroori dawaiyan uplabdh hain.",
            },
            {
                "topic": "home-sample",
                "answer_text": "Blood tests ke liye home sample collection ki suvidha subah 7:00 baje se available hai. Iske liye aap reception par pehle se book kar sakte hain.",
            },
            {
                "topic": "insurance",
                "answer_text": "Hum sabhi major health insurance TPAs ke through cashless consultation aur claim assistance provide karte hain. TPA desk subah 10 baje se shaam 6 baje tak open rehta hai.",
            },
        ]

        for item in clinic_info_data:
            info, created = ClinicInfo.objects.update_or_create(
                topic=item["topic"],
                defaults={"answer_text": item["answer_text"]},
            )
            action = "Created" if created else "Updated"
            self.stdout.write(f"{action} clinic info: '{info.topic}'")

    def _seed_fake_patients(self):
        demo_patients = [
            {"name": "Demo Patient One", "phone": "+919999900001"},
            {"name": "Demo Patient Two", "phone": "+919999900002"},
            {"name": "Demo Patient Three", "phone": "+919999900003"},
        ]
        for p in demo_patients:
            patient, created = Patient.objects.update_or_create(
                phone=p["phone"],
                defaults={"name": p["name"]},
            )
            action = "Created" if created else "Updated"
            self.stdout.write(f"{action} demo patient: {patient.name} ({patient.phone})")
