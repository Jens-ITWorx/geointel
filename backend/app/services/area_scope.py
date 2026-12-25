"""Coverage scope label for data acquired over a saved work area."""

from __future__ import annotations

from app.models import Area


def area_coverage_scope(area: Area | None) -> str:
    """Return ``municipality`` only for an official municipality Area.

    Municipality Areas are named "Gemeente <name> - NIS <code>". Province,
    region and drawn Areas are clipped to their own outline, but they are not
    a municipality and are labelled as a bounded selection.
    """
    if area is not None and str(area.name or "").strip().casefold().startswith("gemeente "):
        return "municipality"
    return "bounded_selection"
