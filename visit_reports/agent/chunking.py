"""Split a visit's notes into parts that each fit the model's context window.

Notes have no length limit. When everything fits in one request (the normal
case) nothing changes. Otherwise the notes are packed into consecutive parts; a
note that is itself too long is cut at paragraph, then sentence boundaries, and
only as a last resort mid-text. Each piece keeps its note id, so evidence
quotes are still checked against the original notes.
"""
from __future__ import annotations

import re
from dataclasses import replace

from django.conf import settings

from ..source import Visit, VisitComment
from .prompts import build_messages

_SENTENCE_END = re.compile(r"(?<=[.!?؟。])\s+")
_PER_NOTE_LABEL = 48  # "[Comment 12 | 2026-12-06 13:05]\n" + blank line


def budget_chars(visit: Visit) -> int:
    """How many characters of notes fit in one request next to the fixed prompt."""
    usable_tokens = settings.OLLAMA_NUM_CTX - settings.OLLAMA_MAX_OUTPUT_TOKENS - 256
    fixed = sum(len(m["content"]) for m in build_messages(replace(visit, comments=())))
    return max(1000, int((usable_tokens * 3 - fixed) * 0.9))  # ~3 chars/token, 10% safety margin


def _split_text(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    pieces, current = [], ""
    units = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    for unit in units:
        sub = [unit] if len(unit) <= limit else [s for s in _SENTENCE_END.split(unit) if s.strip()]
        for s in sub:
            while len(s) > limit:            # one enormous sentence: hard cut
                pieces.append(s[:limit]); s = s[limit:]
            if current and len(current) + 2 + len(s) > limit:
                pieces.append(current); current = ""
            current = f"{current}\n\n{s}" if current else s
    if current:
        pieces.append(current)
    return pieces


def chunk_visit(visit: Visit, limit: int | None = None) -> list[Visit]:
    """One Visit per part; a single-element list when everything fits."""
    limit = limit or budget_chars(visit)
    piece_limit = max(200, limit - _PER_NOTE_LABEL)
    parts, current, size = [], [], 0
    for c in visit.comments:
        for text in _split_text(c.text, piece_limit):
            cost = len(text) + _PER_NOTE_LABEL
            if current and size + cost > limit:
                parts.append(current); current, size = [], 0
            current.append(VisitComment(c.comment_id, text, c.created_at)); size += cost
    if current or not parts:
        parts.append(current)
    return [replace(visit, comments=tuple(p)) for p in parts]
