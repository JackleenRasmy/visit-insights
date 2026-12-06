"""REST API so other systems can trigger/fetch reports. Same access rules as the UI."""
from rest_framework import serializers, status
from rest_framework.decorators import api_view
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from . import access, source
from .agent import generate_report
from .models import VisitReport
from .rendering import to_export_dict


class VisitReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = VisitReport
        fields = ["id", "visit", "version", "status", "visit_header", "content",
                  "source_comment_ids", "model_name", "prompt_version",
                  "generation_seconds", "error", "created_at"]


def _forbidden():
    return Response({"detail": "You don't have access to this visit."}, status=status.HTTP_403_FORBIDDEN)


@api_view(["GET", "POST"])
def visit_reports(request, visit_id):
    """GET: list report versions for a visit. POST: generate a new report."""
    try:
        visit = source.get_visit(visit_id)
    except source.VisitNotFound as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)
    if not access.can_view_visit(request.user, visit):
        return _forbidden()
    if request.method == "POST":
        if not access.can_generate(request.user, visit):
            return _forbidden()
        report = generate_report(visit_id, user=request.user)
        code = status.HTTP_201_CREATED if report.status == VisitReport.Status.COMPLETED else status.HTTP_502_BAD_GATEWAY
        return Response(VisitReportSerializer(report).data, status=code)
    qs = VisitReport.objects.filter(visit_id=int(visit.visit_id))
    return Response(VisitReportSerializer(qs, many=True).data)


@api_view(["GET"])
def report_detail(request, pk):
    report = get_object_or_404(VisitReport, pk=pk)
    try:
        visit = source.get_visit(report.visit_id)
        allowed = access.can_view_visit(request.user, visit)
    except source.VisitNotFound:
        allowed = access.is_manager(request.user)
    if not allowed:
        return _forbidden()
    return Response(to_export_dict(report))
