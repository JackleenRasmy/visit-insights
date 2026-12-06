"""Turn uploaded documents and voice recordings into note text.

* Word (.docx), PDF and plain-text files -> text extraction
* Audio (recorded in the browser or uploaded) -> offline speech-to-text with
  faster-whisper

The result is only a DRAFT: it is shown to the advisor to review and edit
before it is saved as a note.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".txt"}
AUDIO_EXTENSIONS = {".webm", ".ogg", ".oga", ".mp3", ".m4a", ".mp4", ".wav", ".aac", ".3gp", ".amr"}


class NoteSourceError(Exception):
    """A user-facing problem with the uploaded file."""


@dataclass
class Extraction:
    text: str
    warnings: list[str] = field(default_factory=list)
    language: str = ""
    duration_seconds: float | None = None
    processing_seconds: float = 0.0


def sha256_of(fileobj) -> str:
    h = hashlib.sha256()
    for chunk in fileobj.chunks():
        h.update(chunk)
    fileobj.seek(0)
    return h.hexdigest()


def classify(filename: str, kind_hint: str = "") -> str:
    ext = Path(filename).suffix.lower()
    if ext in DOCUMENT_EXTENSIONS:
        return "document"
    if ext in AUDIO_EXTENSIONS or kind_hint == "audio":
        return "audio"
    if ext == ".doc":
        raise NoteSourceError("Old Word format (.doc) isn't supported. Please save the file as .docx or PDF.")
    raise NoteSourceError("Unsupported file type. Use a Word (.docx) or PDF document, or an audio recording.")


def validate_upload(upload, kind: str) -> None:
    limit_mb = settings.DOCUMENT_MAX_MB if kind == "document" else settings.AUDIO_MAX_MB
    if upload.size > limit_mb * 1024 * 1024:
        raise NoteSourceError(f"The file is too large. The maximum size is {limit_mb} MB.")
    if upload.size == 0:
        raise NoteSourceError("The file is empty.")
    head = upload.read(8)
    upload.seek(0)
    ext = Path(upload.name).suffix.lower()
    # Check the content really is what the extension says.
    if ext == ".pdf" and not head.startswith(b"%PDF"):
        raise NoteSourceError("This file is not a valid PDF.")
    if ext == ".docx" and not head.startswith(b"PK"):
        raise NoteSourceError("This file is not a valid Word (.docx) document.")


def _tidy(text: str) -> str:
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out, blank = [], 0
    for ln in lines:
        blank = blank + 1 if not ln.strip() else 0
        if blank <= 1:
            out.append(ln)
    return "\n".join(out).strip()


# ---------------------------------------------------------------- documents

def extract_document(path: str | Path) -> Extraction:
    started = time.monotonic()
    path = Path(path)
    ext = path.suffix.lower()
    warnings: list[str] = []
    try:
        if ext == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            if reader.is_encrypted:
                try:
                    reader.decrypt("")
                except Exception:
                    raise NoteSourceError("This PDF is password-protected. Please upload an unprotected copy.")
            pages = [(p.extract_text() or "") for p in reader.pages]
            text = "\n\n".join(t.strip() for t in pages if t.strip())
            if not text:
                warnings.append("No text could be read from this PDF. It is probably a scanned image. "
                                "The file is attached, but please type the key points of the visit.")
        elif ext == ".docx":
            import docx

            d = docx.Document(str(path))
            parts = [p.text for p in d.paragraphs]
            for table in d.tables:
                for row in table.rows:
                    cells = []
                    for c in row.cells:
                        t = c.text.strip()
                        if t and t not in cells:  # merged cells repeat their text
                            cells.append(t)
                    if cells:
                        parts.append(" | ".join(cells))
            text = "\n".join(parts)
        elif ext == ".txt":
            raw = path.read_bytes()
            for enc in ("utf-8-sig", "cp1256", "latin-1"):  # cp1256 = Windows Arabic
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
        else:
            raise NoteSourceError("Unsupported document type.")
    except NoteSourceError:
        raise
    except Exception as exc:
        logger.exception("Document extraction failed for %s", path.name)
        raise NoteSourceError("The document could not be read. It may be damaged.") from exc

    text = _tidy(text)
    return Extraction(text=text, warnings=warnings, processing_seconds=round(time.monotonic() - started, 2))


# ---------------------------------------------------------------- audio

_model = None
_model_lock = threading.Lock()


def _whisper():
    """Load the speech-to-text model once per process (first call downloads it)."""
    global _model
    with _model_lock:
        if _model is None:
            from faster_whisper import WhisperModel

            logger.info("Loading Whisper model '%s' on %s", settings.WHISPER_MODEL, settings.WHISPER_DEVICE)
            _model = WhisperModel(
                settings.WHISPER_MODEL,
                device=settings.WHISPER_DEVICE,
                compute_type=settings.WHISPER_COMPUTE_TYPE,
                download_root=settings.WHISPER_MODEL_DIR,
            )
        return _model


def transcribe_audio(path: str | Path) -> Extraction:
    started = time.monotonic()
    try:
        model = _whisper()
        segments, info = model.transcribe(
            str(path),
            language=settings.WHISPER_LANGUAGE,
            initial_prompt=settings.WHISPER_VOCABULARY or None,
            vad_filter=True,          # skip silences
            beam_size=5,
            condition_on_previous_text=False,  # reduces repeated-phrase hallucinations
        )
        if info.duration and info.duration > settings.AUDIO_MAX_MINUTES * 60:
            raise NoteSourceError(f"The recording is longer than {settings.AUDIO_MAX_MINUTES} minutes. "
                                  "Please split it into shorter recordings.")
        text = " ".join(s.text.strip() for s in segments if s.text.strip())
    except NoteSourceError:
        raise
    except Exception as exc:
        logger.exception("Transcription failed for %s", Path(path).name)
        raise NoteSourceError("The recording could not be transcribed. Please try again or type your notes.") from exc

    warnings = ["Speech recognition can mishear names, products and numbers. "
                "Please check the text carefully before saving."]
    if not text:
        warnings = ["No speech was detected in the recording. Please record again or type your notes."]
    return Extraction(
        text=_tidy(text),
        warnings=warnings,
        language=info.language or "",
        duration_seconds=round(info.duration or 0, 1),
        processing_seconds=round(time.monotonic() - started, 2),
    )
