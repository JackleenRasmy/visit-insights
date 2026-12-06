from django.core.management.base import BaseCommand

from visit_reports import source
from visit_reports.agent import generate_report
from visit_reports.models import VisitReport
from visit_reports.rendering import to_markdown


class Command(BaseCommand):
    help = "Generate summary reports for one or more visits (e.g. from a nightly scheduler)."

    def add_arguments(self, parser):
        parser.add_argument("visit_ids", nargs="+")
        parser.add_argument("--print", action="store_true", help="Print the report as Markdown.")

    def handle(self, *args, visit_ids, **opts):
        for vid in visit_ids:
            try:
                report = generate_report(vid)
            except source.VisitNotFound as exc:
                self.stderr.write(self.style.ERROR(str(exc)))
                continue
            if report.status == VisitReport.Status.FAILED:
                self.stderr.write(self.style.ERROR(f"Visit {vid}: FAILED - {report.error}"))
                continue
            rejected = len(report.content.get("rejected_items", []))
            self.stdout.write(self.style.SUCCESS(
                f"Visit {vid}: report v{report.version} (id={report.pk}) in {report.generation_seconds}s, "
                f"{rejected} unverified statement(s) excluded"))
            if opts["print"]:
                self.stdout.write(to_markdown(report))
