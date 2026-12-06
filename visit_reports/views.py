import logging

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import access, doctors as doctor_rules, note_sources, source
from .agent import generate_report
from .forms import CommentForm, DoctorForm, LoginForm, NewVisitForm
from .models import NoteAttachment, VisitReport
from .rendering import header_rows

logger = logging.getLogger(__name__)
PAGE_SIZE = 25
SAVE_ERROR = "Your notes could not be saved. Please try again or contact support."


# ---------------------------------------------------------------- auth

class LoginView(auth_views.LoginView):
    template_name = "visit_reports/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        if not form.cleaned_data.get("remember_me"):
            self.request.session.set_expiry(0)  # expire when the browser closes
        return response


# ---------------------------------------------------------------- helpers

def _get_visit_or_404(visit_id):
    try:
        return source.get_visit(visit_id)
    except source.VisitNotFound as exc:
        raise Http404(str(exc))


def _get_visible_visit(request, visit_id):
    visit = _get_visit_or_404(visit_id)
    if not access.can_view_visit(request.user, visit):
        raise PermissionDenied("You don't have access to this visit.")
    return visit


def _draft_attachments(user, ids):
    """The user's own not-yet-saved attachments among ``ids``."""
    if not ids:
        return NoteAttachment.objects.none()
    return NoteAttachment.objects.filter(pk__in=ids, uploaded_by=user, note__isnull=True)


def _posted_attachment_ids(request):
    raw = request.POST.get("attachment_ids", "")
    return [int(x) for x in raw.split(",") if x.strip().isdigit()]


def _link_attachments(user, ids, visit_id, note_id):
    _draft_attachments(user, ids).update(visit_id=int(visit_id), note_id=int(note_id))


# ---------------------------------------------------------------- dashboard

@login_required
def dashboard(request):
    from . import dashboard as dash
    advisor_id = access.advisor_id_for(request.user)
    if advisor_id is None and not access.is_manager(request.user):
        return render(request, "visit_reports/no_role.html", status=403)
    data = dash.build(request.user, request.GET.get("period", dash.DEFAULT_PERIOD), advisor_id)
    return render(request, "visit_reports/dashboard.html", {**data, "is_advisor_view": advisor_id is not None})


# ---------------------------------------------------------------- visits

@login_required
def visit_list(request):
    user = request.user
    advisor_id = access.advisor_id_for(user)
    if advisor_id is None and not access.is_manager(user):
        return render(request, "visit_reports/no_role.html", status=403)

    q = request.GET.get("q", "")
    try:
        page = max(int(request.GET.get("page", 1)), 1)
    except ValueError:
        page = 1
    visits = source.list_visits(q, limit=PAGE_SIZE + 1, offset=(page - 1) * PAGE_SIZE,
                                advisor_id=advisor_id)  # None = manager, sees everyone
    has_next = len(visits) > PAGE_SIZE
    visits = visits[:PAGE_SIZE]

    latest = {}
    for r in VisitReport.objects.filter(visit_id__in=[v["visit_id"] for v in visits],
                                        status=VisitReport.Status.COMPLETED).order_by("version"):
        latest[str(r.visit_id)] = r
    for v in visits:
        v["latest_report"] = latest.get(v["visit_id"])
    return render(request, "visit_reports/visit_list.html", {
        "visits": visits, "q": q, "page": page, "has_next": has_next,
        "is_advisor_view": advisor_id is not None,
    })


@login_required
def visit_new(request):
    advisor_id = access.advisor_id_for(request.user)
    if advisor_id is None:
        raise PermissionDenied("Only Medical Advisors can log visits.")
    doctors = source.list_doctors()
    # ?doctor=<id> pre-selects a doctor, e.g. one just added via "Add a new doctor".
    preselected = [d for d in request.GET.getlist("doctor") if d]
    form = NewVisitForm(request.POST or None, doctors=doctors, initial={"doctors": preselected})
    if request.method == "POST" and form.is_valid():
        try:
            visit_id, comment_ids = source.create_visit(
                doctor_ids=form.cleaned_data["doctors"],
                advisor_id=advisor_id,
                created_by=request.user,
                visit_date=form.cleaned_data["visit_date"],
                comments=[form.cleaned_data["comment"]],
            )
        except DatabaseError:
            logger.exception("Failed to create visit for advisor %s", advisor_id)
            messages.error(request, SAVE_ERROR)
        else:
            _link_attachments(request.user, form.cleaned_data["attachment_ids"], visit_id, comment_ids[0])
            messages.success(request, "Visit saved. You can add more notes or generate the summary report.")
            return redirect("visit_reports:visit_detail", visit_id=visit_id)
    selected = request.POST.getlist("doctors") if request.method == "POST" else preselected
    return render(request, "visit_reports/visit_new.html", {
        "form": form, "doctors": doctors, "selected_doctors": [str(x) for x in selected],
        "draft_attachments": _draft_attachments(request.user, _posted_attachment_ids(request)),
    })


@login_required
def visit_detail(request, visit_id):
    visit = _get_visible_visit(request, visit_id)
    can_write = access.can_write_visit(request.user, visit)
    form = CommentForm(request.POST or None) if can_write else None

    if request.method == "POST":
        if not can_write:
            raise PermissionDenied("Only the visit's Medical Advisor can add notes.")
        if form.is_valid():
            try:
                comment_id = source.add_comment(visit.visit_id, form.cleaned_data["comment"], created_by=request.user)
            except DatabaseError:
                logger.exception("Failed to add comment to visit %s", visit.visit_id)
                messages.error(request, SAVE_ERROR)
            else:
                _link_attachments(request.user, form.cleaned_data["attachment_ids"], visit.visit_id, comment_id)
                messages.success(request, "Note added to the visit.")
                return redirect("visit_reports:visit_detail", visit_id=visit.visit_id)

    reports = VisitReport.objects.filter(visit_id=visit.visit_id)
    latest = reports.filter(status=VisitReport.Status.COMPLETED).first()
    by_comment = {}
    for att in NoteAttachment.objects.filter(visit_id=int(visit.visit_id), note__isnull=False):
        by_comment.setdefault(str(att.note_id), []).append(att)
    notes = [(c, by_comment.get(c.comment_id, [])) for c in visit.comments]
    return render(request, "visit_reports/visit_detail.html", {
        "visit": visit,
        "notes": notes,
        "draft_attachments": _draft_attachments(request.user, _posted_attachment_ids(request)) if can_write else [],
        "form": form,
        "can_write": can_write,
        "can_generate": access.can_generate(request.user, visit),
        "reports": reports,
        "latest": latest,
        "stale": bool(latest and latest.source_fingerprint != visit.comments_fingerprint),
    })


@login_required
@require_POST
def generate(request, visit_id):
    visit = _get_visible_visit(request, visit_id)
    if not access.can_generate(request.user, visit):
        raise PermissionDenied
    if not visit.comments:
        messages.error(request, "Add at least one note before generating a report.")
        return redirect("visit_reports:visit_detail", visit_id=visit_id)
    report = generate_report(visit_id, user=request.user)
    if report.status == VisitReport.Status.FAILED:
        messages.error(request, f"Report generation failed: {report.error}")
        return redirect("visit_reports:visit_detail", visit_id=visit_id)
    messages.success(request, f"Summary report v{report.version} generated.")
    return redirect("visit_reports:report_detail", pk=report.pk)


# ---------------------------------------------------------------- doctors (managers / admins)

def _require_doctor_admin(user):
    if not access.can_manage_doctors(user):
        raise PermissionDenied("Your account isn't allowed to manage the doctor list.")


@login_required
def doctor_list(request):
    _require_doctor_admin(request.user)
    q = request.GET.get("q", "").strip()
    doctors = source.list_doctors()
    if q:
        key = doctor_rules.name_key(q)
        doctors = [d for d in doctors if key in doctor_rules.name_key(d["doctor_name"])
                   or q.lower() in (d.get("doctor_specialty") or "").lower()
                   or q.lower() in (d.get("institution") or "").lower()]
    return render(request, "visit_reports/doctor_list.html", {"doctors": doctors, "q": q,
                                                               "new_id": request.GET.get("added", "")})


@login_required
def doctor_new(request):
    _require_doctor_admin(request.user)
    existing = source.list_doctors()
    # Opened from "Log a visit": go back there afterwards (only for users who can log visits).
    from_visit = (request.POST.get("from") or request.GET.get("from")) == "visit"         and access.advisor_id_for(request.user) is not None
    # Doctors already ticked on "Log a visit", handed back together with the new one.
    keep = [k for k in (request.POST.getlist("keep") or request.GET.getlist("keep")) if k.isdigit()][:20]
    form = DoctorForm(request.POST or None)
    exact, similar = [], []
    if request.method == "POST" and form.is_valid():
        name = form.cleaned_data["full_name"]
        exact, similar = doctor_rules.find_duplicates(name, existing)
        if exact:
            form.add_error("full_name", "This doctor is already in the list.")
        elif similar and not form.cleaned_data["confirm_different"]:
            form.add_error(None, "Similar doctors already exist. Check the list below. If this is a different "
                                 "doctor, tick the confirmation box and save again.")
        else:
            try:
                doctor_id = source.create_doctor(name, form.cleaned_data["specialty"], form.cleaned_data["institution"],
                                                 created_by=request.user)
            except DatabaseError:
                logger.exception("Failed to add doctor %r", name)
                messages.error(request, "The doctor could not be saved. Please try again.")
            else:
                logger.info("Doctor %s (%r) added by %s", doctor_id, name, request.user)
                if from_visit:
                    messages.success(request, f"{name} was added to the doctor list and selected for this visit.")
                    ids = [k for k in keep if k != str(doctor_id)] + [str(doctor_id)]
                    return redirect(f"{reverse('visit_reports:visit_new')}?" + "&".join(f"doctor={i}" for i in ids))
                messages.success(request, f"{name} was added to the doctor list.")
                return redirect(f"{reverse('visit_reports:doctor_list')}?added={doctor_id}")
    specialties = sorted({d["doctor_specialty"] for d in existing if d.get("doctor_specialty")}, key=str.lower)
    institutions = sorted({d["institution"] for d in existing if d.get("institution")}, key=str.lower)
    return render(request, "visit_reports/doctor_new.html", {
        "form": form, "exact": exact, "similar": similar,
        "specialties": specialties, "institutions": institutions, "from_visit": from_visit, "keep": keep,
    })


# ---------------------------------------------------------------- note sources

@login_required
@require_POST
def note_source_extract(request):
    """Upload a document / recording, return its text as a draft for review.

    JSON in/out (called by the note input widget). The text is NOT saved to the
    database here; that only happens when the advisor submits the note form.
    """
    if access.advisor_id_for(request.user) is None:
        return JsonResponse({"error": "Only Medical Advisors can add notes."}, status=403)
    visit_id = request.POST.get("visit_id", "").strip()
    if visit_id:
        try:
            visit = source.get_visit(visit_id)
        except source.VisitNotFound:
            return JsonResponse({"error": "Visit not found."}, status=404)
        if not access.can_write_visit(request.user, visit):
            return JsonResponse({"error": "You can't add notes to this visit."}, status=403)

    upload = request.FILES.get("file")
    if not upload:
        return JsonResponse({"error": "No file was received."}, status=400)
    try:
        kind = note_sources.classify(upload.name, request.POST.get("kind", ""))
        note_sources.validate_upload(upload, kind)
    except note_sources.NoteSourceError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    att = NoteAttachment.objects.create(
        kind=kind, file=upload, original_name=upload.name[:255],
        content_type=(upload.content_type or "")[:100], size_bytes=upload.size,
        sha256=note_sources.sha256_of(upload), uploaded_by=request.user,
    )
    try:
        if kind == NoteAttachment.Kind.DOCUMENT:
            result = note_sources.extract_document(att.file.path)
        else:
            result = note_sources.transcribe_audio(att.file.path)
    except note_sources.NoteSourceError as exc:
        att.file.delete(save=False)
        att.delete()
        return JsonResponse({"error": str(exc)}, status=400)

    att.extracted_text = result.text
    att.detected_language = result.language
    att.duration_seconds = result.duration_seconds
    att.processing_seconds = result.processing_seconds
    att.save()
    return JsonResponse({
        "id": att.pk, "kind": kind, "name": att.original_name, "text": result.text,
        "warnings": result.warnings, "language": result.language,
        "duration_seconds": result.duration_seconds, "url": reverse("visit_reports:attachment_file", args=[att.pk]),
        "discard_url": reverse("visit_reports:note_source_discard", args=[att.pk]),
    })


@login_required
@require_POST
def note_source_discard(request, pk):
    """Remove a draft upload the advisor decided not to use (saved ones are permanent)."""
    att = get_object_or_404(NoteAttachment, pk=pk, uploaded_by=request.user, note__isnull=True)
    att.file.delete(save=False)
    att.delete()
    return JsonResponse({"ok": True})


@login_required
def attachment_file(request, pk):
    att = get_object_or_404(NoteAttachment, pk=pk)
    if att.is_linked:
        _get_visible_visit(request, att.visit_id)  # same access rules as the visit
    elif att.uploaded_by_id != request.user.pk:
        raise PermissionDenied
    inline = att.kind == NoteAttachment.Kind.AUDIO or att.original_name.lower().endswith(".pdf")
    return FileResponse(att.file.open("rb"), as_attachment=not inline, filename=att.original_name,
                        content_type=att.content_type or None)


# ---------------------------------------------------------------- reports

def _get_visible_report(request, pk, **filters):
    report = get_object_or_404(VisitReport, pk=pk, **filters)
    try:
        visit = source.get_visit(report.visit_id)
    except source.VisitNotFound:
        visit = None
    if visit is not None and access.can_view_visit(request.user, visit):
        return report, visit
    if visit is None and access.is_manager(request.user):
        return report, None
    raise PermissionDenied("You don't have access to this report.")


@login_required
def report_detail(request, pk):
    report, visit = _get_visible_report(request, pk)
    return render(request, "visit_reports/report_detail.html", {
        "report": report,
        "c": report.content,
        "header_rows": header_rows(report),
        "stale": visit is not None and visit.comments_fingerprint != report.source_fingerprint,
    })
