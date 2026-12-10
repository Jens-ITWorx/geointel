from pathlib import Path
from tests.frontend_contract import read_frontend_styles


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_calm_workbench_layout_reduces_duplicate_navigation_density() -> None:
    css = read_frontend_styles()

    assert "Sprint 113 calm workbench UX pass" in css
    # `.workspace-command-bar` assertion dropped: no component renders it, so PR #19 removed it as a dead selector.
    assert "display: none;" in css
    assert ".workbench-layout" in css
    # The 10.25rem/18.5rem columns were always overridden by the geointel-system layout (removed in PR #19).
    assert "grid-template-columns: var(--gi-sidebar-w) minmax(0, 1fr)" in css


def test_calm_workbench_layout_keeps_mobile_safe_navigation() -> None:
    css = read_frontend_styles()

    assert "@media (max-width: 620px)" in css
    assert ".workbench-sidebar .nav-item" in css
    # min-width: 7.75rem (620px) was always overridden by the later 920px atlas rule (removed in PR #19).
    assert "min-width: 4.4rem" in css
    assert ".status-strip-grid" in css
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in css
