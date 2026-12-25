from pathlib import Path
from tests.frontend_contract import read_feature


ROOT = Path(__file__).resolve().parents[2]


def test_long_context_names_remain_compact_and_inspectable() -> None:
    app = read_feature("shell")
    status = (
        ROOT / "frontend" / "src" / "components" / "WorkbenchStatusStrip.tsx"
    ).read_text(encoding="utf-8")
    css = (ROOT / "frontend" / "src" / "styles" / "app.css").read_text(
        encoding="utf-8"
    )

    assert "selectedProject?.name === REGIONAL_WORKSPACE_PROJECT_NAME" in app
    assert "? REGIONAL_WORKSPACE_LABEL" in app
    assert "const datasetContextLabel = activeWorkspace === 'map' && mapContextSourceLabel" in app
    assert ": analysisMapLayerActive && mapFeatureCollection" in app
    assert "? getDatasetDisplayName(selectedDataset)" in app
    assert "`${mapLayerLabel} · controle vereist`" in app
    assert "<dd title={projectContextLabel}>{projectContextLabel}</dd>" in app
    assert "<dd title={`${datasetContextLabel}, ${layerContextLabel}`}>{datasetContextLabel}</dd>" in app
    assert "<strong title={item.value}>{item.value}</strong>" in status
    assert ".status-tile > strong" in css
    assert "-webkit-line-clamp: 2;" in css
