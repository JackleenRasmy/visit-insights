"""Data access for visits, doctors and notes.

Views and the AI agent read visits through ``get_visit`` (which returns a plain,
read-only ``Visit`` snapshot) and write only through the functions below, so the
rules live in one place:

* notes are add-only (see ``models.VisitNote``),
* doctors are add-only from the app,
* a visit has one or more doctors; position 0 is the main doctor.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.utils import timezone

from . import models as m


class VisitNotFound(Exception):
    pass


@dataclass(frozen=True)
class VisitComment:
    comment_id: str
    text: str
    created_at: str | None = None


@dataclass(frozen=True)
class VisitDoctor:
    doctor_id: str
    name: str | None
    specialty: str | None = None
    institution: str | None = None


def _distinct_join(values) -> str | None:
    seen = []
    for v in values:
        if v and v not in seen:
            seen.append(v)
    return ", ".join(seen) or None


@dataclass(frozen=True)
class Visit:
    visit_id: str
    visit_date: str | None
    doctor_id: str | None
    doctor_name: str | None
    doctor_specialty: str | None
    institution: str | None
    advisor_name: str | None
    comments: tuple[VisitComment, ...] = field(default_factory=tuple)
    advisor_id: str | None = None
    # Every doctor in the visit, main doctor first. For a multi-doctor visit the
    # doctor_name / doctor_specialty / institution fields hold the joined values.
    doctors: tuple[VisitDoctor, ...] = field(default_factory=tuple)

    @property
    def is_multi_doctor(self) -> bool:
        return len(self.doctors) > 1

    @property
    def comments_fingerprint(self) -> str:
        """Hash of the notes a report was built from - lets us detect when a
        report is out of date because notes were added."""
        h = hashlib.sha256()
        for c in self.comments:
            h.update(f"{c.comment_id}\x1f{c.text}\x1e".encode("utf-8"))
        return h.hexdigest()

    def header(self) -> dict[str, Any]:
        return {
            "visit_id": self.visit_id,
            "visit_date": self.visit_date,
            "doctor_id": self.doctor_id,
            "doctor_name": self.doctor_name,
            "doctor_specialty": self.doctor_specialty,
            "institution": self.institution,
            "advisor_name": self.advisor_name,
            "doctors": [{"doctor_id": d.doctor_id, "name": d.name, "specialty": d.specialty,
                         "institution": d.institution} for d in self.doctors],
        }


def _user_name(user) -> str | None:
    if user is None:
        return None
    return user.get_full_name() or user.get_username()


def _local_dt(value) -> str | None:
    return timezone.localtime(value).strftime("%Y-%m-%d %H:%M") if value else None


def _as_int(value) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise VisitNotFound(f"Visit {value} not found.")


# ---------------------------------------------------------------- reading

def get_visit(visit_id: str | int) -> Visit:
    try:
        v = m.Visit.objects.select_related("advisor").get(pk=_as_int(visit_id))
    except m.Visit.DoesNotExist:
        raise VisitNotFound(f"Visit {visit_id} not found.")
    doctors = tuple(
        VisitDoctor(str(vd.doctor_id), vd.doctor.full_name or None, vd.doctor.specialty or None,
                    vd.doctor.institution or None)
        for vd in v.visit_doctors.select_related("doctor")
    )
    comments = tuple(
        VisitComment(str(n.pk), n.body.strip(), _local_dt(n.created_at))
        for n in v.notes.all() if n.body and n.body.strip()
    )
    return Visit(
        visit_id=str(v.pk),
        visit_date=v.visit_date.isoformat() if v.visit_date else None,
        doctor_id=doctors[0].doctor_id if doctors else None,
        doctor_name=_distinct_join(d.name for d in doctors),
        doctor_specialty=_distinct_join(d.specialty for d in doctors),
        institution=_distinct_join(d.institution for d in doctors),
        advisor_name=_user_name(v.advisor),
        comments=comments,
        advisor_id=str(v.advisor_id),
        doctors=doctors,
    )


def list_visits(search: str = "", limit: int = 50, offset: int = 0,
                advisor_id: str | None = None) -> list[dict[str, Any]]:
    """Visits for the list pages, newest first. ``advisor_id`` limits to one advisor.
    The search matches any doctor of the visit (and, for managers, the advisor's name)."""
    main = m.VisitDoctor.objects.filter(visit=OuterRef("pk"), position=0)
    qs = m.Visit.objects.select_related("advisor").annotate(
        comment_count=Count("notes", distinct=True),
        doctor_count=Count("visit_doctors", distinct=True),
        main_doctor_name=Subquery(main.values("doctor__full_name")[:1]),
        main_doctor_specialty=Subquery(main.values("doctor__specialty")[:1]),
    )
    if advisor_id is not None:
        qs = qs.filter(advisor_id=_as_int(advisor_id))
    term = (search or "").strip()
    if term:
        match = Q(visit_doctors__doctor__full_name__icontains=term)
        if advisor_id is None:
            match |= (Q(advisor__first_name__icontains=term) | Q(advisor__last_name__icontains=term)
                      | Q(advisor__username__icontains=term))
        qs = qs.filter(pk__in=m.Visit.objects.filter(match).values("pk"))
    rows = []
    for v in qs.order_by("-visit_date", "-id")[offset:offset + limit]:
        rows.append({
            "visit_id": str(v.pk),
            "visit_date": v.visit_date.isoformat() if v.visit_date else None,
            "doctor_name": v.main_doctor_name,
            "doctor_specialty": v.main_doctor_specialty or None,
            "advisor_name": _user_name(v.advisor),
            "comment_count": v.comment_count,
            "doctor_count": max(v.doctor_count, 1),
        })
    return rows


def list_doctors() -> list[dict[str, Any]]:
    return [
        {"doctor_id": str(d.pk), "doctor_name": d.full_name,
         "doctor_specialty": d.specialty or None, "institution": d.institution or None}
        for d in m.Doctor.objects.order_by("full_name")
    ]


# ---------------------------------------------------------------- writing (add-only)

def create_visit(doctor_ids: list[str], advisor_id: str, visit_date: date,
                 comments: list[str], created_by=None) -> tuple[str, list[str]]:
    """Create one visit for one or more doctors plus its first note(s), atomically.
    Returns (visit_id, [note_id, ...])."""
    ids = [int(d) for d in dict.fromkeys(str(x) for x in doctor_ids)]
    if not ids:
        raise ValueError("A visit needs at least one doctor.")
    with transaction.atomic():
        visit = m.Visit.objects.create(advisor_id=_as_int(advisor_id), visit_date=visit_date)
        m.VisitDoctor.objects.bulk_create(
            [m.VisitDoctor(visit=visit, doctor_id=d, position=i) for i, d in enumerate(ids)])
        notes = [m.VisitNote.objects.create(visit=visit, body=text.strip(),
                                            created_by=created_by or visit.advisor)
                 for text in comments]
    return str(visit.pk), [str(n.pk) for n in notes]


def add_comment(visit_id: str, text: str, created_by=None) -> str:
    """Add a note to a visit. Returns the new note id."""
    visit = m.Visit.objects.get(pk=_as_int(visit_id))
    note = m.VisitNote.objects.create(visit=visit, body=text.strip(), created_by=created_by or visit.advisor)
    return str(note.pk)


def create_doctor(full_name: str, specialty: str | None, institution: str | None, created_by=None) -> str:
    """Add a doctor. Returns the new doctor id."""
    d = m.Doctor.objects.create(full_name=full_name.strip(), specialty=(specialty or "").strip(),
                                institution=(institution or "").strip(), created_by=created_by)
    return str(d.pk)
