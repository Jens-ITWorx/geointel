import pytest
from shapely.geometry import LineString, MultiPolygon, Polygon, box

from app.core.errors import AppError
from app.services.grb_acquisition_service import GrbAcquisitionService as Grb

SCOPE = box(0.0, 0.0, 10.0, 10.0)


def _reference(geometry, dimension, scope):
    """The per-feature path before bulk normalisation."""

    source = Grb._extract_dimension(geometry, dimension)
    if source is None:
        raise AppError(code="GRB_PROVIDER_INVALID_RESPONSE", message="x", status_code=502)
    if not source.intersects(scope):
        return None
    retained = Grb._extract_dimension(source.intersection(scope), dimension)
    return None if retained is None else (retained, not scope.covers(source))


POLYGONS = [
    box(1, 1, 2, 2),                                       # inside
    box(9, 9, 11, 11),                                     # crosses the boundary
    box(20, 20, 21, 21),                                   # outside
    Polygon([(1, 1), (3, 3), (3, 1), (1, 3)]),            # invalid bow-tie inside
    Polygon([(8, 8), (12, 12), (12, 8), (8, 12)]),        # invalid bow-tie on boundary
    MultiPolygon([box(1, 1, 2, 2), box(4, 4, 5, 5)]),     # multipart inside
    MultiPolygon([box(1, 1, 2, 2), box(30, 30, 31, 31)]),  # multipart half outside
    box(10, 0, 12, 10),                                    # touches the scope edge only
    box(0, 0, 10, 10),                                     # equals the scope
]

LINES = [
    LineString([(1, 1), (5, 5)]),
    LineString([(5, 5), (15, 5)]),
    LineString([(1, 1), (4, 4), (4, 1), (1, 4)]),          # self-crossing
    LineString([(20, 20), (21, 21)]),
    LineString([(10, 0), (10, 10)]),                       # on the scope boundary
]


@pytest.mark.parametrize(("geometries", "dimension"), [(POLYGONS, 2), (LINES, 1)])
def test_bulk_page_matches_per_feature_normalisation(geometries, dimension):
    bulk = Grb._page_geometries(list(geometries), dimension, box(*SCOPE.bounds))
    assert len(bulk) == len(geometries)
    for geometry, outcome in zip(geometries, bulk, strict=True):
        expected = _reference(geometry, dimension, SCOPE)
        if expected is None:
            assert outcome is None, geometry.wkt
            continue
        assert outcome is not None, geometry.wkt
        _, retained, clipped = outcome
        assert retained.equals(expected[0]), geometry.wkt
        assert retained.geom_type == expected[0].geom_type or retained.area == pytest.approx(expected[0].area)
        assert clipped is expected[1], geometry.wkt
        assert retained.is_valid


def test_bulk_page_keeps_the_dimension_error_of_the_scalar_path():
    with pytest.raises(AppError) as error:
        Grb._page_geometries([box(1, 1, 2, 2), LineString([(1, 1), (2, 2)])], 2, box(*SCOPE.bounds))
    assert error.value.code == "GRB_PROVIDER_INVALID_RESPONSE"


def test_empty_page_has_no_outcomes():
    assert Grb._page_geometries([], 2, box(*SCOPE.bounds)) == []


def test_next_page_downloads_while_the_current_page_is_processed(monkeypatch):
    import threading

    from app.core.config import Settings
    from tests.test_sprint239_bounded_grb_acquisition import JsonResponse, polygon_feature

    second_requested = threading.Event()
    seen_while_processing: list[bool] = []
    feature = polygon_feature("GBG.1", [(5.151, 51.181), (5.152, 51.181), (5.152, 51.182), (5.151, 51.182), (5.151, 51.181)])
    other = polygon_feature("GBG.2", [(5.153, 51.181), (5.154, 51.181), (5.154, 51.182), (5.153, 51.182), (5.153, 51.181)])

    def opener(raw_request, timeout):
        if "cursor=next" in raw_request.full_url:
            second_requested.set()
            return JsonResponse({"type": "FeatureCollection", "features": [other], "links": []})
        return JsonResponse({
            "type": "FeatureCollection",
            "features": [feature],
            "links": [{"rel": "next", "href": "https://geo.api.vlaanderen.be/GRB/ogc/features/v1/collections/GBG/items?cursor=next"}],
        })

    original = Grb._page_geometries

    def observed(geometries, dimension, scope):
        if not seen_while_processing:
            seen_while_processing.append(second_requested.wait(timeout=5))
        return original(geometries, dimension, scope)

    monkeypatch.setattr(Grb, "_page_geometries", staticmethod(observed))
    scope = box(5.15, 51.18, 5.17, 51.20)
    features, transfer = Grb._fetch_features(
        Grb._product("buildings"), scope, scope.bounds, "bounded_selection", Settings(_env_file=None), opener
    )

    assert seen_while_processing == [True]
    assert [item["id"] for item in features] == ["GBG:GBG.1", "GBG:GBG.2"]
    assert transfer["page_count"] == 2
