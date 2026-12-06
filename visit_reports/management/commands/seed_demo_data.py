"""Fill an empty installation with demo users, doctors and visits.

Safe to run on a database that is in use: it never deletes or changes data.
Users and doctors are created only if missing; sample visits are added only
when there are no visits at all.
"""
from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

from visit_reports import source
from visit_reports.access import ADVISOR_GROUP
from visit_reports.models import Doctor, Visit

DOCTORS = [
    ("Dr. Ahmed Hassan", "Cardiology", "Cairo University Hospital"),
    ("Dr. Mona Farouk", "Endocrinology", ""),
    ("Dr. Karim Nabil", "Internal Medicine", "El Salam Clinic"),
]
# (username, first, last, is_advisor)
USERS = [("sara.adel", "Sara", "Adel", True), ("omar.khaled", "Omar", "Khaled", True),
         ("manager", "Nadia", "Samir", False)]
VISITS = [  # (advisor username, doctor names, date, notes)
    ("sara.adel", ["Dr. Ahmed Hassan"], date(2026, 11, 24), [
        "Discussed Cardiorex 10mg efficacy data from the latest trial. Dr. Hassan was interested in the reduction "
        "of hospital readmissions but concerned about the price for his private-clinic patients.",
        "Left 10 sample packs and the patient leaflet. Agreed to follow up in two weeks with the "
        "pharmacoeconomic study he asked for."]),
    ("sara.adel", ["Dr. Mona Farouk"], date(2026, 11, 26), [
        "Short visit, doctor only had 5 minutes. Introduced Glucobalance XR. She asked about gastrointestinal "
        "side effects compared with metformin IR.",
        "الدكتورة طلبت دراسات عن الأعراض الجانبية وقالت إنها ممكن تجرب الدواء مع المرضى الجدد."]),
    ("omar.khaled", ["Dr. Karim Nabil", "Dr. Ahmed Hassan"], date(2026, 11, 28), [
        "Joint meeting at El Salam Clinic. Dr. Nabil asked for the Cardiorex pricing sheet; "
        "Dr. Hassan shared his experience with elderly patients."]),
]


class Command(BaseCommand):
    help = "Add demo users, doctors and visits (never deletes existing data)."

    def add_arguments(self, parser):
        parser.add_argument("--password", default="Demo@2026", help="Password for NEW demo accounts.")

    def handle(self, *args, password, **opts):
        User = get_user_model()
        group, _ = Group.objects.get_or_create(name=ADVISOR_GROUP)
        for username, first, last, advisor in USERS:
            user, created = User.objects.get_or_create(
                username=username, defaults={"first_name": first, "last_name": last, "is_staff": not advisor})
            if created:
                user.set_password(password)
                user.save()
            if advisor:
                user.groups.add(group)
            state = f"created (password {password})" if created else "already exists, unchanged"
            self.stdout.write(f"  {username:<12} {'Medical Advisor' if advisor else 'Manager':<16} {state}")

        ids = {}
        for name, specialty, institution in DOCTORS:
            d, _ = Doctor.objects.get_or_create(full_name=name, defaults={"specialty": specialty,
                                                                          "institution": institution})
            ids[name] = str(d.pk)

        if Visit.objects.exists():
            self.stdout.write("Visits already exist - no sample visits added.")
        else:
            for username, doctors, when, notes in VISITS:
                advisor = User.objects.get(username=username)
                source.create_visit([ids[n] for n in doctors], str(advisor.pk), when, notes, created_by=advisor)
            self.stdout.write(f"Added {len(VISITS)} sample visits.")
        self.stdout.write(self.style.SUCCESS("Demo data ready."))
