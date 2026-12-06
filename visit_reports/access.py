"""Who can see / write what.

* Medical Advisor  = user in the "Medical Advisors" group (Admin → Users → Groups).
  Logs visits and sees / writes only their own visits.
* Manager          = staff or has ``visit_reports.view_all_visits``. Sees every
  visit and report, read-only.
"""
from __future__ import annotations

from django.conf import settings

ADVISOR_GROUP = "Medical Advisors"


def is_advisor(user) -> bool:
    if not getattr(user, "is_authenticated", False):
        return False
    cached = getattr(user, "_is_advisor_cache", None)
    if cached is None:
        cached = user.groups.filter(name=ADVISOR_GROUP).exists()
        user._is_advisor_cache = cached
    return cached


def advisor_id_for(user) -> str | None:
    """The advisor identity used on visits (the user's id), or None if the user isn't an advisor."""
    return str(user.pk) if is_advisor(user) else None


def is_manager(user) -> bool:
    return bool(getattr(user, "is_authenticated", False)) and (
        user.is_staff or user.has_perm("visit_reports.view_all_visits")
    )


def can_view_visit(user, visit) -> bool:
    if is_manager(user):
        return True
    advisor_id = advisor_id_for(user)
    return advisor_id is not None and visit.advisor_id == advisor_id


def can_write_visit(user, visit) -> bool:
    """Only the advisor who owns the visit can add comments / generate reports."""
    advisor_id = advisor_id_for(user)
    return advisor_id is not None and visit.advisor_id == advisor_id


def can_manage_doctors(user) -> bool:
    """Medical Advisors, managers and admins can view the doctor list and add doctors
    (insert-only: existing doctors can't be edited or deleted from the app)."""
    return (advisor_id_for(user) is not None or is_manager(user)
            or bool(getattr(user, "is_superuser", False)))


def can_generate(user, visit) -> bool:
    return can_write_visit(user, visit) or is_manager(user)


def role_label(user) -> str:
    if advisor_id_for(user):
        return "Medical Advisor"
    if is_manager(user):
        return "Manager"
    return "No role assigned"


def initials(user) -> str:
    name = user.get_full_name() or user.get_username()
    parts = [p for p in name.replace(".", " ").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def context(request):
    user = request.user
    data = {
        "brand_name": settings.APP_BRAND_NAME,
        "document_max_mb": settings.DOCUMENT_MAX_MB,
        "audio_max_mb": settings.AUDIO_MAX_MB,
        "audio_max_minutes": settings.AUDIO_MAX_MINUTES,
        "audio_max_seconds": settings.AUDIO_MAX_MINUTES * 60,
    }
    if getattr(user, "is_authenticated", False):
        data.update(
            nav_is_advisor=advisor_id_for(user) is not None,
            nav_is_manager=is_manager(user),
            nav_can_manage_doctors=can_manage_doctors(user),
            nav_role=role_label(user),
            nav_initials=initials(user),
            nav_display_name=user.get_full_name() or user.get_username(),
        )
    return data
