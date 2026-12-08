from pathlib import Path
from tests.frontend_contract import read_feature


ROOT = Path(__file__).resolve().parents[2]


def test_raster_controls_expose_pipeline_readiness_and_handoff() -> None:
    raster_controls = read_feature("datasets")

    assert "rasterReadinessItems" in raster_controls
    assert "rasterGuardrailItems" in raster_controls
    assert "Gereedheid van rasterverwerking" in raster_controls
    assert "Bestandsprofiel" in raster_controls
    assert "Coördinatenstelsel" in raster_controls
    assert "Voorbeeldweergave" in raster_controls
    assert "Laatste beeldtegelmanifest" in raster_controls
    assert "Werkgebied voor begrenzing" in raster_controls
    assert "Veiligheidscontroles" in raster_controls
    assert "selectedRasterMetadata?.crs" in raster_controls
    assert "rasterPreview ?" in raster_controls
    assert "isRasterTileInputValid" in raster_controls


def test_raster_pipeline_readiness_css_contracts() -> None:
    css = (ROOT / "frontend" / "src" / "styles" / "app.css").read_text(encoding="utf-8")

    assert ".raster-readiness-surface" in css
    assert ".raster-readiness-grid" in css
    assert ".raster-readiness-item" in css
    assert ".raster-readiness-state" in css
    assert ".raster-guardrail-surface" in css
    assert ".raster-guardrail-list" in css
    assert ".raster-manifest-handoff" in css
    assert "grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr));" in css
