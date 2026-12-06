"""Shared test fixtures: real users, doctors and visits in the test database."""
from datetime import date

import pytest
from django.contrib.auth.models import Group, User

from visit_reports import source
from visit_reports.access import ADVISOR_GROUP
from visit_reports.models import Doctor


@pytest.fixture(autouse=True)
def _hosts_and_media(settings, tmp_path):
    settings.ALLOWED_HOSTS = ["testserver"]
    settings.MEDIA_ROOT = tmp_path / "media"


def _advisor(username, first="", last=""):
    u = User.objects.create_user(username, password="pw-12345", first_name=first, last_name=last)
    u.groups.add(Group.objects.get_or_create(name=ADVISOR_GROUP)[0])
    return u


@pytest.fixture
def advisor(db):
    return _advisor("sara", "Sara", "Adel")


@pytest.fixture
def other_advisor(db):
    return _advisor("omar", "Omar", "Khaled")


@pytest.fixture
def manager(db):
    return User.objects.create_user("boss", password="pw-12345", is_staff=True, first_name="Nadia")


@pytest.fixture
def doctors(db):
    return [
        Doctor.objects.create(full_name="Dr. Ahmed Hassan", specialty="Cardiology", institution="Cairo University Hospital"),
        Doctor.objects.create(full_name="Dr. Mona Farouk", specialty="Endocrinology"),
        Doctor.objects.create(full_name="Dr. Karim Nabil", specialty="Internal Medicine", institution="El Salam Clinic"),
    ]


@pytest.fixture
def make_visit(db):
    """make_visit(advisor, [doctor, ...], "note 1", "note 2", when=date) -> visit id (str)."""
    def _make(advisor, doctor_list, *notes, when=date(2026, 11, 24)):
        visit_id, _ = source.create_visit([str(d.pk) for d in doctor_list], str(advisor.pk), when, list(notes))
        return visit_id
    return _make
