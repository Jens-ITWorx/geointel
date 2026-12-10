from pathlib import Path
from tests.frontend_contract import read_feature, read_frontend, read_frontend_styles


ROOT = Path(__file__).resolve().parents[2]


def test_result_state_css_contracts() -> None:
    css = read_frontend_styles()

    assert ".result-state" in css
    assert ".result-state-error" in css
    assert ".result-state-empty" in css
    assert ".result-state-loading" in css
    assert ".result-state-ready" in css
    assert ".result-state strong" in css
    assert ".result-state p" in css
    assert "overflow-wrap: anywhere;" in css


def test_quality_and_export_panels_use_result_state_blocks() -> None:
    quality_panel = read_feature("quality")
    export_center = read_feature("exports")

    # PR #19 moved the quality panel onto the shared StatusNotice, which renders the
    # same result-state blocks (panel variant) for its error/empty kinds.
    status_notice = read_frontend("components/status/StatusNotice.tsx")
    assert "import { StatusNotice } from '../status/StatusNotice'" in quality_panel
    assert '<StatusNotice kind="error"' in quality_panel
    assert '<StatusNotice kind="empty"' in quality_panel
    assert "variant === 'panel' ? `result-state ${toneClass[kind]}` : null" in status_notice
    assert "error: 'result-state-error'" in status_notice
    assert "empty: 'result-state-empty'" in status_notice
    assert 'className="result-state result-state-error"' in export_center
    assert 'className="result-state result-state-empty"' in export_center
    assert 'className="result-state result-state-loading"' in export_center


def test_ai_labs_use_result_state_blocks() -> None:
    detection_lab = read_feature("detection")
    segmentation_lab = read_feature("segmentation")

    for content in (detection_lab, segmentation_lab):
        assert "result-state-loading" in content
        assert "result-state-error" in content
        assert "result-state-empty" in content
        assert "result-state-ready" in content
