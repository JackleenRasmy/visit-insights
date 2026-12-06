"""Doctor list maintenance (managers/admins): duplicate detection helpers."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from .agent.grounding import normalize

SIMILAR_THRESHOLD = 0.85
_TITLES = re.compile(r"^(dr|doctor|prof|professor|د|دكتور|دكتورة|الدكتور|الدكتورة|أ\.?د)\b\.?\s*", re.IGNORECASE)


def name_key(name: str) -> str:
    """Comparable form of a doctor's name: no title, case, punctuation or spacing
    differences, Arabic letter variants unified. 'Dr. Ahmed  Hassan' -> 'ahmed hassan'."""
    n = normalize(name or "")
    previous = None
    while previous != n:  # "Prof. Dr. ..." -> strip repeatedly
        previous = n
        n = _TITLES.sub("", n).strip()
    return n


def find_duplicates(name: str, doctors: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return (exact_matches, similar_matches) among existing doctors."""
    key = name_key(name)
    exact, similar = [], []
    if not key:
        return exact, similar
    for d in doctors:
        other = name_key(d.get("doctor_name") or "")
        if not other:
            continue
        if other == key:
            exact.append(d)
            continue
        ratio = SequenceMatcher(None, key, other).ratio()
        # also catch "Ahmed Hassan" vs "Ahmed Mohamed Hassan"
        tokens_a, tokens_b = set(key.split()), set(other.split())
        subset = len(tokens_a) >= 2 and len(tokens_b) >= 2 and (tokens_a <= tokens_b or tokens_b <= tokens_a)
        if ratio >= SIMILAR_THRESHOLD or subset:
            similar.append(d)
    return exact, similar
