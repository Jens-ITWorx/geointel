"""The saved golden area needs separately verified coverage on both sides."""

import importlib.util
from pathlib import Path

import pytest
from shapely import area
from shapely.geometry import box

from app.services.aoi_operation_service import AoiOperationService

spec = importlib.util.spec_from_file_location(
    "reacquire_cross_region_roads",
    Path(__file__).resolve().parents[2] / "scripts" / "reacquire_cross_region_roads.py",
)
assert spec and spec.loader
roads = importlib.util.module_from_spec(spec)
spec.loader.exec_module(roads)


def test_each_operator_theme_uses_only_its_governed_provider_products():
    routes = {
        (zone, provider, product)
        for products in roads.PRODUCTS_BY_THEME.values()
        for zone, (provider, product, _source_name) in products.items()
    }
    assert routes == AoiOperationService.SCOPED_VECTOR_LAYER_PRODUCTS
    assert roads.PRODUCTS_BY_THEME["buildings"]["flanders"] == ("grb", "buildings", "grb")
    assert roads.PRODUCTS_BY_THEME["buildings"]["wallonia"] == ("official_vector", "spw_picc_buildings", "spw_picc")


def test_success_in_one_jurisdiction_reports_partial_area_coverage():
    flanders = box(0, 0, 5, 10)
    wallonia = box(5, 0, 10, 10)

    coverage = roads.measure_coverage(box(0, 0, 10, 10), [flanders, wallonia], [flanders], area_size=area)

    assert coverage["status"] == "partial"
    assert coverage["unverified_m2"] == pytest.approx(50)
    assert coverage["authority_gap_m2"] == 0


@pytest.mark.parametrize(
    ("wallonia_start", "status", "gap", "overlap"),
    [(5, "covered", 0, 0), (6, "partial", 10, 0), (4, "partial", 0, 10)],
)
def test_even_two_verified_sources_must_account_for_authority_gaps_and_overlaps(
    wallonia_start, status, gap, overlap,
):
    scopes = [box(0, 0, 5, 10), box(wallonia_start, 0, 10, 10)]

    coverage = roads.measure_coverage(box(0, 0, 10, 10), scopes, scopes, area_size=area)

    assert coverage["status"] == status
    assert coverage["authority_gap_m2"] == pytest.approx(gap)
    assert coverage["authority_overlap_m2"] == pytest.approx(overlap)


def test_planned_scopes_without_verified_artifacts_are_pending():
    scopes = [box(0, 0, 5, 10), box(5, 0, 10, 10)]

    coverage = roads.measure_coverage(box(0, 0, 10, 10), scopes, [], area_size=area)

    assert coverage["status"] == "pending"
    assert coverage["unverified_m2"] == pytest.approx(100)
