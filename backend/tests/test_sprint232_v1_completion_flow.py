from pathlib import Path
from tests.frontend_contract import read_feature


ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_theme_overview_names_the_metric_instead_of_showing_a_bare_value() -> None:
    workspace = read_feature("map_workspace")
    styles = read("frontend/src/styles/app.css")

    assert 'className="geo-theme-result-value"' in workspace
    assert "item.result.summary.metric_label" in workspace
    assert ".geo-theme-result-value" in styles


def test_current_and_historical_results_are_downloadable() -> None:
    workspace = read_feature("map_workspace")

    assert "activeTheme.id}-analysis.json" in workspace
    assert "activeTheme.id}-selection.geojson" in workspace
    assert "application/geo+json" in workspace
    assert "downloadTemporalComparison" in workspace
    assert "Download vergelijking" in workspace
    assert "Kopieer vergelijking" in workspace


def test_completed_analysis_hands_off_to_ai_and_downloads_responsively() -> None:
    app = read_feature("shell")
    workspace = read_feature("map_workspace")
    styles = read("frontend/src/styles/app.css")

    assert "onOpenAssistant: () => void" in workspace
    assert "onOpenExports: () => void" in workspace
    assert "Stel AI-vraag" in workspace
    assert "Bewaar in downloads" in workspace
    assert "persistActiveResultAndOpenDownloads" in workspace
    assert "onPersistMapResult(payload)" in workspace
    assert "onOpenAssistant={() => setActiveWorkspace('assistant')}" in app
    assert "onOpenExports={() => setActiveWorkspace('exports')}" in app
    assert "onPersistMapResult={persistMapResult}" in app
    assert 'className="workspace-persistent-map"' in app
    assert "hidden={activeWorkspace !== 'map'}" in app
    assert "{activeWorkspace === 'map' ? (" not in app
    assert ".geo-result-next-actions" in styles
    assert ".geo-results-panel > .geo-result-next-actions" in styles
    assert ".workspace-persistent-map[hidden]" in styles
