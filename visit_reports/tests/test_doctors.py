import re
"""Doctor list maintenance: managers/admins only, with duplicate protection."""
from unittest import mock

import pytest
from django.contrib.auth.models import User

from visit_reports.doctors import find_duplicates, name_key
from visit_reports.models import Doctor

EXISTING = [
    {"doctor_id": "1", "doctor_name": "Dr. Ahmed Hassan", "doctor_specialty": "Cardiology", "institution": "Cairo University Hospital"},
    {"doctor_id": "2", "doctor_name": "Dr. Mona Farouk", "doctor_specialty": "Endocrinology", "institution": None},
    {"doctor_id": "3", "doctor_name": "د. أحمد حسن", "doctor_specialty": "Cardiology", "institution": None},
]


def test_name_key_ignores_titles_case_spacing_and_arabic_variants():
    assert name_key("Dr.  AHMED   Hassan") == name_key("ahmed hassan") == "ahmed hassan"
    assert name_key("Prof. Dr. Mona Farouk") == "mona farouk"
    assert name_key("الدكتور أحمد حسن") == name_key("د. احمد حسن")


@pytest.mark.parametrize("name,exact_ids,similar_ids", [
    ("ahmed hassan", ["1"], []),
    ("Dr. Ahmed Hasan", [], ["1"]),                 # typo
    ("Dr. Ahmed Mohamed Hassan", [], ["1"]),        # extra middle name
    ("الدكتور احمد حسن", ["3"], []),               # Arabic spelling variant
    ("Dr. Karim Nabil", [], []),                    # genuinely new
])
def test_find_duplicates(name, exact_ids, similar_ids):
    exact, similar = find_duplicates(name, EXISTING)
    assert [d["doctor_id"] for d in exact] == exact_ids
    assert [d["doctor_id"] for d in similar] == similar_ids


# ---------------------------------------------------------------- pages
# (advisor, manager and the "doctors" fixture come from conftest.py)

def test_advisor_can_add_doctor(client, advisor, doctors):
    client.force_login(advisor)
    page = client.get("/doctors/")
    assert page.status_code == 200 and "Dr. Karim Nabil" in page.content.decode()
    assert 'href="/doctors/"' in page.content.decode().split("<main")[0]   # "Doctors" link in the nav
    r = client.post("/doctors/new/", {"full_name": "  Dr. Laila   Mansour ", "specialty": "Pediatrics"})
    new = Doctor.objects.get(full_name="Dr. Laila Mansour")
    assert r.status_code == 302 and r["Location"] == f"/doctors/?added={new.pk}"
    assert (new.specialty, new.institution, new.created_by) == ("Pediatrics", "", advisor)


def test_add_doctor_from_log_a_visit_keeps_selection(client, advisor, doctors):
    client.force_login(advisor)
    assert "Add a new doctor" in client.get("/visits/new/").content.decode()
    keep = str(doctors[0].pk)   # already ticked on "Log a visit" before adding a new doctor
    r = client.post("/doctors/new/", {"full_name": "Dr. Laila Mansour", "specialty": "Pediatrics",
                                      "from": "visit", "keep": [keep]})
    new = Doctor.objects.get(full_name="Dr. Laila Mansour")
    assert r.status_code == 302 and r["Location"] == f"/visits/new/?doctor={keep}&doctor={new.pk}"
    html = client.get(r["Location"]).content.decode()
    assert f'value="{new.pk}" data-name="Dr. Laila Mansour" checked' in html
    assert f'value="{keep}" data-name="Dr. Ahmed Hassan" checked' in html


def test_manager_adds_new_doctor(client, manager, doctors):
    client.force_login(manager)
    r = client.post("/doctors/new/", {"full_name": "Dr. Sherif Kamal", "specialty": "Internal Medicine",
                                      "institution": "El Salam Clinic"})
    assert r.status_code == 302 and Doctor.objects.filter(full_name="Dr. Sherif Kamal", institution="El Salam Clinic").exists()


def test_exact_duplicate_is_blocked(client, manager, doctors):
    client.force_login(manager)
    r = client.post("/doctors/new/", {"full_name": "dr ahmed hassan", "specialty": "Cardiology",
                                      "confirm_different": "on"})
    assert r.status_code == 200 and "already in the list" in r.content.decode()
    assert Doctor.objects.filter(full_name__iexact="dr ahmed hassan").count() == 0


def test_similar_doctor_needs_confirmation(client, manager, doctors):
    client.force_login(manager)
    data = {"full_name": "Dr. Ahmed Hasan", "specialty": "Cardiology"}
    html = client.post("/doctors/new/", data).content.decode()
    assert "Possible duplicates" in html and "Dr. Ahmed Hassan" in html
    assert not Doctor.objects.filter(full_name="Dr. Ahmed Hasan").exists()
    assert client.post("/doctors/new/", {**data, "confirm_different": "on"}).status_code == 302
    assert Doctor.objects.filter(full_name="Dr. Ahmed Hasan").exists()


def test_user_without_role_cannot_manage_doctors(client, db):
    from django.contrib.auth.models import User
    client.force_login(User.objects.create_user("nobody", password="pw-12345"))
    assert client.get("/doctors/").status_code == 403
    assert client.post("/doctors/new/", {"full_name": "Dr. New", "specialty": "X"}).status_code == 403
    assert not Doctor.objects.filter(full_name="Dr. New").exists()
