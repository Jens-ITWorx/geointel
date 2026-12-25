from __future__ import annotations

import numpy as np
import pytest
import shapely
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPoint,
    MultiPolygon,
    Point,
    Polygon,
    box,
)

from app.services import source_stock_codec as codec

HOLE = Polygon(
    [(4.1, 51.1), (4.2, 51.1), (4.2, 51.2), (4.1, 51.2)],
    [[(4.12, 51.12), (4.14, 51.12), (4.14, 51.14)], [(4.16, 51.16), (4.18, 51.16), (4.18, 51.18)]],
)
GEOMETRIES = [
    Point(4.12345678, 51.87654321),
    LineString([(4.1, 51.1), (4.10000001, 51.10000001), (4.3, 51.0)]),
    HOLE,
    box(4.0, 51.0, 4.00000001, 51.00000001),
    MultiPoint([(4.1, 51.1), (4.2, 51.2)]),
    MultiLineString([[(4.1, 51.1), (4.2, 51.2)], [(4.3, 51.3), (4.4, 51.4), (4.5, 51.4)]]),
    MultiPolygon([HOLE, box(5.0, 50.0, 5.1, 50.1)]),
    # Kept as WKB: empty, with height, and a collection.
    Polygon(),
    Point(4.1, 51.1, 12.5),
    GeometryCollection([Point(4.1, 51.1), LineString([(4.1, 51.1), (4.2, 51.2)])]),
]


def objects(geometries) -> list:
    return [
        ("GBG" if index % 2 else "GBA", f"GBG:{index}", {"OIDN": index, "NAAM": "Sint-Jan\u0302 \u20ac"}, geometry)
        for index, geometry in enumerate(geometries)
    ]


def assert_same(before, after) -> None:
    assert [item[:3] for item in after] == [item[:3] for item in before]
    assert [list(item[2]) for item in after] == [list(item[2]) for item in before]
    assert [shapely.to_wkb(item[3]) for item in after] == [shapely.to_wkb(item[3]) for item in before]


def test_every_kind_of_geometry_comes_back_exactly() -> None:
    before = objects(GEOMETRIES)
    assert_same(before, codec.decode(codec.encode(before)))


@pytest.mark.parametrize("decimals", [8, None])
def test_coordinates_are_exact_for_rounded_and_for_full_precision_sources(decimals) -> None:
    random = np.random.default_rng(7)
    corners = random.uniform((2.5, 49.5), (6.4, 51.5), size=(500, 2))
    if decimals is not None:
        corners = np.round(corners, decimals)
    before = objects([box(x, y, x + 0.0002, y + 0.0001) for x, y in corners.tolist()])
    assert_same(before, codec.decode(codec.encode(before)))


def test_a_missing_property_differs_from_an_empty_one() -> None:
    before = [
        ("A", "A:1", {"a": None, "b": 1}, Point(4, 51)),
        ("A", "A:2", {"b": 1}, Point(4, 51)),
        ("A", "A:3", {"b": 2, "a": [1, {"c": 0.1}]}, Point(4, 51)),
        ("A", "A:4", {}, Point(4, 51)),
        ("A", "A:5", {"a": True, "b": 1.0}, Point(4, 51)),
    ]
    assert_same(before, codec.decode(codec.encode(before)))


def test_an_empty_tile_is_a_valid_payload() -> None:
    assert codec.decode(codec.encode([])) == []
    assert codec.decode(codec.encode([]), (4.0, 51.0, 4.1, 51.1)) == []


def test_bounds_keep_every_object_whose_box_meets_them() -> None:
    before = objects([box(x / 10, 51.0, x / 10 + 0.05, 51.05) for x in range(40, 50)])
    kept = codec.decode(codec.encode(before), (4.25, 50.0, 4.5, 51.0))
    # 4.2-4.25 touches the west side and 4.5-4.55 the east side.
    assert [item[1] for item in kept] == ["GBG:2", "GBG:3", "GBG:4", "GBG:5"]


def test_a_damaged_payload_is_refused() -> None:
    payload = codec.encode(objects(GEOMETRIES))
    for damaged in (b"", b"nope" + payload[4:], payload[:-10], payload + b"x"):
        with pytest.raises(codec.StockPayloadError):
            codec.decode(damaged)


def test_an_encoding_that_reads_back_differently_is_never_returned(monkeypatch) -> None:
    before = objects(GEOMETRIES)
    other = codec._encode_unchecked([*before[:-1], (*before[-1][:3], Point(1, 1))])
    monkeypatch.setattr(codec, "_encode_unchecked", lambda _objects: other)
    with pytest.raises(codec.StockPayloadError):
        codec.encode(before)


def test_repeated_property_names_are_not_stored_per_object() -> None:
    before = [
        ("GBG", f"GBG:{i}", {"IDENTIFICATIE_VAN_HET_GEBOUW": i, "BESCHRIJVING": "hoofdgebouw"}, box(4 + i / 1e4, 51, 4.00005 + i / 1e4, 51.0001))
        for i in range(5000)
    ]
    assert len(codec.encode(before)) / len(before) < 40


def test_checks_of_geometries_are_kept_with_the_objects():
    area = shapely.from_wkt("POLYGON ((4 50, 4.1 50, 4.1 50.1, 4 50.1, 4 50))")
    bowtie = shapely.from_wkt("POLYGON ((5 50, 5.1 50.1, 5.1 50, 5 50.1, 5 50))")
    repaired = shapely.from_wkt("MULTIPOLYGON (((250000 90000, 250500 90500, 250000 91000, 250000 90000)))")
    before = [
        codec.StockObject("c", "c:1", {"a": 1}, area, True),
        codec.StockObject("c", "c:2", {"a": 2}, bowtie, repaired),
        codec.StockObject("c", "c:3", {"a": 3}, area),
    ]
    payload = codec.encode(before)
    after = codec.decode(payload)
    assert after[0].checked is True
    assert shapely.to_wkb(after[1].checked) == shapely.to_wkb(repaired)
    assert after[2].checked is None
    inside = codec.decode(payload, (4.9, 50.0, 5.2, 50.2))
    assert [item.feature_id for item in inside] == ["c:2"]
    assert shapely.to_wkb(inside[0].checked) == shapely.to_wkb(repaired)
