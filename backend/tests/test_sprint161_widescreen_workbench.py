from pathlib import Path
from tests.frontend_contract import read_frontend_styles


ROOT = Path(__file__).resolve().parents[2]


def test_workbench_adds_widescreen_layout_contracts() -> None:
    css = read_frontend_styles()

    assert "Sprint 161 widescreen workbench support" in css
    assert "@media (min-width: 1800px)" in css
    # PR #19 removed the original widescreen layout/padding/data-grid declarations as
    # dead CSS (later same-selector rules always overrode them); assert the winners.
    assert ".workbench-layout {\n  display: grid;\n  grid-template-columns: var(--gi-sidebar-w) minmax(0, 1fr);" in css
    assert ".workbench-main {\n    padding: 1.9rem 2.25rem 3rem;" in css
    assert ".workspace-grid-data {\n    grid-template-columns: minmax(18rem, 0.78fr) minmax(28rem, 1.5fr)" in css
    assert (
        ".workspace-grid-analysis,\n  .workspace-grid-ai,\n  .workspace-grid-exports {\n"
        "    grid-template-columns: repeat(2, minmax(0, 1fr));"
    ) in css
    assert ".workspace-grid-data > section:nth-child(3) {\n    grid-column: auto;" in css
    # The original calc(100vh - 18rem) map height was overridden by the later 1800px rule.
    assert (
        ".map-frame-surface .map-container,\n  .workbench-main .map-container {\n"
        "    height: clamp(38rem, 68vh, 58rem);\n    min-height: 38rem;"
    ) in css


def test_workbench_adds_ultrawide_map_priority_contracts() -> None:
    css = read_frontend_styles()

    assert "@media (min-width: 2200px)" in css
    # PR #19 removed the ultrawide layout/data-grid overrides as dead CSS: the base
    # geointel-system layout and the later 1800px data grid always won at >= 2200px.
    assert ".workbench-layout {\n  display: grid;\n  grid-template-columns: var(--gi-sidebar-w) minmax(0, 1fr);" in css
    assert ".workspace-grid-data {\n    grid-template-columns: minmax(18rem, 0.78fr) minmax(28rem, 1.5fr)" in css
    assert css.count(
        ".workspace-grid-analysis,\n  .workspace-grid-ai,\n  .workspace-grid-exports {\n"
        "    grid-template-columns: repeat(2, minmax(0, 1fr));"
    ) == 2
    # The ultrawide map height was overridden by the later 1800px rule, which applies here.
    assert "height: clamp(38rem, 68vh, 58rem);\n    min-height: 38rem;" in css
