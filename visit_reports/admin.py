from django.contrib import admin

from .models import Doctor, NoteAttachment, Visit, VisitDoctor, VisitNote, VisitReport


class VisitDoctorInline(admin.TabularInline):
    model = VisitDoctor
    extra = 0
    autocomplete_fields = ["doctor"]


class VisitNoteInline(admin.StackedInline):
    """Notes are permanent: shown read-only, never editable or deletable."""
    model = VisitNote
    extra = 0
    fields = ["body", "created_by", "created_at"]
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Doctor)
class DoctorAdmin(admin.ModelAdmin):
    list_display = ("full_name", "specialty", "institution", "created_by", "created_at")
    search_fields = ("full_name", "specialty", "institution")
    list_filter = ("specialty",)

    def has_delete_permission(self, request, obj=None):
        return False  # doctors are referenced by visits


@admin.register(Visit)
class VisitAdmin(admin.ModelAdmin):
    list_display = ("id", "visit_date", "advisor", "doctor_names", "created_at")
    list_filter = ("visit_date", "advisor")
    search_fields = ("id", "visit_doctors__doctor__full_name", "advisor__username",
                     "advisor__first_name", "advisor__last_name")
    inlines = [VisitDoctorInline, VisitNoteInline]
    date_hierarchy = "visit_date"

    @admin.display(description="Doctors")
    def doctor_names(self, obj):
        return ", ".join(vd.doctor.full_name for vd in obj.visit_doctors.select_related("doctor"))

    def has_delete_permission(self, request, obj=None):
        return False  # visits hold permanent notes


@admin.register(VisitReport)
class VisitReportAdmin(admin.ModelAdmin):
    list_display = ("visit", "version", "status", "model_name", "created_by", "created_at")
    list_filter = ("status", "model_name")
    search_fields = ("visit__id",)
    readonly_fields = [f.name for f in VisitReport._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(NoteAttachment)
class NoteAttachmentAdmin(admin.ModelAdmin):
    list_display = ("original_name", "kind", "visit", "note", "uploaded_by", "created_at")
    list_filter = ("kind",)
    readonly_fields = [f.name for f in NoteAttachment._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
