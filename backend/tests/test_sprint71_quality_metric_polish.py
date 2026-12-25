from pathlib import Path
from tests.frontend_contract import read_feature


ROOT = Path(__file__).resolve().parents[2]


def test_quality_panel_promotes_core_metrics_before_raw_metric_list() -> None:
    quality_panel = read_feature("quality")

    assert "CORE_METRIC_ORDER" in quality_panel
    assert "precision" in quality_panel
    assert "recall" in quality_panel
    assert "f1" in quality_panel
    assert "mean_iou" in quality_panel
    assert "false_positive_count" in quality_panel
    assert "false_negative_count" in quality_panel
    assert "qualityMetricValue" in quality_panel
    assert "qualityMetricLabel" in quality_panel


def test_quality_panel_renders_metric_evidence_cards_and_raw_metrics() -> None:
    quality_panel = read_feature("quality")

    assert "quality-metric-grid" in quality_panel
    assert "quality-metric-card" in quality_panel
    assert "quality-metric-card-critical" in quality_panel
    assert "Gemeten kwaliteit" in quality_panel
    assert "Overige meetwaarden" in quality_panel
    assert "!CORE_METRIC_ORDER.includes(metric.metric_key)" in quality_panel
    assert "Alle meetwaarden" not in quality_panel


def test_quality_metric_styles_are_dense_and_responsive() -> None:
    css = (ROOT / "frontend" / "src" / "styles" / "app.css").read_text(encoding="utf-8")

    assert ".quality-metric-grid" in css
    assert "repeat(auto-fit, minmax(7.5rem, 1fr))" in css
    assert ".quality-metric-card" in css
    assert ".quality-metric-card-critical" in css
    assert ".quality-metric-card strong" in css
