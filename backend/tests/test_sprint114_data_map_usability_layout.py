from pathlib import Path
from tests.frontend_contract import read_frontend_styles


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_data_workspace_uses_compact_catalog_layout() -> None:
    css = read_frontend_styles()

    assert "Sprint 114 data/map usability pass" in css
    assert ".workspace-grid-data" in css
    # The Sprint 114 two-column grid was always overridden by the atlas data grid (removed in PR #19).
    assert "grid-template-columns:\n    minmax(14rem, 0.7fr)\n    minmax(27rem, 1.45fr)\n    minmax(18rem, 0.9fr);" in css
    assert ".dataset-action-grid" in css
    assert "grid-template-columns: repeat(4, minmax(0, 1fr))" in css
    assert ".dataset-action-button small" in css
    assert "display: none;" in css


def test_map_workspace_prioritizes_map_before_dense_controls() -> None:
    css = read_frontend_styles()

    assert ".map-context-summary" in css
    assert "order: 1;" in css
    assert ".map-frame-surface" in css
    assert "order: 2;" in css
    assert ".map-control-surface" in css
    assert "order: 3;" in css
    assert ".map-inspection-surface" in css
    assert "order: 6;" in css
    assert "min-height: 34rem;" in css
