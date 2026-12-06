"""Hallucination guard.

The LLM must back every statement with a verbatim quote. Here we check every
quote against the advisor's saved notes and drop anything that cannot be
found. We also reject statements that contain numbers (doses, dates,
quantities...) that do not appear anywhere in the source.

"Missing information" is computed here deterministically - it never depends on
the LLM.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from ..source import Visit
from .schema import SECTIONS, LLMReport

MATCH_THRESHOLD = 0.9
MIN_EVIDENCE_CHARS = 4

_ARABIC_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_ARABIC_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})
_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|…)\s*")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")

HEADER_LABELS = {
    "visit_date": "Visit date",
    "doctor_name": "Doctor name",
    "doctor_specialty": "Doctor specialty",
    "institution": "Institution",
    "advisor_name": "Medical Advisor",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()
    # Arabic-Indic and other unicode digits -> ASCII digits
    text = re.sub(r"\d", lambda m: str(unicodedata.digit(m.group(), 0)), text)
    text = _ARABIC_DIACRITICS.sub("", text).translate(_ARABIC_LETTERS)
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _fragment_score(fragment: str, comment: str) -> float:
    if fragment in comment:
        return 1.0
    sm = SequenceMatcher(None, fragment, comment, autojunk=False)
    matched = sum(b.size for b in sm.get_matching_blocks() if b.size >= 3)
    return matched / len(fragment)


def locate_evidence(evidence: str, comments: list[tuple[str, str]]) -> tuple[float, list[str]]:
    """Return (score, comment_ids) for the best match of ``evidence``.

    ``comments`` is a list of (comment_id, normalized_text). Quotes containing
    an ellipsis are split and every fragment must match.
    """
    fragments = [normalize(f) for f in _ELLIPSIS.split(evidence or "")]
    fragments = [f for f in fragments if f]
    if not fragments or sum(len(f) for f in fragments) < MIN_EVIDENCE_CHARS:
        return 0.0, []
    worst, ids = 1.0, []
    for frag in fragments:
        best_score, best_id = 0.0, None
        for cid, ctext in comments:
            score = _fragment_score(frag, ctext)
            if score > best_score:
                best_score, best_id = score, cid
        worst = min(worst, best_score)
        if best_id and best_id not in ids:
            ids.append(best_id)
    return worst, ids


def _canonical_number(n: str) -> str:
    """'02' -> '2', '1,000' -> '1000', '10.50' -> '10.5' so formatting differences don't count."""
    n = n.replace(",", "")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n.lstrip("0") or "0"


def _unsupported_numbers(text: str, source_text: str) -> list[str]:
    source_numbers = {_canonical_number(n) for n in _NUMBER.findall(source_text)}
    return [n for n in _NUMBER.findall(normalize_digits(text))
            if _canonical_number(n) not in source_numbers]


def normalize_digits(text: str) -> str:
    return re.sub(r"\d", lambda m: str(unicodedata.digit(m.group(), 0)), text or "")


def ground_report(raw: LLMReport, visit: Visit) -> dict:
    comments = [(c.comment_id, normalize(c.text)) for c in visit.comments]
    source_text = normalize_digits(
        " ".join([c.text for c in visit.comments] + [str(v) for v in visit.header().values() if v])
    )
    rejected: list[dict] = []

    def check(section: str, point: str, evidence: str):
        point, evidence = (point or "").strip(), (evidence or "").strip()
        if not point:
            return None
        score, ids = locate_evidence(evidence, comments)
        if score < MATCH_THRESHOLD:
            rejected.append({"section": section, "point": point, "evidence": evidence,
                             "reason": "Evidence quote not found in the advisor's comments."})
            return None
        bad_numbers = _unsupported_numbers(point, source_text)
        if bad_numbers:
            rejected.append({"section": section, "point": point, "evidence": evidence,
                             "reason": f"Contains numbers not in the comments: {', '.join(bad_numbers)}"})
            return None
        return {"point": point, "evidence": evidence, "comment_ids": ids, "match_score": round(score, 3)}

    sections, seen = [], set()
    for spec in SECTIONS:
        items = []
        for raw_item in getattr(raw, spec.key):
            key = normalize(raw_item.point)
            if key in seen:
                continue
            item = check(spec.title, raw_item.point, raw_item.evidence)
            if item:
                seen.add(key)
                items.append(item)
        sections.append({"key": spec.key, "title": spec.title, "items": items})

    # Overview: kept only if every supporting quote is verified.
    overview = (raw.overview or "").strip()
    ov_quotes = [q for q in raw.overview_evidence if q and q.strip()]
    ov_ok = verify_overview(overview, ov_quotes, visit)
    if overview and not ov_ok:
        rejected.append({"section": "Overview", "point": overview, "evidence": " | ".join(ov_quotes),
                         "reason": "Overview could not be fully verified against the comments."})

    return {
        "overview": overview if ov_ok else "",
        "sections": sections,
        "missing_information": missing_information(visit, sections),
        "rejected_items": rejected,
        "comment_count": len(visit.comments),
    }


def missing_information(visit: Visit, sections: list[dict]) -> list[str]:
    missing = [
        f"{label}: not recorded."
        for key, label in HEADER_LABELS.items()
        if not getattr(visit, key)
    ]
    if not visit.comments:
        missing.append("No comments were recorded by the Medical Advisor for this visit.")
    missing += [
        f"{s['title']}: not provided in the advisor's comments."
        for s in sections
        if not s["items"]
    ]
    return missing


def empty_content(visit: Visit) -> dict:
    sections = [{"key": s.key, "title": s.title, "items": []} for s in SECTIONS]
    return {
        "overview": "",
        "sections": sections,
        "missing_information": missing_information(visit, sections),
        "rejected_items": [],
        "comment_count": 0,
    }


def verify_overview(overview: str, quotes: list[str], visit: Visit) -> bool:
    """True when the overview has quotes, every quote is found in the notes and it
    mentions no number that isn't in the notes."""
    comments = [(c.comment_id, normalize(c.text)) for c in visit.comments]
    source_text = normalize_digits(
        " ".join([c.text for c in visit.comments] + [str(v) for v in visit.header().values() if v and not isinstance(v, list)])
    )
    quotes = [q for q in quotes if q and q.strip()]
    return bool(overview and quotes) and all(
        locate_evidence(q, comments)[0] >= MATCH_THRESHOLD for q in quotes
    ) and not _unsupported_numbers(overview, source_text)


def merge_contents(contents: list[dict], visit: Visit) -> dict:
    """Combine grounded results from several parts of a long visit into one report.
    Duplicate points are dropped; "not provided" is recomputed for the whole visit.
    The overview is written afterwards from the merged points."""
    by_key = {spec.key: {"key": spec.key, "title": spec.title, "items": []} for spec in SECTIONS}
    seen = set()
    for content in contents:
        for s in content.get("sections", []):
            for item in s.get("items", []):
                k = normalize(item["point"])
                if k and k not in seen:
                    seen.add(k)
                    by_key[s["key"]]["items"].append(item)
    sections = list(by_key.values())
    rejected = [r for c in contents for r in c.get("rejected_items", []) if r.get("section") != "Overview"]
    return {
        "overview": "",
        "sections": sections,
        "missing_information": missing_information(visit, sections),
        "rejected_items": rejected,
        "comment_count": len(visit.comments),
        "parts": len(contents),
    }
