"""A selection keeps its edges when it goes from degrees to metres.

A straight line in degrees is curved in Lambert 72. Projecting only the
corners moved the edges of a large rectangle and left a gap between a part and
the quarters of a neighbour that had been split.
"""

from __future__ import annotations

import numpy as np
import pytest
from pyproj import Transformer
from shapely.geometry import Point, Polygon, box
from shapely.ops import transform, unary_union

from app.services.aoi_operation_service import AoiOperationService
from app.services.source_stock_service import SourceStockService
from app.utils.geometry import project_selection

TO_METRIC = Transformer.from_crs(4326, 31370, always_xy=True).transform
TO_WGS84 = Transformer.from_crs(31370, 4326, always_xy=True).transform


def edge_points(west: float, south: float, east: float, north: float) -> list[Point]:
    """Points on the four edges, 2 m inside the rectangle."""

    lon, lat = 2 / 70_000, 2 / 111_000
    along_x, along_y = np.linspace(west + lon, east - lon, 41), np.linspace(south + lat, north - lat, 41)
    return [
        *(Point(x, y) for x in along_x for y in (south + lat, north - lat)),
        *(Point(x, y) for y in along_y for x in (west + lon, east - lon)),
    ]


@pytest.mark.parametrize("bounds", [
    (4.35, 50.82, 4.45, 50.88),
    (3.749, 50.349, 4.169, 50.619),
    (3.7, 50.4, 5.1, 51.3),
])
def test_a_projected_selection_keeps_its_edges(bounds):
    projected = project_selection(TO_METRIC, box(*bounds))

    assert all(projected.contains(transform(TO_METRIC, point)) for point in edge_points(*bounds))
    outside = box(bounds[0] - 0.01, bounds[1] - 0.01, bounds[2] + 0.01, bounds[3] + 0.01).difference(box(*bounds))
    assert projected.intersection(project_selection(TO_METRIC, outside)).area < 100


@pytest.mark.parametrize("bounds", [(3.749, 50.349, 4.169, 50.619), (3.7, 50.4, 5.1, 51.3)])
def test_the_parts_of_a_large_rectangle_cover_all_of_it(bounds):
    metric = project_selection(AoiOperationService._to_metric.transform, box(*bounds))
    parts = [
        project_selection(TO_METRIC, transform(AoiOperationService._to_wgs84.transform, cell))
        for cell in AoiOperationService._partition(metric, 17_000)
    ]

    covered = unary_union(parts)
    points = [transform(TO_METRIC, point) for point in edge_points(*bounds)]
    assert len(parts) >= 4 and all(covered.contains(point) for point in points)
    # A few millimetres along the seams at most; no square metre is counted twice.
    assert metric.difference(covered).area < 1e-6 * metric.area
    assert sum(part.area for part in parts) - covered.area < 1e-6 * metric.area


def test_a_split_part_still_meets_its_neighbour():
    """The seam of a production selection that lost a 4 m² flood polygon.

    The part north of the seam has two corners on it. The part south of it was
    split, so its quarter has a corner halfway.
    """

    north = Polygon([(4.168999995931027, 50.61900000256994), (4.168999993619617, 50.50183595913719),
                     (3.986665439929945, 50.501381397329865), (3.985714292582801, 50.619185871836386)])
    quarter = Polygon([(4.168999993619617, 50.50183595913719), (4.16899999476086, 50.425417980883836),
                       (4.077832717916024, 50.425417980883836), (4.077832717916024, 50.50160867823637)])
    lost = box(129481, 132355, 129483, 132357)

    corners_only = transform(TO_METRIC, north).union(transform(TO_METRIC, quarter))
    assert corners_only.intersection(lost).area == 0
    both = [project_selection(TO_METRIC, part) for part in (north, quarter)]
    assert sum(part.intersection(lost).area for part in both) == pytest.approx(4.0, abs=0.02)


def test_the_stock_reads_every_cell_that_the_edge_touches():
    """The middle of the southern edge dips into a row of cells that its corners do not reach."""

    size, west, east = 5000, 3.86, 4.88
    # Both corners lie 40 m above the row at 130 km, the middle about 80 m below it.
    south = TO_WGS84(TO_METRIC(west, 50.5)[0], 130_040)[1]
    points = [TO_METRIC(lon, south) for lon in np.linspace(west, east, 201)]
    corners = {int(points[0][1] // size), int(points[-1][1] // size)}
    touched = {(int(x // size), int(y // size)) for x, y in points[1:-1]}
    assert {row for _, row in touched} - corners, "the edge must reach a row that the corners miss"

    cells = set(SourceStockService.cells_for_geometry(box(west, south, east, south + 0.2), size))
    assert touched <= cells
