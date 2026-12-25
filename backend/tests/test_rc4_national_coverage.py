from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from shapely.geometry import Polygon, box, mapping
from sqlalchemy.sql import operators

from app.core.errors import AppError
from app.main import app
from app.models import Area, Dataset, Project
from app.schemas.coverage import CoverageBBox
from app.services.coverage_boundary_service import NATIONAL_COVERAGE_PROJECT
from app.services.coverage_registry_service import (
    THEMES,
    ZONES,
    CoverageRegistryService,
)
from app.services.vector_feature_service import VectorFeatureService
from tests.frontend_contract import read_feature, read_map_workspace


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *conditions):
        rows = self.rows
        for condition in conditions:
            key = condition.left.key
            value = condition.right.value
            if condition.operator is operators.in_op:
                rows = [row for row in rows if getattr(row, key) in value]
            else:
                assert condition.operator is operators.eq
                rows = [row for row in rows if getattr(row, key, value) == value]
        return FakeQuery(rows)

    def limit(self, size):
        return FakeQuery(self.rows[:size])

    def options(self, *_args):
        return self

    def all(self):
        return list(self.rows)


class FakeSession:
    def __init__(self, *, project, areas, datasets, reference_projects=None):
        self.project = project
        self.areas = areas
        self.datasets = datasets
        for area in areas:
            if not hasattr(area, "project_id"):
                area.project_id = project.id
        if reference_projects is None:
            project.name = NATIONAL_COVERAGE_PROJECT
            project.status = "active"
            reference_projects = [project]
        self.reference_projects = reference_projects

    def get(self, model, object_id):
        if model is Project and str(self.project.id) == str(object_id):
            return self.project
        if model is Area:
            return next((area for area in self.areas if getattr(area, "id", None) == object_id), None)
        return None

    def query(self, model):
        if model is Project:
            return FakeQuery(self.reference_projects)
        if model is Area:
            return FakeQuery(self.areas)
        if model is Dataset:
            return FakeQuery(self.datasets)
        raise AssertionError(f"Unexpected query model: {model}")


def scope_area(name: str, geometry):
    return SimpleNamespace(name=name, geometry=geometry)


def governed_materialization(
    *,
    source_name: str,
    reference_layer_name: str | None,
    source_metadata: dict[str, object],
    dataset_id=None,
) -> SimpleNamespace:
    """Build a complete authoritative materialization for coverage tests.

    Coverage is a production-facing statement.  These fixtures must therefore
    carry the same registry, immutable snapshot, checksum and freshness state
    that a materialized official dataset needs in production.
    """

    source_registry_id = uuid4()
    source_snapshot_id = uuid4()
    checksum_sha256 = "a" * 64
    return SimpleNamespace(
        id=dataset_id or uuid4(),
        status="ready",
        source=source_name,
        source_name=source_name,
        reference_layer_name=reference_layer_name,
        source_metadata=dict(source_metadata),
        checksum_sha256=checksum_sha256,
        source_registry_id=source_registry_id,
        source_snapshot_id=source_snapshot_id,
        data_contract_key="geointel.vector.geojson",
        data_contract_version="1.0.0",
        validation_status="passed",
        provenance_status="complete",
        lineage_status="not_applicable",
        quarantine_status="not_quarantined",
        source_registry=SimpleNamespace(
            source_key=source_name,
            classification="authoritative",
            authority_scope_json={"scope": "coverage test"},
            usage_policy_json={},
        ),
        source_snapshot=SimpleNamespace(
            source_registry_id=source_registry_id,
            checksum_sha256=checksum_sha256,
            freshness_status="current",
            ingest_status="ingested",
        ),
    )


def test_coverage_catalog_uses_normalized_contracts_and_does_not_change_provider_registry() -> None:
    catalog = CoverageRegistryService.catalog()

    assert set(catalog.themes) == set(THEMES)
    assert set(catalog.zones) == set(ZONES)
    assert catalog.statuses == ["unsupported", "not_configured", "partial", "operational"]
    assert {source.source_name for source in catalog.sources} >= {
        "ngi_adminvector",
        "statbel",
        "digitaal_vlaanderen",
        "spw_geoportail",
        "urbis",
        "rbins_marine_reporting_units",
        "rbins_msp_2026",
        "mdk_bathymetry",
        "vmm_vha_bathymetry_profiles",
    }
    assert next(source for source in catalog.sources if source.source_name == "ngi_adminvector").license_note == "CC BY 4.0"
    assert next(source for source in catalog.sources if source.source_name == "mdk_bathymetry").integration_status == "not_configured"
    assert next(
        source for source in catalog.sources if source.source_name == "vmm_vha_bathymetry_profiles"
    ).integration_status == "operational"

    response = TestClient(app).get("/api/v1/external/coverage/catalog")
    assert response.status_code == 200
    assert response.json()["data"]["themes"] == list(THEMES)


def test_national_and_maritime_reference_layers_are_selection_analyzable() -> None:
    cases = (
        ("ngi_adminvector", "belgium_municipalities", "administrative"),
        ("rbins_marine_reporting_units", "marine_legal_scopes", "marine_environment"),
        ("rbins_msp_2026", "marine_spatial_plan_2026", "maritime_planning"),
    )
    for source_name, layer_name, expected_theme in cases:
        dataset = Dataset(
            id=uuid4(),
            project_id=uuid4(),
            name=f"{layer_name}.geojson",
            dataset_type="vector",
            source="operator_official_import",
            source_name=source_name,
            reference_layer_name=layer_name,
            source_metadata={"authority_level": "authoritative"},
            status="ready",
        )

        assert VectorFeatureService._dataset_theme(dataset) == expected_theme
        assert VectorFeatureService.supports_selection_summary(dataset) is True


def test_national_scope_operator_assigns_explicit_map_themes() -> None:
    root = Path(__file__).resolve().parents[2]
    operator = (root / "scripts" / "provision_belgium_north_sea_scope.py").read_text(encoding="utf-8")
    map_workspace = read_map_workspace()

    assert '"belgium_municipalities": "administrative"' in operator
    assert '"marine_legal_scopes": "marine_environment"' in operator
    assert '"marine_spatial_plan_2026": "maritime_planning"' in operator
    assert "id: 'administrative'" in map_workspace
    assert "id: 'maritime_planning'" in map_workspace
    assert "id: 'marine_environment'" in map_workspace


def test_coverage_resolver_only_reports_operational_for_materialized_ready_dataset() -> None:
    project_id = uuid4()
    project = SimpleNamespace(id=project_id)
    areas = [
        scope_area("Belgium land", box(2.5, 49.5, 6.4, 51.5)),
        scope_area("Flanders", box(2.5, 50.7, 5.9, 51.5)),
    ]
    bbox = CoverageBBox(minx=4.9, miny=50.9, maxx=5.0, maxy=51.0)

    without_materialized = CoverageRegistryService.resolve(
        FakeSession(project=project, areas=areas, datasets=[]),
        project_id,
        bbox,
        ["admin"],
    )
    assert without_materialized.intersected_zones == ["flanders"]
    assert without_materialized.items[0].status == "partial"
    assert without_materialized.items[0].materialized_dataset_ids == []

    dataset_id = uuid4()
    materialized = governed_materialization(
        dataset_id=dataset_id,
        source_name="ngi_adminvector",
        reference_layer_name="belgium_regions",
        source_metadata={"coverage_zones": ["belgium", "flanders", "wallonia", "brussels"]},
    )
    with_materialized = CoverageRegistryService.resolve(
        FakeSession(project=project, areas=areas, datasets=[materialized]),
        project_id,
        bbox,
        ["admin"],
    )
    admin_item = next(item for item in with_materialized.items if item.zone == "flanders")
    assert admin_item.status == "operational"
    assert admin_item.materialized_dataset_ids == [dataset_id]


def test_statbel_population_materialization_does_not_masquerade_as_admin_data() -> None:
    project_id = uuid4()
    statbel_id = uuid4()
    statbel = governed_materialization(
        dataset_id=statbel_id,
        source_name="statbel",
        reference_layer_name="population",
        source_metadata={"coverage_zones": ["belgium", "flanders", "wallonia", "brussels"]},
    )
    result = CoverageRegistryService.resolve(
        FakeSession(
            project=SimpleNamespace(id=project_id),
            areas=[
                scope_area("Belgium land", box(2.5, 49.5, 6.4, 51.5)),
                scope_area("Flanders", box(2.5, 50.7, 5.9, 51.5)),
            ],
            datasets=[statbel],
        ),
        project_id,
        CoverageBBox(minx=4.9, miny=50.9, maxx=5.0, maxy=51.0),
        ["admin", "population"],
    )

    admin = next(item for item in result.items if item.theme == "admin")
    population = next(item for item in result.items if item.theme == "population")
    assert admin.materialized_dataset_ids == []
    assert population.status == "operational"
    assert population.materialized_dataset_ids == [statbel_id]


def test_bounded_api_materialization_only_covers_its_persisted_bbox() -> None:
    project_id = uuid4()
    dataset_id = uuid4()
    dataset = governed_materialization(
        dataset_id=dataset_id,
        source_name="spw_picc",
        reference_layer_name="buildings",
        source_metadata={
            "coverage_zones": ["wallonia"],
            "bbox_epsg4326": [4.55, 50.58, 4.56, 50.59],
        },
    )
    session = FakeSession(
        project=SimpleNamespace(id=project_id),
        areas=[
            scope_area("Belgium land", box(2.5, 49.5, 6.4, 51.5)),
            scope_area("Wallonia", box(2.5, 49.5, 6.4, 50.8)),
        ],
        datasets=[dataset],
    )

    inside = CoverageRegistryService.resolve(
        session,
        project_id,
        CoverageBBox(minx=4.551, miny=50.581, maxx=4.559, maxy=50.589),
        ["buildings"],
    )
    outside = CoverageRegistryService.resolve(
        session,
        project_id,
        CoverageBBox(minx=4.7, miny=50.6, maxx=4.71, maxy=50.61),
        ["buildings"],
    )

    assert inside.items[0].status == "operational"
    assert inside.items[0].materialized_dataset_ids == [dataset_id]
    assert outside.items[0].status == "partial"
    assert outside.items[0].materialized_dataset_ids == []


def test_bounded_partition_union_can_be_operational() -> None:
    project_id = uuid4()
    left_id = uuid4()
    right_id = uuid4()
    datasets = [
        governed_materialization(
            dataset_id=left_id,
            source_name="spw_picc",
            reference_layer_name="buildings",
            source_metadata={
                "coverage_zones": ["wallonia"],
                "bbox_epsg4326": [4.50, 50.50, 4.60, 50.60],
            },
        ),
        governed_materialization(
            dataset_id=right_id,
            source_name="spw_picc",
            reference_layer_name="buildings",
            source_metadata={
                "coverage_zones": ["wallonia"],
                "bbox_epsg4326": [4.60, 50.50, 4.70, 50.60],
            },
        ),
    ]
    session = FakeSession(
        project=SimpleNamespace(id=project_id),
        areas=[scope_area("Belgium land", box(2.5, 49.5, 6.4, 51.5)), scope_area("Wallonia", box(2.5, 49.5, 6.4, 50.8))],
        datasets=datasets,
    )

    result = CoverageRegistryService.resolve(session, project_id, CoverageBBox(minx=4.51, miny=50.51, maxx=4.69, maxy=50.59), ["buildings"])

    assert result.items[0].status == "operational"
    assert result.items[0].materialized_dataset_ids == [left_id, right_id]
    assert [item.covers_selection for item in result.items[0].evidence] == [False, False]


def test_other_layers_and_invalid_envelopes_cannot_fill_a_building_gap() -> None:
    project_id = uuid4()
    def tile(layer, bounds, zone="wallonia"):
        return governed_materialization(
            source_name="spw_picc", reference_layer_name=layer,
            source_metadata={"coverage_zones": [zone], "bbox_epsg4326": bounds},
        )

    left = tile("buildings", [4, 50, 4.5, 51])
    session = FakeSession(
        project=SimpleNamespace(id=project_id),
        areas=[scope_area("Wallonia", box(4, 50, 5, 51))],
        datasets=[
            left, tile("roads", [4.5, 50, 5, 51]), tile("buildings", [4, 50, 5, 51], "brussels"),
            tile("buildings", [5, 51, 4, 50]), tile("buildings", [4, 50, 5]),
            tile("buildings", [5, 50, 6, 51]),
        ],
    )
    result = CoverageRegistryService.resolve(
        session, project_id, CoverageBBox(minx=4, miny=50, maxx=5, maxy=51), ["buildings"],
    )
    item, = result.items
    assert item.status == "partial"
    assert item.materialized_dataset_ids == [left.id]
    assert result.selection_coverage == {"buildings": "partial"}


def test_border_selection_measures_each_authority_inside_its_own_zone() -> None:
    project_id = uuid4()
    walloon = governed_materialization(
        source_name="spw_picc", reference_layer_name="roads",
        source_metadata={"coverage_zones": ["wallonia"], "bbox_epsg4326": [4, 50, 4.5, 51]},
    )
    session = FakeSession(
        project=SimpleNamespace(id=project_id),
        areas=[scope_area("Wallonia", box(4, 50, 4.5, 51)), scope_area("Flanders", box(4.5, 50, 5, 51)),
               scope_area("Brussels-Capital Region", box(5, 50, 6, 51))],
        datasets=[walloon],
    )
    response = CoverageRegistryService.resolve(
        session, project_id, CoverageBBox(minx=4, miny=50, maxx=5, maxy=51), ["roads"],
    )
    assert [(item.zone, item.status) for item in response.items] == [
        ("flanders", "partial"), ("wallonia", "operational"),
    ]
    assert not response.outside_supported_scope
    assert response.items[1].evidence[0].covers_selection is True
    assert response.selection_coverage == {"roads": "partial"}

    wider = CoverageRegistryService.resolve(
        session, project_id, CoverageBBox(minx=3.9, miny=50, maxx=4.5, maxy=51), ["roads"],
    )
    assert wider.intersected_zones == ["wallonia"]
    assert wider.outside_supported_scope
    assert wider.selection_coverage == {"roads": "partial"}

    saved = scope_area("Border selection", box(4, 50, 4.5, 51))
    saved.id, saved.project_id = uuid4(), project_id
    session.areas.append(saved)
    clipped = CoverageRegistryService.resolve(
        session, project_id, CoverageBBox(minx=4, miny=50, maxx=5, maxy=51), ["roads"], area_id=saved.id,
    )
    assert clipped.intersected_zones == ["wallonia"]
    assert clipped.items[0].status == "operational"
    assert clipped.items[0].evidence[0].covers_selection is True
    assert clipped.selection_coverage == {"roads": "full"}

    walloon.source_metadata["geometry_clipped_to_area"] = True
    legacy = CoverageRegistryService.resolve(
        session, project_id, CoverageBBox(minx=4, miny=50, maxx=5, maxy=51), ["roads"], area_id=saved.id,
    )
    assert legacy.items[0].evidence[0].covers_selection is None
    assert legacy.items[0].status == "partial"
    assert legacy.selection_coverage == {"roads": "unknown"}

    walloon.provenance_metadata = {"coverage_geometry": saved.geometry.__geo_interface__}
    verified = CoverageRegistryService.resolve(
        session, project_id, CoverageBBox(minx=4, miny=50, maxx=5, maxy=51), ["roads"], area_id=saved.id,
    )
    assert verified.items[0].status == "operational"
    assert verified.items[0].evidence[0].covers_selection is True


def test_published_layers_use_the_saved_polygon_and_exclude_internal_tiles() -> None:
    from hashlib import sha256

    project_id = uuid4()
    area = scope_area("L-shaped work area", box(4, 50, 5, 51).difference(box(4.5, 50.5, 5, 51)))
    area.id = uuid4()
    metadata = {"coverage_zones": ["flanders"], "bbox_epsg4326": [4, 50, 5, 51]}
    def layer(**flags):
        return governed_materialization(source_name="grb", reference_layer_name="roads", source_metadata={**metadata, **flags})

    published = layer(aoi_vector_layer_complete=True)
    published.area_id = area.id
    published.provenance_metadata = {"aoi_partition_manifest": {
        "area_id": str(area.id), "area_geometry_sha256": sha256(area.geometry.wkb).hexdigest(),
    }}
    db = FakeSession(project=SimpleNamespace(id=project_id), areas=[scope_area("Flanders", box(4, 50, 5, 51)), area],
                     datasets=[published, layer(aoi_vector_partition=True)])
    def resolve(left, bottom):
        return CoverageRegistryService.resolve(
            db, project_id, CoverageBBox(minx=left, miny=bottom, maxx=left+0.1, maxy=bottom+0.1), ["roads"],
        ).items[0]

    assert resolve(4.1, 50.1).materialized_dataset_ids == [published.id]
    assert resolve(4.1, 50.1).evidence[0].covers_selection is True
    assert not resolve(4.7, 50.7).materialized_dataset_ids
    area.geometry = box(4, 50, 5, 51)
    assert not resolve(4.1, 50.1).materialized_dataset_ids


def test_spw_bathymetry_materialization_is_source_specific() -> None:
    project_id = uuid4()
    scope = [
        scope_area("Belgium land", box(2.5, 49.5, 6.4, 51.5)),
        scope_area("Wallonia", box(2.5, 49.5, 6.4, 50.8)),
    ]
    selection = CoverageBBox(minx=4.851, miny=50.451, maxx=4.869, maxy=50.469)
    spw_picc = governed_materialization(
        source_name="spw_picc",
        reference_layer_name="buildings",
        source_metadata={
            "coverage_zones": ["wallonia"],
            "bbox_epsg4326": [4.85, 50.45, 4.87, 50.47],
        },
    )
    without_bathymetry = CoverageRegistryService.resolve(
        FakeSession(project=SimpleNamespace(id=project_id), areas=scope, datasets=[spw_picc]),
        project_id,
        selection,
        ["bathymetry"],
    )
    assert without_bathymetry.items[0].status == "partial"
    assert without_bathymetry.items[0].materialized_dataset_ids == []

    bathymetry_id = uuid4()
    bathymetry = governed_materialization(
        dataset_id=bathymetry_id,
        source_name="spw_bathymetry",
        reference_layer_name=None,
        source_metadata={
            "coverage_zones": ["wallonia"],
            "bbox_epsg4326": [4.85, 50.45, 4.87, 50.47],
        },
    )
    with_bathymetry = CoverageRegistryService.resolve(
        FakeSession(project=SimpleNamespace(id=project_id), areas=scope, datasets=[spw_picc, bathymetry]),
        project_id,
        selection,
        ["bathymetry"],
    )
    assert with_bathymetry.items[0].status == "operational"
    assert with_bathymetry.items[0].materialized_dataset_ids == [bathymetry_id]


def test_vha_bathymetry_profiles_are_operational_only_inside_the_persisted_selection() -> None:
    project_id = uuid4()
    scope = [
        scope_area("Belgium land", box(2.5, 49.5, 6.4, 51.5)),
        scope_area("Flanders", box(2.5, 50.7, 5.9, 51.5)),
    ]
    selection = CoverageBBox(minx=5.101, miny=51.171, maxx=5.109, maxy=51.179)
    without_profiles = CoverageRegistryService.resolve(
        FakeSession(project=SimpleNamespace(id=project_id), areas=scope, datasets=[]),
        project_id,
        selection,
        ["bathymetry"],
    )
    assert without_profiles.items[0].status == "partial"
    assert without_profiles.items[0].source_names == ["vmm_vha_bathymetry_profiles"]

    profile_id = uuid4()
    profiles = governed_materialization(
        dataset_id=profile_id,
        source_name="vmm_vha_bathymetry_profiles",
        reference_layer_name="bathymetry_profile_points",
        source_metadata={
            "coverage_zones": ["flanders"],
            "bbox_epsg4326": [5.1, 51.17, 5.11, 51.18],
        },
    )
    with_profiles = CoverageRegistryService.resolve(
        FakeSession(project=SimpleNamespace(id=project_id), areas=scope, datasets=[profiles]),
        project_id,
        selection,
        ["bathymetry"],
    )
    assert with_profiles.items[0].status == "operational"
    assert with_profiles.items[0].materialized_dataset_ids == [profile_id]


def test_mixed_land_and_north_sea_selection_remains_split() -> None:
    project_id = uuid4()
    project = SimpleNamespace(id=project_id)
    areas = [
        scope_area("Belgium land", box(2.5, 49.5, 6.4, 51.5)),
        scope_area("Flanders", box(2.5, 50.7, 5.9, 51.5)),
        scope_area("Belgian part of the North Sea", box(2.2, 51.1, 3.4, 51.9)),
        scope_area("Belgian territorial sea (0-12 nautical miles)", box(2.7, 51.1, 3.4, 51.5)),
        scope_area("Belgian exclusive economic zone beyond territorial sea", box(2.2, 51.5, 3.1, 51.9)),
        scope_area("Belgian continental shelf beyond territorial sea", box(2.2, 51.5, 3.1, 51.9)),
    ]

    result = CoverageRegistryService.resolve(
        FakeSession(project=project, areas=areas, datasets=[]),
        project_id,
        CoverageBBox(minx=2.65, miny=51.05, maxx=2.85, maxy=51.2),
        ["admin", "bathymetry"],
    )

    assert result.intersected_zones == ["flanders", "territorial_sea"]
    assert len(result.items) == 4
    assert any("overspant meerdere dekkingszones" in warning for warning in result.warnings)
    bathymetry = next(item for item in result.items if item.zone == "territorial_sea" and item.theme == "bathymetry")
    assert bathymetry.status == "partial"
    assert set(bathymetry.source_names) == {"emodnet_bathymetry", "mdk_bathymetry"}
    assert bathymetry.materialized_dataset_ids == []
    assert bathymetry.materialized_dataset_ids == []


def test_flemish_materialization_is_theme_specific() -> None:
    project_id = uuid4()
    project = SimpleNamespace(id=project_id)
    orthophoto_id = uuid4()
    orthophoto = governed_materialization(
        dataset_id=orthophoto_id,
        source_name="digitaal_vlaanderen_orthophoto",
        reference_layer_name="orthophoto",
        source_metadata={"coverage_zones": ["flanders"], "bbox_epsg4326": [4.9, 50.9, 5.0, 51.0]},
    )
    result = CoverageRegistryService.resolve(
        FakeSession(
            project=project,
            areas=[scope_area("Flanders", box(2.5, 50.7, 5.9, 51.5))],
            datasets=[orthophoto],
        ),
        project_id,
        CoverageBBox(minx=4.9, miny=50.9, maxx=5.0, maxy=51.0),
        ["orthophoto", "roads"],
    )

    assert next(item for item in result.items if item.theme == "orthophoto").status == "operational"
    assert next(item for item in result.items if item.theme == "roads").status == "partial"

    del orthophoto.source_metadata["bbox_epsg4326"]
    regional_label_only = CoverageRegistryService.resolve(
        FakeSession(project=project, areas=[scope_area("Flanders", box(2.5, 50.7, 5.9, 51.5))], datasets=[orthophoto]),
        project_id, CoverageBBox(minx=4.9, miny=50.9, maxx=5.0, maxy=51.0), ["orthophoto"],
    )
    assert regional_label_only.items[0].status == "partial"


def test_brussels_elevation_only_reports_the_matching_dhmv_raster() -> None:
    project = SimpleNamespace(id=uuid4())
    datasets = [
        governed_materialization(
            dataset_id=uuid4(),
            source_name="digitaal_vlaanderen_dhmv",
            reference_layer_name="elevation",
            source_metadata={"bbox_epsg4326": extent},
        )
        for extent in ([4.35, 50.84, 4.36, 50.85], [5.1, 51.1, 5.2, 51.2])
    ]
    result = CoverageRegistryService.resolve(
        FakeSession(
            project=project,
            areas=[scope_area("Brussels-Capital Region", box(4.2, 50.7, 4.5, 50.95))],
            datasets=datasets,
        ),
        project.id,
        CoverageBBox(minx=4.35, miny=50.84, maxx=4.36, maxy=50.85),
        ["elevation"],
    )
    assert result.items[0].status == "operational"
    assert result.items[0].materialized_dataset_ids == [datasets[0].id]
    assert result.items[0].evidence[0].covers_selection is True


def test_outside_scope_and_unknown_theme_are_explicit() -> None:
    project_id = uuid4()
    project = SimpleNamespace(id=project_id)
    db = FakeSession(
        project=project,
        areas=[scope_area("Belgium land", box(2.5, 49.5, 6.4, 51.5))],
        datasets=[],
    )
    result = CoverageRegistryService.resolve(
        db,
        project_id,
        CoverageBBox(minx=7.0, miny=52.0, maxx=7.1, maxy=52.1),
        ["admin"],
    )
    assert result.intersected_zones == []
    assert result.outside_supported_scope is True
    assert result.items == []

    try:
        CoverageRegistryService.resolve(
            db,
            project_id,
            CoverageBBox(minx=4.0, miny=50.0, maxx=4.1, maxy=50.1),
            ["invented_metric"],
        )
    except AppError as exc:
        assert exc.code == "COVERAGE_THEME_UNSUPPORTED"
        assert exc.status_code == 422
        assert exc.details["unsupported_themes"] == ["invented_metric"]
    else:
        raise AssertionError("Unknown coverage theme was accepted")


def test_free_rectangle_uses_national_scope_and_only_current_project_materializations() -> None:
    project = SimpleNamespace(id=uuid4(), name="Ordinary work project")
    national = SimpleNamespace(id=uuid4(), name=NATIONAL_COVERAGE_PROJECT, status="active")
    boundary = scope_area("Wallonia", box(4.5, 49.5, 6.4, 50.8))
    boundary.project_id = national.id
    local_lookalike = scope_area("Flanders", box(4.5, 49.5, 6.4, 50.8))
    own = governed_materialization(
        source_name="spw_cnsw", reference_layer_name="soil",
        source_metadata={"coverage_zones": ["wallonia"], "bbox_epsg4326": [4.5, 50.5, 4.8, 50.7]},
    )
    own.project_id = project.id
    foreign = governed_materialization(
        source_name="spw_natura2000", reference_layer_name="nature_value",
        source_metadata={"coverage_zones": ["wallonia"], "bbox_epsg4326": [4.5, 50.5, 4.8, 50.7]},
    )
    foreign.project_id = national.id
    db = FakeSession(
        project=project, reference_projects=[national], areas=[boundary, local_lookalike], datasets=[own, foreign],
    )
    bbox = CoverageBBox(minx=4.55, miny=50.55, maxx=4.60, maxy=50.60)

    response = CoverageRegistryService.resolve(db, project.id, bbox, ["soil", "nature"])

    assert response.intersected_zones == ["wallonia"]
    assert not response.outside_supported_scope
    assert [(item.status, item.materialized_dataset_ids) for item in response.items] == [
        ("operational", [own.id]), ("partial", []),
    ]

    db.reference_projects = [
        national, SimpleNamespace(id=uuid4(), name=NATIONAL_COVERAGE_PROJECT, status="active"),
    ]
    missing_reference = CoverageRegistryService.resolve(db, project.id, bbox, ["soil"])
    assert missing_reference.outside_supported_scope
    assert missing_reference.selection_coverage == {"soil": "unknown"}
    assert not missing_reference.items


def test_sigec_only_materializes_agricultural_land_use_for_wallonia() -> None:
    project = SimpleNamespace(id=uuid4())
    dataset = governed_materialization(
        source_name="spw_sigec_agricultural_parcels", reference_layer_name="agriculture",
        source_metadata={"coverage_zones": ["wallonia"], "bbox_epsg4326": [4.5, 50.5, 4.8, 50.7]},
    )
    db = FakeSession(project=project, areas=[scope_area("Wallonia", box(4.5, 50.5, 4.8, 50.7))], datasets=[dataset])
    bbox = CoverageBBox(minx=4.55, miny=50.55, maxx=4.60, maxy=50.60)

    land_use, cadastre = CoverageRegistryService.resolve(db, project.id, bbox, ["land_cover_use", "parcels"]).items

    assert land_use.status == "operational"
    assert land_use.materialized_dataset_ids == [dataset.id]
    assert not cadastre.materialized_dataset_ids


def test_brussels_environment_materializations_remain_theme_specific() -> None:
    project = SimpleNamespace(id=uuid4())
    dataset = governed_materialization(
        source_name="brussels_soil_quality_index", reference_layer_name="soil_quality",
        source_metadata={"coverage_zones": ["brussels"], "bbox_epsg4326": [4.3, 50.8, 4.5, 50.9]},
    )
    db = FakeSession(
        project=project, areas=[scope_area("Brussels-Capital Region", box(4.3, 50.8, 4.5, 50.9))], datasets=[dataset],
    )
    bbox = CoverageBBox(minx=4.35, miny=50.83, maxx=4.4, maxy=50.87)

    soil, nature = CoverageRegistryService.resolve(db, project.id, bbox, ["soil", "nature"]).items

    assert soil.materialized_dataset_ids == [dataset.id]
    assert not nature.materialized_dataset_ids


def test_border_rounding_does_not_report_uncovered_area() -> None:
    boundary = Polygon([
        (3.5, 49.0798142379857), (5.7, 50.81078468498708),
        (5.6, 51.7505570667874), (3.7, 51.9),
    ])
    rectangle = box(4.16891, 50.34732, 5.11394, 51.25781)
    areas = {"flanders": scope_area("Flanders", boundary)}
    selection = rectangle.intersection(boundary)

    scopes, outside = CoverageRegistryService._intersected_zones(areas, selection)
    assert selection.difference(scopes["flanders"]).area < 1e-17
    assert outside is False

    _, outside = CoverageRegistryService._intersected_zones(areas, rectangle)
    assert outside is True


def test_regional_orthophotos_require_materialized_footprints() -> None:
    project = SimpleNamespace(id=uuid4())
    areas = [
        scope_area("Wallonia", box(4, 50, 6, 50.8)),
        scope_area("Brussels-Capital Region", box(4.3, 50.8, 4.5, 51)),
    ]
    for zone, source_name, bounds in (
        ("wallonia", "spw_orthophoto", [4.5, 50.5, 4.7, 50.6]),
        ("brussels", "urbis_orthophoto", [4.31, 50.85, 4.35, 50.9]),
        ("brussels", "digitaal_vlaanderen_orthophoto", [4.31, 50.85, 4.35, 50.9]),
    ):
        dataset = governed_materialization(
            source_name=source_name, reference_layer_name="orthophoto",
            source_metadata={"coverage_zone": zone},
        )
        dataset.provenance_metadata = {"bbox_epsg4326": bounds}
        minx, miny, maxx, maxy = bounds
        bbox = CoverageBBox(minx=minx, miny=miny, maxx=maxx, maxy=maxy)
        db = FakeSession(project=project, areas=areas, datasets=[dataset])

        item, = CoverageRegistryService.resolve(db, project.id, bbox, ["orthophoto"]).items
        assert (item.zone, item.status, item.materialized_dataset_ids) == (zone, "operational", [dataset.id])
        assert item.evidence[0].coverage_bbox_epsg4326 == bounds
        assert item.evidence[0].covers_selection is True

        dataset.provenance_metadata.clear()
        item, = CoverageRegistryService.resolve(db, project.id, bbox, ["orthophoto"]).items
        assert item.status == "partial"
        assert item.evidence[0].covers_selection is None


def test_masked_orthophoto_uses_exact_footprint_and_requires_mask_evidence() -> None:
    project = SimpleNamespace(id=uuid4())
    extent = box(4.5, 50.5, 4.7, 50.7)
    mask = extent.difference(box(4.6, 50.6, 4.7, 50.7))
    dataset = governed_materialization(
        source_name="spw_orthophoto", reference_layer_name="orthophoto",
        source_metadata={"coverage_zone": "wallonia", "clipped_to_coverage_zone": True},
    )
    dataset.provenance_metadata = {"bbox_epsg4326": list(extent.bounds), "coverage_geometry": mapping(mask)}
    db = FakeSession(project=project, areas=[scope_area("Wallonia", extent)], datasets=[dataset])

    def resolve(*bounds):
        west, south, east, north = bounds
        rectangle = CoverageBBox(minx=west, miny=south, maxx=east, maxy=north)
        item, = CoverageRegistryService.resolve(db, project.id, rectangle, ["orthophoto"]).items
        return item

    whole = resolve(*extent.bounds)
    assert whole.status == "partial"
    assert whole.evidence[0].covers_selection is False
    inside_mask = resolve(4.54, 50.54, 4.56, 50.56)
    assert inside_mask.status == "operational"
    assert inside_mask.evidence[0].covers_selection is True
    assert not resolve(4.64, 50.64, 4.66, 50.66).evidence

    dataset.provenance_metadata.pop("coverage_geometry")
    assert not resolve(*extent.bounds).materialized_dataset_ids
    dataset.provenance_metadata["coverage_geometry"] = {"type": "Polygon", "coordinates": [[["invalid"]]]}
    assert not resolve(*extent.bounds).materialized_dataset_ids
    dataset.provenance_metadata["coverage_geometry"] = mapping(box(4.4, 50.4, 4.8, 50.8))
    assert not resolve(*extent.bounds).materialized_dataset_ids


def test_frontend_prefers_materialized_national_workspace_and_resolves_drawn_bbox() -> None:
    root = Path(__file__).parents[2]
    focus = (root / "frontend" / "src" / "config" / "primaryFocus.ts").read_text(encoding="utf-8")
    workspace_hook = read_feature("shell")
    coverage_hook = read_feature("map_workspace")
    map_workspace = read_map_workspace()

    assert "Belgium and North Sea Workbench" in focus
    assert "nationalProject" in workspace_hook
    assert "return nationalProject.id" in workspace_hook
    assert "NATIONAL_WORKSPACE_REGION" in workspace_hook
    assert "externalApi.resolveCoverage" in coverage_hook
    assert "coverage.outside_supported_scope" in map_workspace
    assert "coverageStatusLabel" in map_workspace
    assert "activeThemeSupportsCurrentSelection" in map_workspace
    assert "activeThemeAvailable && !regionalPartitionedThemeActive" in map_workspace
