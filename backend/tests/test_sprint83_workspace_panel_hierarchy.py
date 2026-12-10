from __future__ import annotations

from pathlib import Path
from tests.frontend_contract import read_feature, read_frontend_styles


ROOT = Path(__file__).resolve().parents[2]


def test_overview_uses_named_hierarchy_regions() -> None:
    app = read_feature("shell")

    assert 'className="overview-action-copy"' in app
    assert 'className="quick-action-grid overview-quick-actions"' in app
    assert 'className="quick-action-button"' in app
    assert 'aria-label="Aanbevolen acties"' in app


def test_status_strip_has_compact_section_surface_contracts() -> None:
    css = read_frontend_styles()

    assert ".workbench-status-strip" in css
    assert "background: linear-gradient(180deg, var(--gi-surface), var(--gi-brand-50));" in css
    assert ".status-strip-grid" in css
    # The auto-fit status grid and 5.85rem tile height were always overridden by later
    # same-selector rules (removed in PR #19); assert the declarations that win.
    assert "grid-template-columns: repeat(6, minmax(0, 1fr));" in css
    assert ".status-tile-topline" in css
    assert ".status-tile strong" in css
    assert "min-height: 8rem;" in css


def test_overview_action_callout_is_visually_secondary() -> None:
    css = read_frontend_styles()

    assert ".overview-action-copy" in css
    assert ".overview-quick-actions" in css
    assert ".quick-action-button" in css
    # The gradient was always overridden by the atlas panel surface (removed in PR #19).
    assert ".overview-actions" in css
    assert "background: var(--atlas-surface);" in css
    assert "border-left: 4px solid var(--accent);" in css
    assert "align-content: center;" in css
