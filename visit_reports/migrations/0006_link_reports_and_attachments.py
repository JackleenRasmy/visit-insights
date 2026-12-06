"""Reports and uploaded files now point at Visit / VisitNote with real foreign keys
(they used to store the CRM's visit/comment ids as text)."""
import django.db.models.deletion
from django.db import migrations, models


def to_foreign_keys(apps, schema_editor):
    Visit = apps.get_model("visit_reports", "Visit")
    VisitNote = apps.get_model("visit_reports", "VisitNote")
    VisitReport = apps.get_model("visit_reports", "VisitReport")
    NoteAttachment = apps.get_model("visit_reports", "NoteAttachment")
    visits = set(Visit.objects.values_list("id", flat=True))
    notes = set(VisitNote.objects.values_list("id", flat=True))

    def as_id(value, known):
        try:
            i = int(str(value).strip())
        except (TypeError, ValueError):
            return None
        return i if i in known else None

    orphans = []
    for r in VisitReport.objects.all():
        vid = as_id(r.legacy_visit_id, visits)
        if vid is None:
            orphans.append(r.pk)
        else:
            VisitReport.objects.filter(pk=r.pk).update(visit_id=vid)
    if orphans:  # reports whose visit no longer exists cannot be kept with a required link
        VisitReport.objects.filter(pk__in=orphans).delete()

    for a in NoteAttachment.objects.all():
        NoteAttachment.objects.filter(pk=a.pk).update(
            visit_id=as_id(a.legacy_visit_id, visits), note_id=as_id(a.legacy_comment_id, notes))


class Migration(migrations.Migration):
    dependencies = [("visit_reports", "0005_import_legacy_crm")]

    operations = [
        migrations.RemoveConstraint(model_name="visitreport", name="uniq_visit_report_version"),
        # Drop the old indexes first: SQLite keeps an index's name when its column is
        # renamed, and the new foreign keys need those same names.
        migrations.AlterField("visitreport", "visit_id", models.CharField(max_length=64)),
        migrations.AlterField("noteattachment", "visit_id", models.CharField(max_length=64, blank=True)),
        migrations.AlterField("noteattachment", "comment_id", models.CharField(max_length=64, blank=True)),
        migrations.RenameField("visitreport", "visit_id", "legacy_visit_id"),
        migrations.RenameField("noteattachment", "visit_id", "legacy_visit_id"),
        migrations.RenameField("noteattachment", "comment_id", "legacy_comment_id"),
        migrations.AddField("visitreport", "visit", models.ForeignKey(
            null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reports", to="visit_reports.visit")),
        migrations.AddField("noteattachment", "visit", models.ForeignKey(
            null=True, blank=True, on_delete=django.db.models.deletion.PROTECT, related_name="attachments",
            to="visit_reports.visit")),
        migrations.AddField("noteattachment", "note", models.ForeignKey(
            null=True, blank=True, on_delete=django.db.models.deletion.PROTECT, related_name="attachments",
            to="visit_reports.visitnote")),
        migrations.RunPython(to_foreign_keys, migrations.RunPython.noop),
        migrations.RemoveField("visitreport", "legacy_visit_id"),
        migrations.RemoveField("noteattachment", "legacy_visit_id"),
        migrations.RemoveField("noteattachment", "legacy_comment_id"),
        migrations.AlterField("visitreport", "visit", models.ForeignKey(
            on_delete=django.db.models.deletion.PROTECT, related_name="reports", to="visit_reports.visit")),
        migrations.AddConstraint("visitreport", models.UniqueConstraint(
            fields=("visit", "version"), name="uniq_visit_report_version")),
    ]
