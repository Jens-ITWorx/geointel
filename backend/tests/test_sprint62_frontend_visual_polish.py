from __future__ import annotations

from pathlib import Path
from tests.frontend_contract import read_feature


ROOT = Path(__file__).resolve().parents[2]


def test_frontend_shell_has_atlas_workbench_contracts() -> None:
    app = read_feature("shell")
    css = (ROOT / "frontend" / "src" / "styles" / "atlas-workbench.css").read_text(
        encoding="utf-8"
    )
    navigation = read_feature("shell")

    assert "workspace-command-bar" not in app
    assert "workspace-nav-cluster" not in app
    assert "WorkbenchNavigation" in app
    assert "lucide-react" in navigation
    assert "--atlas-nav-width" in css
    assert ".workbench-stage" in css
    assert ".geo-explorer-layout" in css
    assert "grid-template-columns: 15.75rem minmax(28rem, 1fr) 20rem;" in css
    assert ".workspace-panel" in css
    assert ".geo-assistant-panel" in css


def test_primary_panels_use_empty_state_components() -> None:
    project_panel = (ROOT / "frontend" / "src" / "components" / "project" / "ProjectPanel.tsx").read_text(
        encoding="utf-8"
    )
    dataset_panel = read_feature("datasets")
    detection_lab = read_feature("detection")
    segmentation_lab = read_feature("segmentation")

    assert "empty-state" in project_panel
    assert "empty-state" in dataset_panel
    assert "result-summary-card" in detection_lab
    assert "result-summary-card" in segmentation_lab
    assert "table-scroll" in detection_lab
    assert "table-scroll" in segmentation_lab
