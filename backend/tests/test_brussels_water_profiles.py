from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from shapely.geometry import LineString, box, mapping
from shapely.ops import transform

from app.core.config import Settings
from app.services.official_vector_acquisition_service import (
    _TO_WGS84,
    OfficialVectorAcquisitionService,
)


@pytest.mark.parametrize("count", (0, 1))
def test_brussels_profile_index_preserves_measurement_attributes_without_depth_metrics(monkeypatch, count):
    service = OfficialVectorAcquisitionService
    product = service._product("brussels_water_atlas_cross_sections")
    metric_scope = box(146460, 174560, 146505, 174620)
    scope = transform(_TO_WGS84.transform, metric_scope)
    line = LineString([(146483.20, 174586.17), (146484.77, 174596.28)])
    label = "14/01/2015 - 16/06/2015"
    document_url = "https://app.bruxellesenvironnement.be/geodata/water/atlas/MOL_2183_profil.pdf"

    def read_page(url, _settings, _opener, *, json_listing=False, hits_listing=False):
        assert not json_listing
        parsed = urlparse(url)
        assert parsed.netloc == "ows.environnement.brussels" and parsed.path == "/water"
        assert parse_qs(parsed.query)["typeName"] == ["water_atlas_cross_section"]
        if hits_listing:
            assert parse_qs(parsed.query)["resultType"] == ["hits"]
            return {"numberMatched": count}, "a" * 64, 10
        return {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::31370"}},
            "features": [{
                "type": "Feature",
                "id": "water_atlas_cross_section.1",
                "geometry": mapping(line),
                "properties": {
                    "gid": 1, "idprofil": "MOL_2183", "date_session": label,
                    "z_min": 24.405, "z_max": 25.335, "fiche": f'<a href="{document_url}">link pdf</a>',
                },
            }],
        }, "b" * 64, 120

    monkeypatch.setattr(service, "_read_page", read_page)
    features, receipt = service._fetch_features(product, scope, metric_scope, "brussels", Settings(_env_file=None), None)

    assert len(features) == receipt["candidate_feature_count"] == count
    if not count:
        assert receipt["empty_evidence_kind"] == "wfs_hits"
        return
    feature = features[0]
    properties = feature["properties"]
    assert feature["id"] == "water_atlas_cross_section:1"
    assert all(len(coordinate) == 2 for coordinate in feature["geometry"]["coordinates"])
    assert (properties["date_session"], properties["z_min"], properties["z_max"]) == (label, 24.405, 25.335)
    assert properties["profile_pdf_url"] == document_url
    assert "fiche" not in properties
    assert product.primary_metric["method"] == "feature_count"
    assert product.primary_metric["unit"] == "profielen"
    assert product.selection_metrics == ()
