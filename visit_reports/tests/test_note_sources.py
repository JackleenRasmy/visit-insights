"""Notes from Word/PDF documents and voice recordings."""
import io
from unittest import mock

import docx
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from visit_reports import note_sources
from visit_reports.models import NoteAttachment, VisitNote


def make_docx(paragraphs, table=None):
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    if table:
        t = d.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, val in enumerate(row):
                t.cell(r, c).text = val
    buf = io.BytesIO(); d.save(buf)
    return buf.getvalue()


def make_pdf(text):
    """Minimal one-page PDF with a single line of text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell()); out.write(b"%d 0 obj\n" % i + o + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


# ---------------------------------------------------------------- extraction

def test_docx_extraction_includes_paragraphs_and_tables(tmp_path):
    f = tmp_path / "visit.docx"
    f.write_bytes(make_docx(["Discussed Cardiorex with the doctor.", "", "", "Left samples."],
                            table=[["Product", "Feedback"], ["Cardiorex", "Concerned about price"]]))
    r = note_sources.extract_document(f)
    assert "Discussed Cardiorex with the doctor.\n\nLeft samples." in r.text
    assert "Cardiorex | Concerned about price" in r.text
    assert r.warnings == []


def test_pdf_extraction(tmp_path):
    f = tmp_path / "visit.pdf"
    f.write_bytes(make_pdf("Doctor agreed to follow up in two weeks"))
    assert "Doctor agreed to follow up in two weeks" in note_sources.extract_document(f).text


def test_pdf_without_text_warns(tmp_path):
    f = tmp_path / "scan.pdf"
    f.write_bytes(make_pdf(""))
    r = note_sources.extract_document(f)
    assert r.text == "" and "scanned" in r.warnings[0]


def test_long_document_is_kept_whole(tmp_path):
    f = tmp_path / "long.txt"
    f.write_text("word " * 10000, encoding="utf-8")       # 50,000 characters: no limit any more
    r = note_sources.extract_document(f)
    assert len(r.text) == 49999 and r.warnings == []


@pytest.mark.parametrize("name,content,error", [
    ("old.doc", b"xx", "save the file as .docx"),
    ("fake.pdf", b"not a pdf", "not a valid PDF"),
    ("fake.docx", b"not a zip", "not a valid Word"),
    ("virus.exe", b"MZ", "Unsupported file type"),
])
def test_bad_uploads_are_rejected(name, content, error):
    up = SimpleUploadedFile(name, content)
    with pytest.raises(note_sources.NoteSourceError, match=error):
        note_sources.validate_upload(up, note_sources.classify(name))


# ---------------------------------------------------------------- endpoint
# (users, doctors and make_visit come from conftest.py)

def test_document_upload_returns_draft_text(client, advisor):
    client.force_login(advisor)
    up = SimpleUploadedFile("visit.docx", make_docx(["Doctor asked for the efficacy study."]))
    r = client.post("/notes/extract/", {"file": up})
    data = r.json()
    assert r.status_code == 200 and data["kind"] == "document"
    assert data["text"] == "Doctor asked for the efficacy study."
    att = NoteAttachment.objects.get(pk=data["id"])
    assert att.note_id is None and att.extracted_text == data["text"] and len(att.sha256) == 64


@mock.patch("visit_reports.note_sources.transcribe_audio",
            return_value=note_sources.Extraction("Discussed pricing with the doctor.", ["check"], "en", 12.0, 3.0))
def test_audio_upload_is_transcribed(_t, client, advisor):
    client.force_login(advisor)
    up = SimpleUploadedFile("voice-note.webm", b"\x1aE\xdf\xa3fake-webm", content_type="audio/webm")
    data = client.post("/notes/extract/", {"file": up, "kind": "audio"}).json()
    assert data["kind"] == "audio" and data["text"] == "Discussed pricing with the doctor."
    assert NoteAttachment.objects.get(pk=data["id"]).duration_seconds == 12.0


def test_bad_file_is_not_kept(client, advisor):
    client.force_login(advisor)
    r = client.post("/notes/extract/", {"file": SimpleUploadedFile("x.pdf", b"nope")})
    assert r.status_code == 400 and "not a valid PDF" in r.json()["error"]
    assert NoteAttachment.objects.count() == 0


def test_upload_to_someone_elses_visit_is_refused(client, advisor, other_advisor, doctors, make_visit):
    visit_id = make_visit(other_advisor, [doctors[0]], "Omar's visit notes.")
    client.force_login(advisor)
    r = client.post("/notes/extract/", {"file": SimpleUploadedFile("a.txt", b"hello there"), "visit_id": visit_id})
    assert r.status_code == 403


def test_saving_note_links_attachment_and_file_is_protected(client, advisor, other_advisor, doctors, make_visit):
    visit_id = make_visit(advisor, [doctors[0]], "First note of the visit.")
    client.force_login(advisor)
    att_id = client.post("/notes/extract/", {"file": SimpleUploadedFile("n.txt", b"Notes from my file")}).json()["id"]
    r = client.post(f"/visits/{visit_id}/", {"comment": "Notes from my file (reviewed)", "attachment_ids": str(att_id)})
    assert r.status_code == 302
    att = NoteAttachment.objects.get(pk=att_id)
    note = VisitNote.objects.get(visit_id=visit_id, body="Notes from my file (reviewed)")
    assert (att.visit_id, att.note_id) == (int(visit_id), note.pk)
    assert "n.txt" in client.get(f"/visits/{visit_id}/").content.decode()   # shown under the note

    # owner can download; once linked it can no longer be discarded
    assert client.get(f"/notes/attachments/{att_id}/").status_code == 200
    assert client.post(f"/notes/attachments/{att_id}/discard/").status_code == 404

    # another advisor cannot download it
    client.force_login(other_advisor)
    assert client.get(f"/notes/attachments/{att_id}/").status_code == 403


def test_cannot_link_someone_elses_draft(client, advisor, other_advisor, doctors, make_visit):
    visit_id = make_visit(advisor, [doctors[0]], "First note of the visit.")
    client.force_login(other_advisor)
    att_id = client.post("/notes/extract/", {"file": SimpleUploadedFile("n.txt", b"Omar's private draft")}).json()["id"]
    client.force_login(advisor)
    client.post(f"/visits/{visit_id}/", {"comment": "My own note text", "attachment_ids": str(att_id)})
    assert NoteAttachment.objects.get(pk=att_id).note_id is None


def test_discard_draft_deletes_file(client, advisor):
    client.force_login(advisor)
    att_id = client.post("/notes/extract/", {"file": SimpleUploadedFile("n.txt", b"draft text here")}).json()["id"]
    path = NoteAttachment.objects.get(pk=att_id).file.path
    assert client.post(f"/notes/attachments/{att_id}/discard/").json() == {"ok": True}
    assert not NoteAttachment.objects.filter(pk=att_id).exists()
    import os; assert not os.path.exists(path)
