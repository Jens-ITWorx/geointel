from __future__ import annotations

from pathlib import Path
from tests.frontend_contract import read_feature


ROOT = Path(__file__).resolve().parents[2]


def test_data_workspace_panels_use_operator_friendly_cards_and_forms() -> None:
    project_panel = (ROOT / "frontend" / "src" / "components" / "project" / "ProjectPanel.tsx").read_text(
        encoding="utf-8"
    )
    area_panel = (ROOT / "frontend" / "src" / "components" / "project" / "AreaPanel.tsx").read_text(
        encoding="utf-8"
    )
    dataset_panel = read_feature("datasets")

    assert "compact-form" in project_panel
    assert "entity-card-active" in project_panel
    assert "<h2>Gebieden</h2>" in area_panel
    assert "compact-form" in area_panel
    assert "entity-card-active" in area_panel
    assert "dataset-upload-form" in dataset_panel
    assert "dataset-card" in dataset_panel
    assert "status-badge-ready" in dataset_panel


def test_map_and_ai_workspaces_use_task_blocks_not_raw_stacks() -> None:
    map_workspace = read_feature("map_workspace")
    detection_lab = "\n".join(
        (
            (ROOT / "frontend" / "src" / "components" / "detection" / "DetectionLab.tsx").read_text(encoding="utf-8"),
            (ROOT / "frontend" / "src" / "components" / "detection" / "DetectionModelManagement.tsx").read_text(encoding="utf-8"),
        )
    )
    segmentation_lab = read_feature("segmentation")
    styles = (ROOT / "frontend" / "src" / "styles" / "app.css").read_text(encoding="utf-8")

    assert "map-toolbar" in map_workspace
    assert "layer-control-card" in map_workspace
    assert "Kwaliteit controleren" in map_workspace
    assert "model-list" in detection_lab
    assert "lab-block" in detection_lab
    assert "lab-form-grid" in detection_lab
    assert "model-list" in segmentation_lab
    assert "lab-block" in segmentation_lab
    assert ".dataset-upload-form" in styles
    assert ".map-toolbar" in styles
    assert ".workspace-grid-ai .lab-form-grid" in styles
