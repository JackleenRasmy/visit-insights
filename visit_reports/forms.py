from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm
from django.utils import timezone


class LoginForm(AuthenticationForm):
    username = forms.CharField(widget=forms.TextInput(attrs={
        "autofocus": True, "autocomplete": "username", "placeholder": "e.g. sara.adel"}))
    password = forms.CharField(strip=False, widget=forms.PasswordInput(attrs={
        "autocomplete": "current-password", "placeholder": "Your password", "class": "has-toggle"}))
    remember_me = forms.BooleanField(required=False, initial=True)

    error_messages = {
        "invalid_login": "Incorrect username or password. Please try again.",
        "inactive": "This account is inactive. Please contact your administrator.",
    }


def _comment_field(required=True):
    return forms.CharField(
        required=required,
        min_length=settings.COMMENT_MIN_CHARS,
        strip=True,
        widget=forms.Textarea(attrs={
            "rows": 9, "dir": "auto",
            "placeholder": "What was discussed? Which products were presented? What was the doctor's "
                           "feedback or concerns? What did you observe? What was agreed as next steps?",
        }),
        error_messages={"min_length": "Please write at least %(limit_value)d characters."},
    )


class AttachmentIdsField(forms.CharField):
    """Hidden comma-separated list of NoteAttachment ids created by the upload/record widget."""

    widget = forms.HiddenInput

    def __init__(self, **kwargs):
        super().__init__(required=False, **kwargs)

    def to_python(self, value):
        ids = []
        for part in (value or "").split(","):
            part = part.strip()
            if part:
                if not part.isdigit():
                    raise forms.ValidationError("Invalid attachment reference.")
                ids.append(int(part))
        return ids


class NewVisitForm(forms.Form):
    doctors = forms.MultipleChoiceField(
        label="Doctors", widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Select at least one doctor.",
                        "invalid_choice": "One of the selected doctors is no longer in the list. Please select again."})
    visit_date = forms.DateField(label="Visit date", widget=forms.DateInput(attrs={"type": "date"}))
    comment = _comment_field()
    attachment_ids = AttachmentIdsField()

    def __init__(self, *args, doctors=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.doctors = list(doctors)
        self.fields["doctors"].choices = [(d["doctor_id"], d["doctor_name"]) for d in self.doctors]
        today = timezone.localdate()
        self.fields["visit_date"].initial = today
        self.fields["visit_date"].widget.attrs["max"] = today.isoformat()

    MAX_DOCTORS = 10

    def clean_doctors(self):
        ids = list(dict.fromkeys(self.cleaned_data["doctors"]))  # keep order, drop repeats
        if len(ids) > self.MAX_DOCTORS:
            raise forms.ValidationError(f"Select at most {self.MAX_DOCTORS} doctors for one visit.")
        return ids

    def clean_visit_date(self):
        value = self.cleaned_data["visit_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("The visit date cannot be in the future.")
        return value


class CommentForm(forms.Form):
    comment = _comment_field()
    attachment_ids = AttachmentIdsField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["comment"].widget.attrs.update(
            rows=6, placeholder="Add more notes about this visit…")


class DoctorForm(forms.Form):
    full_name = forms.CharField(label="Full name", max_length=150, min_length=3, widget=forms.TextInput(attrs={
        "autocomplete": "off", "dir": "auto", "autofocus": True}))
    specialty = forms.CharField(label="Specialty", max_length=100, widget=forms.TextInput(attrs={
        "list": "specialty-options", "autocomplete": "off", "dir": "auto"}))
    institution = forms.CharField(label="Hospital / clinic", max_length=200, required=False, widget=forms.TextInput(attrs={
        "list": "institution-options", "autocomplete": "off", "dir": "auto"}))
    confirm_different = forms.BooleanField(required=False)

    def clean_full_name(self):
        return " ".join(self.cleaned_data["full_name"].split())

    def clean_specialty(self):
        return " ".join(self.cleaned_data["specialty"].split())

    def clean_institution(self):
        return " ".join(self.cleaned_data["institution"].split())
