from __future__ import annotations

import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from app.core.config import Settings
from app.core.errors import AppError
from app.models import Area, Dataset, Job, Project, VectorFeature
from app.schemas.official_vector import OfficialVectorAcquireRequest
from app.services.coverage_boundary_service import NATIONAL_COVERAGE_PROJECT
from app.services.dataset_service import DatasetService
from app.services.job_service import JobService
from app.services.official_vector_acquisition_service import (
    _TO_LAMBERT72,
    OfficialVectorAcquisitionService,
)
from app.services.vector_feature_service import VectorFeatureService
from geoalchemy2.shape import from_shape
from pyproj import Transformer
from shapely.geometry import MultiPolygon, Polygon, box, mapping
from shapely.ops import transform
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.sql import operators


class FakeQuery:
    def __init__(self, result=None):
        self.result = result

    def filter(self, *conditions):
        rows = self.all()
        if rows and isinstance(rows[0], (Project, Area)):
            for condition in conditions:
                key = condition.left.key
                value = condition.right.value
                if condition.operator is operators.in_op:
                    rows = [row for row in rows if getattr(row, key) in value]
                else:
                    assert condition.operator is operators.eq
                    rows = [row for row in rows if getattr(row, key) == value]
        return FakeQuery(rows)

    def limit(self, count):
        return FakeQuery(self.all()[:count])

    def order_by(self, *_args):
        return self

    def all(self):
        return self.result if isinstance(self.result, list) else []


class FakeSession:
    def __init__(self, rows=None, query_result=None):
        self.rows = rows or {}
        self.query_result = query_result

    def get(self, model, row_id):
        return self.rows.get((model, row_id))

    def query(self, model):
        if model in (Area, Project):
            return FakeQuery([row for (row_model, _), row in self.rows.items() if row_model is model])
        return FakeQuery(self.query_result)


class JsonResponse:
    def __init__(self, payload, content_type="application/geo+json"):
        self.content = json.dumps(payload).encode("utf-8")
        self.content_type = content_type

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size=-1):
        return self.content if size < 0 else self.content[:size]

    def getheader(self, name):
        return self.content_type if name.lower() == "content-type" else None


class XmlResponse(JsonResponse):
    def __init__(self, count):
        self.content = f'<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs" numberOfFeatures="{count}" />'.encode()
        self.content_type = "text/xml"


def request(product_key: str, bbox: tuple[float, float, float, float], area_id=None):
    return OfficialVectorAcquireRequest(
        bbox={
            "min_x": bbox[0],
            "min_y": bbox[1],
            "max_x": bbox[2],
            "max_y": bbox[3],
            "crs": "EPSG:4326",
        },
        area_id=area_id,
        product_key=product_key,
        force_refresh=True,
    )


def area(project_id, name: str, bounds: tuple[float, float, float, float]):
    min_x, min_y, max_x, max_y = bounds
    geometry = MultiPolygon(
        [
            Polygon(
                [
                    (min_x, min_y),
                    (max_x, min_y),
                    (max_x, max_y),
                    (min_x, max_y),
                    (min_x, min_y),
                ]
            )
        ]
    )
    return Area(
        id=uuid4(),
        project_id=project_id,
        name=name,
        geometry=from_shape(geometry, srid=4326),
    )


def test_regional_product_registry_is_explicit_and_source_specific() -> None:
    products = {
        item["key"]: item
        for item in OfficialVectorAcquisitionService.list_products()
    }
    assert products["brussels_water_atlas_cross_sections"]["coverage_zones"] == ["brussels"]
    sigec = products["spw_sigec_agricultural_parcels_2025"]
    assert sigec["source_name"] == "spw_sigec_agricultural_parcels"
    assert sigec["theme"] == sigec["reference_layer_name"] == "agriculture"
    assert sigec["coverage_zones"] == ["wallonia"]
    assert sigec["collection"] == "4"
    assert sigec["source_crs"] == "EPSG:3812"
    assert "CC BY 4.0" in sigec["license_note"]

    assert products["spw_picc_buildings"]["coverage_zones"] == ["wallonia"]
    assert products["spw_picc_roads"]["geometry_types"] == [
        "LineString",
        "MultiLineString",
    ]
    assert products["spw_picc_waterways"]["collection"] == "28"
    assert products["spw_picc_water_surfaces"]["collection"] == "30"
    assert products["spw_flood_hazard_2021"]["collection"] == "2"
    assert products["spw_flood_hazard_2021"]["theme"] == "flood_hazard"
    assert products["spw_flood_hazard_2021"]["coverage_zones"] == ["wallonia"]
    assert products["urbis_buildings"]["coverage_zones"] == ["brussels"]
    assert products["urbis_buildings"]["license_note"] == "Buildings are published under CC0."
    assert "FPS Finance" in products["urbis_cadastral_parcels"]["license_note"]
    # urbis_street_axes is live-validated against the UrbIS WFS capabilities:
    # urbisvector:StreetAxes exposes INSPIRE_ID and LineString geometry. The
    # same capabilities document advertises no hydrography feature type, so
    # Brussels surface water intentionally stays not_configured.
    assert products["urbis_street_axes"]["coverage_zones"] == ["brussels"]
    assert products["urbis_street_axes"]["collection"] == "urbisvector:StreetAxes"
    assert products["urbis_street_axes"]["geometry_types"] == [
        "LineString",
        "MultiLineString",
    ]
    assert products["urbis_street_axes"]["theme"] == "roads"
    assert products["urbis_land_cover_blocks"]["collection"] == "urbisvector:Blocks"
    assert products["urbis_land_cover_blocks"]["theme"] == "land_cover"
    assert products["urbis_forest_parks"]["theme"] == "forest"
    assert products["urbis_water_surfaces"]["theme"] == "water"


@pytest.mark.parametrize("response_case", ["complete", "missing_id", "duplicate_identity", "invalid_campaign"])
def test_sigec_verifies_id_manifest_and_retains_classification(response_case) -> None:
    product = OfficialVectorAcquisitionService._product("spw_sigec_agricultural_parcels_2025")
    scope = box(4.727, 50.550, 4.734, 50.556)
    metric_scope = transform(_TO_LAMBERT72.transform, scope)
    batch_requests = []
    source_geometry = mapping(box(4.726, 50.5505, 4.729, 50.552))

    def feature(object_id):
        stable_id = "first" if object_id == 1 or (object_id == 3 and response_case == "duplicate_identity") else str(object_id)
        return {
            "type": "Feature",
            "id": object_id,
            "geometry": source_geometry,
            "properties": {
                "OBJECTID": object_id,
                "LOCALID": stable_id,
                "CAMPAGNE": 2024 if response_case == "invalid_campaign" else 2025,
                "CROP": "cereals",
                "CROP_ID": "cereals",
                "CULT_CODE": "311",
                "CULT_NOM": "Froment d’hiver",
            },
        }

    def opener(raw_request, **_kwargs):
        url = urlparse(raw_request.full_url)
        assert url.path.endswith("/SIGEC_PARC_AGRI_2025/MapServer/4/query")
        params = parse_qs(url.query)
        if params.get("returnIdsOnly") == ["true"]:
            assert params["geometryType"] == ["esriGeometryEnvelope"]
            assert params["inSR"] == ["4326"]
            assert "geometry" in params
            return JsonResponse({"objectIdFieldName": "OBJECTID", "objectIds": [3, 1, 2]}, "application/json")
        assert "resultOffset" not in params
        ids = [int(item) for item in params["objectIds"][0].split(",")]
        batch_requests.append(ids)
        returned = ids[:-1] if response_case == "missing_id" else ids
        return JsonResponse({
            "type": "FeatureCollection",
            "features": [feature(object_id) for object_id in reversed(returned)],
        })

    settings = Settings(_env_file=None, official_vector_page_size=2)
    if response_case != "complete":
        with pytest.raises(AppError) as raised:
            OfficialVectorAcquisitionService._fetch_features(product, scope, metric_scope, "wallonia", settings, opener)
        assert raised.value.code == (
            "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE" if response_case == "missing_id"
            else "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"
        )
        return

    features, transfer = OfficialVectorAcquisitionService._fetch_features(
        product, scope, metric_scope, "wallonia", settings, opener,
    )
    assert batch_requests == [[1, 2], [3]]
    assert [item["id"] for item in features] == ["4:first", "4:2", "4:3"]
    assert transfer["candidate_feature_count"] == 3
    assert transfer["page_count"] == len(transfer["response_sha256"]) == 3
    first = features[0]["properties"]
    assert first["crop_class"] == "cereals"
    assert first["crop_code"] == "311"
    assert first["crop_label"] == "Froment d’hiver"
    assert first["geometry_clipped_to_selection"] is True
    assert first["clipped_area_ha"] > 0
    row = VectorFeature(
        id=uuid4(), dataset_id=uuid4(), feature_class="agriculture", source_feature_id=features[0]["id"],
        geometry=from_shape(scope, srid=4326), properties_json=first,
    )
    visible_feature = VectorFeatureService._row_to_geojson_feature(row)
    assert visible_feature["properties"]["crop_class"] == "cereals"
    assert any(metric.get("filter_property") == "crop_class_id" for metric in product.selection_metrics)


def test_arcgis_manifest_explicit_null_means_no_parcels() -> None:
    product = OfficialVectorAcquisitionService._product("spw_sigec_agricultural_parcels_2025")
    assert not list(OfficialVectorAcquisitionService._arcgis_id_pages(
        product, Settings(_env_file=None), {"objectIdFieldName": "OBJECTID", "objectIds": None},
    ))
    with pytest.raises(AppError, match="OBJECTID list"):
        list(OfficialVectorAcquisitionService._arcgis_id_pages(
            product, Settings(_env_file=None), {"objectIdFieldName": "OBJECTID"},
        ))


@pytest.mark.parametrize(("product_key", "response", "evidence_kind"), [
    ("spw_sigec_agricultural_parcels_2025", {"objectIdFieldName": "OBJECTID", "objectIds": None}, "arcgis_object_ids"),
    ("brussels_soil_quality_index", 0, "wfs_hits"),
    ("spw_picc_waterways", {"count": 0}, "arcgis_count"),
    ("spw_picc_water_surfaces", {"count": 0}, "arcgis_count"),
    ("spw_flood_hazard_2021", {"count": 0}, "arcgis_count"),
    ("spw_natura2000", {"count": 0}, "arcgis_count"),
    ("spw_cnsw", {"count": 0}, "arcgis_count"),
    ("dov_soil_types", {"type": "FeatureCollection", "features": [], "numberMatched": 0}, "wfs_matched_count"),
])
def test_official_zero_is_a_reusable_job_without_a_dataset(monkeypatch, product_key, response, evidence_kind):
    engine = create_engine("sqlite://")
    Job.__table__.create(engine)
    project_id = uuid4()
    bounds = (4.886, 50.397, 4.895, 50.405)
    calls = []
    requested_bounds = []

    def scope(_db, _project, payload, *_args):
        bounds = [payload.bbox.min_x, payload.bbox.min_y, payload.bbox.max_x, payload.bbox.max_y]
        geometry = box(*bounds)
        metric = transform(_TO_LAMBERT72.transform, geometry)
        return geometry, metric, bounds, list(metric.bounds)

    def opener(req, **_kwargs):
        calls.append(req.full_url)
        if evidence_kind == "arcgis_count":
            params = parse_qs(urlparse(req.full_url).query)
            assert params["geometry"] == [",".join(f"{value:.8f}" for value in requested_bounds[-1])]
            if params.get("returnCountOnly") == ["true"]:
                return JsonResponse(response)
            if params.get("returnIdsOnly") == ["true"]:
                return JsonResponse({"objectIdFieldName": "OBJECTID", "objectIds": None})
            return JsonResponse({"type": "FeatureCollection", "features": []})
        return XmlResponse(response) if isinstance(response, int) else JsonResponse(response)

    monkeypatch.setattr(OfficialVectorAcquisitionService, "_validate_scope", scope)
    monkeypatch.setattr(OfficialVectorAcquisitionService, "_cached_dataset", lambda *_args: None)
    settings = Settings(_env_file=None, official_vector_cache_ttl_hours=2)
    def acquire(db, bounds, force_refresh=False):
        requested_bounds.append(bounds)
        payload = request(product_key, bounds).model_copy(update={"force_refresh": force_refresh})
        return JobService.run_sync_job(
            db, project_id, "vector.official.acquire", payload.model_dump(mode="json"),
            lambda: OfficialVectorAcquisitionService.acquire(db, project_id, payload, settings=settings, opener=opener),
        )

    with Session(engine) as db:
        original = acquire(db, bounds)
        assert original["status"] == "success" and original["output_dataset_id"] is None
        proof = original["result_json"]
        assert proof["verified_empty"] and not proof["reused"]
        assert proof["evidence_kind"] == evidence_kind and proof["product_key"] == product_key
        assert proof["feature_count"] == proof["candidate_feature_count"] == 0
        expected_pages = 2 if evidence_kind == "arcgis_count" else 1
        assert proof["page_count"] == len(proof["response_sha256"]) == expected_pages
        assert all(len(checksum) == 64 for checksum in proof["response_sha256"])
    with Session(engine) as db:
        repeated = acquire(db, bounds)
        assert len(calls) == expected_pages and repeated["output_dataset_id"] is None
        assert repeated["result_json"] == {**proof, "reused": True, "evidence_job_id": str(original["id"])}
        different = acquire(db, (4.885, *bounds[1:]))
        refreshed = acquire(db, bounds, force_refresh=True)
        assert not different["result_json"]["reused"] and not refreshed["result_json"]["reused"]
        assert len(calls) == 3 * expected_pages


@pytest.mark.parametrize(("count_payload", "expected_error"), [
    ({"count": 2}, "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE"),
    ({}, "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"),
    ({"count": False}, "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"),
    ({"count": 0, "exceededTransferLimit": True}, "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"),
    ({"count": 0, "error": {"code": 500}}, "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"),
])
def test_spw_empty_features_require_a_valid_matching_count(count_payload, expected_error):
    product = OfficialVectorAcquisitionService._product("spw_flood_hazard_2021")
    scope = box(4.8660, 50.4642, 4.8662, 50.4644)

    def opener(raw_request, **_kwargs):
        params = parse_qs(urlparse(raw_request.full_url).query)
        if params.get("returnCountOnly") == ["true"]:
            return JsonResponse(count_payload)
        assert params["returnIdsOnly"] == ["true"]
        return JsonResponse({"objectIdFieldName": "OBJECTID", "objectIds": None})

    with pytest.raises(AppError) as exc:
        OfficialVectorAcquisitionService._fetch_features(
            product, scope, transform(_TO_LAMBERT72.transform, scope),
            "wallonia", Settings(_env_file=None), opener,
        )
    assert exc.value.code == expected_error


def test_official_empty_wfs_response_without_match_count_is_not_persisted(monkeypatch):
    bounds = (5.1051, 51.1901, 5.1053, 51.1903)
    scope = box(*bounds)
    metric_scope = transform(_TO_LAMBERT72.transform, scope)
    monkeypatch.setattr(
        OfficialVectorAcquisitionService, "_validate_scope",
        lambda *_args: (scope, metric_scope, list(bounds), list(metric_scope.bounds)),
    )

    def opener(_request, **_kwargs):
        return JsonResponse({"type": "FeatureCollection", "features": [], "numberMatched": "unknown"})

    with pytest.raises(AppError) as exc:
        OfficialVectorAcquisitionService.acquire(
            None, uuid4(), request("dov_soil_types", bounds),
            settings=Settings(_env_file=None, official_vector_cache_ttl_hours=0), opener=opener,
        )
    assert exc.value.code == "OFFICIAL_VECTOR_SELECTION_UNVERIFIED_EMPTY"


@pytest.mark.parametrize(("key", "properties", "class_key", "class_value"), [
    ("brussels_biological_value_biotopes", {"gid": 12, "eval_new": "z"}, "bwk_evaluation_code", "z"),
    ("brussels_soil_quality_index", {"id": 61, "iqsb_ibkb": 54.0, "iqsb_ibkb_cat": 2}, "soil_quality_class", 2),
])
@pytest.mark.parametrize("case", ["complete", "truncated", "too_many"])
def test_brussels_wfs_requires_verified_hits_and_retains_source_classes(key, properties, class_key, class_value, case):
    product = OfficialVectorAcquisitionService._product(key)
    scope = box(4.421, 50.766, 4.435, 50.776)
    metric_scope = transform(_TO_LAMBERT72.transform, scope)
    geometry = transform(_TO_LAMBERT72.transform, box(4.424, 50.767, 4.426, 50.770))
    calls = []

    def opener(raw_request, **_kwargs):
        params = parse_qs(urlparse(raw_request.full_url).query)
        calls.append(params)
        assert params["version"] == ["1.1.0"]
        assert params["typeName"] == [product.collection]
        assert params["bbox"][0].endswith(",EPSG:31370")
        if params.get("resultType") == ["hits"]:
            return XmlResponse({"complete": 1, "truncated": 2, "too_many": 3}[case])
        assert params["maxFeatures"] == [str(1 if case == "complete" else 2)]
        assert params["outputFormat"] == ["GeoJSON"]
        return JsonResponse({
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::31370"}},
            "features": [{"type": "Feature", "geometry": mapping(geometry), "properties": properties}],
        }, "application/vnd.geo+json; charset=utf-8")

    settings = Settings(_env_file=None, official_vector_page_size=2)
    if case != "complete":
        with pytest.raises(AppError) as exc:
            OfficialVectorAcquisitionService._fetch_features(product, scope, metric_scope, "brussels", settings, opener)
        assert exc.value.code == (
            "OFFICIAL_VECTOR_SELECTION_TOO_LARGE" if case == "too_many"
            else "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE"
        )
        # Too many: the hits count and four quadrants that do not reduce it.
        assert len(calls) == (5 if case == "too_many" else 2)
        return

    features, transfer = OfficialVectorAcquisitionService._fetch_features(
        product, scope, metric_scope, "brussels", settings, opener,
    )
    assert transfer["candidate_feature_count"] == 1
    assert transfer["page_count"] == 2
    assert features[0]["properties"][class_key] == class_value
    assert "survey_period" not in features[0]["properties"]


def test_urbis_land_cover_products_filter_only_documented_block_classes() -> None:
    scope_wgs84 = Polygon(
        [(4.35, 50.84), (4.36, 50.84), (4.36, 50.85), (4.35, 50.85), (4.35, 50.84)]
    )
    scope_metric = Polygon([_TO_LAMBERT72.transform(x, y) for x, y in scope_wgs84.exterior.coords])
    min_x, min_y, _, _ = scope_metric.bounds

    def block(block_type: str):
        return {
            "type": "Feature",
            "id": f"Blocks.{block_type}",
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [min_x + 10, min_y + 10],
                    [min_x + 100, min_y + 10],
                    [min_x + 100, min_y + 100],
                    [min_x + 10, min_y + 100],
                    [min_x + 10, min_y + 10],
                ]],
            },
            "properties": {
                "INSPIRE_ID": f"https://databrussels.be/id/block/{block_type}",
                "TYPE": block_type,
            },
        }

    forest_product = OfficialVectorAcquisitionService._product("urbis_forest_parks")
    water_product = OfficialVectorAcquisitionService._product("urbis_water_surfaces")
    land_cover_product = OfficialVectorAcquisitionService._product("urbis_land_cover_blocks")

    assert OfficialVectorAcquisitionService._normalize_regional_feature(
        forest_product, block("FO"), scope_metric, "brussels"
    ) is not None
    assert OfficialVectorAcquisitionService._normalize_regional_feature(
        forest_product, block("CB"), scope_metric, "brussels"
    ) is None
    assert OfficialVectorAcquisitionService._normalize_regional_feature(
        water_product, block("WB"), scope_metric, "brussels"
    ) is not None
    assert OfficialVectorAcquisitionService._normalize_regional_feature(
        water_product, block("GB"), scope_metric, "brussels"
    ) is None
    normalized = OfficialVectorAcquisitionService._normalize_regional_feature(
        land_cover_product, block("CB"), scope_metric, "brussels"
    )
    assert normalized is not None
    assert normalized["properties"]["TYPE"] == "CB"
    assert normalized["properties"]["clipped_area_ha"] > 0


@pytest.mark.parametrize("reported, returned", [(0, None), (1, "FO"), (1, "CB"), (1, None)])
def test_urbis_class_acquisition_verifies_bounded_hits_and_exact_classes(monkeypatch, reported, returned) -> None:
    service = OfficialVectorAcquisitionService
    product = service._product("urbis_forest_parks")
    bounds = box(149900, 170900, 150100, 171100)
    scope = box(4.35, 50.84, 4.36, 50.85)

    def page(url, settings, opener, *, json_listing=False, hits_listing=False):
        params = parse_qs(urlparse(url).query)
        assert not json_listing
        assert "bbox" not in params
        assert params["CQL_FILTER"] == ["BBOX(geom,149900.000,170900.000,150100.000,171100.000,'EPSG:31370') AND TYPE IN ('FO','GB')"]
        if hits_listing:
            assert params["resultType"] == ["hits"]
            return {"numberMatched": reported}, "a" * 64, 10
        features = [{
            "type": "Feature", "geometry": mapping(bounds),
            "properties": {"TYPE": returned, "INSPIRE_ID": "id-1"},
        }] if returned else []
        return {
            "type": "FeatureCollection", "features": features,
            "crs": {"properties": {"name": "urn:ogc:def:crs:EPSG::31370"}},
        }, "b" * 64, 20

    monkeypatch.setattr(service, "_read_page", page)
    if reported and returned != "FO":
        with pytest.raises(AppError) as failure:
            service._fetch_features(product, scope, bounds, "brussels", Settings(), None)
        assert failure.value.code in {"OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE", "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE"}
        return
    features, evidence = service._fetch_features(product, scope, bounds, "brussels", Settings(), None)
    assert len(features) == reported
    assert evidence["empty_evidence_kind"] == ("wfs_hits" if not reported else None)
    assert evidence["response_sha256"] == ["a" * 64, "b" * 64]


def test_spw_arcgis_paging_is_bounded_stable_and_clipped() -> None:
    product = OfficialVectorAcquisitionService._product("spw_picc_buildings")
    scope = Polygon(
        [(4.55, 50.58), (4.56, 50.58), (4.56, 50.59), (4.55, 50.59), (4.55, 50.58)]
    )
    scope_metric = Polygon(
        [
            _TO_LAMBERT72.transform(x, y)
            for x, y in scope.exterior.coords
        ]
    )
    offsets = []
    counts = []

    def feature(object_id: int, min_x: float):
        return {
            "type": "Feature",
            "id": object_id,
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [min_x, 50.581],
                    [min_x + 0.002, 50.581],
                    [min_x + 0.002, 50.583],
                    [min_x, 50.583],
                    [min_x, 50.581],
                ]],
            },
            "properties": {"OBJECTID": object_id, "GEOREF_ID": f"wallonia-{object_id}"},
        }

    def opener(raw_request, timeout):
        assert timeout == 180
        query = parse_qs(urlparse(raw_request.full_url).query)
        if query.get("returnCountOnly") == ["true"]:
            counts.append(1)
            return JsonResponse({"count": 2})
        assert query["orderByFields"] == ["OBJECTID"]
        assert query["f"] == ["geojson"]
        offset = int(query["resultOffset"][0])
        offsets.append(offset)
        return JsonResponse(
            {
                "type": "FeatureCollection",
                "features": [feature(offset + 1, 4.551 + offset * 0.0001)] if offset < 2 else [],
                "exceededTransferLimit": offset == 0,
            }
        )

    features, transfer = OfficialVectorAcquisitionService._fetch_features(
        product,
        scope,
        scope_metric,
        "wallonia",
        Settings(_env_file=None, OFFICIAL_VECTOR_PAGE_SIZE=1),
        opener,
    )

    # One bounded count precedes the pages and is part of the evidence. The
    # last page was full, so one empty page proves that nothing follows.
    assert counts == [1]
    assert offsets == [0, 1, 2]
    assert transfer["page_count"] == 4
    assert transfer["reference_truncated"] is False
    assert {item["properties"]["source_feature_id"] for item in features} == {
        "11:wallonia-1",
        "11:wallonia-2",
    }
    assert all(item["properties"]["coverage_scope"] == "wallonia" for item in features)
    assert all(item["properties"]["clipped_area_ha"] > 0 for item in features)


def _picc_pages(rows, *, count, listed=None, flagged=(), page_size=2):
    """A PICC layer that serves ``rows`` (OBJECTIDs) by offset; returns the result and the requests."""

    scope = box(4.55, 50.58, 4.56, 50.59)
    requests = []

    def opener(raw_request, **_kwargs):
        query = parse_qs(urlparse(raw_request.full_url).query)
        if query.get("returnCountOnly") == ["true"]:
            requests.append("count")
            return JsonResponse({"count": count})
        if query.get("returnIdsOnly") == ["true"]:
            requests.append("ids")
            return JsonResponse({"objectIdFieldName": "OBJECTID", "objectIds": sorted(set(rows if listed is None else listed))})
        offset = int(query["resultOffset"][0])
        requests.append(offset)
        return JsonResponse({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "id": object_id,
                "geometry": mapping(box(4.551 + object_id * 0.0001, 50.581, 4.55105 + object_id * 0.0001, 50.582)),
                "properties": {"OBJECTID": object_id, "GEOREF_ID": f"w-{object_id}"},
            } for object_id in rows[offset:offset + page_size]],
            **({"exceededTransferLimit": True} if offset in flagged else {}),
        })

    features, transfer = OfficialVectorAcquisitionService._fetch_features(
        OfficialVectorAcquisitionService._product("spw_picc_buildings"),
        scope, transform(_TO_LAMBERT72.transform, scope), "wallonia",
        Settings(_env_file=None, OFFICIAL_VECTOR_PAGE_SIZE=page_size), opener,
    )
    assert len(transfer["request_urls"]) == len(transfer["response_sha256"]) == transfer["page_count"] == len(requests)
    return [int(item["id"].split("-")[1]) for item in features], requests


@pytest.mark.parametrize(("rows", "count", "listed", "flagged", "requests"), [
    # The server left the flag out of a full first page: 1,000 of 18,782.
    ([1, 2, 3, 4, 5], 5, None, (), ["count", 0, 2, 4]),
    ([1, 2, 3, 4, 5], 5, None, (2,), ["count", 0, 2, 4]),
    # A full final page needs one more request to know that it was the last.
    ([1, 2, 3, 4], 4, None, (0,), ["count", 0, 2, 4]),
    # The count is one too high or one too low; the OBJECTID list decides.
    ([1, 2, 3], 4, None, (0,), ["count", 0, 2, 3, "ids"]),
    ([1, 2, 3], 2, [1, 2], (0,), ["count", 0, 2, "ids"]),
    # Dense pages repeat a feature: nothing is missing.
    ([1, 2, 2, 3, 4], 5, None, (0, 2), ["count", 0, 2, 4, "ids"]),
])
def test_picc_pages_are_complete_without_trusting_the_transfer_flag(rows, count, listed, flagged, requests):
    received, asked = _picc_pages(rows, count=count, listed=listed, flagged=flagged)
    assert received == sorted(set(rows))
    assert asked == requests


@pytest.mark.parametrize(("rows", "count", "listed"), [
    ([1, 2, 3], 4, [1, 2, 3, 4]),
    # A repeated feature hides a missing one: the rows match the count.
    ([1, 2, 2, 3], 4, [1, 2, 3, 4]),
    # A page that brings nothing new ends the paging instead of looping.
    ([1, 2, 1, 2, 1, 2, 1, 2], 4, [1, 2, 3, 4]),
])
def test_picc_pages_that_miss_a_listed_feature_are_refused(rows, count, listed):
    with pytest.raises(AppError) as exc:
        _picc_pages(rows, count=count, listed=listed)
    assert exc.value.code == "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE"
    assert exc.value.details["missing"] == len(set(listed) - set(rows))


@pytest.mark.parametrize(("returned_id", "local_id", "error"), [
    (None, None, "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE"),
    (3, "ALEA-3", "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE"),
    (2, "ALEA-1", "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"),
])
def test_spw_flood_rejects_incomplete_or_duplicate_manifest_batches(returned_id, local_id, error):
    product = OfficialVectorAcquisitionService._product("spw_flood_hazard_2021")
    scope = box(4.86, 50.46, 4.87, 50.465)
    batches = []

    def opener(req, **_kwargs):
        query = parse_qs(urlparse(req.full_url).query)
        if query.get("returnIdsOnly") == ["true"]:
            return JsonResponse({"objectIdFieldName": "OBJECTID", "objectIds": [2, 1]})
        batches.append(query["objectIds"][0])
        object_id, identity = (1, "ALEA-1") if batches[-1] == "1" else (returned_id, local_id)
        return JsonResponse({
            "type": "FeatureCollection",
            "features": [] if object_id is None else [{
                "type": "Feature", "geometry": mapping(scope),
                "properties": {"OBJECTID": object_id, "LOCALID": identity},
            }],
        })

    with pytest.raises(AppError) as exc:
        OfficialVectorAcquisitionService._fetch_features(
            product, scope, transform(_TO_LAMBERT72.transform, scope),
            "wallonia", Settings(_env_file=None, official_vector_page_size=1), opener,
        )
    assert exc.value.code == error
    assert batches == ["1", "2"]


def test_spw_flood_hazard_uses_separate_governed_endpoint_and_persists_classification() -> None:
    product = OfficialVectorAcquisitionService._product("spw_flood_hazard_2021")
    scope = Polygon(
        [(4.55, 50.58), (4.56, 50.58), (4.56, 50.59), (4.55, 50.59), (4.55, 50.58)]
    )
    scope_metric = Polygon(
        [_TO_LAMBERT72.transform(x, y) for x, y in scope.exterior.coords]
    )

    def opener(raw_request, timeout):
        assert timeout == 180
        parsed = urlparse(raw_request.full_url)
        assert parsed.path.endswith("/EAU/ALEA_INOND/MapServer/2/query")
        query = parse_qs(parsed.query)
        if query.get("returnIdsOnly") == ["true"]:
            assert query["geometry"] == [",".join(f"{value:.8f}" for value in scope.bounds)]
            return JsonResponse({"objectIdFieldName": "OBJECTID", "objectIds": [7]})
        assert query["objectIds"] == ["7"] and "geometry" not in query
        assert query["outSR"] == ["4326"]
        return JsonResponse(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "id": 7,
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[
                                [4.551, 50.581],
                                [4.559, 50.581],
                                [4.559, 50.589],
                                [4.551, 50.589],
                                [4.551, 50.581],
                            ]],
                        },
                        "properties": {
                            "OBJECTID": 7,
                            "LOCALID": "ALEA-7",
                            "TYPEALEA": "Debordement",
                            "CLASSEMENT": 130,
                            "MILLESIME": 2021,
                        },
                    }
                ],
                "exceededTransferLimit": False,
            }
        )

    features, transfer = OfficialVectorAcquisitionService._fetch_features(
        product,
        scope,
        scope_metric,
        "wallonia",
        Settings(_env_file=None),
        opener,
    )

    assert transfer["feature_count"] == 1
    assert transfer["candidate_feature_count"] == 1 and transfer["page_count"] == 2
    assert len(set(transfer["response_sha256"])) == 2
    assert features[0]["id"] == "2:ALEA-7"
    assert features[0]["properties"]["CLASSEMENT"] == 130
    assert features[0]["properties"]["source_name"] == "spw_flood_hazard"
    assert features[0]["properties"]["clipped_area_ha"] > 0


@pytest.mark.parametrize(
    ("key", "path", "native_properties"),
    [
        ("spw_cnsw", "/SOL_SOUS_SOL/CNSW/MapServer/2/query", {"SIGLE_PEDO": "Aba"}),
        ("spw_natura2000", "/FAUNE_FLORE/NATURA2000/MapServer/10/query", {"CODE_SITE": "BE35004"}),
    ],
)
def test_walloon_thematic_query_preserves_attributes_and_clips(key, path, native_properties):
    product = OfficialVectorAcquisitionService._product(key)
    scope = Polygon.from_bounds(4.55, 50.58, 4.56, 50.59)
    scope_metric = Polygon([_TO_LAMBERT72.transform(*xy) for xy in scope.exterior.coords])

    def opener(raw_request, timeout):
        parsed = urlparse(raw_request.full_url)
        assert parsed.path.endswith(path)
        assert parse_qs(parsed.query)["geometryType"] == ["esriGeometryEnvelope"]
        if parse_qs(parsed.query).get("returnCountOnly") == ["true"]:
            return JsonResponse({"count": 1})
        return JsonResponse({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "geometry": Polygon.from_bounds(4.54, 50.57, 4.57, 50.60).__geo_interface__,
                "properties": {"OBJECTID": 13, **native_properties},
            }],
            "exceededTransferLimit": False,
        })

    features, transfer = OfficialVectorAcquisitionService._fetch_features(
        product, scope, scope_metric, "wallonia", Settings(_env_file=None), opener,
    )
    assert transfer["feature_count"] == len(features) == 1
    props = features[0]["properties"]
    assert native_properties.items() <= props.items()
    assert props["geometry_clipped_to_selection"]
    assert props["source_name"] == key
    assert props["clipped_area_ha"] == pytest.approx(scope_metric.area / 10000)


@pytest.mark.parametrize(("identities", "expected", "error"), [
    (["BE32040_000000032", "BE32040_000100603"], 2, None),
    ([], 0, None),
    (["BE32040_000000032"], 2, "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE"),
    (["BE32040_000000032", "BE32040_000100603"], 1, "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE"),
    (["BE32040_000000032", "BE32040_000000032"], 2, "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"),
    (["BE32040_000100603", "BE32040_000000032"], 2, "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"),
    ([None], 1, "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"),
    (["BE32040_000000032"], 0, "OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE"),
])
def test_spw_habitat_inventory_requires_native_count_and_stable_units(identities, expected, error):
    product = OfficialVectorAcquisitionService._product("spw_natura_inventoried_habitats")
    scope = box(4.37560, 49.96885, 4.37577, 49.96900)
    native_bounds = Transformer.from_crs(4326, 3812, always_xy=True).transform_bounds(*scope.bounds)
    offsets = []

    def opener(req, **_kwargs):
        parsed = urlparse(req.full_url)
        assert parsed.path.endswith("/FAUNE_FLORE/NATURA_HN/MapServer/7/query")
        query = parse_qs(parsed.query)
        assert query["inSR"] == ["3812"]
        assert list(map(float, query["geometry"][0].split(","))) == pytest.approx(native_bounds, abs=1e-6, rel=0)
        if query.get("returnCountOnly") == ["true"]:
            return JsonResponse({"count": expected})
        assert query["orderByFields"] == ["ID_UNIQUE"] and query["outSR"] == ["4326"]
        offset = int(query["resultOffset"][0])
        offsets.append(offset)
        return JsonResponse({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature", "geometry": mapping(scope),
                "properties": {"ID_UNIQUE": identity, "CODE_SITE": "BE32040", "EUNIS": "G4.Fc(a)", "EUR15_WAL": "9160"},
            } for identity in identities[offset:offset + 1]],
        })

    def fetch():
        return OfficialVectorAcquisitionService._fetch_features(
            product, scope, transform(_TO_LAMBERT72.transform, scope),
            "wallonia", Settings(_env_file=None, official_vector_page_size=1), opener,
        )

    if error:
        with pytest.raises(AppError) as exc:
            fetch()
        assert exc.value.code == error
        return
    features, transfer = fetch()
    assert len(transfer["response_sha256"]) == transfer["page_count"] == 1 + len(offsets)
    assert transfer["candidate_feature_count"] == len(features) == expected
    assert offsets == sorted(set(offsets))
    if expected:
        assert [f["id"] for f in features] == [f"7:{identity}" for identity in identities]
        assert all(f["properties"]["EUNIS"] == "G4.Fc(a)" for f in features)
        assert all(f["properties"]["clipped_area_ha"] > 0 for f in features)
    else:
        assert transfer["empty_evidence_kind"] == "arcgis_count"


def test_spw_flood_hazard_can_be_disabled_independently() -> None:
    project_id = uuid4()
    db = FakeSession({(Project, project_id): Project(id=project_id, name="Belgium")})

    with pytest.raises(AppError) as exc_info:
        OfficialVectorAcquisitionService.acquire(
            db,
            project_id,
            request("spw_flood_hazard_2021", (4.55, 50.58, 4.56, 50.59)),
            settings=Settings(_env_file=None, SPW_FLOOD_HAZARD_ENABLED=False),
        )

    assert exc_info.value.code == "SPW_FLOOD_HAZARD_NOT_CONFIGURED"


def test_regional_products_require_the_persisted_authoritative_coverage_area() -> None:
    project_id = uuid4()
    lookalike = area(project_id, "Wallonia", (4.5, 50.5, 4.6, 50.6))
    db = FakeSession({
        (Project, project_id): Project(id=project_id, name="Ordinary work project"),
        (Area, lookalike.id): lookalike,
    })

    with pytest.raises(AppError) as exc_info:
        OfficialVectorAcquisitionService.acquire(
            db,
            project_id,
            request("spw_picc_buildings", (4.55, 50.58, 4.56, 50.59)),
            settings=Settings(_env_file=None),
        )

    assert exc_info.value.code == "OFFICIAL_VECTOR_COVERAGE_NOT_READY"


def test_urbis_wfs_transforms_lambert72_and_persists_through_dataset_service(
    monkeypatch,
) -> None:
    project_id, dataset_id = uuid4(), uuid4()
    national = Project(id=uuid4(), name=NATIONAL_COVERAGE_PROJECT, status="active")
    national_brussels = area(national.id, "Brussels-Capital Region", (4.25, 50.75, 4.5, 50.95))
    brussels = area(project_id, "Saved work area", (4.3, 50.8, 4.4, 50.9))
    db = FakeSession(
        {
            (Project, project_id): Project(id=project_id, name="Belgium"),
            (Project, national.id): national,
            (Area, national_brussels.id): national_brussels,
            (Area, brussels.id): brussels,
        },
    )
    to_lambert = Transformer.from_crs("EPSG:4326", "EPSG:31370", always_xy=True)
    min_x, min_y = to_lambert.transform(4.35, 50.84)
    max_x, max_y = to_lambert.transform(4.351, 50.841)
    captured = {}

    def opener(raw_request, timeout):
        assert timeout == 180
        query = parse_qs(urlparse(raw_request.full_url).query)
        assert query["typeNames"] == ["urbisvector:Buildings"]
        assert query["srsName"] == ["EPSG:31370"]
        assert query["sortBy"] == ["INSPIRE_ID"]
        return JsonResponse(
            {
                "type": "FeatureCollection",
                "numberMatched": 1,
                "numberReturned": 1,
                "features": [
                    {
                        "type": "Feature",
                        "id": "Buildings.1",
                        "geometry": {
                            "type": "MultiPolygon",
                            "coordinates": [[[
                                [min_x, min_y],
                                [max_x, min_y],
                                [max_x, max_y],
                                [min_x, max_y],
                                [min_x, min_y],
                            ]]],
                        },
                        "properties": {
                            "INSPIRE_ID": "https://databrussels.be/id/building/1",
                            "AREA": 75,
                        },
                    }
                ],
            },
            "application/json",
        )

    def persist(_db, **kwargs):
        captured.update(kwargs)
        dataset = Dataset(
            id=dataset_id,
            project_id=project_id,
            area_id=brussels.id,
            name=kwargs["filename"],
            dataset_type="vector",
            source=kwargs["source"],
            dataset_role=kwargs["dataset_role"],
            source_name=kwargs["source_name"],
            reference_layer_name=kwargs["reference_layer_name"],
            temporal_series_key=kwargs["temporal_series_key"],
            observed_at=kwargs["observed_at"],
            source_version=kwargs["source_version"],
            source_metadata=kwargs["source_metadata"],
            provenance_metadata=kwargs["provenance_metadata"],
            metadata_json={"feature_count": 1},
            status="ready",
        )
        db.rows[(Dataset, dataset_id)] = dataset
        return SimpleNamespace(id=dataset_id)

    monkeypatch.setattr(DatasetService, "import_vector_bytes", persist)
    result = OfficialVectorAcquisitionService.acquire(
        db,
        project_id,
        request(
            "urbis_buildings",
            (4.349, 50.839, 4.352, 50.842),
            area_id=brussels.id,
        ),
        settings=Settings(_env_file=None),
        opener=opener,
    )

    assert result["output_dataset_id"] == str(dataset_id)
    assert captured["source_name"] == "urbis"
    assert captured["reference_layer_name"] == "buildings"
    assert captured["source_metadata"]["coverage_zones"] == ["brussels"]
    assert captured["source_metadata"]["selection_aggregation"]["metric_key"] == (
        "building_footprint_area"
    )
    collection = json.loads(captured["content"])
    geometry = collection["features"][0]["geometry"]
    assert geometry["type"] in {"Polygon", "MultiPolygon"}
    first_coordinate = (
        geometry["coordinates"][0][0][0]
        if geometry["type"] == "MultiPolygon"
        else geometry["coordinates"][0][0]
    )
    assert 4.34999 <= first_coordinate[0] <= 4.35101
    assert 50.83999 <= first_coordinate[1] <= 50.84101


def _coast_selection(monkeypatch):
    # A selection whose exact geometry is a triangle inside its bounding box,
    # like a coastal selection where the bounding box reaches the sea.
    bounds = (2.9163, 51.2405, 2.9193, 51.2425)
    scope = Polygon([(bounds[0], bounds[1]), (bounds[2], bounds[1]), (bounds[0], bounds[3])])
    metric_scope = transform(_TO_LAMBERT72.transform, scope)
    monkeypatch.setattr(
        OfficialVectorAcquisitionService, "_validate_scope",
        lambda *_args: (scope, metric_scope, list(bounds), list(metric_scope.bounds)),
    )
    monkeypatch.setattr(OfficialVectorAcquisitionService, "_cached_dataset", lambda *_args: None)
    # Inside the bounding box, beyond the triangle's diagonal.
    return bounds, mapping(box(2.9188, 51.2420, 2.9192, 51.2424))


def _dov_page(geometry):
    return {
        "type": "FeatureCollection",
        "numberMatched": 1,
        "features": [{"type": "Feature", "id": "bodemtypes.1", "geometry": geometry, "properties": {"id": 1}}],
    }


def test_candidates_outside_the_exact_selection_prove_zero(monkeypatch):
    engine = create_engine("sqlite://")
    Job.__table__.create(engine)
    project_id = uuid4()
    bounds, outside = _coast_selection(monkeypatch)
    payload = request("dov_soil_types", bounds)
    settings = Settings(_env_file=None, official_vector_cache_ttl_hours=0)
    with Session(engine) as db:
        job = JobService.run_sync_job(
            db, project_id, "vector.official.acquire", payload.model_dump(mode="json"),
            lambda: OfficialVectorAcquisitionService.acquire(
                db, project_id, payload, settings=settings, opener=lambda *_a, **_k: JsonResponse(_dov_page(outside)),
            ),
        )
    assert job["status"] == "success" and job["output_dataset_id"] is None
    proof = job["result_json"]
    assert proof["verified_empty"] is True
    assert proof["evidence_kind"] == "candidates_outside_selection"
    assert proof["feature_count"] == 0 and proof["candidate_feature_count"] == 1


def test_a_candidate_without_geometry_is_not_proof_of_zero(monkeypatch):
    bounds, _outside = _coast_selection(monkeypatch)

    with pytest.raises(AppError) as exc:
        OfficialVectorAcquisitionService.acquire(
            None, uuid4(), request("dov_soil_types", bounds),
            settings=Settings(_env_file=None, official_vector_cache_ttl_hours=0),
            opener=lambda *_a, **_k: JsonResponse(_dov_page(None)),
        )
    # Never a verified zero: the provider response itself is refused.
    assert exc.value.code == "OFFICIAL_VECTOR_PROVIDER_INVALID_GEOMETRY"


def test_an_invalid_candidate_whose_envelope_misses_the_selection_proves_zero(monkeypatch):
    # A self-intersecting polygon beyond the triangle's diagonal: invalid, but
    # its whole bounding box lies outside the exact selection.
    bounds, _outside = _coast_selection(monkeypatch)
    bowtie = {"type": "Polygon", "coordinates": [[
        [2.9182, 51.2416], [2.9192, 51.2424], [2.9192, 51.2416], [2.9182, 51.2424], [2.9182, 51.2416],
    ]]}
    result = OfficialVectorAcquisitionService.acquire(
        None, uuid4(), request("dov_soil_types", bounds),
        settings=Settings(_env_file=None, official_vector_cache_ttl_hours=0),
        opener=lambda *_a, **_k: JsonResponse(_dov_page(bowtie)),
    )
    assert result["verified_empty"] is True
    assert result["evidence_kind"] == "candidates_outside_selection"
    assert result["candidate_feature_count"] == 1


def test_an_invalid_candidate_whose_repaired_area_misses_the_selection_proves_zero(monkeypatch):
    # Two overlapping parts make an invalid MultiPolygon, as the DOV soil map
    # returns along the coast. Its bounding box reaches into the triangle, its
    # repaired area does not.
    bounds, _outside = _coast_selection(monkeypatch)
    overlapping = {"type": "MultiPolygon", "coordinates": [
        [[[2.9180, 51.2421], [2.9190, 51.2421], [2.9190, 51.2424], [2.9180, 51.2424], [2.9180, 51.2421]]],
        [[[2.9187, 51.2413], [2.9192, 51.2413], [2.9192, 51.2423], [2.9187, 51.2423], [2.9187, 51.2413]]],
    ]}
    result = OfficialVectorAcquisitionService.acquire(
        None, uuid4(), request("dov_soil_types", bounds),
        settings=Settings(_env_file=None, official_vector_cache_ttl_hours=0),
        opener=lambda *_a, **_k: JsonResponse(_dov_page(overlapping)),
    )
    assert result["verified_empty"] is True
    assert result["evidence_kind"] == "candidates_outside_selection"


def test_an_invalid_candidate_inside_the_selection_is_kept(monkeypatch):
    bounds, _outside = _coast_selection(monkeypatch)
    overlapping = {"type": "MultiPolygon", "coordinates": [
        [[[2.9165, 51.2407], [2.9170, 51.2407], [2.9170, 51.2410], [2.9165, 51.2410], [2.9165, 51.2407]]],
        [[[2.9168, 51.2406], [2.9172, 51.2406], [2.9172, 51.2409], [2.9168, 51.2409], [2.9168, 51.2406]]],
    ]}
    features, transfer = OfficialVectorAcquisitionService._fetch_features(
        OfficialVectorAcquisitionService._product("dov_soil_types"),
        *OfficialVectorAcquisitionService._validate_scope(None, None, request("dov_soil_types", bounds), None, None)[:2],
        "bounded_selection", Settings(_env_file=None), lambda *_a, **_k: JsonResponse(_dov_page(overlapping)),
    )
    assert len(features) == 1
    assert transfer["empty_evidence_kind"] != "candidates_outside_selection"
