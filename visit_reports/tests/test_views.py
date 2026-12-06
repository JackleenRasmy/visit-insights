"""Pages: sign-in, logging visits (one or several doctors), notes and access control."""
from datetime import date

import pytest
from django.contrib.auth.models import User

from visit_reports import source
from visit_reports.models import Visit, VisitDoctor, VisitNote, VisitReport
from visit_reports.source import Visit as VisitSnapshot, VisitComment, VisitDoctor as DoctorSnapshot

pytestmark = pytest.mark.django_db


def test_login_page_and_redirects(client, advisor):
    assert client.get("/").status_code == 302
    assert "Welcome back" in client.get("/login/").content.decode()
    bad = client.post("/login/", {"username": "sara", "password": "nope"})
    assert "Incorrect username or password" in bad.content.decode()
    ok = client.post("/login/", {"username": "sara", "password": "pw-12345"})
    assert ok.status_code == 302 and client.session.get_expire_at_browser_close()


def test_advisor_logs_visit_for_one_doctor(client, advisor, doctors):
    client.force_login(advisor)
    r = client.post("/visits/new/", {"doctors": [str(doctors[0].pk)], "visit_date": "2026-11-30",
                                     "comment": "Discussed product X with the doctor."})
    visit = Visit.objects.get()
    assert r.status_code == 302 and r["Location"] == f"/visits/{visit.pk}/"
    assert visit.advisor == advisor and visit.visit_date == date(2026, 11, 30)
    assert list(visit.visit_doctors.values_list("doctor_id", "position")) == [(doctors[0].pk, 0)]
    note = visit.notes.get()
    assert note.body == "Discussed product X with the doctor." and note.created_by == advisor


def test_one_shared_visit_with_several_doctors(client, advisor, doctors):
    client.force_login(advisor)
    ids = [str(doctors[2].pk), str(doctors[0].pk), str(doctors[2].pk)]
    client.post("/visits/new/", {"doctors": ids, "visit_date": "2026-11-30", "comment": "Group meeting about product X."})
    visit = Visit.objects.get()   # exactly one visit
    assert list(visit.visit_doctors.values_list("doctor_id", flat=True)) == [doctors[2].pk, doctors[0].pk]
    html = client.get(f"/visits/{visit.pk}/").content.decode()
    assert "2 doctors" in html and "Dr. Karim Nabil" in html and "Dr. Ahmed Hassan" in html


def test_new_visit_validation_keeps_selection(client, advisor, doctors):
    client.force_login(advisor)
    html = client.post("/visits/new/", {"visit_date": "2026-11-30", "comment": "Notes without a doctor."}).content.decode()
    assert "Select at least one doctor." in html
    picked = [str(doctors[1].pk), str(doctors[2].pk)]
    html = client.post("/visits/new/", {"doctors": picked, "visit_date": "2999-01-01", "comment": "short"}).content.decode()
    assert "cannot be in the future" in html and "at least 10" in html
    assert f'value="{doctors[1].pk}" data-name="Dr. Mona Farouk" checked' in html
    assert f'value="{doctors[0].pk}" data-name="Dr. Ahmed Hassan" checked' not in html
    assert not Visit.objects.exists()


def test_owner_adds_note(client, advisor, doctors, make_visit):
    visit_id = make_visit(advisor, [doctors[0]], "First note about the visit.")
    client.force_login(advisor)
    r = client.post(f"/visits/{visit_id}/", {"comment": "Doctor asked for the study."})
    assert r.status_code == 302
    assert list(VisitNote.objects.filter(visit_id=visit_id).values_list("body", flat=True)) == [
        "First note about the visit.", "Doctor asked for the study."]


def test_notes_are_permanent(advisor, doctors, make_visit):
    from visit_reports.models import ImmutableRecordError
    note = VisitNote.objects.get(visit_id=make_visit(advisor, [doctors[0]], "Original text of the note."))
    note.body = "Changed"
    with pytest.raises(ImmutableRecordError):
        note.save()
    with pytest.raises(ImmutableRecordError):
        note.delete()
    assert VisitNote.objects.get(pk=note.pk).body == "Original text of the note."


def test_other_advisor_cannot_view_or_write(client, advisor, other_advisor, doctors, make_visit):
    visit_id = make_visit(other_advisor, [doctors[0]], "Omar's private notes.")
    client.force_login(advisor)
    assert client.get(f"/visits/{visit_id}/").status_code == 403
    assert client.post(f"/visits/{visit_id}/", {"comment": "Trying to write here"}).status_code == 403
    assert VisitNote.objects.filter(visit_id=visit_id).count() == 1
    assert f"Visit {visit_id}" not in client.get("/").content.decode()   # not in Sara's list


def test_manager_reads_everything_but_cannot_write(client, advisor, manager, doctors, make_visit):
    visit_id = make_visit(advisor, [doctors[0]], "Sara's notes.")
    client.force_login(manager)
    r = client.get(f"/visits/{visit_id}/")
    assert r.status_code == 200 and "Add a note" not in r.content.decode()
    assert f"Visit {visit_id}" in client.get("/").content.decode()
    assert client.post(f"/visits/{visit_id}/", {"comment": "Manager writing a note"}).status_code == 403
    assert client.get("/visits/new/").status_code == 403


def test_visit_list_search_matches_any_doctor(client, advisor, doctors, make_visit):
    shared = make_visit(advisor, [doctors[0], doctors[1]], "Joint meeting.", when=date(2026, 11, 2))
    solo = make_visit(advisor, [doctors[2]], "Solo visit.", when=date(2026, 11, 1))
    client.force_login(advisor)
    html = client.get("/?q=Farouk").content.decode()
    assert f"Visit {shared}" in html and f"Visit {solo}" not in html and "+1 more" in html
    rows = source.list_visits(advisor_id=str(advisor.pk))
    assert [r["visit_id"] for r in rows] == [shared, solo]
    assert rows[0]["doctor_name"] == "Dr. Ahmed Hassan" and rows[0]["doctor_count"] == 2 and rows[0]["comment_count"] == 1


def test_user_without_role_sees_setup_message(client, db):
    client.force_login(User.objects.create_user("nobody", password="pw-12345"))
    r = client.get("/")
    assert r.status_code == 403 and "doesn't have a role" in r.content.decode()


def test_multi_doctor_prompt_and_report_header():
    from visit_reports.agent.prompts import build_messages
    from visit_reports.rendering import header_rows
    docs = (DoctorSnapshot("1", "Dr. Ahmed Hassan", "Cardiology", "Cairo University Hospital"),
            DoctorSnapshot("2", "Dr. Mona Farouk", "Endocrinology", None))
    v = VisitSnapshot("120", "2026-12-06", "1", "Dr. Ahmed Hassan, Dr. Mona Farouk", "Cardiology, Endocrinology",
                      "Cairo University Hospital", "Sara", (VisitComment("1", "Met both doctors."),),
                      advisor_id="1", doctors=docs)
    prompt = build_messages(v)[1]["content"]
    assert "Doctors present (2): Dr. Ahmed Hassan (Cardiology, Cairo University Hospital); Dr. Mona Farouk (Endocrinology)" in prompt
    labels = dict(header_rows(VisitReport(visit_header=v.header())))
    assert labels["Doctors"] == "Dr. Ahmed Hassan, Dr. Mona Farouk" and labels["Specialties"] == "Cardiology, Endocrinology"
