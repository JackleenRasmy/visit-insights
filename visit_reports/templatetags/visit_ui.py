from django import template

register = template.Library()

_TITLES = {"dr", "dr.", "prof", "prof.", "mr", "mrs", "ms"}


@register.filter
def initials(name):
    """'Dr. Ahmed Hassan' -> 'AH'"""
    parts = [p for p in str(name or "").split() if p.lower() not in _TITLES]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


@register.filter
def duration(seconds):
    """83.4 -> '1:23'"""
    try:
        s = int(round(float(seconds)))
    except (TypeError, ValueError):
        return ""
    return f"{s // 60}:{s % 60:02d}"


@register.simple_tag
def asset(path):
    """Static URL with a version stamp (?v=<file mtime>) so browsers always load the
    latest CSS/JS after a change instead of a stale cached copy."""
    import os

    from django.contrib.staticfiles import finders
    from django.templatetags.static import static

    url = static(path)
    found = finders.find(path)
    if found:
        url += f"?v={int(os.path.getmtime(found))}"
    return url


@register.filter
def name_head(name):
    """'Dr. Ahmed Hassan' -> 'Dr. Ahmed' (everything but the last word)."""
    parts = str(name or "").split()
    return " ".join(parts[:-1])


@register.filter
def name_tail(name):
    """'Dr. Ahmed Hassan' -> 'Hassan' (the last word, set in the brand colour)."""
    parts = str(name or "").split()
    return parts[-1] if parts else ""
