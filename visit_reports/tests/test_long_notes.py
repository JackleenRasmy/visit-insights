"""Notes have no length limit: long visits are summarised in parts and merged."""
import pytest

from visit_reports import source
from visit_reports.agent import generate_report
from visit_reports.agent.chunking import _split_text, chunk_visit
from visit_reports.agent.schema import LLMReport, OverviewOnly
from visit_reports.models import VisitNote, VisitReport

PARA = ("Dr. Hassan discussed Cardiorex with the advisor in detail. He is concerned about the price "
        "for elderly patients. He asked for the comparison study. ")


def test_split_text_keeps_everything_and_respects_limit():
    text = "\n\n".join(PARA * 3 for _ in range(10))
    pieces = _split_text(text, 600)
    assert all(len(p) <= 600 for p in pieces) and len(pieces) > 1
    assert "".join(pieces).replace("\n", "").replace(" ", "") == text.replace("\n", "").replace(" ", "")


def test_chunk_visit_keeps_note_ids(advisor, doctors, make_visit):
    visit = source.get_visit(make_visit(advisor, [doctors[0]], PARA * 40, "Short second note about samples."))
    parts = chunk_visit(visit, limit=1500)
    assert len(parts) > 2
    ids = {c.comment_id for p in parts for c in p.comments}
    assert ids == {c.comment_id for c in visit.comments}
    assert chunk_visit(visit, limit=10 ** 7)[0].comments == visit.comments   # fits -> unchanged, one part


class SchemaAwareLLM:
    """Fake model: answers the per-part report requests and the final overview request."""
    model_name = "fake"

    def __init__(self):
        self.calls = []

    def generate(self, messages, schema):
        self.calls.append(schema)
        if schema is OverviewOnly:
            return OverviewOnly(overview="The doctor raised the price for elderly patients and asked for the study.",
                                overview_evidence=["concerned about the price for elderly patients",
                                                   "He asked for the comparison study"])
        return LLMReport.model_validate({
            "overview": "part overview", "overview_evidence": ["discussed Cardiorex"],
            "discussion_points": [{"point": "Cardiorex was discussed in detail.", "evidence": "discussed Cardiorex with the advisor in detail"}],
            "products_discussed": [], "key_insights": [], "observations": [], "next_steps": [],
            "doctor_feedback": [{"point": "Price concern for elderly patients.", "evidence": "concerned about the price for elderly patients"},
                                {"point": "Invented point.", "evidence": "this text is not in the notes"}],
        })


def test_long_visit_is_summarised_in_parts(settings, advisor, doctors, make_visit):
    settings.OLLAMA_NUM_CTX = 3200          # tiny window -> forces several parts
    visit_id = make_visit(advisor, [doctors[0]], PARA * 60)
    llm = SchemaAwareLLM()
    r = generate_report(visit_id, llm=llm)
    assert r.status == VisitReport.Status.COMPLETED
    assert r.content["parts"] > 1 and llm.calls.count(OverviewOnly) == 1
    assert llm.calls.count(LLMReport) == r.content["parts"]
    sections = {s["key"]: s for s in r.content["sections"]}
    assert [i["point"] for i in sections["doctor_feedback"]["items"]] == ["Price concern for elderly patients."]  # merged, no duplicates
    assert r.content["overview"].startswith("The doctor raised the price")
    assert any(x["point"] == "Invented point." for x in r.content["rejected_items"])                           # still fact-checked


def test_form_accepts_note_longer_than_old_limit(client, advisor, doctors):
    client.force_login(advisor)
    long_note = PARA * 200          # ~30,000 characters
    assert len(long_note) > 15000
    r = client.post("/visits/new/", {"doctors": [str(doctors[0].pk)], "visit_date": "2026-11-30", "comment": long_note})
    assert r.status_code == 302 and VisitNote.objects.get().body == long_note.strip()
