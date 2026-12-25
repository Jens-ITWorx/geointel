import pytest
from shapely.geometry import shape
from shapely.ops import transform

from app.core.errors import AppError
from app.services.official_vector_acquisition_service import (
    _TO_LAMBERT72,
    OfficialVectorAcquisitionService as Service,
)

# Selection: roughly 4.30-4.40 E, 50.80-50.86 N, in Lambert 72 like the service.
SCOPE_WGS84 = shape({"type": "Polygon", "coordinates": [[[4.30, 50.80], [4.40, 50.80], [4.40, 50.86], [4.30, 50.86], [4.30, 50.80]]]})
SCOPE_METRIC = transform(_TO_LAMBERT72.transform, SCOPE_WGS84)


def square(x, y, side):
    return [[x, y], [x + side, y], [x + side, y + side], [x, y + side], [x, y]]


def wgs84_features(dimension):
    def feature(fid, geometry, **properties):
        return {"type": "Feature", "id": fid, "properties": {"OBJECTID": fid, "UIDN": fid, "gid": fid, **properties}, "geometry": geometry}

    if dimension == 1:
        return [
            feature(1, {"type": "LineString", "coordinates": [[4.32, 50.82], [4.33, 50.83]]}),
            feature(2, {"type": "LineString", "coordinates": [[4.39, 50.82], [4.42, 50.83]]}),
            feature(3, {"type": "LineString", "coordinates": [[4.50, 50.82], [4.51, 50.83]]}),
            feature(4, {"type": "LineString", "coordinates": [[4.32, 50.82], [4.34, 50.84], [4.34, 50.82], [4.32, 50.84]]}),
            feature(5, {"type": "MultiLineString", "coordinates": [[[4.32, 50.82], [4.33, 50.83]], [[4.35, 50.82], [4.36, 50.83]]]}),
            "not a feature",
        ]
    return [
        feature(1, {"type": "Polygon", "coordinates": [square(4.32, 50.82, 0.001)]}),
        feature(2, {"type": "Polygon", "coordinates": [square(4.399, 50.83, 0.01)]}),
        feature(3, {"type": "Polygon", "coordinates": [square(4.6, 50.83, 0.001)]}),
        feature(4, {"type": "Polygon", "coordinates": [[[4.33, 50.82], [4.34, 50.83], [4.34, 50.82], [4.33, 50.83], [4.33, 50.82]]]}),
        feature(5, {"type": "MultiPolygon", "coordinates": [[square(4.32, 50.82, 0.001)], [square(4.35, 50.84, 0.001)]]}),
        feature(6, {"type": "MultiPolygon", "coordinates": [[square(4.32, 50.82, 0.001)], [square(4.5, 50.84, 0.001)]]}),
        feature(7, {"type": "Polygon", "coordinates": [square(4.30, 50.80, 0.1)]}),
        feature(8, {"type": "Polygon", "coordinates": [[[4.32, 50.82, 1.0], [4.33, 50.82, 1.0], [4.33, 50.83, 1.0], [4.32, 50.82, 1.0]]]}),
        feature(9, {"type": "Polygon", "coordinates": [square(4.36, 50.85, 0.0002)]}),
        "not a feature",
    ]


def lambert_features(dimension):
    def to_lambert(feature):
        return {**feature, "geometry": transform(_TO_LAMBERT72.transform, shape(feature["geometry"])).__geo_interface__}

    return [to_lambert(item) for item in wgs84_features(dimension) if isinstance(item, dict)]


def assert_same(product_key, features):
    product = Service._product(product_key)
    expected = [
        Service._normalize_feature(product, item, SCOPE_METRIC, "bounded_selection") if isinstance(item, dict) else None
        for item in features
    ]
    actual = Service._normalize_page(product, features, SCOPE_METRIC, "bounded_selection")
    assert len(actual) == len(expected)
    kept = 0
    for old, new in zip(expected, actual, strict=True):
        if old is None:
            assert new is None
            continue
        kept += 1
        assert new is not None
        assert new["id"] == old["id"]
        assert set(new["properties"]) == set(old["properties"])
        for key, value in old["properties"].items():
            if isinstance(value, float):
                assert new["properties"][key] == pytest.approx(value, rel=1e-9, abs=1e-9), key
            else:
                assert new["properties"][key] == value, key
        old_geometry, new_geometry = shape(old["geometry"]), shape(new["geometry"])
        assert new_geometry.is_valid
        assert new_geometry.symmetric_difference(old_geometry).area <= 1e-12 * max(old_geometry.area, 1e-12)
        assert new_geometry.length == pytest.approx(old_geometry.length, rel=1e-9)
    return kept


@pytest.mark.parametrize(
    ("product_key", "dimension"),
    [
        ("spw_picc_buildings", 2),
        ("spw_flood_hazard_2021", 2),
        ("aapd_cadastral_parcels", 2),
        ("spw_picc_roads", 1),
        ("ngi_top10vector_constructions_2026", 2),
        ("bwk_natura2000_2025", 2),
        ("dov_soil_types", 2),
    ],
)
def test_page_matches_per_feature_normalisation_for_wgs84_sources(product_key, dimension):
    assert assert_same(product_key, wgs84_features(dimension)) >= 3


@pytest.mark.parametrize(
    ("product_key", "dimension"),
    [("urbis_buildings", 2), ("urbis_street_axes", 1), ("brussels_soil_quality_index", 2)],
)
def test_page_matches_per_feature_normalisation_for_lambert_sources(product_key, dimension):
    assert assert_same(product_key, lambert_features(dimension)) >= 3


def bowtie(x, y, side):
    return [[x, y], [x + side, y + side], [x + side, y], [x, y + side], [x, y]]


def polygons_needing_repair():
    def feature(fid, coordinates):
        return {
            "type": "Feature", "id": fid, "properties": {"OBJECTID": fid, "UIDN": fid, "gid": fid},
            "geometry": {"type": "Polygon", "coordinates": coordinates},
        }

    return [
        feature(1, [bowtie(4.33, 50.82, 0.01)]),
        # Crosses the eastern edge of the selection.
        feature(2, [bowtie(4.395, 50.83, 0.01)]),
        # Its bounding box meets the selection, its area does not.
        feature(3, [bowtie(4.40001, 50.85, 0.02)]),
        feature(4, [[[4.29, 50.81], [4.45, 50.81], [4.45, 50.79], [4.29, 50.79], [4.45, 50.81], [4.29, 50.81]]]),
        # The hole touches the shell along an edge.
        feature(5, [square(4.35, 50.82, 0.01), square(4.35, 50.825, 0.002)]),
        feature(6, [square(4.31, 50.81, 0.004)]),
        # Shares only its western edge with the selection.
        feature(7, [square(4.40, 50.82, 0.01)]),
    ]


@pytest.mark.parametrize("product_key", ["spw_flood_hazard_2021", "bwk_natura2000_2025"])
def test_polygons_needing_repair_match_the_per_feature_path(product_key):
    assert assert_same(product_key, polygons_needing_repair()) >= 4


@pytest.mark.parametrize("product_key", ["spw_flood_hazard_2021", "bwk_natura2000_2025"])
def test_stored_checks_give_the_same_page_without_checking_again(product_key, monkeypatch):
    product = Service._product(product_key)
    features = [item for item in [*wgs84_features(2), *polygons_needing_repair()] if isinstance(item, dict)]
    live_outside: list[int] = []
    live = Service._normalize_page(product, features, SCOPE_METRIC, "bounded_selection", live_outside)
    checks = Service.checked_geometries(product, [shape(item["geometry"]) for item in features])
    assert checks[0] is True
    assert checks[3].is_valid and checks[3].area > 0
    assert checks[7] is None  # a polygon with Z values takes the per-feature path

    repaired: list[int] = []
    original = Service._repaired_metric
    monkeypatch.setattr(
        Service, "_repaired_metric", staticmethod(lambda *args, **kwargs: repaired.append(1) or original(*args, **kwargs))
    )
    stored_outside: list[int] = []
    stored = Service._normalize_page(product, features, SCOPE_METRIC, "bounded_selection", stored_outside, checks)
    assert stored == live
    assert stored_outside == live_outside
    assert repaired == []


def test_a_repaired_polygon_is_checked_a_bounded_number_of_times(monkeypatch):
    """Each check of a flood-hazard polygon with thousands of holes takes seconds."""

    import shapely
    from shapely.geometry.base import BaseGeometry

    feature = {
        "type": "Feature", "id": 1, "properties": {"OBJECTID": 1},
        "geometry": {"type": "Polygon", "coordinates": [
            [*bowtie(4.29, 50.79, 0.15)[:-1], [4.29, 50.79]],
            *[square(4.33 + 0.002 * column, 50.795 + 0.002 * row, 0.001) for column in range(6) for row in range(6)],
        ]},
    }
    large = 100
    checked: list[int] = []
    original = shapely.is_valid

    def counted(geometry, **kwargs):
        sizes = shapely.get_num_coordinates(geometry)
        checked.append(int((sizes >= large).sum()))
        return original(geometry, **kwargs)

    monkeypatch.setattr(shapely, "is_valid", counted)
    monkeypatch.setattr(BaseGeometry, "is_valid", property(lambda self: bool(counted(self))))
    Service._normalize_page(Service._product("spw_flood_hazard_2021"), [feature], SCOPE_METRIC, "bounded_selection")
    # Source, source before repair, after repair, in Lambert 72, and the cut
    # in both reference systems. It used to be more than ten.
    assert sum(checked) <= 7


def test_page_applies_the_property_filter_like_the_per_feature_path():
    product = Service._product("urbis_water_surfaces")
    allowed = {name: next(iter(values)) for name, values in product.property_filter.items()}
    features = lambert_features(2)
    features[0]["properties"].update(allowed)
    features[4]["properties"].update(allowed)
    assert_same("urbis_water_surfaces", features)


def test_page_raises_the_per_feature_error_for_unparseable_geometry():
    features = wgs84_features(2)
    features[3] = {"type": "Feature", "id": 99, "properties": {"OBJECTID": 99}, "geometry": {"type": "Nope"}}
    product = Service._product("spw_picc_buildings")
    with pytest.raises(AppError) as error:
        Service._normalize_page(product, features, SCOPE_METRIC, "bounded_selection")
    assert error.value.code == "OFFICIAL_VECTOR_PROVIDER_INVALID_GEOMETRY"


def test_page_keeps_the_identity_error_for_kept_features():
    product = Service._product("spw_picc_buildings")
    features = [{"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [square(4.32, 50.82, 0.001)]}}]
    with pytest.raises(AppError) as error:
        Service._normalize_page(product, features, SCOPE_METRIC, "bounded_selection")
    assert error.value.code == "OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE"


def test_next_page_downloads_while_the_current_page_is_normalised(monkeypatch):
    import threading
    from urllib.parse import parse_qs, urlparse

    from shapely.geometry import Polygon

    from app.core.config import Settings
    from tests.test_post_rc_regional_official_vector import JsonResponse

    product = Service._product("spw_picc_buildings")
    scope = Polygon([(4.55, 50.58), (4.56, 50.58), (4.56, 50.59), (4.55, 50.59), (4.55, 50.58)])
    scope_metric = transform(_TO_LAMBERT72.transform, scope)
    second_requested = threading.Event()
    seen_while_normalising: list[bool] = []

    def opener(raw_request, timeout):
        query = parse_qs(urlparse(raw_request.full_url).query)
        if query.get("returnCountOnly") == ["true"]:
            return JsonResponse({"count": 2})
        offset = int(query["resultOffset"][0])
        if offset == 1:
            second_requested.set()
        x = 4.551 + offset * 0.001
        return JsonResponse({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "id": offset + 1,
                "geometry": {"type": "Polygon", "coordinates": [square(x, 50.581, 0.0005)]},
                "properties": {"OBJECTID": offset + 1, "GEOREF_ID": f"w-{offset + 1}"},
            }] if offset < 2 else [],
            "exceededTransferLimit": offset == 0,
        })

    original = Service._normalize_page

    def observed(*args):
        if not seen_while_normalising:
            seen_while_normalising.append(second_requested.wait(timeout=5))
        return original(*args)

    monkeypatch.setattr(Service, "_normalize_page", staticmethod(observed))
    features, transfer = Service._fetch_features(
        product, scope, scope_metric, "wallonia", Settings(_env_file=None, OFFICIAL_VECTOR_PAGE_SIZE=1), opener
    )
    assert seen_while_normalising == [True]
    assert [item["properties"]["source_feature_id"] for item in features] == ["11:w-1", "11:w-2"]
    assert transfer["page_count"] == 4


def test_manifest_pages_download_three_at_a_time_in_order():
    import threading
    import time
    from urllib.parse import parse_qs, urlparse

    from shapely.geometry import box, mapping

    from app.core.config import Settings
    from tests.test_post_rc_regional_official_vector import JsonResponse

    product = Service._product("spw_sigec_agricultural_parcels_2025")
    scope = box(4.727, 50.550, 4.734, 50.556)
    lock = threading.Lock()
    active = 0
    peak = 0
    requested: list[int] = []

    def opener(raw_request, **_kwargs):
        nonlocal active, peak
        params = parse_qs(urlparse(raw_request.full_url).query)
        if params.get("returnIdsOnly") == ["true"]:
            return JsonResponse({"objectIdFieldName": "OBJECTID", "objectIds": [6, 5, 4, 3, 2, 1]}, "application/json")
        object_id = int(params["objectIds"][0])
        with lock:
            active += 1
            peak = max(peak, active)
            requested.append(object_id)
        time.sleep(0.15)
        with lock:
            active -= 1
        return JsonResponse({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "id": object_id,
                "geometry": mapping(box(4.728 + object_id * 0.0005, 50.551, 4.7283 + object_id * 0.0005, 50.5513)),
                "properties": {"OBJECTID": object_id, "LOCALID": str(object_id), "CAMPAGNE": 2025, "CROP": "c", "CROP_ID": "c"},
            }],
        })

    features, transfer = Service._fetch_features(
        product, scope, transform(_TO_LAMBERT72.transform, scope), "wallonia",
        Settings(_env_file=None, official_vector_page_size=1), opener,
    )
    assert peak == Service._PREFETCH_ID_PAGES == 3
    assert sorted(requested) == [1, 2, 3, 4, 5, 6]
    assert [item["id"] for item in features] == [f"4:{index}" for index in range(1, 7)]
    assert transfer["page_count"] == 7


def test_oversized_arcgis_selection_fails_on_its_count_before_paging():
    from urllib.parse import parse_qs, urlparse

    from shapely.geometry import box

    from app.core.config import Settings
    from tests.test_post_rc_regional_official_vector import JsonResponse

    product = Service._product("spw_picc_buildings")
    scope = box(4.55, 50.58, 4.56, 50.59)
    requested: list[dict] = []

    def opener(raw_request, timeout):
        query = parse_qs(urlparse(raw_request.full_url).query)
        requested.append(query)
        assert query.get("returnCountOnly") == ["true"]
        return JsonResponse({"count": 101})

    with pytest.raises(AppError) as error:
        Service._fetch_features(
            product, scope, transform(_TO_LAMBERT72.transform, scope), "wallonia",
            Settings(_env_file=None, OFFICIAL_VECTOR_MAX_FEATURES=100), opener,
        )
    # The scheduler splits on this code; no feature page was downloaded.
    assert error.value.code == "OFFICIAL_VECTOR_SELECTION_TOO_LARGE"
    assert error.value.details["source_count"] == 101
    assert len(requested) == 1
