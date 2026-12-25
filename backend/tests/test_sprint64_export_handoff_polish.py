from pathlib import Path
from tests.frontend_contract import read_feature


ROOT = Path(__file__).resolve().parents[2]


def test_export_center_surfaces_handoff_readiness_context() -> None:
    export_center = read_feature("exports")

    assert 'className="handoff-summary-card"' in export_center
    assert 'className="handoff-readiness-grid"' in export_center
    assert 'className="handoff-action-grid"' in export_center
    assert 'className="export-type-badge"' in export_center
    assert "Laatste bestand" in export_center
    assert "Leesbaar rapport" in export_center
    assert "Gebouwanalyse" in export_center
    assert "Segmentatieanalyse" in export_center
    assert "selectedDetectionRunId ? 'gekozen analyse' : 'geen'" in export_center
    assert "selectedSegmentationRunId ? 'gekozen analyse' : 'geen'" in export_center


def test_export_handoff_polish_has_responsive_styles() -> None:
    css = (ROOT / "frontend" / "src" / "styles" / "app.css").read_text(encoding="utf-8")

    assert ".handoff-summary-card" in css
    assert ".handoff-readiness-grid" in css
    assert ".handoff-action-grid" in css
    assert ".export-type-badge" in css
    assert ".handoff-action-card" in css
    assert "grid-template-columns: repeat(4, minmax(0, 1fr));" in css
    assert ".handoff-action-grid" in css and "@media (max-width: 980px)" in css
