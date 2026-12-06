"""Export formats for a stored report."""
from __future__ import annotations

from django.utils import timezone

from .models import VisitReport

HEADER_ROWS = [
    ("Visit ID", "visit_id"),
    ("Visit date", "visit_date"),
    ("Doctor", "doctor_name"),
    ("Specialty", "doctor_specialty"),
    ("Institution", "institution"),
    ("Medical Advisor", "advisor_name"),
]
NOT_PROVIDED = "Not provided"


def header_rows(report: VisitReport) -> list[tuple[str, str]]:
    h = report.visit_header or {}
    multi = len(h.get("doctors") or []) > 1
    rows = []
    for label, key in HEADER_ROWS:
        if multi and key == "doctor_name":
            label = "Doctors"
        elif multi and key == "doctor_specialty":
            label = "Specialties"
        rows.append((label, h.get(key) or NOT_PROVIDED))
    return rows


def to_markdown(report: VisitReport) -> str:
    c = report.content or {}
    out = [f"# Visit Summary Report - Visit {report.visit_id}", ""]
    out += [f"| Field | Value |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in header_rows(report)]
    out += ["", "## Overview", "", c.get("overview") or "_No verified overview available._", ""]
    for s in c.get("sections", []):
        out += [f"## {s['title']}", ""]
        if s["items"]:
            out += [f"- {i['point']}" for i in s["items"]]
        else:
            out.append(f"_{NOT_PROVIDED} in the advisor's comments._")
        out.append("")
    if c.get("missing_information"):
        out += ["## Information Not Provided", ""]
        out += [f"- {m}" for m in c["missing_information"]]
        out.append("")
    created = timezone.localtime(report.created_at).strftime("%Y-%m-%d %H:%M")
    out += [
        "---",
        f"_Generated {created} by AI model `{report.model_name}` (report v{report.version}, "
        f"prompt v{report.prompt_version}) strictly from {c.get('comment_count', 0)} "
        f"Medical Advisor comment(s). Original notes are unchanged._",
    ]
    return "\n".join(out)


def to_export_dict(report: VisitReport) -> dict:
    return {
        "report_id": report.pk,
        "visit_id": report.visit_id,
        "version": report.version,
        "status": report.status,
        "visit": report.visit_header,
        "overview": report.content.get("overview", ""),
        "sections": [
            {"title": s["title"], "items": [
                {"point": i["point"], "evidence": i["evidence"], "source_comment_ids": i["comment_ids"]}
                for i in s["items"]
            ]}
            for s in report.content.get("sections", [])
        ],
        "missing_information": report.content.get("missing_information", []),
        "model": report.model_name,
        "prompt_version": report.prompt_version,
        "source_comment_ids": report.source_comment_ids,
        "created_at": report.created_at.isoformat(),
    }
