"""An import reads each geometry once and still gives the same result."""

import json
import time
from uuid import RFC_4122

import pytest
import shapely
from shapely.geometry import LineString, MultiLineString, Polygon, box, mapping, shape
from shapely.ops import transform, unary_union

from app.core.errors import AppError
from app.services import geojson_service
from app.services.geojson_service import (
    ParsedGeometry,
    geometry_members,
    geometry_of,
    parse_geojson_payload,
    remember_geometries,
)
from app.services.vector_feature_service import VectorFeatureService, time_ordered_ids


def square(x, y, side):
    return [[x, y], [x + side, y], [x + side, y + side], [x, y + side], [x, y]]


def collection(crs="EPSG:4326"):
    geometries = [
        {"type": "Polygon", "coordinates": [square(4.32, 50.82, 0.001)]},
        # A bow tie: valid only after repair.
        {"type": "Polygon", "coordinates": [[[4.33, 50.82], [4.34, 50.83], [4.34, 50.82], [4.33, 50.83], [4.33, 50.82]]]},
        {"type": "MultiPolygon", "coordinates": [[square(4.32, 50.82, 0.001)], [square(4.35, 50.84, 0.001)]]},
        {"type": "LineString", "coordinates": [[4.30, 50.80], [4.31, 50.81]]},
        {"type": "Point", "coordinates": [4.4, 50.9]},
        {"type": "Polygon", "coordinates": [[[4.32, 50.82, 1.0], [4.33, 50.82, 1.0], [4.33, 50.83, 1.0], [4.32, 50.82, 1.0]]]},
        None,
    ]
    return {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": crs}},
        "features": [
            {"type": "Feature", "id": f"f{index}", "properties": {"n": index}, "geometry": geometry}
            for index, geometry in enumerate(geometries)
        ],
    }


def test_metadata_equals_a_union_and_a_projection_per_polygon():
    payload = collection()
    metadata = parse_geojson_payload(payload)
    shapes = [shape(item["geometry"]) for item in payload["features"] if item["geometry"]]
    shapes = [item if item.is_valid else shapely.make_valid(item) for item in shapes]
    assert tuple(metadata["bounds_json"].values()) == unary_union(shapes).bounds
    transformer = geojson_service.Transformer.from_crs("EPSG:4326", "EPSG:31370", always_xy=True)
    # The area is that of the stored, two-dimensional shape: a height takes no
    # part in the projection.
    flat = [shapely.force_2d(item) for item in shapes if "Polygon" in item.geom_type]
    expected = sum(transform(transformer.transform, item).area for item in flat)
    assert metadata["approximate_area_m2"] == pytest.approx(expected, rel=1e-12)
    assert metadata["geometry_types"] == ["LineString", "MultiPolygon", "Point", "Polygon"]
    assert metadata["z_dimension_feature_count"] == 1
    assert metadata["feature_count"] == 7
    assert metadata["feature_geometry_count"] == 6


def test_empty_collection_has_no_bounds():
    metadata = parse_geojson_payload({"type": "FeatureCollection", "features": []})
    assert metadata["bounds_json"] is None
    assert metadata["geometry_types"] == []
    assert metadata["approximate_area_m2"] == 0.0


@pytest.mark.parametrize("keep_members", [False, True])
def test_remembered_geometries_give_the_same_canonical_payload(keep_members):
    expected = VectorFeatureService.canonicalize_geojson_payload(collection(), source_crs="EPSG:4326")
    payload = collection()
    before = json.dumps(payload)
    remember_geometries(payload)
    assert json.dumps(payload) == before
    canonical = VectorFeatureService.canonicalize_geojson_payload(
        payload, source_crs="EPSG:4326", keep_members=keep_members
    )
    assert json.dumps(canonical) == json.dumps(expected)
    for item in canonical["features"]:
        if item["geometry"] is not None:
            assert isinstance(item["geometry"], ParsedGeometry)
            assert geometry_of(item["geometry"]).equals(shape(dict(item["geometry"])))
    plain, reused = parse_geojson_payload(expected), parse_geojson_payload(canonical)
    plain.pop("extracted_at"), reused.pop("extracted_at")
    assert reused == plain


def test_a_projected_source_is_still_transformed():
    payload = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [square(150_000, 170_000, 100)]}}],
    }
    remember_geometries(payload)
    canonical = VectorFeatureService.canonicalize_geojson_payload(payload, source_crs="EPSG:31370", keep_members=True)
    min_x, min_y, _, _ = geometry_of(canonical["features"][0]["geometry"]).bounds
    assert 4 < min_x < 5 and 50 < min_y < 51
    assert canonical["features"][0]["geometry"]["coordinates"][0][0][0] == pytest.approx(min_x, abs=1e-3)


def test_errors_keep_their_feature_order():
    payload = collection()
    payload["features"][2]["geometry"] = {"type": "Nope"}
    payload["features"][4] = "not a feature"
    remember_geometries(payload)
    with pytest.raises(AppError) as error:
        VectorFeatureService.canonicalize_geojson_payload(payload, source_crs="EPSG:4326", keep_members=True)
    assert (error.value.code, error.value.message) == ("INVALID_GEOJSON", "Invalid feature geometry at index 2")
    with pytest.raises(ValueError, match="Invalid feature geometry"):
        parse_geojson_payload(payload)


def test_rows_from_remembered_geometries_are_identical():
    from uuid import uuid4

    dataset_id = uuid4()
    canonical = VectorFeatureService.canonicalize_geojson_payload(collection(), source_crs="EPSG:4326")
    plain = json.loads(json.dumps(canonical))
    reused = VectorFeatureService._feature_rows(dataset_id, canonical["features"], 0, "x", source_crs="EPSG:4326")
    parsed = VectorFeatureService._feature_rows(dataset_id, plain["features"], 0, "x", source_crs="EPSG:4326")
    assert [(row.source_feature_id, bytes(row.geometry.data)) for row in reused] == [
        (row.source_feature_id, bytes(row.geometry.data)) for row in parsed
    ]


def test_bulk_geometry_members_equal_mapping():
    holed = box(0, 0, 9, 9).difference(box(1, 1, 2, 2))
    geometries = [shape(item["geometry"]) for item in collection()["features"] if item["geometry"]]
    geometries += [LineString([(0, 0), (1, 1), (2, 0)]), MultiLineString([[(0, 0), (1, 1)], [(2, 2), (3, 3)]]), holed]
    geometries += [Polygon(), LineString([(0, 0, 5), (1, 1, 5)]), box(1 / 3, 2 / 3, 1, 1)]
    members = geometry_members(geometries)
    assert members == [mapping(item) for item in geometries]
    assert json.dumps(members) == json.dumps([mapping(item) for item in geometries])
    assert geometry_members([]) == []


def test_new_rows_get_unique_keys_in_time_order():
    first = time_ordered_ids(5000)
    time.sleep(0.005)
    second = time_ordered_ids(5000)
    assert len({*first, *second}) == 10_000
    assert {(key.version, key.variant) for key in first} == {(7, RFC_4122)}
    assert max(first) < min(second)
    assert abs((first[0].int >> 80) / 1000 - time.time()) < 60
    assert time_ordered_ids(0) == []
