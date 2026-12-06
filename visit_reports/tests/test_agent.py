from unittest import mock

import pytest

from visit_reports.agent import generate_report
from visit_reports.agent.grounding import ground_report, locate_evidence, normalize
from visit_reports.agent.llm import LLMError
from visit_reports.agent.schema import LLMReport
from visit_reports.models import VisitReport
from visit_reports.rendering import to_markdown
from visit_reports.source import Visit, VisitComment

VISIT = Visit(
    visit_id="101", visit_date="2026-11-24", doctor_id="1", doctor_name="Dr. Ahmed Hassan",
    doctor_specialty="Cardiology", institution=None, advisor_name="Sara Adel",
    comments=(
        VisitComment("1", "Discussed Cardiorex 10mg efficacy. Doctor concerned about the price."),
        VisitComment("2", "Agreed to follow up in two weeks with the study he asked for."),
        VisitComment("3", "الدكتورة طلبت دراسات عن الأعراض الجانبية"),
    ),
)


def llm_output(**overrides):
    data = dict(
        overview="Cardiorex efficacy was discussed; the doctor raised price concerns.",
        overview_evidence=["Discussed Cardiorex 10mg efficacy", "concerned about the price"],
        discussion_points=[{"point": "Cardiorex 10mg efficacy was discussed.", "evidence": "Discussed Cardiorex 10mg efficacy"}],
        products_discussed=[],
        doctor_feedback=[
            {"point": "The doctor was concerned about price.", "evidence": "Doctor concerned about the price"},
            {"point": "The doctor prefers once-daily dosing.", "evidence": "prefers once daily dosing"},  # invented
        ],
        key_insights=[],
        observations=[],
        next_steps=[
            {"point": "Follow up in two weeks with the requested study.", "evidence": "follow up in two weeks"},
            {"point": "Follow up in 3 weeks.", "evidence": "follow up in two weeks"},  # wrong number
        ],
    )
    data.update(overrides)
    return LLMReport.model_validate(data)


class FakeLLM:
    model_name = "fake"

    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, 0

    def generate(self, messages, schema):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def test_normalize_handles_arabic_and_digits():
    assert normalize("الأعراض  ٣ mg!") == "الاعراض 3 mg"


def test_locate_evidence_exact_fuzzy_and_missing():
    comments = [(c.comment_id, normalize(c.text)) for c in VISIT.comments]
    assert locate_evidence("concerned about the price", comments) == (1.0, ["1"])
    assert locate_evidence("concerned about the prices", comments)[0] >= 0.9  # minor typo
    assert locate_evidence("طلبت دراسات", comments)[1] == ["3"]
    assert locate_evidence("patient was elderly", comments)[0] < 0.9
    assert locate_evidence("Discussed Cardiorex ... the study he asked for", comments)[1] == ["1", "2"]


def test_grounding_drops_unsupported_statements():
    content = ground_report(llm_output(), VISIT)
    by_key = {s["key"]: s for s in content["sections"]}
    assert [i["point"] for i in by_key["doctor_feedback"]["items"]] == ["The doctor was concerned about price."]
    assert [i["point"] for i in by_key["next_steps"]["items"]] == ["Follow up in two weeks with the requested study."]
    reasons = " ".join(r["reason"] for r in content["rejected_items"])
    assert "not found" in reasons and "numbers" in reasons
    assert content["overview"]
    assert "Institution: not recorded." in content["missing_information"]
    assert "Products Discussed: not provided in the advisor's comments." in content["missing_information"]


def test_unverifiable_overview_is_removed():
    content = ground_report(llm_output(overview="Visit went great.", overview_evidence=["great visit"]), VISIT)
    assert content["overview"] == ""


@pytest.fixture
def real_visit(advisor, doctors, make_visit):
    """The same notes as VISIT, saved as a real visit."""
    return make_visit(advisor, [doctors[0]], *[c.text for c in VISIT.comments])


def test_generate_report_versions_and_snapshot(real_visit):
    from visit_reports import source
    r1 = generate_report(real_visit, llm=FakeLLM(llm_output()))
    r2 = generate_report(real_visit, llm=FakeLLM(llm_output()))
    visit = source.get_visit(real_visit)
    assert (r1.version, r2.version) == (1, 2) and r1.visit_id == int(real_visit)
    assert r1.status == VisitReport.Status.COMPLETED
    assert r1.source_comment_ids == [c.comment_id for c in visit.comments] and len(r1.source_comment_ids) == 3
    assert r1.source_fingerprint == visit.comments_fingerprint
    assert r1.visit_header["doctor_name"] == "Dr. Ahmed Hassan" and r1.visit_header["advisor_name"] == "Sara Adel"
    assert "## Information Not Provided" in to_markdown(r1)


def test_no_comments_skips_llm(advisor, doctors, make_visit):
    visit_id = make_visit(advisor, [doctors[1]])   # a visit without notes
    llm = FakeLLM()
    r = generate_report(visit_id, llm=llm)
    assert llm.calls == 0 and r.status == VisitReport.Status.COMPLETED
    assert "No comments were recorded by the Medical Advisor for this visit." in r.content["missing_information"]


def test_llm_failure_is_recorded(real_visit):
    r = generate_report(real_visit, llm=FakeLLM(error=LLMError("ollama down")))
    assert r.status == VisitReport.Status.FAILED and "ollama down" in r.error


def test_number_check_ignores_formatting_but_catches_new_numbers():
    from visit_reports.agent.grounding import _unsupported_numbers
    src = "visit 2026-12-02, left 1,000 units, dose 10.50mg"
    assert _unsupported_numbers("On December 2, 2026 they left 1000 units of 10.5mg", src) == []
    assert _unsupported_numbers("Left 7 units", src) == ["7"]
