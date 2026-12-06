"""One-time move from the separate demo "CRM" database into the app database.

* Creates the "Medical Advisors" group and adds every user that had an
  AdvisorProfile (the old link to a CRM advisor record).
* Copies doctors, visits, visit doctors and notes from demo_source.sqlite3,
  keeping their ID numbers so existing reports and uploaded files stay linked.

Skipped when the old file is missing (fresh install) and on test databases.
"""
import sqlite3
from pathlib import Path

from django.conf import settings
from django.db import migrations

ADVISOR_GROUP = "Medical Advisors"


def _is_test_db(connection):
    name = str(connection.settings_dict.get("NAME") or "")
    return "memorydb" in name or ":memory:" in name or Path(name).name.startswith("test_")


def forwards(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    AdvisorProfile = apps.get_model("visit_reports", "AdvisorProfile")
    Doctor = apps.get_model("visit_reports", "Doctor")
    Visit = apps.get_model("visit_reports", "Visit")
    VisitDoctor = apps.get_model("visit_reports", "VisitDoctor")
    VisitNote = apps.get_model("visit_reports", "VisitNote")

    group, _ = Group.objects.get_or_create(name=ADVISOR_GROUP)
    advisor_user = {}  # old CRM advisor id -> user
    for profile in AdvisorProfile.objects.select_related("user"):
        profile.user.groups.add(group)
        advisor_user[str(profile.advisor_id)] = profile.user

    legacy = Path(settings.BASE_DIR) / "demo_source.sqlite3"
    if not legacy.exists() or _is_test_db(schema_editor.connection):
        return

    con = sqlite3.connect(legacy)
    con.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}

        for r in con.execute("SELECT id, full_name, specialty, institution FROM doctors"):
            Doctor.objects.update_or_create(id=r["id"], defaults={
                "full_name": r["full_name"] or "", "specialty": r["specialty"] or "",
                "institution": r["institution"] or ""})

        names = {str(r["id"]): r["full_name"] for r in con.execute("SELECT id, full_name FROM medical_advisors")}
        for r in con.execute("SELECT id, doctor_id, advisor_id, visit_date FROM visits ORDER BY id"):
            key = str(r["advisor_id"])
            user = advisor_user.get(key)
            if user is None:  # advisor never linked to a login: keep the record with an inactive account
                full = (names.get(key) or f"Advisor {key}").split()
                user, _ = User.objects.get_or_create(username=f"advisor-{key}", defaults={
                    "first_name": full[0], "last_name": " ".join(full[1:]), "is_active": False})
                user.groups.add(group)
                advisor_user[key] = user
            visit, _ = Visit.objects.update_or_create(id=r["id"], defaults={
                "advisor": user, "visit_date": r["visit_date"]})
            links = []
            if "visit_doctors" in tables:
                links = [(d["doctor_id"], d["position"]) for d in con.execute(
                    "SELECT doctor_id, position FROM visit_doctors WHERE visit_id = ? ORDER BY position",
                    (r["id"],))]
            if not links and r["doctor_id"] is not None:
                links = [(r["doctor_id"], 0)]
            for doctor_id, position in links:
                VisitDoctor.objects.get_or_create(visit=visit, doctor_id=doctor_id, defaults={"position": position})

        for r in con.execute("SELECT id, visit_id, body, created_at FROM visit_comments ORDER BY id"):
            if VisitNote.objects.filter(id=r["id"]).exists():
                continue
            note = VisitNote(id=r["id"], visit_id=r["visit_id"], body=r["body"] or "",
                             created_by=advisor_user.get(str(Visit.objects.get(id=r["visit_id"]).advisor_id)))
            note.save()
            if r["created_at"]:  # keep the original timestamp (auto_now_add sets "now" on insert)
                from datetime import datetime
                from django.utils import timezone
                ts = datetime.fromisoformat(str(r["created_at"]).strip())
                if timezone.is_naive(ts):
                    ts = timezone.make_aware(ts)
                VisitNote.objects.filter(id=note.id).update(created_at=ts)
    finally:
        con.close()

    # keep auto-increment counters ahead of the imported ids (needed on PostgreSQL)
    with schema_editor.connection.cursor() as cur:
        for sql in schema_editor.connection.ops.sequence_reset_sql(
                __import__("django.core.management.color", fromlist=["no_style"]).no_style(),
                [Doctor, Visit, VisitDoctor, VisitNote]):
            cur.execute(sql)


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("visit_reports", "0004_single_db_models"),
    ]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
