import time

from django.conf import settings
from django.core.management.base import BaseCommand

from visit_reports.note_sources import _whisper


class Command(BaseCommand):
    help = ("Download and load the speech-to-text model ahead of time, so the first voice note "
            "doesn't wait for the download (run once after installing / changing WHISPER_MODEL).")

    def handle(self, *args, **opts):
        started = time.monotonic()
        self.stdout.write(f"Preparing Whisper model '{settings.WHISPER_MODEL}' in {settings.WHISPER_MODEL_DIR} ...")
        _whisper()
        self.stdout.write(self.style.SUCCESS(f"Ready in {time.monotonic() - started:.0f}s."))
