"""Dashboard: numbers per role, period filter, stable colours and empty state."""
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from visit_reports import dashboard as dash
from visit_reports.models import Doctor

pytestmark = pytest.mark.django_db


@pytest.fixture
def data(advisor, other_advisor, doctors, make_visit):
    today = timezone.localdate()
    make_visit(advisor, [doctors[0], doctors[1]], "Joint meeting.", "Follow-up note.", when=today)
    make_visit(advisor, [doctors[0]], "Second visit to Dr. Hassan.", when=today - timedelta(days=10))
    make_visit(other_advisor, [doctors[2]], "Omar's visit.", when=today - timedelta(days=5))
    make_visit(advisor, [doctors[2]], "An old visit.", when=today - timedelta(days=200))


def test_advisor_sees_only_own_numbers(client, advisor, data):
    client.force_login(advisor)
    r = client.get("/dashboard/?period=30d")
    assert r.status_code == 200
    kpi = r.context["kpi"]
    assert (kpi["visits"], kpi["doctors"], kpi["notes"]) == (2, 2, 3)     # the 200-day-old visit is outside 30 days
    assert r.context["by_advisor"] is None                                # no per-advisor chart for advisors
    rows = {row["label"]: row["value"] for row in r.context["top_doctors"]["rows"]}
    assert rows == {"Dr. Ahmed Hassan": 2, "Dr. Mona Farouk": 1}


def test_manager_sees_everyone_and_advisor_chart(client, manager, data):
    client.force_login(manager)
    r = client.get("/dashboard/?period=all")
    assert r.context["kpi"]["visits"] == 4
    assert {row["label"]: row["value"] for row in r.context["by_advisor"]["rows"]} == {"Sara Adel": 3, "Omar Khaled": 1}
    assert "Visits by Medical Advisor" in r.content.decode()


def test_specialty_colour_does_not_depend_on_period(client, manager, data):
    client.force_login(manager)
    colours = []
    for period in ("30d", "all"):
        legend = client.get(f"/dashboard/?period={period}").context["specialty"]["legend"]
        colours.append({i["label"]: i["color"] for i in legend})
    for name in colours[0]:
        assert colours[0][name] == colours[1][name]


def test_counts_and_geometry_add_up(advisor, data):
    d = dash.build(advisor, "all", str(advisor.pk))
    assert sum(v for _, v in d["timeline_rows"]) == d["kpi"]["visits"] == 3
    assert d["specialty"]["total"] == 3 and sum(s["value"] for s in d["specialty"]["legend"]) == 3
    assert d["note_types"]["total"] == d["kpi"]["notes"] == 4
    assert all(s["path"].startswith("M") for s in d["specialty"]["segments"])


def test_brand_link_and_menu_open_dashboard(client, advisor):
    client.force_login(advisor)
    html = client.get("/visits/new/").content.decode()
    assert 'class="brand" href="/dashboard/"' in html and '>Dashboard</a>' in html


def test_empty_period_and_no_role(client, advisor, db):
    client.force_login(advisor)
    assert "No visits in this period" in client.get("/dashboard/").content.decode()
    client.force_login(User.objects.create_user("nobody", password="pw-12345"))
    assert client.get("/dashboard/").status_code == 403
