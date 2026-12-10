"""The open insights toggle must sit next to the drawer, not under it.

The CSS refactor of 2026-11-18 (8f1efbf2) folded the toggle base rule into
``.workbench-shell .geo-results-toggle { right: 0 }``. The plain
``.geo-results-toggle-open`` offsets lost on specificity, so the open toggle
("Sluit inzichten") stayed at the viewport edge underneath the drawer at every
width. The release UX audit found it on 2026-11-19.
"""

from __future__ import annotations

import re
from pathlib import Path

CSS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "styles" / "geointel-system.css"


def test_open_toggle_offsets_outrank_the_base_toggle_rule() -> None:
    css = CSS.read_text(encoding="utf-8")

    assert ".workbench-shell .geo-results-toggle {" in css
    open_rules = re.findall(r"^\s*([^{}\n]*geo-results-toggle-open[^{}\n]*)\{", css, re.M)
    assert open_rules, "no open-toggle rule found"
    for selector in open_rules:
        assert selector.strip().startswith(".workbench-shell .geo-results-toggle.geo-results-toggle-open"), selector
