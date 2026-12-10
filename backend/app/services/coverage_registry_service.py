from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from typing import Any
from uuid import UUID

from geoalchemy2.shape import to_shape
from shapely.errors import ShapelyError
from shapely.geometry import box, shape
from shapely.ops import unary_union
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import Area, Dataset, Project
from app.schemas.coverage import (
    CoverageBBox,
    CoverageCatalogResponse,
    CoverageResolutionItem,
    CoverageResolveResponse,
    CoverageSourceContract,
)
from app.services import ngi_topography_snapshot
from app.services.aoi_operation_service import AoiOperationService
from app.services.coverage_boundary_service import CoverageBoundaryService
from app.services.dataset_consumption_gate_service import DatasetConsumptionGate

THEMES = (
    "admin",
    "buildings",
    "roads",
    "surface_water",
    "land_cover_use",
    "nature",
    "population",
    "parcels",
    "soil",
    "elevation",
    "orthophoto",
    "flood_climate",
    "maritime_planning",
    "marine_environment",
    "bathymetry",
)

ZONES = (
    "belgium",
    "flanders",
    "wallonia",
    "brussels",
    "belgian_north_sea",
    "territorial_sea",
    "exclusive_economic_zone",
    "continental_shelf",
)

STATUS_ORDER = ("unsupported", "not_configured", "partial", "operational")
STATUS_RANK = {status: index for index, status in enumerate(STATUS_ORDER)}

DETAIL_ZONES = (
    "flanders",
    "wallonia",
    "brussels",
    "territorial_sea",
    "exclusive_economic_zone",
    "continental_shelf",
)

# WGS84 degrees are at most about 112 km along either axis in the relevant
# latitude range. This conservative upper bound permits at most 1 mm² of
# uncovered area without changing the shape by reprojecting the overlay.
_GEOMETRY_ROUNDING_AREA_DEG2 = 1e-6 / 112_000**2


@dataclass(frozen=True)
class _SourceDefinition:
    contract: CoverageSourceContract
    materialized_layer_names: tuple[str, ...] = ()
    materialized_source_names: tuple[str, ...] = ()
    operational_themes: tuple[str, ...] = ()


def _contract(
    *,
    source_name: str,
    display_name: str,
    authority_level: str,
    coverage_zones: tuple[str, ...],
    themes: tuple[str, ...],
    native_layers: tuple[str, ...],
    geometry_types: tuple[str, ...],
    acquisition_mode: str,
    integration_status: str,
    source_url: str,
    attribution: str,
    license_note: str,
    limitation_message: str,
    materialized_layer_names: tuple[str, ...] = (),
    materialized_source_names: tuple[str, ...] = (),
    operational_themes: tuple[str, ...] = (),
) -> _SourceDefinition:
    return _SourceDefinition(
        contract=CoverageSourceContract(
            source_name=source_name,
            display_name=display_name,
            authority_level=authority_level,
            coverage_zones=list(coverage_zones),
            themes=list(themes),
            native_layers=list(native_layers),
            supported_geometry_types=list(geometry_types),
            acquisition_mode=acquisition_mode,
            integration_status=integration_status,
            source_url=source_url,
            attribution=attribution,
            license_note=license_note,
            limitation_message=limitation_message,
        ),
        materialized_layer_names=materialized_layer_names,
        materialized_source_names=materialized_source_names or (source_name,),
        operational_themes=operational_themes,
    )


SOURCE_DEFINITIONS = (
    _contract(
        source_name="spw_natura_habitats",
        display_name="SPW geïnventariseerde Natura 2000-habitats",
        authority_level="authoritative",
        coverage_zones=("wallonia",),
        themes=("nature",),
        native_layers=("NATURA_HN/7",),
        geometry_types=("Polygon", "MultiPolygon"),
        acquisition_mode="bounded_api",
        integration_status="operational",
        source_url="https://geoportail.wallonie.be/catalogue/3c35881c-dde1-4d85-8873-b60229afea9b.html",
        attribution="Service public de Wallonie",
        license_note="See the official SPW catalogue and retained attribution.",
        limitation_message="De kaart beschrijft geïnventariseerde Natura 2000-habitats binnen de opnamezones. De inventaris dekt slechts een deel van Wallonië.",
        materialized_layer_names=("nature_value",),
    ),
    _contract(
        source_name=ngi_topography_snapshot.SOURCE_NAME,
        display_name="NGI Top10Vector constructies",
        authority_level="authoritative",
        coverage_zones=("belgium", "flanders", "wallonia", "brussels"),
        themes=("buildings",),
        native_layers=(ngi_topography_snapshot.LAYER,),
        geometry_types=("Polygon", "MultiPolygon"),
        acquisition_mode="bounded_api",
        integration_status="not_configured",
        source_url=ngi_topography_snapshot.CATALOG_URL,
        attribution=ngi_topography_snapshot.ATTRIBUTION,
        license_note=ngi_topography_snapshot.LICENSE_NOTE,
        limitation_message=ngi_topography_snapshot.LIMITATION,
        materialized_layer_names=("buildings",),
    ),
    _contract(
        source_name="ngi_adminvector",
        display_name="NGI AdminVector",
        authority_level="authoritative",
        coverage_zones=("belgium", "flanders", "wallonia", "brussels", "belgian_north_sea"),
        themes=("admin",),
        native_layers=(
            "belgianterritory",
            "belgianmaritimezone",
            "region",
            "province",
            "municipality",
        ),
        geometry_types=("Polygon", "MultiPolygon"),
        acquisition_mode="operator_archive",
        integration_status="operational",
        source_url="https://www.geo.be/catalog/details/fb1e2993-2020-428c-9188-eb5f75e284b9",
        attribution="National Geographic Institute (NGI), AdminVector",
        license_note="CC BY 4.0",
        limitation_message="Administrative reference geometry; it does not provide thematic land content.",
        materialized_layer_names=(
            "belgium_land_boundary",
            "belgium_regions",
            "belgium_provinces",
            "belgium_municipalities",
        ),
    ),
    _contract(
        source_name="statbel",
        display_name="Statbel statistical sectors and population",
        authority_level="authoritative",
        coverage_zones=("belgium", "flanders", "wallonia", "brussels"),
        themes=("admin", "population"),
        native_layers=("statistical_sectors", "population_statistics"),
        geometry_types=("Polygon", "MultiPolygon", "Tabular"),
        acquisition_mode="operator_archive",
        integration_status="operational",
        source_url="https://statbel.fgov.be/en/open-data",
        attribution="Statbel",
        license_note="Consult the license of the selected Statbel release.",
        limitation_message=(
            "National editions require the governed plan-stage-review-apply operator; "
            "population in partially selected sectors is area-weighted."
        ),
        materialized_layer_names=("population",),
        operational_themes=("population",),
    ),
    _contract(
        source_name="digitaal_vlaanderen",
        display_name="Flemish authoritative services",
        authority_level="authoritative",
        coverage_zones=("flanders",),
        themes=(
            "buildings",
            "roads",
            "surface_water",
            "land_cover_use",
            "nature",
            "parcels",
            "soil",
            "orthophoto",
            "flood_climate",
        ),
        native_layers=("GRB", "BWK", "OMWRGBMRVL", "OGRK", "Mercator"),
        geometry_types=("Point", "LineString", "Polygon", "MultiPolygon", "Raster"),
        acquisition_mode="bounded_api",
        integration_status="operational",
        source_url="https://www.vlaanderen.be/datavindplaats",
        attribution="Digitaal Vlaanderen and the authoritative Flemish source owners",
        license_note="Consult the license and attribution stored with each acquired dataset.",
        limitation_message="Operational only for bounded products implemented by GeoIntel and materialized in the project.",
        materialized_source_names=(
            "grb",
            "digitaal_vlaanderen_buildings_addresses_register",
            "digitaal_vlaanderen_orthophoto",
            "vmm_flood_hazard",
            "department_omgeving_thematic_raster",
            "inbo_bwk_natura2000",
            "dov_soil_map",
            "agentschap_landbouw_zeevisserij_agricultural_parcels",
        ),
    ),
    _contract(
        source_name="digitaal_vlaanderen_dhmv",
        display_name="Digitaal Hoogtemodel Vlaanderen II",
        authority_level="authoritative",
        coverage_zones=("flanders", "brussels"),
        themes=("elevation",),
        native_layers=("DHMVII_DTM_1m", "DHMVII_DSM_1m"),
        geometry_types=("Raster",),
        acquisition_mode="bounded_raster",
        integration_status="operational",
        source_url="https://www.vlaanderen.be/datavindplaats/catalogus/digitaal-hoogtemodel-vlaanderen-ii-dtm-raster-1-m",
        attribution="Digitaal Vlaanderen",
        license_note="See the official product conditions and recorded source attribution.",
        limitation_message="Maaiveld of oppervlak in meter TAW, gebaseerd op opnamen in 2013–2015.",
    ),
    _contract(
        source_name="vmm_vha_bathymetry_profiles",
        display_name="VHA historische dwarsprofielen",
        authority_level="authoritative",
        coverage_zones=("flanders",),
        themes=("bathymetry",),
        native_layers=("digitale_atlas_profile_points",),
        geometry_types=("Point",),
        acquisition_mode="bounded_api",
        integration_status="operational",
        source_url="https://vha.waterinfo.be/arcgis/rest/services/digitale_atlas/MapServer/0",
        attribution="Vlaamse Milieumaatschappij (VMM), Vlaamse Hydrografische Atlas",
        license_note="Hergebruik volgens de voorwaarden van de Vlaamse overheid en de bronmetadata.",
        limitation_message=(
            "Historische puntmetingen met bronafhankelijke meetdatum en verticale referentie; "
            "geen continue actuele bodemkaart en zonder gelijktijdig waterpeil geen watervolume."
        ),
        materialized_source_names=("vmm_vha_bathymetry_profiles",),
    ),
    _contract(
        source_name="aapd_cadastral_parcels",
        display_name="FOD Financiën – AAPD, kadastrale planpercelen",
        authority_level="authoritative",
        coverage_zones=("wallonia",),
        themes=("parcels",),
        native_layers=("Cadastral Parcel",),
        geometry_types=("Polygon", "MultiPolygon"),
        acquisition_mode="bounded_api",
        integration_status="operational",
        source_url="https://eservices.minfin.fgov.be/geoservices/arcgis/rest/services/INSPIRE/CP/MapServer/1",
        attribution="FOD Financiën – AAPD",
        license_note="CC BY 4.0",
        limitation_message="Het federale plan levert de Waalse perceelgeometrie. Identificatie en versie worden per perceel bewaard.",
        materialized_layer_names=("parcels",),
        operational_themes=("parcels",),
    ),
    _contract(
        source_name="spw_geoportail",
        display_name="SPW Geoportail Wallonie",
        authority_level="authoritative",
        coverage_zones=("wallonia",),
        themes=(
            "buildings",
            "roads",
            "surface_water",
            "land_cover_use",
            "nature",
            "soil",
            "elevation",
            "orthophoto",
            "flood_climate",
            "bathymetry",
        ),
        native_layers=("PICC", "orthophotos", "MNT", "hydrography", "land_cover", "CNSW", "Natura 2000", "SIGEC GSA"),
        geometry_types=("Point", "LineString", "Polygon", "MultiPolygon", "Raster"),
        acquisition_mode="bounded_api",
        integration_status="operational",
        source_url="https://geoportail.wallonie.be/catalogue",
        attribution="Service public de Wallonie",
        license_note="Consult the license of each Geoportail Wallonie product.",
        limitation_message=(
            "Bounded PICC buildings, road axes and hydrography, the legally current flood-hazard polygons, "
            "SPW orthophotos, CNSW soils, Natura 2000, operator-imported bathymetry and bounded MNT terrain "
            "are supported within their own documented footprints. SIGEC covers declared agricultural parcels."
        ),
        materialized_source_names=(
            "spw_picc", "spw_flood_hazard", "spw_walous_land_cover", "spw_bathymetry", "spw_terrain",
            "spw_orthophoto", "spw_cnsw", "spw_natura2000", "spw_sigec_agricultural_parcels",
        ),
        operational_themes=(
            "buildings", "roads", "surface_water", "land_cover_use", "nature", "soil",
            "elevation", "orthophoto", "flood_climate", "bathymetry",
        ),
    ),
    _contract(
        source_name="leefmilieu_brussel",
        display_name="Leefmilieu Brussel",
        authority_level="authoritative",
        coverage_zones=("brussels",),
        themes=("nature", "soil", "flood_climate", "bathymetry"),
        native_layers=(
            "map_bio_value_biotope", "soil_quality_index_parcel",
            "flood_hazardmap_pluvial_2025", "flood_hazardmap_fluvial_2025", "water_atlas_cross_section",
        ),
        geometry_types=("Polygon", "MultiPolygon", "LineString"),
        acquisition_mode="bounded_api",
        integration_status="operational",
        source_url="https://leefmilieu.brussels/burgers/documentatie-en-tools/kaarten/atlas-van-de-milieutoestand-brussel",
        attribution="Bruxelles Environnement / Leefmilieu Brussel",
        license_note="CC BY 4.0 with attribution and indication of changes.",
        limitation_message=(
            "Biological valuation is indicative. Soil quality measures examined parcels. "
            "The 2025 flood hazard map retains pluvial and fluvial zones separately. "
            "River cross sections index historical measurements on designated non-navigable waterways."
        ),
        materialized_source_names=(
            "brussels_biological_value", "brussels_soil_quality_index",
            "brussels_flood_hazard", "brussels_water_atlas_profiles",
        ),
    ),
    _contract(
        source_name="brussels_terrain",
        display_name="UrbIS terrain model 2021",
        authority_level="authoritative",
        coverage_zones=("brussels",),
        themes=("elevation",),
        native_layers=("UrbDTM_2021",),
        geometry_types=("Raster",),
        acquisition_mode="bounded_raster",
        integration_status="operational",
        source_url="https://datastore.brussels/web/data/dataset/1d7bd49d-fe83-4388-af85-6f5dc8ec7909",
        attribution="Paradigm / Brussels UrbIS",
        license_note="CC0 1.0. Paradigm / Brussels UrbIS and clipping/resampling remain recorded as provenance.",
        limitation_message="Validated tiles from the local Brussels LiDAR flight of 9 October 2021, with heights in TAW.",
    ),
    _contract(
        source_name="urbis",
        display_name="UrbIS Brussels",
        authority_level="authoritative",
        coverage_zones=("brussels",),
        themes=("buildings", "roads", "surface_water", "land_cover_use", "parcels", "orthophoto"),
        native_layers=("parcels", "buildings", "roads", "hydrography", "orthophoto"),
        geometry_types=("Point", "LineString", "Polygon", "MultiPolygon", "Raster"),
        acquisition_mode="bounded_api",
        integration_status="operational",
        source_url="https://datastore.brussels",
        attribution="Brussels UrbIS",
        license_note="Consult the license of the selected UrbIS dataset.",
        limitation_message=(
            "Bounded UrbIS buildings, cadastral parcels, street axes, Land Cover blocks and orthophotos are supported. "
            "Permanent water uses the official WB block class; no separate hydrography network is inferred."
        ),
        materialized_source_names=("urbis", "urbis_orthophoto"),
        operational_themes=("buildings", "parcels", "roads", "surface_water", "land_cover_use", "orthophoto"),
    ),
    _contract(
        source_name="digitaal_vlaanderen_orthophoto",
        display_name="Brussels winter orthophoto 2025",
        authority_level="authoritative",
        coverage_zones=("brussels",),
        themes=("orthophoto",),
        native_layers=("OMWRGB25VL",),
        geometry_types=("Raster",),
        acquisition_mode="bounded_api",
        integration_status="operational",
        source_url="https://www.vlaanderen.be/datavindplaats/catalogus/orthofotomozaiek-middenschalig-winteropnamen-kleur-2025-vlaanderen",
        attribution="Digitaal Vlaanderen",
        license_note="Consult the usage rights for the Digitaal Vlaanderen geospatial web services.",
        limitation_message="The 2025 winter edition covers Brussels. Its exact survey day depends on the flight contour.",
    ),
    _contract(
        source_name="rbins_marine_reporting_units",
        display_name="RBINS marine reporting units",
        authority_level="authoritative",
        coverage_zones=(
            "belgian_north_sea",
            "territorial_sea",
            "exclusive_economic_zone",
            "continental_shelf",
        ),
        themes=("admin", "marine_environment"),
        native_layers=("marine_reporting_units_2024",),
        geometry_types=("Polygon", "MultiPolygon"),
        acquisition_mode="operator_wfs",
        integration_status="operational",
        source_url=(
            "https://metadata.naturalsciences.be/geonetwork/srv/api/records/"
            "29f40b0d-2a3e-49a8-870a-e9b4acd4d1e3"
        ),
        attribution="Royal Belgian Institute of Natural Sciences (RBINS), BMDC",
        license_note="Reuse conditions are retained from the source metadata with every persisted artifact.",
        limitation_message="The EEZ and continental shelf can share geometry while retaining different legal semantics.",
        materialized_layer_names=("marine_legal_scopes",),
    ),
    _contract(
        source_name="rbins_msp_2026",
        display_name="Belgian Marine Spatial Plan 2026-2034",
        authority_level="authoritative",
        coverage_zones=(
            "belgian_north_sea",
            "territorial_sea",
            "exclusive_economic_zone",
            "continental_shelf",
        ),
        themes=("maritime_planning", "marine_environment"),
        native_layers=("imsp26",),
        geometry_types=("Point", "MultiPoint", "LineString", "Polygon", "MultiPolygon", "GeometryCollection"),
        acquisition_mode="operator_wfs",
        integration_status="operational",
        source_url="https://www.health.belgium.be/en/themes/environment/marine-environment/marine-spatial-plan",
        attribution="Belgian federal Marine Environment service and RBINS",
        license_note="Official source metadata and attribution are retained with the imported snapshot.",
        limitation_message="The dataset represents the legally current 2026-2034 plan, not live maritime activity.",
        materialized_layer_names=("marine_spatial_plan_2026",),
    ),
    _contract(
        source_name="emodnet_bathymetry",
        display_name="EMODnet zeebodemmodel 2024",
        authority_level="authoritative",
        coverage_zones=("belgian_north_sea", "territorial_sea", "exclusive_economic_zone", "continental_shelf"),
        themes=("bathymetry",),
        native_layers=("emodnet:mean",),
        geometry_types=("Raster",),
        acquisition_mode="bounded_api",
        integration_status="operational",
        source_url="https://doi.org/10.12770/cf51df64-56f9-4a99-b1aa-36b8d7b743a1",
        attribution="EMODnet Bathymetry Consortium (2024)",
        license_note="CC BY 4.0",
        limitation_message="Samengesteld regionaal model in meter ten opzichte van LAT. Onbruikbaar voor navigatie.",
    ),
    _contract(
        source_name="mdk_bathymetry",
        display_name="MDK Belgian North Sea depth model",
        authority_level="authoritative",
        coverage_zones=(
            "belgian_north_sea",
            "territorial_sea",
            "exclusive_economic_zone",
            "continental_shelf",
        ),
        themes=("bathymetry",),
        native_layers=("depth_model_20m_lat",),
        geometry_types=("Raster",),
        acquisition_mode="catalog_only",
        integration_status="not_configured",
        source_url="https://www.vlaanderen.be/datavindplaats",
        attribution="Agentschap Maritieme Dienstverlening en Kust (MDK)",
        license_note="Consult the official product license before acquisition.",
        limitation_message=(
            "Bounded strict-TLS WCS acquisition is implemented but stays disabled until the operator enables it "
            "with a live-validated coverage id; no depths are synthesized."
        ),
    ),
)

FLANDERS_THEME_DATASETS: dict[str, dict[str, tuple[str, ...]]] = {
    "buildings": {
        "grb": ("buildings",),
        "digitaal_vlaanderen_buildings_addresses_register": (),
    },
    "roads": {"grb": ("roads",)},
    "surface_water": {"grb": ("water",)},
    "land_cover_use": {
        "department_omgeving_thematic_raster": (),
        "agentschap_landbouw_zeevisserij_agricultural_parcels": (),
    },
    "nature": {"inbo_bwk_natura2000": ()},
    "parcels": {
        "grb": ("parcels",),
        "agentschap_landbouw_zeevisserij_agricultural_parcels": (),
    },
    "soil": {"dov_soil_map": ()},
    "elevation": {"digitaal_vlaanderen_dhmv": ()},
    "orthophoto": {"digitaal_vlaanderen_orthophoto": ()},
    "flood_climate": {"vmm_flood_hazard": ()},
}

REGIONAL_THEME_DATASETS: dict[str, dict[str, dict[str, tuple[str, ...]]]] = {
    "spw_geoportail": {
        "buildings": {"spw_picc": ("buildings",)},
        "roads": {"spw_picc": ("roads",)},
        "surface_water": {"spw_picc": ("water",)},
        "land_cover_use": {"spw_walous_land_cover": (), "spw_sigec_agricultural_parcels": ("agriculture",)},
        "nature": {"spw_natura2000": ()},
        "soil": {"spw_cnsw": ()},
        "elevation": {"spw_terrain": ()},
        "flood_climate": {"spw_flood_hazard": ("flood_hazard",)},
        "bathymetry": {"spw_bathymetry": ()},
        "orthophoto": {"spw_orthophoto": ()},
    },
    "urbis": {
        "buildings": {"urbis": ("buildings",)},
        "parcels": {"urbis": ("parcels",)},
        "roads": {"urbis": ("roads",)},
        "surface_water": {"urbis": ("water",)},
        "land_cover_use": {"urbis": ("space_occupation", "forest")},
        "orthophoto": {"urbis_orthophoto": ()},
    },
    "leefmilieu_brussel": {
        "nature": {"brussels_biological_value": ("nature_value",)},
        "soil": {"brussels_soil_quality_index": ("soil_quality",)},
        "flood_climate": {"brussels_flood_hazard": ("flood_hazard",)},
        "bathymetry": {"brussels_water_atlas_profiles": ("bathymetry_profiles",)},
    },
}


class CoverageRegistryService:
    @staticmethod
    def _runtime_contract(definition: _SourceDefinition) -> CoverageSourceContract:
        contract = definition.contract
        if contract.source_name == ngi_topography_snapshot.SOURCE_NAME and ngi_topography_snapshot.configured(get_settings()):
            return contract.model_copy(update={"integration_status": "operational"})
        return contract

    @staticmethod
    def catalog() -> CoverageCatalogResponse:
        return CoverageCatalogResponse(
            themes=list(THEMES),
            zones=list(ZONES),
            statuses=list(STATUS_ORDER),
            sources=[CoverageRegistryService._runtime_contract(definition) for definition in SOURCE_DEFINITIONS],
        )

    @staticmethod
    def normalize_themes(themes: Iterable[str]) -> list[str]:
        requested = list(dict.fromkeys(str(theme).strip().lower() for theme in themes if str(theme).strip()))
        invalid = sorted(set(requested) - set(THEMES))
        if invalid:
            raise AppError(
                code="COVERAGE_THEME_UNSUPPORTED",
                message="One or more coverage themes are unsupported",
                status_code=422,
                details={"unsupported_themes": invalid, "supported_themes": list(THEMES)},
            )
        return requested or list(THEMES)

    @staticmethod
    def _geometry(value: Any):
        if value is None:
            return None
        return value if hasattr(value, "__geo_interface__") else to_shape(value)

    @staticmethod
    def _has_uncovered_area(selection, coverage) -> bool:
        return selection.difference(coverage).area > _GEOMETRY_ROUNDING_AREA_DEG2

    @staticmethod
    def _intersected_zones(areas: dict[str, Area], selection) -> tuple[dict[str, Any], bool]:
        geometries = {zone: CoverageBoundaryService.geometry(area) for zone, area in areas.items()}
        intersections = {
            zone: geometry.intersection(selection)
            for zone, geometry in geometries.items() if geometry.intersects(selection)
        }
        # A shared border without area supplies no analytical coverage.
        intersections = {zone: clipped for zone, clipped in intersections.items() if clipped.area > 0}
        detail_intersections = [zone for zone in DETAIL_ZONES if zone in intersections]
        zones = detail_intersections
        if "belgium" in intersections and not {"flanders", "wallonia", "brussels"}.intersection(zones):
            zones = ["belgium", *zones]
        if "belgian_north_sea" in intersections and not {
            "territorial_sea", "exclusive_economic_zone", "continental_shelf",
        }.intersection(zones):
            zones = [*zones, "belgian_north_sea"]

        zone_scopes = {zone: intersections[zone] for zone in zones}
        covered = unary_union(list(intersections.values())) if intersections else None
        outside = covered is None or CoverageRegistryService._has_uncovered_area(selection, covered)
        return zone_scopes, outside

    @staticmethod
    def _published_scopes(db: Session, datasets: list[Dataset], areas: list[Area]) -> dict:
        """Resolve immutable publication footprints, keeping stale layers out of the matrix."""
        by_id = {area.id: area for area in areas if getattr(area, "id", None)}
        results = {}
        current_scopes = {}
        for dataset in datasets:
            metadata = dataset.source_metadata or {}
            if metadata.get("aoi_vector_layer_complete") is not True:
                continue
            area = by_id.get(dataset.area_id)
            if area is None or metadata.get("aoi_vector_area_changed") is True:
                continue
            manifest = (dataset.provenance_metadata or {}).get("aoi_partition_manifest") or {}
            if manifest.get("area_id") != str(area.id):
                continue
            zone = metadata.get("aoi_vector_coverage_zone")
            if zone:
                key = (area.id, zone)
                if key not in current_scopes:
                    try:
                        current_scopes[key] = AoiOperationService.scoped_vector_geometry(
                            db, dataset.project_id, area.id, zone,
                        )
                    except AppError:
                        current_scopes[key] = (None, None)
                scope, evidence = current_scopes[key]
                if scope is not None and evidence == manifest.get("vector_coverage_scope"):
                    results[dataset.id] = scope
            else:
                scope = CoverageRegistryService._geometry(area.geometry)
                if scope is not None and sha256(scope.wkb).hexdigest() == manifest.get("area_geometry_sha256"):
                    results[dataset.id] = scope
        return results

    @staticmethod
    def _raw_materialized_bbox(dataset: Dataset) -> Any:
        metadata = dataset.source_metadata if isinstance(dataset.source_metadata, dict) else {}
        provenance = getattr(dataset, "provenance_metadata", None)
        bounds = metadata.get("bbox_epsg4326")
        if bounds is None and isinstance(provenance, dict):
            return provenance.get("bbox_epsg4326")
        return bounds

    @staticmethod
    def _validated_bbox(bounds: Any) -> list[float] | None:
        if not isinstance(bounds, list) or len(bounds) != 4:
            return None
        try:
            west, south, east, north = map(float, bounds)
        except (OverflowError, TypeError, ValueError):
            return None
        if all(map(isfinite, (west, south, east, north))) and (
            -180 <= west < east <= 180 and -90 <= south < north <= 90
        ):
            return [west, south, east, north]
        return None

    @staticmethod
    def _stored_coverage_geometry(dataset: Dataset):
        provenance = getattr(dataset, "provenance_metadata", None)
        raw_geometry = provenance.get("coverage_geometry") if isinstance(provenance, dict) else None
        if not isinstance(raw_geometry, dict) or raw_geometry.get("type") not in ("Polygon", "MultiPolygon"):
            return None
        try:
            geometry = shape(raw_geometry)
        except (ShapelyError, AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError):
            return None
        if geometry.is_empty or not geometry.is_valid or geometry.area <= 0:
            return None
        if CoverageRegistryService._validated_bbox(list(geometry.bounds)) is None:
            return None
        raw_bbox = CoverageRegistryService._raw_materialized_bbox(dataset)
        if raw_bbox is not None:
            bbox = CoverageRegistryService._validated_bbox(raw_bbox)
            if bbox is None or CoverageRegistryService._has_uncovered_area(geometry, box(*bbox)):
                return None
        return geometry

    @staticmethod
    def _matching_datasets(
        datasets: list[Dataset],
        definition: _SourceDefinition,
        theme: str,
        zone: str,
        selection: Any,
        published_scopes: dict | None = None,
    ) -> tuple[list[tuple[Dataset, bool | None]], bool]:
        if definition.operational_themes and theme not in definition.operational_themes:
            return [], False
        matches: list[tuple[Dataset, bool | None]] = []
        bounded_scopes: list[Any] = []
        bounded = definition.contract.acquisition_mode in {"bounded_api", "bounded_raster"}
        for dataset in datasets:
            if dataset.status != "ready" or dataset.source_name not in definition.materialized_source_names:
                continue
            # A source-name claim alone must not cause an unsafe artifact to
            # appear as operational authoritative coverage.
            if not DatasetConsumptionGate.eligible_for_authoritative_coverage(dataset):
                continue
            layer_names = definition.materialized_layer_names
            if definition.contract.source_name == "digitaal_vlaanderen":
                theme_sources = FLANDERS_THEME_DATASETS.get(theme, {})
                if dataset.source_name not in theme_sources:
                    continue
                layer_names = theme_sources[dataset.source_name]
            elif definition.contract.source_name in REGIONAL_THEME_DATASETS:
                theme_sources = REGIONAL_THEME_DATASETS[definition.contract.source_name].get(theme, {})
                if dataset.source_name not in theme_sources:
                    continue
                layer_names = theme_sources[dataset.source_name]
            metadata = dataset.source_metadata if isinstance(dataset.source_metadata, dict) else {}
            if metadata.get("aoi_vector_partition") or metadata.get("aoi_vector_area_changed"):
                continue
            coverage_zones = metadata.get("coverage_zones") or metadata.get("coverage_zone") or []
            if isinstance(coverage_zones, str):
                coverage_zones = [coverage_zones]
            if layer_names and dataset.reference_layer_name not in layer_names:
                continue
            if definition.contract.source_name == "digitaal_vlaanderen_orthophoto" and zone not in coverage_zones:
                continue
            if coverage_zones and zone not in coverage_zones and "belgium" not in coverage_zones:
                continue
            covers_selection = None
            published = metadata.get("aoi_vector_layer_complete")
            masked = metadata.get("clipped_to_coverage_zone")
            provenance = getattr(dataset, "provenance_metadata", None)
            area_clipped = metadata.get("geometry_clipped_to_area") or (
                isinstance(provenance, dict) and provenance.get("clipped_to_area_id")
            )
            has_stored_geometry = isinstance(provenance, dict) and "coverage_geometry" in provenance
            if published or masked or (area_clipped and has_stored_geometry):
                acquired_scope = (
                    (published_scopes or {}).get(dataset.id) if published
                    else CoverageRegistryService._stored_coverage_geometry(dataset)
                )
                if acquired_scope is None or acquired_scope.intersection(selection).area <= 0:
                    continue
                bounded_scopes.append(acquired_scope)
                covers_selection = not CoverageRegistryService._has_uncovered_area(selection, acquired_scope)
            elif bounded:
                raw_bbox = CoverageRegistryService._raw_materialized_bbox(dataset)
                if raw_bbox is not None:
                    acquired_bbox = CoverageRegistryService._validated_bbox(raw_bbox)
                    if acquired_bbox is None:
                        continue
                    acquired_scope = box(*acquired_bbox)
                    if not acquired_scope.intersects(selection) or acquired_scope.touches(selection):
                        continue
                    bbox_covers = not CoverageRegistryService._has_uncovered_area(selection, acquired_scope)
                    # A request envelope can rule out full coverage but cannot
                    # prove it for an artifact clipped to a separate saved Area.
                    if not area_clipped:
                        bounded_scopes.append(acquired_scope)
                    if not bbox_covers or not area_clipped:
                        covers_selection = bbox_covers
            matches.append((dataset, covers_selection))
        if not matches:
            return [], False
        fully_covered = True
        if bounded:
            fully_covered = bool(bounded_scopes) and not CoverageRegistryService._has_uncovered_area(
                selection, unary_union(bounded_scopes),
            )
        if definition.contract.source_name == "spw_natura_habitats":
            # A complete feature request covers the inventory, while the
            # inventoried locations are only partially surveyed.
            fully_covered = False
        return matches, fully_covered

    @staticmethod
    def _resolve_item(
        *,
        zone: str,
        theme: str,
        datasets: list[Dataset],
        selection: Any,
        published_scopes: dict | None = None,
    ) -> CoverageResolutionItem:
        definitions = [
            definition
            for definition in SOURCE_DEFINITIONS
            if zone in definition.contract.coverage_zones and theme in definition.contract.themes
        ]
        if not definitions:
            return CoverageResolutionItem(
                zone=zone,
                theme=theme,
                status="unsupported",
                source_names=[],
                materialized_dataset_ids=[],
                limitation_message="No audited source contract supports this theme in the selected zone.",
            )

        materialized: list[Dataset] = []
        evidence: list[dict[str, Any]] = []
        source_statuses: list[str] = []
        limitations: list[str] = []
        for definition in definitions:
            integration_status = CoverageRegistryService._runtime_contract(definition).integration_status
            matches, fully_covered = CoverageRegistryService._matching_datasets(
                datasets,
                definition,
                theme,
                zone,
                selection,
                published_scopes,
            )
            materialized.extend(dataset for dataset, _covers_selection in matches)
            for dataset, covers_selection in matches:
                metadata = dataset.source_metadata if isinstance(getattr(dataset, "source_metadata", None), dict) else {}
                observed_at = getattr(dataset, "observed_at", None)
                published_at = metadata.get("published_at") or metadata.get("publication_date") or metadata.get("published_on")
                evidence.append({
                    "dataset_id": dataset.id,
                    "source_name": str(dataset.source_name or definition.contract.source_name),
                    "authority_level": definition.contract.authority_level,
                    "source_version": getattr(dataset, "source_version", None),
                    "observed_at": observed_at.isoformat() if hasattr(observed_at, "isoformat") else (str(observed_at) if observed_at else None),
                    "published_at": str(published_at) if published_at else None,
                    "crs": getattr(dataset, "crs", None) or metadata.get("source_crs"),
                    "resolution": getattr(dataset, "resolution_json", None),
                    "coverage_bbox_epsg4326": CoverageRegistryService._validated_bbox(
                        CoverageRegistryService._raw_materialized_bbox(dataset),
                    ),
                    "covers_selection": covers_selection,
                    "attribution": metadata.get("attribution") or definition.contract.attribution,
                    "license_note": metadata.get("license_note") or definition.contract.license_note,
                    "checksum_sha256": getattr(dataset, "checksum_sha256", None),
                })
            if matches and fully_covered:
                source_statuses.append("operational")
            elif matches or (
                integration_status == "operational"
                and (not definition.operational_themes or theme in definition.operational_themes)
            ):
                source_statuses.append("partial")
            else:
                source_statuses.append(
                    "not_configured"
                    if integration_status == "operational"
                    else integration_status
                )
            limitations.append(definition.contract.limitation_message)

        best_status = max(source_statuses, key=STATUS_RANK.__getitem__)
        return CoverageResolutionItem(
            zone=zone,
            theme=theme,
            status=best_status,
            source_names=[definition.contract.source_name for definition in definitions],
            materialized_dataset_ids=list(dict.fromkeys(dataset.id for dataset in materialized)),
            evidence=list({str(item["dataset_id"]): item for item in evidence}.values()),
            limitation_message=" ".join(dict.fromkeys(limitations)),
        )

    @staticmethod
    def resolve(
        db: Session,
        project_id: UUID,
        bbox: CoverageBBox,
        themes: Iterable[str],
        area_id: UUID | None = None,
    ) -> CoverageResolveResponse:
        if not db.get(Project, project_id):
            raise AppError(code="PROJECT_NOT_FOUND", message="Project not found", status_code=404)

        requested_themes = CoverageRegistryService.normalize_themes(themes)
        selection = box(bbox.minx, bbox.miny, bbox.maxx, bbox.maxy)
        if area_id is not None:
            area = db.get(Area, area_id)
            if area is None or area.project_id != project_id:
                raise AppError(code="AREA_NOT_FOUND", message="Saved work area not found", status_code=404)
            geometry = CoverageRegistryService._geometry(area.geometry)
            if geometry is None or geometry.is_empty or not geometry.is_valid:
                raise AppError(code="INVALID_AREA_GEOMETRY", message="Invalid saved work area", status_code=422)
            selection = selection.intersection(geometry)
        boundary_areas = CoverageBoundaryService.canonical_areas(db)
        scopes, outside_supported_scope = CoverageRegistryService._intersected_zones(boundary_areas, selection)
        zones = list(scopes)
        if not zones:
            warning = (
                "The selection does not intersect a persisted Belgium or Belgian North Sea scope."
                if boundary_areas else
                "No unambiguous national coverage boundaries are available in the active national workbench."
            )
            return CoverageResolveResponse(
                project_id=project_id,
                bbox=bbox,
                requested_themes=requested_themes,
                intersected_zones=[],
                outside_supported_scope=True,
                items=[],
                warnings=[warning],
            )

        datasets = db.query(Dataset).filter(Dataset.project_id == project_id, Dataset.status == "ready").options(
            selectinload(Dataset.source_registry), selectinload(Dataset.source_snapshot),
        ).all()
        areas = db.query(Area).filter(Area.project_id == project_id).all()
        published_scopes = CoverageRegistryService._published_scopes(db, datasets, areas)
        items = [
            CoverageRegistryService._resolve_item(
                zone=zone,
                theme=theme,
                datasets=datasets,
                selection=scopes[zone],
                published_scopes=published_scopes,
            )
            for zone in zones
            for theme in requested_themes
        ]
        warnings = []
        if outside_supported_scope:
            warnings.append("Part of the selection lies outside the persisted Belgium and Belgian North Sea scopes.")
        if len(zones) > 1:
            warnings.append(
                "The selection crosses coverage zones; results remain split and only semantically compatible metrics may be merged."
            )
        return CoverageResolveResponse(
            project_id=project_id,
            bbox=bbox,
            requested_themes=requested_themes,
            intersected_zones=zones,
            outside_supported_scope=outside_supported_scope,
            items=items,
            warnings=warnings,
        )
