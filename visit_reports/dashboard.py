"""Numbers and chart geometry for the dashboard.

Everything is computed here and drawn as plain SVG/HTML by the template, so the
dashboard needs no chart library and works offline. Advisors see their own
visits; managers see everyone's.
"""
from __future__ import annotations

import math
from collections import Counter, OrderedDict
from datetime import date, timedelta

from django.db.models import Count
from django.utils import timezone

from .agent.schema import SECTIONS
from .models import Doctor, NoteAttachment, Visit, VisitDoctor, VisitNote, VisitReport

# Categorical slots (validated: lightness band, chroma, CVD and normal-vision
# separation all pass on white). Order is fixed - colour follows the category.
SLOTS = ["#4A5BD0", "#EC4647", "#00B894", "#F2A600", "#EE7FAC"]
OTHER = "#B5B8C8"
NAVY = "#2B3487"

PERIODS = OrderedDict([("30d", ("Last 30 days", 30)), ("90d", ("Last 90 days", 90)),
                       ("12m", ("Last 12 months", 365)), ("all", ("All time", None))])
DEFAULT_PERIOD = "90d"
NOTE_TYPES = [("typed", "Typed", SLOTS[0]), ("document", "Document", SLOTS[1]), ("audio", "Voice", SLOTS[2])]


# ---------------------------------------------------------------- helpers

def _nice_ceiling(value: float) -> tuple[int, int]:
    """(axis max, tick step) with clean steps of 1, 2 or 5 x 10^k and ~4 ticks."""
    if value <= 4:
        return 4, 1
    raw = value / 4
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    return int(math.ceil(value / step) * step), int(step)


def _pct(part, whole) -> int:
    return round(100 * part / whole) if whole else 0


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _add_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


# ---------------------------------------------------------------- chart geometry

def _columns(buckets: list[tuple[str, str, int]]) -> dict:
    """Column chart: buckets = [(short label, long label, value)]."""
    W, H, left, right, top, bottom = 680, 230, 36, 8, 12, 30
    plot_w, plot_h = W - left - right, H - top - bottom
    vmax, step = _nice_ceiling(max((v for *_, v in buckets), default=0))
    n = max(len(buckets), 1)
    band = plot_w / n
    bar = min(24, band * 0.6)
    show_every = 1 if n <= 13 else math.ceil(n / 12)
    cols = []
    for i, (short, long, v) in enumerate(buckets):
        x = left + band * i + (band - bar) / 2
        h = (v / vmax) * plot_h if vmax else 0
        y = top + plot_h - h
        r = min(4, h, bar / 2)
        # rounded data-end (top), square at the baseline
        path = (f"M{x:.1f},{top + plot_h:.1f} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} "
                f"H{x + bar - r:.1f} Q{x + bar:.1f},{y:.1f} {x + bar:.1f},{y + r:.1f} V{top + plot_h:.1f} Z") if v else ""
        cols.append({"path": path, "label": short if i % show_every == 0 else "", "x_mid": x + bar / 2, "y": round(y),
                     "tip": f"{long}: {v} visit{'s' if v != 1 else ''}", "value": v,
                     "hit_x": left + band * i, "hit_w": band, "long": long})
    ticks = [{"y": top + plot_h - (t / vmax) * plot_h, "label": t} for t in range(0, vmax + 1, step)]
    peak = max(cols, key=lambda c: c["value"], default=None)
    return {"W": W, "H": H, "left": left, "right": W - right, "top": top, "base": top + plot_h, "plot_h": plot_h,
            "label_y": H - 10, "cols": cols, "ticks": ticks,
            "peak": peak if peak and peak["value"] else None}


def _donut(items: list[dict]) -> dict:
    """items: [{label, value, color}] -> SVG annular sectors with a 2px surface gap."""
    cx = cy = 90
    R, r = 82, 56
    total = sum(i["value"] for i in items)
    segs, a = [], -math.pi / 2
    for it in items:
        if not it["value"]:
            continue
        sweep = 2 * math.pi * it["value"] / total
        if sweep >= 2 * math.pi - 1e-6:  # a single category: full ring
            path = (f"M{cx},{cy - R} A{R},{R} 0 1 1 {cx - 0.01},{cy - R} Z "
                    f"M{cx},{cy - r} A{r},{r} 0 1 0 {cx - 0.01},{cy - r} Z")
        else:
            a1 = a + sweep
            large = 1 if sweep > math.pi else 0
            p = lambda rad, ang: (cx + rad * math.cos(ang), cy + rad * math.sin(ang))
            (x0, y0), (x1, y1) = p(R, a), p(R, a1)
            (x2, y2), (x3, y3) = p(r, a1), p(r, a)
            path = (f"M{x0:.2f},{y0:.2f} A{R},{R} 0 {large} 1 {x1:.2f},{y1:.2f} "
                    f"L{x2:.2f},{y2:.2f} A{r},{r} 0 {large} 0 {x3:.2f},{y3:.2f} Z")
        segs.append({**it, "path": path, "pct": _pct(it["value"], total),
                     "tip": f"{it['label']}: {it['value']} ({_pct(it['value'], total)}%)"})
        a += sweep
    return {"segments": segs, "total": total,
            "legend": [{**it, "pct": _pct(it["value"], total)} for it in items]}


def _specialty_colors() -> dict[str, str]:
    """Stable colour per specialty, so a specialty keeps its colour in every period:
    the five specialties with the most doctors overall get the five slots."""
    overall = Counter((s or "No specialty") for s in Doctor.objects.values_list("specialty", flat=True))
    ranked = sorted(overall.items(), key=lambda kv: (-kv[1], kv[0]))
    return {name: SLOTS[i] for i, (name, _) in enumerate(ranked[:len(SLOTS)])}


def _fold(counter: Counter, colors: dict[str, str]) -> list[dict]:
    """Categories with a fixed colour (in slot order), everything else folded into 'Other'."""
    items = [{"label": k, "value": counter[k], "color": c} for k, c in colors.items() if counter.get(k)]
    rest = {k: v for k, v in counter.items() if k not in colors and v}
    if rest:
        items.append({"label": f"Other ({len(rest)})", "value": sum(rest.values()), "color": OTHER})
    return items


def _ranked(rows: list[tuple[str, str, int]], limit: int = 6) -> dict:
    """Ranked horizontal bars: rows = [(label, sublabel, value)]."""
    rows = sorted(rows, key=lambda r: (-r[2], r[0]))[:limit]
    top = max((v for *_, v in rows), default=0)
    return {"rows": [{"label": l, "sub": s, "value": v, "width": max(2, round(100 * v / top)) if top else 0}
                     for l, s, v in rows]}


# ---------------------------------------------------------------- the dashboard

def build(user, period: str, advisor_id: str | None) -> dict:
    if period not in PERIODS:
        period = DEFAULT_PERIOD
    label, days = PERIODS[period]
    today = timezone.localdate()
    start = today - timedelta(days=days - 1) if days else None

    scope = Visit.objects.all()
    if advisor_id is not None:
        scope = scope.filter(advisor_id=int(advisor_id))
    visits = scope.filter(visit_date__gte=start, visit_date__lte=today) if start else scope
    visit_ids = list(visits.values_list("pk", flat=True))
    n_visits = len(visit_ids)

    prev = None
    if start:
        prev = scope.filter(visit_date__gte=start - timedelta(days=days), visit_date__lt=start).count()

    links = VisitDoctor.objects.filter(visit_id__in=visit_ids).select_related("doctor")
    doctors = {}
    visits_per_doctor = Counter()
    for vd in links:
        doctors[vd.doctor_id] = vd.doctor
        visits_per_doctor[vd.doctor_id] += 1

    note_ids = list(VisitNote.objects.filter(visit_id__in=visit_ids).values_list("pk", flat=True))
    kinds = {}
    for note_id, kind in NoteAttachment.objects.filter(note_id__in=note_ids).values_list("note_id", "kind").order_by("pk"):
        kinds.setdefault(note_id, kind)
    note_type_count = Counter(kinds.get(n, "typed") for n in note_ids)

    latest = {}
    for r in VisitReport.objects.filter(visit_id__in=visit_ids, status=VisitReport.Status.COMPLETED).order_by("-version"):
        latest.setdefault(r.visit_id, r)
    key_insights = sum(len(s.get("items") or []) for r in latest.values()
                       for s in (r.content or {}).get("sections", []) if s.get("key") == "key_insights")

    # visits over time: weekly for short periods, monthly otherwise
    dates = Counter(visits.values_list("visit_date", flat=True))
    buckets = []
    if days and days <= 90:
        wk = start - timedelta(days=start.weekday())
        while wk <= today:
            end = wk + timedelta(days=6)
            v = sum(c for d, c in dates.items() if wk <= d <= end)
            buckets.append((wk.strftime("%d %b").lstrip("0"), f"Week of {wk.strftime('%d %b %Y').lstrip('0')}", v))
            wk += timedelta(days=7)
        grain = "week"
    else:
        first = start or (min(dates) if dates else today)
        m = _month_start(max(first, today - timedelta(days=730)))
        while m <= today:
            nxt = _add_month(m)
            v = sum(c for d, c in dates.items() if m <= d < nxt)
            buckets.append((m.strftime("%b") if m.month != 1 else m.strftime("%b %y"), m.strftime("%B %Y"), v))
            m = nxt
        grain = "month"

    specialty = Counter((d.specialty or "No specialty") for d in doctors.values())
    note_items = [{"label": lbl, "value": note_type_count.get(key, 0), "color": col} for key, lbl, col in NOTE_TYPES]

    completeness = []
    for spec in SECTIONS:
        have = sum(1 for r in latest.values() for s in (r.content or {}).get("sections", [])
                   if s.get("key") == spec.key and s.get("items"))
        completeness.append({"label": spec.title, "have": have, "of": len(latest), "pct": _pct(have, len(latest))})

    by_advisor = None
    if advisor_id is None:
        rows = visits.values("advisor__first_name", "advisor__last_name", "advisor__username").annotate(n=Count("id"))
        by_advisor = _ranked([((f"{r['advisor__first_name']} {r['advisor__last_name']}".strip() or r["advisor__username"]),
                               "", r["n"]) for r in rows], limit=8)

    delta = None
    if prev is not None:
        diff = n_visits - prev
        delta = {"diff": diff, "abs": abs(diff), "up": diff > 0, "down": diff < 0,
                 "pct": _pct(abs(diff), prev) if prev else None}

    return {
        "period": period, "period_label": label, "periods": [(k, v[0]) for k, v in PERIODS.items()],
        "is_empty": n_visits == 0,
        "kpi": {
            "visits": n_visits, "delta": delta,
            "doctors": len(doctors), "notes": len(note_ids), "key_insights": key_insights,
            "reported": len(latest), "report_pct": _pct(len(latest), n_visits),
        },
        "timeline": _columns(buckets), "grain": grain, "timeline_rows": [(l, v) for _, l, v in buckets],
        "specialty": _donut(_fold(specialty, _specialty_colors())),
        "note_types": _donut([i for i in note_items]),
        "top_doctors": _ranked([(d.full_name, d.specialty or "", visits_per_doctor[pk]) for pk, d in doctors.items()]),
        "completeness": completeness, "reports_considered": len(latest),
        "by_advisor": by_advisor,
        "colors": {"navy": NAVY},
    }
