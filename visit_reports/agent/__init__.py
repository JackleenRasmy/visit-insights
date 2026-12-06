"""Visit summary agent: read -> prompt -> structured LLM call -> ground -> save."""
from __future__ import annotations

import logging
import time

from django.db import IntegrityError, transaction
from django.db.models import Max

from .. import source
from ..models import VisitReport
from .chunking import chunk_visit
from .grounding import empty_content, ground_report, merge_contents, verify_overview
from .llm import LLMError, OllamaLLM, StructuredLLM
from .prompts import PROMPT_VERSION, build_messages, build_overview_messages
from .schema import LLMReport, OverviewOnly

logger = logging.getLogger(__name__)

__all__ = ["generate_report", "LLMError"]


def _summarise(visit, llm) -> dict:
    """One request when the notes fit; otherwise summarise each part, merge the
    verified points and write one overview of the whole visit from them."""
    parts = chunk_visit(visit)
    if len(parts) == 1:
        return ground_report(llm.generate(build_messages(visit), LLMReport), visit)
    logger.info("Visit %s: notes are long, summarising in %s parts", visit.visit_id, len(parts))
    # each part is checked against ALL notes, so quotes stay traceable to the originals
    content = merge_contents([ground_report(llm.generate(build_messages(p), LLMReport), visit) for p in parts], visit)
    if any(s["items"] for s in content["sections"]):
        ov = llm.generate(build_overview_messages(visit, content["sections"]), OverviewOnly)
        if verify_overview(ov.overview.strip(), ov.overview_evidence, visit):
            content["overview"] = ov.overview.strip()
    return content


def generate_report(visit_id: str | int, user=None, llm: StructuredLLM | None = None) -> VisitReport:
    """Generate and store a new report version for one visit.

    Raises ``source.VisitNotFound`` if the visit doesn't exist. LLM failures
    are stored as a FAILED report (so they are auditable) rather than raised.
    """
    visit = source.get_visit(visit_id)
    llm = llm or OllamaLLM()
    started = time.monotonic()

    status, content, error = VisitReport.Status.COMPLETED, {}, ""
    try:
        if visit.comments:
            content = _summarise(visit, llm)
        else:
            content = empty_content(visit)  # nothing to summarise - no LLM call
    except LLMError as exc:
        logger.exception("Report generation failed for visit %s", visit.visit_id)
        status, error = VisitReport.Status.FAILED, str(exc)

    fields = dict(
        status=status,
        visit_header=visit.header(),
        content=content,
        source_comment_ids=[c.comment_id for c in visit.comments],
        source_fingerprint=visit.comments_fingerprint,
        model_name=llm.model_name,
        prompt_version=PROMPT_VERSION,
        generation_seconds=round(time.monotonic() - started, 2),
        error=error,
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )
    for _ in range(3):  # retry on concurrent version clash
        try:
            with transaction.atomic():
                last = VisitReport.objects.filter(visit_id=int(visit.visit_id)).aggregate(v=Max("version"))["v"]
                return VisitReport.objects.create(visit_id=int(visit.visit_id), version=(last or 0) + 1, **fields)
        except IntegrityError:
            continue
    raise RuntimeError("Could not allocate a report version.")
