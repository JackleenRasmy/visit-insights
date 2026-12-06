"""Structured output contract between the agent and the LLM.

The JSON schema of ``LLMReport`` is passed to Ollama (``format=``) so the model
is forced to return exactly this shape.
"""
from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field


@dataclass(frozen=True)
class SectionSpec:
    key: str
    title: str
    instruction: str


# Report sections, in display order. The instruction text goes into the prompt.
SECTIONS: tuple[SectionSpec, ...] = (
    SectionSpec(
        "discussion_points",
        "Main Discussion Points",
        "The main topics discussed between the Medical Advisor and the doctor.",
    ),
    SectionSpec(
        "products_discussed",
        "Products Discussed",
        "Each product, brand or molecule mentioned and what was said about it. "
        "Write the point as '<Product>: <what was said>'.",
    ),
    SectionSpec(
        "doctor_feedback",
        "Doctor Feedback & Concerns",
        "The doctor's opinions, questions, concerns, objections or requests, as reported.",
    ),
    SectionSpec(
        "key_insights",
        "Key Insights",
        "Business-relevant takeaways that are EXPLICITLY stated, e.g. prescribing habits, "
        "patient profile, competitor products used, barriers, opportunities.",
    ),
    SectionSpec(
        "observations",
        "Advisor Observations",
        "The advisor's own observations, e.g. clinic setting, patient load, materials or "
        "samples provided, doctor's availability.",
    ),
    SectionSpec(
        "next_steps",
        "Agreed Actions & Follow-up",
        "Agreed actions, commitments, requests to follow up and planned next visits, "
        "including who and when ONLY if stated.",
    ),
)
SECTION_KEYS = tuple(s.key for s in SECTIONS)


class EvidencedPoint(BaseModel):
    point: str = Field(description="Concise professional statement of one fact.")
    evidence: str = Field(
        description="Exact word-for-word quote copied from the comments that supports the point."
    )


class LLMReport(BaseModel):
    overview: str = Field(description="2-3 sentence factual overview of the visit.")
    overview_evidence: list[str] = Field(
        description="Exact quotes from the comments that support the overview."
    )
    discussion_points: list[EvidencedPoint]
    products_discussed: list[EvidencedPoint]
    doctor_feedback: list[EvidencedPoint]
    key_insights: list[EvidencedPoint]
    observations: list[EvidencedPoint]
    next_steps: list[EvidencedPoint]


class OverviewOnly(BaseModel):
    """Final step for long visits summarised in parts: one overview of the whole visit."""
    overview: str = Field(description="2-3 sentence factual overview of the visit.")
    overview_evidence: list[str] = Field(description="Exact quotes, copied from the quotes provided.")
