from __future__ import annotations

import json
from io import BytesIO
from urllib.parse import parse_qs, urlparse

import pytest
from shapely.geometry import box, mapping
from shapely.ops import transform

from app.core.config import Settings
from app.services.official_vector_acquisition_service import (
    _TO_WGS84,
    OfficialVectorAcquisitionService,
)


class ProviderResponse(BytesIO):
    def __init__(self, content: bytes, content_type: str) -> None:
        super().__init__(content)
        self.content_type = content_type

    def getheader(self, name: str) -> str | None:
        return self.content_type if name.lower() == "content-type" else None


def test_flood_catalog_has_both_brussels_origins_as_distinct_products():
    products = [
        item
        for item in OfficialVectorAcquisitionService.list_products()
        if item["source_name"] == "brussels_flood_hazard"
    ]
    assert {item["key"] for item in products} == {
        "brussels_flood_hazard_pluvial_2025",
        "brussels_flood_hazard_fluvial_2025",
    }
    assert all(
        item["coverage_zones"] == ["brussels"]
        and item["theme"] == "flood_hazard"
        and item["source_version"] == "2025"
        and "CC BY 4.0" in item["license_note"]
        for item in products
    )


@pytest.mark.parametrize(("origin", "hit_count"), [("pluvial", 1), ("fluvial", 1), ("fluvial", 0)])
def test_bounded_brussels_wfs_preserves_hazard_origin_and_native_class(origin, hit_count):
    product = OfficialVectorAcquisitionService._product(f"brussels_flood_hazard_{origin}_2025")
    metric_scope = box(148500, 170500, 149000, 171000)
    scope = transform(_TO_WGS84.transform, metric_scope)
    source_geometry = box(148400, 170600, 148600, 170700)
    requests = []

    def opener(request, **_kwargs):
        requests.append(request.full_url)
        url = urlparse(request.full_url)
        params = parse_qs(url.query)
        assert url.netloc == "ows.environnement.brussels"
        assert url.path == "/water"
        assert params["version"] == ["1.1.0"]
        assert params["typeName"] == [f"flood_hazardmap_{origin}_2025"]
        assert params["bbox"] == ["148500.000,170500.000,149000.000,171000.000,EPSG:31370"]
        if params.get("resultType") == ["hits"]:
            hits = (
                '<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs" '
                f'numberOfFeatures="{hit_count}" />'
            )
            return ProviderResponse(hits.encode(), "text/xml")
        assert params["sortBy"] == ["gid"]
        assert params["maxFeatures"] == ["1"]
        assert params["outputFormat"] == ["GeoJSON"]
        payload = {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::31370"}},
            "features": [
                {
                    "type": "Feature",
                    "id": f"{product.collection}.3550",
                    "geometry": mapping(source_geometry),
                    "properties": {
                        "gid": 3550,
                        "class": "T100",
                        "code_alea": "2",
                        "legende_nl": "middelgrote kans",
                        "legende_fr": "aléa moyen",
                    },
                },
            ],
        }
        return ProviderResponse(json.dumps(payload).encode(), "application/geo+json")

    features, transfer = OfficialVectorAcquisitionService._fetch_features(
        product, scope, metric_scope, "brussels", Settings(_env_file=None), opener,
    )

    assert len(requests) == transfer["page_count"] == hit_count + 1
    assert len(transfer["response_sha256"]) == len(requests)
    assert transfer["candidate_feature_count"] == len(features) == hit_count
    if not hit_count:
        assert transfer["empty_evidence_kind"] == "wfs_hits"
        return
    feature = features[0]
    assert feature["id"] == f"{product.collection}:3550"
    assert feature["properties"]["class"] == "T100"
    assert feature["properties"]["code_alea"] == "2"
    assert feature["properties"]["geometry_clipped_to_selection"] is True
    assert feature["properties"]["clipped_area_ha"] == pytest.approx(1)
    assert product.primary_metric["metric_key"] == f"brussels_flood_{origin}_hazard_area"
    assert [metric["filter_values"] for metric in product.selection_metrics] == [["T25"], ["T100"], ["T1000"]]
    assert all(metric["filter_property"] == "class" for metric in product.selection_metrics)
