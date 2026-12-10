from pathlib import Path
from tests.frontend_contract import read_frontend_styles


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_quality_workspace_uses_compact_evidence_review_layout() -> None:
    css = read_frontend_styles()

    assert "Sprint 115 QA/Exports usability pass" in css
    assert ".workspace-grid-analysis" in css
    assert "grid-template-columns: minmax(19rem, 0.82fr) minmax(26rem, 1.18fr)" in css
    assert ".quality-drilldown-grid" in css
    assert "grid-template-columns: repeat(3, minmax(0, 1fr))" in css
    assert ".quality-provenance-pre" in css
    assert "max-height: 7.5rem" in css


def test_export_workspace_uses_compact_handoff_layout() -> None:
    css = read_frontend_styles()

    assert ".workspace-grid-exports" in css
    # The Sprint 115 export grid was always overridden by the atlas export grid (removed in PR #19).
    assert "grid-template-columns: minmax(32rem, 1.45fr) minmax(20rem, 0.72fr)" in css
    assert ".latest-artifact-grid" in css
    assert "grid-template-columns: repeat(5, minmax(0, 1fr))" in css
    assert ".handoff-action-grid" in css
    assert "grid-template-columns: repeat(3, minmax(0, 1fr))" in css
