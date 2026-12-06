from django.conf import settings
from django.db import models


class ImmutableRecordError(Exception):
    """Raised when code tries to change or delete a permanent record."""


class Doctor(models.Model):
    """A doctor that Medical Advisors visit. Doctors can be added, not edited or
    deleted from the app (corrections go through the Django admin)."""

    full_name = models.CharField(max_length=150)
    specialty = models.CharField(max_length=100, blank=True)
    institution = models.CharField("hospital / clinic", max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name


class Visit(models.Model):
    """One visit by a Medical Advisor to one or more doctors."""

    advisor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="visits")
    visit_date = models.DateField()
    doctors = models.ManyToManyField(Doctor, through="VisitDoctor", related_name="visits")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-visit_date", "-id"]

    def __str__(self):
        return f"Visit {self.pk} · {self.visit_date}"


class VisitDoctor(models.Model):
    """A doctor taking part in a visit; position 0 is the main doctor."""

    visit = models.ForeignKey(Visit, on_delete=models.CASCADE, related_name="visit_doctors")
    doctor = models.ForeignKey(Doctor, on_delete=models.PROTECT, related_name="+")
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        constraints = [models.UniqueConstraint(fields=["visit", "doctor"], name="uniq_visit_doctor")]


class VisitNote(models.Model):
    """A note the advisor wrote about a visit. Notes are permanent: they can be
    added but never changed or deleted, so reports always trace back to them."""

    visit = models.ForeignKey(Visit, on_delete=models.PROTECT, related_name="notes")
    body = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableRecordError("Visit notes can't be changed once saved. Add a new note instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableRecordError("Visit notes can't be deleted.")

    def __str__(self):
        return f"Note {self.pk} on visit {self.visit_id}"


class NoteAttachment(models.Model):
    """Original Word/PDF document or voice recording a visit note was created from.

    Flow: the advisor uploads/records -> text is extracted/transcribed -> the
    advisor reviews & edits the text -> the text is saved as a VisitNote -> this
    row is linked to that note. Until then ``note`` is empty (an unsaved draft).
    """

    class Kind(models.TextChoices):
        DOCUMENT = "document", "Document"
        AUDIO = "audio", "Voice recording"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    file = models.FileField(upload_to="note_attachments/%Y/%m/")
    original_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100, blank=True)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)

    # Raw machine output, kept for audit (the advisor may edit it before saving).
    extracted_text = models.TextField(blank=True)
    detected_language = models.CharField(max_length=10, blank=True)
    duration_seconds = models.FloatField(null=True, blank=True)
    processing_seconds = models.FloatField(null=True, blank=True)

    # Set once the note is saved.
    visit = models.ForeignKey(Visit, null=True, blank=True, on_delete=models.PROTECT, related_name="attachments")
    note = models.ForeignKey(VisitNote, null=True, blank=True, on_delete=models.PROTECT, related_name="attachments")

    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.original_name}"

    @property
    def is_linked(self):
        return self.note_id is not None


class VisitReport(models.Model):
    """An AI-generated summary of one visit. Reports are immutable:
    regenerating creates a new version, so history is kept."""

    class Status(models.TextChoices):
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    visit = models.ForeignKey(Visit, on_delete=models.PROTECT, related_name="reports")
    version = models.PositiveIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices)

    # Snapshot of the visit header (doctors, date, advisor) at generation time.
    visit_header = models.JSONField(default=dict)
    # Validated, grounded report sections (see agent.schema.ReportContent).
    content = models.JSONField(default=dict)
    # Which comments the report was built from, to detect stale reports.
    source_comment_ids = models.JSONField(default=list)
    source_fingerprint = models.CharField(max_length=64, blank=True)

    model_name = models.CharField(max_length=100, blank=True)
    prompt_version = models.CharField(max_length=20, blank=True)
    generation_seconds = models.FloatField(null=True, blank=True)
    error = models.TextField(blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("view_all_visits", "Can view all advisors' visits and reports")]
        constraints = [
            models.UniqueConstraint(fields=["visit", "version"], name="uniq_visit_report_version")
        ]

    def __str__(self):
        return f"Visit {self.visit_id} - report v{self.version} ({self.status})"
