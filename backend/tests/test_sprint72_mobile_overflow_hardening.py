from __future__ import annotations

from pathlib import Path
from tests.frontend_contract import read_frontend_styles


ROOT = Path(__file__).resolve().parents[2]


def test_mobile_overflow_hardening_css_contracts() -> None:
    css = read_frontend_styles()

    assert "overflow-x: hidden;" in css
    assert ".workbench-shell" in css
    assert "max-width: 100vw;" in css
    assert ".workbench-sidebar nav" in css
    assert ".workspace-nav-cluster" in css
    assert ".inspector-tabs" in css
    assert "repeat(2, minmax(0, 1fr))" in css
    assert "overflow-x: clip;" in css
    assert "overscroll-behavior-x: contain;" in css
    assert (
        "section > div:not(.map-controls):not(.feature-inspector):not(.quick-action-grid)"
        ":not(.geo-explorer-layout)"
    ) in css

    # The 920px `display: block` explorer rule was always overridden by a later grid rule
    # (PR #19 removed it as dead CSS). The explorer collapses to one column at 760px.
    explorer_mobile_rule = (
        ".geo-explorer-layout,\n  .workbench-shell-guest .geo-explorer-layout "
        "{ grid-template-columns: minmax(0, 1fr);"
    )
    assert explorer_mobile_rule in css
    enclosing_media = css[: css.index(explorer_mobile_rule)].rsplit("@media", 1)[1]
    assert enclosing_media.startswith(" (max-width: 760px)")

    # Sheets are now concatenated, so locate the compact 620px theme-list rule itself
    # instead of relying on it sitting in the last 620px block.
    compact_theme_start = css.index(".geo-theme-list {\n    max-height: 16rem;")
    assert css[:compact_theme_start].rsplit("@media", 1)[1].startswith(" (max-width: 620px)")
    compact_theme_rule = css[compact_theme_start:].split("}", 1)[0]
    assert "max-height: 16rem;" in compact_theme_rule
    assert "overscroll-behavior-y: contain;" in compact_theme_rule
    # Its `overflow-y: auto` was always overridden by the later base theme-list rule
    # (removed in PR #19); that base rule keeps the list scrollable at every width.
    base_theme_rule = css.split(".geo-theme-list {\n  display: grid;", 1)[1].split("}", 1)[0]
    assert "overflow-y: auto;" in base_theme_rule


def test_long_identifier_wrapping_contracts() -> None:
    css = read_frontend_styles()

    assert ".quality-check-dataset-link" in css
    assert ".quality-score-row strong" in css
    assert ".inspector-field strong" in css
    assert "overflow-wrap: anywhere;" in css
    assert "word-break: break-word;" in css
