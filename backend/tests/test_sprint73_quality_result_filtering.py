from pathlib import Path
from tests.frontend_contract import read_feature


ROOT = Path(__file__).resolve().parents[2]


def test_quality_panel_adds_result_filters_and_density_limit() -> None:
    quality_panel = read_feature("quality")

    assert "useState" in quality_panel
    assert "qualityStatusFilter" in quality_panel
    assert "qualityTypeFilter" in quality_panel
    assert "qualitySearchQuery" in quality_panel
    assert "qualityMatchesSearch" in quality_panel
    assert "filteredQualityChecks = useMemo" in quality_panel
    assert "visibleQualityChecks = showAllQualityChecks ? filteredQualityChecks : filteredQualityChecks.slice(0, 8)" in quality_panel
    assert "quality-history-controls" in quality_panel
    assert "Kwaliteitsresultaten zoeken" in quality_panel
    assert "Alle statussen" in quality_panel
    assert "Alle types" in quality_panel
    assert "Filters wissen" in quality_panel
    assert "Alle kwaliteitsresultaten tonen" in quality_panel
    assert "Geen kwaliteitsresultaten voldoen aan de filters." in quality_panel


def test_quality_filter_styles_reuse_dense_history_patterns() -> None:
    css = (ROOT / "frontend" / "src" / "styles" / "app.css").read_text(encoding="utf-8")

    assert ".quality-history-controls" in css
    assert "repeat(auto-fit, minmax(9rem, 1fr))" in css
    assert ".quality-history-controls label" in css
    assert ".quality-history-controls button" in css
    assert ".quality-list-count" in css
