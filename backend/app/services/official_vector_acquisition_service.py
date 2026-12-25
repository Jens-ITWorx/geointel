from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request
from uuid import UUID
from xml.etree import ElementTree

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.models import Area, Dataset, Job, Project
from app.schemas.official_vector import (
    OfficialVectorAcquireRequest,
    OfficialVectorAcquisitionResult,
    OfficialVectorProductRead,
)
from app.services import ngi_topography_snapshot
from app.services.aoi_operation_service import AoiOperationService
from app.services.coverage_boundary_service import (
    SCOPE_AREA_NAMES,
    CoverageBoundaryService,
)
from app.services.dataset_service import DatasetService
from app.services.outbound_request_guard import guarded_opener
from app.services.source_stock_service import OFFICIAL_VECTOR, SourceStockService, StockSelection
from app.utils.geometry import project_selection
import numpy as np
import shapely
from geoalchemy2.shape import to_shape
from pyproj import Transformer
from shapely.geometry import (
    LineString,
    MultiLineString,
    MultiPolygon,
    Polygon,
    box,
    mapping,
    shape,
)
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform, unary_union
from shapely.validation import make_valid

_TO_LAMBERT72 = Transformer.from_crs("EPSG:4326", "EPSG:31370", always_xy=True)
_TO_LAMBERT2008 = Transformer.from_crs("EPSG:4326", "EPSG:3812", always_xy=True)
_TO_WGS84 = Transformer.from_crs("EPSG:31370", "EPSG:4326", always_xy=True)


def _bulk_transformer(transformer: Transformer) -> Callable[[Any], Any]:
    """A coordinate function for ``shapely.transform``: one pyproj call per page."""

    def apply(coordinates: Any) -> Any:
        x, y = transformer.transform(coordinates[:, 0], coordinates[:, 1])
        return np.column_stack((x, y))

    return apply


_BULK_TO_LAMBERT72 = _bulk_transformer(_TO_LAMBERT72)
_BULK_TO_WGS84 = _bulk_transformer(_TO_WGS84)
_FAST_TYPE_IDS: dict[int, tuple[int, ...]] = {
    2: (int(shapely.GeometryType.POLYGON), int(shapely.GeometryType.MULTIPOLYGON)),
    1: (int(shapely.GeometryType.LINESTRING), int(shapely.GeometryType.MULTILINESTRING)),
}


def _source_shape(value: Any) -> Any:
    """The geometry of a source feature; stored and local sources pass it ready-made."""

    return value if isinstance(value, BaseGeometry) else shape(value)


@dataclass(frozen=True)
class OfficialVectorProduct:
    key: str
    display_name: str
    theme: str
    provider: str
    source_name: str
    reference_layer_name: str
    service_type: str
    collection: str
    source_crs: str
    source_version: str
    observation_label: str
    authority_level: str
    catalog_url: str
    attribution: str
    license_note: str
    limitation_message: str
    source: str
    observed_at: datetime | None
    valid_from: datetime | None
    valid_to: datetime | None
    primary_metric: dict[str, Any]
    selection_metrics: tuple[dict[str, Any], ...]
    geometry_types: tuple[str, ...] = ("Polygon", "MultiPolygon")
    coverage_zones: tuple[str, ...] = ("flanders",)
    endpoint_kind: str = "wfs"
    response_crs: str = "EPSG:4326"
    identity_field: str | None = None
    identity_manifest: bool = False
    requires_coverage_area: bool = False
    property_filter: dict[str, tuple[str, ...]] | None = None


_ARCGIS_THEMATIC_ENDPOINTS = {
    "aapd_cadastral_parcels": "https://eservices.minfin.fgov.be/geoservices/arcgis/rest/services/INSPIRE/CP/MapServer",
    "spw_cnsw": "https://geoservices.wallonie.be/arcgis/rest/services/SOL_SOUS_SOL/CNSW/MapServer",
    "spw_natura2000": "https://geoservices.wallonie.be/arcgis/rest/services/FAUNE_FLORE/NATURA2000/MapServer",
    "spw_natura_habitats": "https://geoservices.wallonie.be/arcgis/rest/services/FAUNE_FLORE/NATURA_HN/MapServer",
    "spw_sigec": "https://geoservices.wallonie.be/arcgis/rest/services/AGRICULTURE/SIGEC_PARC_AGRI_2025/MapServer",
}
_ARCGIS_ENDPOINT_KINDS = {"spw_arcgis", "spw_flood_arcgis", *_ARCGIS_THEMATIC_ENDPOINTS}
# Quadrant levels for a Brussels WFS selection above one request: at most
# 4**4 = 256 parts, further bounded by the page limit.
_BRUSSELS_MAX_SPLIT_DEPTH = 4
# Stored objects are clipped in blocks, so a selection above the feature
# limit stops early.
_STOCK_PAGE_FEATURES = 10_000
_BRUSSELS_ENVIRONMENT_ENDPOINTS = {
    "brussels_green_wfs": "https://ows.environnement.brussels/green",
    "brussels_soil_wfs": "https://ows.environnement.brussels/soil",
    "brussels_flood_wfs": "https://ows.environnement.brussels/water",
    "brussels_profiles_wfs": "https://ows.environnement.brussels/water",
}


class OfficialVectorAcquisitionService:
    # Pages of an OBJECTID manifest downloaded at the same time, per source.
    _PREFETCH_ID_PAGES: ClassVar[int] = 3
    _BWK_EVALUATION_LABELS: ClassVar[dict[str, str]] = {
        "z": "Biologisch zeer waardevol",
        "w": "Biologisch waardevol",
        "m": "Biologisch minder waardevol",
        "wz": "Complex van biologisch waardevolle en zeer waardevolle elementen",
        "mwz": "Complex van minder waardevolle, waardevolle en zeer waardevolle elementen",
        "mz": "Complex van minder waardevolle en zeer waardevolle elementen",
        "mw": "Complex van minder waardevolle en waardevolle elementen",
    }

    @staticmethod
    def _products() -> dict[str, OfficialVectorProduct]:
        share_warning = (
            "PHAB-aandelen gelden voor het volledige bronpolygoon. Bij een gedeeltelijke selectie worden "
            "ze evenredig geschaald en blijven ze dus een oppervlakte-inschatting."
        )
        products = (
            OfficialVectorProduct(
                key=ngi_topography_snapshot.PRODUCT_KEY,
                display_name="NGI Top10Vector constructies",
                theme="buildings",
                provider="Nationaal Geografisch Instituut",
                source_name=ngi_topography_snapshot.SOURCE_NAME,
                reference_layer_name="buildings",
                service_type="GeoPackage",
                collection=ngi_topography_snapshot.LAYER,
                source_crs=ngi_topography_snapshot.SOURCE_CRS,
                source_version=ngi_topography_snapshot.SOURCE_VERSION,
                observation_label="Landelijke editie 2026",
                authority_level="authoritative",
                catalog_url=ngi_topography_snapshot.CATALOG_URL,
                attribution=ngi_topography_snapshot.ATTRIBUTION,
                license_note=ngi_topography_snapshot.LICENSE_NOTE,
                limitation_message=ngi_topography_snapshot.LIMITATION,
                source="NGI Top10Vector Constructies",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "ngi_construction_area",
                    "method": "intersection_area",
                    "label": "Oppervlakte NGI-constructies",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(),
                coverage_zones=("belgium", "flanders", "wallonia", "brussels"),
                endpoint_kind="ngi_topography",
                identity_field="tgid",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="bwk_natura2000_2025",
                display_name="BWK en Natura 2000-habitatkaart 2025",
                theme="nature_value",
                provider="INBO / Digitaal Vlaanderen",
                source_name="inbo_bwk_natura2000",
                reference_layer_name="nature_value",
                service_type="WFS 2.0",
                collection="BWK:Bwkhab",
                identity_field="UIDN",
                source_crs="EPSG:31370",
                source_version="2025",
                observation_label="Toestand 2025",
                authority_level="authoritative",
                catalog_url=(
                    "https://www.vlaanderen.be/datavindplaats/catalogus/"
                    "biologische-waarderingskaart-en-natura-2000-habitatkaart-toestand-2025"
                ),
                attribution="Bron: INBO",
                license_note="Hergebruik volgens de open-datavoorwaarden en bronvermelding van INBO.",
                limitation_message=(
                    "De BWK is een gebiedsdekkende kartering, geen terreinmeting op aanvraag. "
                    "PHAB-oppervlakten zijn proportionele schattingen binnen bronpolygonen."
                ),
                source="INBO BWK WFS",
                observed_at=datetime(2025, 12, 10, tzinfo=UTC),
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "nature_mapped_area",
                    "method": "intersection_area",
                    "label": "Gekarteerde natuuroppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "bwk_very_valuable_area",
                        "method": "intersection_area",
                        "label": "Biologisch zeer waardevol",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "bwk_evaluation_code",
                        "filter_values": ["z"],
                    },
                    {
                        "metric_key": "bwk_valuable_area",
                        "method": "intersection_area",
                        "label": "Biologisch waardevol",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "bwk_evaluation_code",
                        "filter_values": ["w"],
                    },
                    {
                        "metric_key": "bwk_less_valuable_area",
                        "method": "intersection_area",
                        "label": "Biologisch minder waardevol",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "bwk_evaluation_code",
                        "filter_values": ["m"],
                    },
                    {
                        "metric_key": "bwk_mixed_value_area",
                        "method": "intersection_area",
                        "label": "Gemengde BWK-waardering",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "bwk_evaluation_code",
                        "filter_values": ["wz", "mwz", "mz", "mw"],
                    },
                    {
                        "metric_key": "natura2000_area",
                        "method": "area_weighted_sum",
                        "property": "natura2000_area_ha",
                        "label": "Natura 2000-habitat",
                        "unit": "ha",
                        "is_estimate": True,
                        "warning": share_warning,
                        "warning_only_when_estimate": False,
                    },
                    {
                        "metric_key": "regional_biotope_area",
                        "method": "area_weighted_sum",
                        "property": "regional_biotope_area_ha",
                        "label": "Regionaal belangrijk biotoop",
                        "unit": "ha",
                        "is_estimate": True,
                        "warning": share_warning,
                        "warning_only_when_estimate": False,
                    },
                ),
                endpoint_kind="bwk_wfs",
            ),
            OfficialVectorProduct(
                key="dov_soil_types",
                display_name="Digitale bodemkaart Vlaanderen - bodemtypes",
                theme="soil",
                provider="Databank Ondergrond Vlaanderen",
                source_name="dov_soil_map",
                reference_layer_name="soil",
                service_type="WFS 2.0",
                collection="bodemkaart:bodemtypes",
                source_crs="EPSG:31370",
                source_version="Digitale uitgave juni 2017",
                observation_label="Veldkartering 1949-1971",
                authority_level="authoritative_historical_baseline",
                catalog_url=(
                    "https://www.vlaanderen.be/datavindplaats/catalogus/"
                    "digitale-bodemkaart-van-het-vlaams-gewest-bodemtypes"
                ),
                attribution="Databank Ondergrond Vlaanderen - Digitale bodemkaart: bodemtypes",
                license_note="DOV-bronvermelding en de publieke GDI-hergebruikvoorwaarden zijn van toepassing.",
                limitation_message=(
                    "Historische bodemkartering op schaal 1:20.000 op basis van veldwerk 1949-1971. "
                    "De huidige drainage en lokale bodemtoestand kunnen afwijken; dit is geen terreinonderzoek."
                ),
                source="DOV WFS bodemtypes",
                observed_at=datetime(1971, 12, 31, 23, 59, 59, tzinfo=UTC),
                valid_from=datetime(1949, 1, 1, tzinfo=UTC),
                valid_to=datetime(1971, 12, 31, 23, 59, 59, tzinfo=UTC),
                primary_metric={
                    "metric_key": "soil_mapped_area",
                    "method": "intersection_area",
                    "label": "Bodemkaartoppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "soil_dry_sand_area",
                        "method": "intersection_area",
                        "label": "Gekarteerd als droog zand",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "soil_generalized_legend",
                        "filter_values": ["Droog zand", "Zeer droog zand"],
                    },
                    {
                        "metric_key": "soil_moist_sand_area",
                        "method": "intersection_area",
                        "label": "Gekarteerd als vochtig zand",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "soil_generalized_legend",
                        "filter_values": ["Vochtig zand"],
                    },
                    {
                        "metric_key": "soil_wet_sand_area",
                        "method": "intersection_area",
                        "label": "Gekarteerd als nat zand",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "soil_generalized_legend",
                        "filter_values": ["Nat zand", "Zeer nat zand"],
                    },
                    {
                        "metric_key": "soil_anthropogenic_area",
                        "method": "intersection_area",
                        "label": "Antropogene bodemklasse",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "soil_generalized_legend",
                        "filter_values": ["Antropogeen"],
                    },
                ),
                endpoint_kind="dov_wfs",
            ),
            OfficialVectorProduct(
                key="spw_picc_buildings",
                display_name="PICC building footprints",
                theme="buildings",
                provider="Service public de Wallonie",
                source_name="spw_picc",
                reference_layer_name="buildings",
                service_type="ArcGIS REST",
                collection="11",
                source_crs="EPSG:3812",
                source_version="2026-07-11",
                observation_label="Weekly updated PICC snapshot",
                authority_level="authoritative",
                catalog_url=(
                    "https://geoportail.wallonie.be/catalogue/"
                    "b795de68-726c-4bdf-a62a-a42686aa5b6f.html"
                ),
                attribution="Service public de Wallonie (SPW) - PICC",
                license_note="CC BY 4.0; cite SPW PICC and identify modifications.",
                limitation_message=(
                    "Topographic building footprints from PICC; these are not cadastral parcels "
                    "or legal building registrations."
                ),
                source="SPW PICC ArcGIS REST",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "building_footprint_area",
                    "method": "intersection_area",
                    "label": "Bebouwde voetafdruk",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "building_count",
                        "method": "feature_count",
                        "label": "Gebouwen",
                        "unit": "objecten",
                        "geometry_dimension": 2,
                    },
                ),
                coverage_zones=("wallonia",),
                endpoint_kind="spw_arcgis",
                identity_field="GEOREF_ID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="spw_picc_roads",
                display_name="PICC road axes",
                theme="roads",
                provider="Service public de Wallonie",
                source_name="spw_picc",
                reference_layer_name="roads",
                service_type="ArcGIS REST",
                collection="21",
                source_crs="EPSG:3812",
                source_version="2026-07-11",
                observation_label="Weekly updated PICC snapshot",
                authority_level="authoritative",
                catalog_url=(
                    "https://geoportail.wallonie.be/catalogue/"
                    "b795de68-726c-4bdf-a62a-a42686aa5b6f.html"
                ),
                attribution="Service public de Wallonie (SPW) - PICC",
                license_note="CC BY 4.0; cite SPW PICC and identify modifications.",
                limitation_message=(
                    "PICC road axes describe topographic road geometry and are not a routing "
                    "network or a traffic measurement."
                ),
                source="SPW PICC ArcGIS REST",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "road_length",
                    "method": "intersection_length",
                    "label": "Wegaslengte",
                    "unit": "km",
                    "geometry_dimension": 1,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "road_segment_count",
                        "method": "feature_count",
                        "label": "Wegsegmenten",
                        "unit": "objecten",
                        "geometry_dimension": 1,
                    },
                ),
                geometry_types=("LineString", "MultiLineString"),
                coverage_zones=("wallonia",),
                endpoint_kind="spw_arcgis",
                identity_field="GEOREF_ID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="spw_picc_waterways",
                display_name="PICC hydrographic axes",
                theme="water",
                provider="Service public de Wallonie",
                source_name="spw_picc",
                reference_layer_name="water",
                service_type="ArcGIS REST",
                collection="28",
                source_crs="EPSG:3812",
                source_version="2026-07-11",
                observation_label="Weekly updated PICC snapshot",
                authority_level="authoritative",
                catalog_url=(
                    "https://geoportail.wallonie.be/catalogue/"
                    "b795de68-726c-4bdf-a62a-a42686aa5b6f.html"
                ),
                attribution="Service public de Wallonie (SPW) - PICC",
                license_note="CC BY 4.0; cite SPW PICC and identify modifications.",
                limitation_message=(
                    "Hydrographic axes describe mapped centre lines. They do not provide depth, "
                    "discharge or water volume."
                ),
                source="SPW PICC ArcGIS REST",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "waterway_length",
                    "method": "intersection_length",
                    "label": "Waterlooplengte",
                    "unit": "km",
                    "geometry_dimension": 1,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "waterway_segment_count",
                        "method": "feature_count",
                        "label": "Waterloopsegmenten",
                        "unit": "objecten",
                        "geometry_dimension": 1,
                    },
                ),
                geometry_types=("LineString", "MultiLineString"),
                coverage_zones=("wallonia",),
                endpoint_kind="spw_arcgis",
                identity_field="GEOREF_ID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="spw_picc_water_surfaces",
                display_name="PICC hydrographic surfaces",
                theme="water",
                provider="Service public de Wallonie",
                source_name="spw_picc",
                reference_layer_name="water",
                service_type="ArcGIS REST",
                collection="30",
                source_crs="EPSG:3812",
                source_version="2026-07-11",
                observation_label="Weekly updated PICC snapshot",
                authority_level="authoritative",
                catalog_url=(
                    "https://geoportail.wallonie.be/catalogue/"
                    "b795de68-726c-4bdf-a62a-a42686aa5b6f.html"
                ),
                attribution="Service public de Wallonie (SPW) - PICC",
                license_note="CC BY 4.0; cite SPW PICC and identify modifications.",
                limitation_message=(
                    "Mapped hydrographic surface area is not water volume and does not imply "
                    "a measured water level."
                ),
                source="SPW PICC ArcGIS REST",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "water_surface_area",
                    "method": "intersection_area",
                    "label": "Wateroppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "water_surface_count",
                        "method": "feature_count",
                        "label": "Wateroppervlakken",
                        "unit": "objecten",
                        "geometry_dimension": 2,
                    },
                ),
                coverage_zones=("wallonia",),
                endpoint_kind="spw_arcgis",
                identity_field="GEOREF_ID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="spw_cnsw",
                display_name="Waalse bodemkaart (CNSW)",
                theme="soil",
                provider="Service public de Wallonie",
                source_name="spw_cnsw",
                reference_layer_name="soil",
                service_type="ArcGIS REST",
                collection="2",
                source_crs="EPSG:31370",
                source_version="2022-03-14",
                observation_label="Veldkartering 1947–1991",
                authority_level="authoritative_historical_baseline",
                catalog_url="https://geoportail.wallonie.be/catalogue/38c2a87e-d38a-4359-9899-9d4a6b9f0c2a.html",
                attribution="Service public de Wallonie (SPW) - Carte Numérique des Sols de Wallonie (2022-03-14)",
                license_note="CC BY 4.0. Citeer SPW en vermeld de uitsnede.",
                limitation_message="Historische bodemkartering op schaal 1:20.000. Grondwerken en latere veranderingen kunnen ontbreken.",
                source="SPW CNSW ArcGIS REST",
                observed_at=datetime(1991, 12, 31, tzinfo=UTC),
                valid_from=datetime(1947, 1, 1, tzinfo=UTC),
                valid_to=datetime(1991, 12, 31, tzinfo=UTC),
                primary_metric={
                    "metric_key": "soil_mapped_area",
                    "method": "intersection_area",
                    "label": "Gekarteerde bodemoppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(),
                coverage_zones=("wallonia",),
                endpoint_kind="spw_cnsw",
                identity_field="OBJECTID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="spw_natura2000",
                display_name="Aangewezen Natura 2000-gebieden in Wallonië",
                theme="nature_value",
                provider="Service public de Wallonie",
                source_name="spw_natura2000",
                reference_layer_name="nature_value",
                service_type="ArcGIS REST",
                collection="10",
                source_crs="EPSG:31370",
                source_version="2025-12-04",
                observation_label="Aangewezen gebieden, toestand 31 december 2017",
                authority_level="authoritative",
                catalog_url="https://geoportail.wallonie.be/catalogue/80a837d8-2c0b-4f77-b5d5-824e9780a4ae.html",
                attribution="Service public de Wallonie (SPW) - Réseau Natura 2000 désignés sur base de l’AGW du 24 mars 2011 en vigueur au 31/12/2017 (2025-12-04)",
                license_note="CC BY 4.0. Citeer SPW en vermeld de uitsnede.",
                limitation_message="De omtrek geeft de aanwijzing als beschermd gebied aan. De laag beoordeelt de biologische waarde buiten en binnen die omtrek niet.",
                source="SPW Natura 2000 ArcGIS REST",
                observed_at=datetime(2017, 12, 31, tzinfo=UTC),
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "natura2000_designated_area",
                    "method": "intersection_area",
                    "label": "Aangewezen Natura 2000-oppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(),
                coverage_zones=("wallonia",),
                endpoint_kind="spw_natura2000",
                identity_field="OBJECTID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="spw_natura_inventoried_habitats",
                display_name="Geïnventariseerde habitats in Waalse Natura 2000-gebieden",
                theme="nature_value",
                provider="Service public de Wallonie",
                source_name="spw_natura_habitats",
                reference_layer_name="nature_value",
                service_type="ArcGIS REST",
                collection="7",
                source_crs="EPSG:3812",
                source_version="2025-12-31",
                observation_label="Cataloguseditie 31 december 2025, opnamedatum verschilt per habitat",
                authority_level="authoritative",
                catalog_url="https://geoportail.wallonie.be/catalogue/3c35881c-dde1-4d85-8873-b60229afea9b.html",
                attribution="Service public de Wallonie (SPW) - [Brouillon] Habitats Naturels dans les sites Natura 2000 (2025-12-31)",
                license_note="CC BY 4.0. Citeer SPW en vermeld de uitsnede.",
                limitation_message=(
                    "De oppervlakte omvat de gekarteerde EUNIS-habitatvlakken binnen de geïnventariseerde "
                    "Natura 2000-locaties. Buiten de opnamezones is de aanwezigheid van habitats onbekend. "
                    "Punt- en lijnhabitats vallen buiten deze vlakkeninventaris."
                ),
                source="SPW NATURA_HN ArcGIS REST",
                observed_at=None, valid_from=None, valid_to=None,
                primary_metric={
                    "metric_key": "inventoried_habitat_area", "method": "intersection_area",
                    "label": "Geïnventariseerde habitatoppervlakte", "unit": "ha",
                    "geometry_dimension": 2, "is_estimate": False,
                },
                selection_metrics=(), coverage_zones=("wallonia",),
                endpoint_kind="spw_natura_habitats", identity_field="ID_UNIQUE",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="spw_sigec_agricultural_parcels_2025",
                display_name="Waalse landbouwpercelen (SIGEC 2025)",
                theme="agriculture",
                provider="Service public de Wallonie / Organisme Payeur de Wallonie",
                source_name="spw_sigec_agricultural_parcels",
                reference_layer_name="agriculture",
                service_type="ArcGIS REST",
                collection="4",
                source_crs="EPSG:3812",
                source_version="2025",
                observation_label="Teeltjaar 2025, gepubliceerd op 21 oktober 2026",
                authority_level="authoritative",
                catalog_url="https://geoportail.wallonie.be/catalogue/2cf5879d-5758-4f11-a47c-f12ecfd394f9.html",
                attribution="Service public de Wallonie (SPW) – Parcellaire agricole issu du SIGEC 2025 (2026-10-21)",
                license_note="CC BY 4.0. Citeer SPW en vermeld de uitsnede of andere wijzigingen.",
                limitation_message=(
                    "Publieke landbouwdeclaraties voor teeltjaar 2025, zonder persoonsgegevens. "
                    "Perceelsgrenzen volgen subsidiabiliteitsregels en zijn geen eigendomsgrenzen."
                ),
                source="SPW SIGEC 2025 GSA ArcGIS REST",
                observed_at=None,
                valid_from=datetime(2025, 1, 1, tzinfo=UTC),
                valid_to=datetime(2025, 12, 31, 23, 59, 59, tzinfo=UTC),
                primary_metric={
                    "metric_key": "declared_agricultural_parcel_area",
                    "method": "intersection_area",
                    "label": "Gedeclareerde landbouwoppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "sigec_cereals_area",
                        "method": "intersection_area",
                        "label": "Granen",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "crop_class_id",
                        "filter_values": ["cereals"],
                    },
                    {
                        "metric_key": "sigec_pasture_meadow_area",
                        "method": "intersection_area",
                        "label": "Grasland en weiden",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "crop_class_id",
                        "filter_values": ["pasturesAndMeadows"],
                    },
                ),
                coverage_zones=("wallonia",),
                endpoint_kind="spw_sigec",
                identity_field="LOCALID",
                identity_manifest=True,
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="spw_flood_hazard_2021",
                display_name="Waalse overstromingsgevaarkaart 2021",
                theme="flood_hazard",
                provider="Service public de Wallonie",
                source_name="spw_flood_hazard",
                reference_layer_name="flood_hazard",
                service_type="ArcGIS REST",
                collection="2",
                source_crs="EPSG:31370",
                source_version="2021-03-04",
                observation_label="Juridisch geldende toestand 2021",
                authority_level="authoritative",
                catalog_url=(
                    "https://geoportail.wallonie.be/catalogue/"
                    "14084108-2c7b-4091-b62d-ff0fc235213a.html"
                ),
                attribution="Service public de Wallonie (SPW) - Cartographie de l'alea d'inondation",
                license_note="CC BY 4.0; cite SPW and identify modifications.",
                limitation_message=(
                    "Juridische gevarenkaart voor overstroming door waterloopoverloop en afstroming. "
                    "Dit is geen actuele overstroming, gemeten waterdiepte, voorspelling of bathymetrie."
                ),
                source="SPW flood-hazard ArcGIS REST",
                observed_at=datetime(2021, 3, 4, tzinfo=UTC),
                valid_from=datetime(2021, 3, 4, tzinfo=UTC),
                valid_to=None,
                primary_metric={
                    "metric_key": "flood_hazard_area",
                    "method": "intersection_area",
                    "label": "Oppervlakte met overstromingsgevaar",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "flood_hazard_high_area",
                        "method": "intersection_area",
                        "label": "Hoog overstromingsgevaar",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "CLASSEMENT",
                        "filter_values": [130, 230, 330, "130", "230", "330"],
                    },
                    {
                        "metric_key": "flood_hazard_medium_area",
                        "method": "intersection_area",
                        "label": "Middelgroot overstromingsgevaar",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "CLASSEMENT",
                        "filter_values": [120, 220, 320, "120", "220", "320"],
                    },
                    {
                        "metric_key": "flood_hazard_low_area",
                        "method": "intersection_area",
                        "label": "Laag overstromingsgevaar",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "filter_property": "CLASSEMENT",
                        "filter_values": [110, 210, 310, "110", "210", "310"],
                    },
                ),
                coverage_zones=("wallonia",),
                endpoint_kind="spw_flood_arcgis",
                identity_field="LOCALID",
                identity_manifest=True,
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="aapd_cadastral_parcels",
                display_name="Kadastrale planpercelen (AAPD)",
                theme="parcels",
                provider="FOD Financiën – Algemene Administratie van de Patrimoniumdocumentatie",
                source_name="aapd_cadastral_parcels",
                reference_layer_name="parcels",
                service_type="ArcGIS REST",
                collection="1",
                source_crs="EPSG:3857",
                source_version="INSPIRE CP – versie per perceel in id_versionId",
                observation_label="Versie en geldigheidsdatum per bronobject",
                authority_level="authoritative",
                catalog_url="https://data.europa.eu/data/datasets/gapd-tt098dcb-f5c7-49b8-8e0b-7c3811630d85",
                attribution="FOD Financiën – AAPD, Kadastrale percelen INSPIRE",
                license_note="CC BY 4.0. Bronvermelding FOD Financiën – AAPD. Geometrie uitgesneden.",
                limitation_message="Planpercelen voor de Waalse selectie. De perceelsgrens op het plan is indicatief en bevat geen eigendomsgegevens.",
                source="AAPD INSPIRE CP ArcGIS REST",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "cadastral_parcel_area",
                    "method": "intersection_area",
                    "label": "Gekarteerde perceeloppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=({
                    "metric_key": "parcel_count",
                    "method": "feature_count",
                    "label": "Planpercelen",
                    "unit": "percelen",
                    "geometry_dimension": 2,
                },),
                coverage_zones=("wallonia",),
                endpoint_kind="aapd_cadastral_parcels",
                identity_field="nationalCadastralRef",
                identity_manifest=True,
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="brussels_biological_value_biotopes",
                display_name="Brusselse biologische waarderingskaart – biotopen",
                theme="nature_value",
                provider="Leefmilieu Brussel",
                source_name="brussels_biological_value",
                reference_layer_name="nature_value",
                service_type="WFS 1.1.0",
                collection="map_bio_value_biotope",
                source_crs="EPSG:31370",
                source_version="2019-2020",
                observation_label="Actualisatie 2019–2020",
                authority_level="authoritative",
                catalog_url="https://geobru-geonetwork.irisnet.be/geonetwork/srv/dut/catalog.search#/metadata/e4458d17-5cb2-422f-93ec-d36325877771",
                attribution="Bruxelles Environnement / Leefmilieu Brussel",
                license_note="CC BY 4.0. Citeer Leefmilieu Brussel en vermeld de uitsnede.",
                limitation_message="Indicatieve biotoopkartering uit 2019–2020. De waardering geeft op zichzelf geen wettelijke bescherming.",
                source="Leefmilieu Brussel Groene ruimten en biodiversiteit WFS",
                observed_at=None,
                valid_from=datetime(2019, 1, 1, tzinfo=UTC),
                valid_to=datetime(2020, 12, 31, 23, 59, 59, tzinfo=UTC),
                primary_metric={
                    "metric_key": "brussels_biotope_area",
                    "method": "intersection_area",
                    "label": "Gekarteerde biotoopoppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(),
                coverage_zones=("brussels",),
                endpoint_kind="brussels_green_wfs",
                response_crs="EPSG:31370",
                identity_field="gid",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="brussels_soil_quality_index",
                display_name="Brusselse index voor bodemkwaliteit (IBKB/IQSB)",
                theme="soil",
                provider="Leefmilieu Brussel",
                source_name="brussels_soil_quality_index",
                reference_layer_name="soil_quality",
                service_type="WFS 1.1.0",
                collection="soil_quality_index_parcel",
                source_crs="EPSG:31370",
                source_version="live_reference",
                observation_label="Beschikbare meetpercelen uit de bodemkwaliteitsatlas",
                authority_level="authoritative",
                catalog_url="https://geobru-geonetwork.irisnet.be/geonetwork/srv/dut/catalog.search#/metadata/13c09cbf-b211-4144-b0eb-faaccb8a6701",
                attribution="Bruxelles Environnement / Leefmilieu Brussel",
                license_note="CC BY 4.0. Citeer Leefmilieu Brussel en vermeld de uitsnede.",
                limitation_message="Indicatieve bodemkwaliteit op onderzochte percelen. Duidt geen bodemtypes aan en vervangt geen bodemattest.",
                source="Leefmilieu Brussel Bodem WFS",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "brussels_soil_quality_measured_parcel_area",
                    "method": "intersection_area",
                    "label": "Oppervlakte onderzochte bodemkwaliteitspercelen",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(),
                coverage_zones=("brussels",),
                endpoint_kind="brussels_soil_wfs",
                response_crs="EPSG:31370",
                identity_field="id",
                requires_coverage_area=True,
            ),
            *(
                OfficialVectorProduct(
                    key=f"brussels_flood_hazard_{origin}_2025",
                    display_name=f"Brusselse overstromingsgevaarkaart 2025 – {label}",
                    theme="flood_hazard",
                    provider="Leefmilieu Brussel",
                    source_name="brussels_flood_hazard",
                    reference_layer_name="flood_hazard",
                    service_type="WFS 1.1.0",
                    collection=f"flood_hazardmap_{origin}_2025",
                    source_crs="EPSG:31370",
                    source_version="2025",
                    observation_label="Modelkaart 2025",
                    authority_level="authoritative",
                    catalog_url="https://datastore.brussels/web/data/dataset/5b0aca75-af4c-4e2f-86ad-8f5bc56ee0e4",
                    attribution="Bruxelles Environnement / Leefmilieu Brussel",
                    license_note="CC BY 4.0. Citeer Leefmilieu Brussel en vermeld de uitsnede.",
                    limitation_message=(
                        f"Indicatief overstromingsgevaar door {label} volgens de modelkaart 2025. "
                        "De kaart heeft geen verordenende waarde en bevat geen waterdiepte. "
                        "Overlappende oorzaken afzonderlijk lezen."
                    ),
                    source="Leefmilieu Brussel water WFS",
                    observed_at=None,
                    valid_from=None,
                    valid_to=None,
                    primary_metric={
                        "metric_key": f"brussels_flood_{origin}_hazard_area",
                        "method": "intersection_area",
                        "label": f"Gemodelleerde gevarenzone door {label}",
                        "unit": "ha",
                        "geometry_dimension": 2,
                        "is_estimate": False,
                    },
                    selection_metrics=tuple(
                        {
                            "metric_key": f"brussels_flood_{origin}_{scenario.lower()}_area",
                            "method": "intersection_area",
                            "label": f"Gevarenzone door {label} – {scenario}",
                            "unit": "ha",
                            "geometry_dimension": 2,
                            "filter_property": "class",
                            "filter_values": [scenario],
                        }
                        for scenario in ("T25", "T100", "T1000")
                    ),
                    coverage_zones=("brussels",),
                    endpoint_kind="brussels_flood_wfs",
                    response_crs="EPSG:31370",
                    identity_field="gid",
                    requires_coverage_area=True,
                )
                for origin, label in (("pluvial", "hevige neerslag"), ("fluvial", "waterlopen"))
            ),
            OfficialVectorProduct(
                key="brussels_water_atlas_cross_sections",
                display_name="Brusselse wateratlas – historische dwarsprofielen",
                theme="bathymetry",
                provider="Leefmilieu Brussel",
                source_name="brussels_water_atlas_profiles",
                reference_layer_name="bathymetry_profiles",
                service_type="WFS 1.1.0",
                collection="water_atlas_cross_section",
                source_crs="EPSG:31370",
                source_version="hydrographic_atlas_reference",
                observation_label="Meetperiode per dwarsprofiel",
                authority_level="authoritative",
                catalog_url=(
                    "https://geobru-geonetwork.irisnet.be/geonetwork/srv/dut/catalog.search"
                    "#/metadata/6869eed9-6244-44b4-be98-c40080acd5d2"
                ),
                attribution="Bruxelles Environnement / Leefmilieu Brussel",
                license_note="CC BY 4.0. Citeer Leefmilieu Brussel en vermeld de uitsnede.",
                limitation_message=(
                    "Historische profielindex van geklasseerde onbevaarbare waterlopen. "
                    "De bronlijn is tweedimensionaal. De hoogte-extremen horen bij het afzonderlijke "
                    "bronprofiel. Geen actuele waterdiepte, doorlopende waterbodem of watervolume."
                ),
                source="Leefmilieu Brussel Atlas van het hydrografisch netwerk WFS",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "brussels_historical_profile_count",
                    "method": "feature_count",
                    "label": "Historische dwarsprofielen",
                    "unit": "profielen",
                    "geometry_dimension": 1,
                    "is_estimate": False,
                },
                selection_metrics=(),
                geometry_types=("LineString", "MultiLineString"),
                coverage_zones=("brussels",),
                endpoint_kind="brussels_profiles_wfs",
                response_crs="EPSG:31370",
                identity_field="gid",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="urbis_buildings",
                display_name="UrbIS buildings",
                theme="buildings",
                provider="Paradigm Brussels",
                source_name="urbis",
                reference_layer_name="buildings",
                service_type="WFS 2.0",
                collection="urbisvector:Buildings",
                source_crs="EPSG:31370",
                source_version="2026-06-06",
                observation_label="UrbIS revision 6 June 2026",
                authority_level="authoritative",
                catalog_url=(
                    "https://datastore.brussels/web/data/dataset/"
                    "2cf42541-1813-11ef-8a81-00090ffe0001"
                ),
                attribution="Paradigm Brussels - UrbIS",
                license_note="Buildings are published under CC0.",
                limitation_message=(
                    "UrbIS building geometry is a regional topographic reference and is not "
                    "a legal cadastral registration."
                ),
                source="UrbIS WFS",
                observed_at=datetime(2026, 6, 6, tzinfo=UTC),
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "building_footprint_area",
                    "method": "intersection_area",
                    "label": "Bebouwde voetafdruk",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "building_count",
                        "method": "feature_count",
                        "label": "Gebouwen",
                        "unit": "objecten",
                        "geometry_dimension": 2,
                    },
                ),
                coverage_zones=("brussels",),
                endpoint_kind="urbis_wfs",
                response_crs="EPSG:31370",
                identity_field="INSPIRE_ID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="urbis_street_axes",
                display_name="UrbIS street axes",
                theme="roads",
                provider="Paradigm Brussels",
                source_name="urbis",
                reference_layer_name="roads",
                service_type="WFS 2.0",
                collection="urbisvector:StreetAxes",
                source_crs="EPSG:31370",
                source_version="2026-06-06",
                observation_label="UrbIS revision 6 June 2026",
                authority_level="authoritative",
                catalog_url=(
                    "https://datastore.brussels/web/data/dataset/"
                    "2cf42541-1813-11ef-8a81-00090ffe0001"
                ),
                attribution="Paradigm Brussels - UrbIS",
                license_note="UrbIS topographic layers are published under CC0.",
                limitation_message=(
                    "UrbIS street axes describe topographic road geometry for the Brussels-Capital "
                    "Region and are not a routing network or a traffic measurement."
                ),
                source="UrbIS WFS",
                observed_at=datetime(2026, 6, 6, tzinfo=UTC),
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "road_length",
                    "method": "intersection_length",
                    "label": "Wegaslengte",
                    "unit": "km",
                    "geometry_dimension": 1,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "road_segment_count",
                        "method": "feature_count",
                        "label": "Wegsegmenten",
                        "unit": "objecten",
                        "geometry_dimension": 1,
                    },
                ),
                geometry_types=("LineString", "MultiLineString"),
                coverage_zones=("brussels",),
                endpoint_kind="urbis_wfs",
                response_crs="EPSG:31370",
                identity_field="INSPIRE_ID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="urbis_cadastral_parcels",
                display_name="UrbIS cadastral parcels",
                theme="parcels",
                provider="Paradigm Brussels / FPS Finance",
                source_name="urbis",
                reference_layer_name="parcels",
                service_type="WFS 2.0",
                collection="urbisvector:CadastralParcels",
                source_crs="EPSG:31370",
                source_version="2026-06-06",
                observation_label="UrbIS revision 6 June 2026",
                authority_level="authoritative",
                catalog_url=(
                    "https://datastore.brussels/web/data/dataset/"
                    "2cf42541-1813-11ef-8a81-00090ffe0001"
                ),
                attribution="Paradigm Brussels and FPS Finance - cadastral parcel plan",
                license_note=(
                    "The FPS Finance open-data cadastral plan licence applies to cadastral parcels."
                ),
                limitation_message=(
                    "Cadastral parcel geometry is reference data. GeoIntel does not infer "
                    "ownership, rights or legal boundaries beyond the published source."
                ),
                source="UrbIS WFS",
                observed_at=datetime(2026, 1, 1, tzinfo=UTC),
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "parcel_area",
                    "method": "intersection_area",
                    "label": "Perceeloppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "parcel_count",
                        "method": "feature_count",
                        "label": "Percelen",
                        "unit": "objecten",
                        "geometry_dimension": 2,
                    },
                ),
                coverage_zones=("brussels",),
                endpoint_kind="urbis_wfs",
                response_crs="EPSG:31370",
                identity_field="INSPIRE_ID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="urbis_land_cover_blocks",
                display_name="UrbIS land cover blocks",
                # Physical land cover, not the Flemish built-up policy map:
                # this is the Brussels source for the land-cover theme.
                theme="land_cover",
                provider="Paradigm Brussels",
                source_name="urbis",
                reference_layer_name="space_occupation",
                service_type="WFS 2.0",
                collection="urbisvector:Blocks",
                source_crs="EPSG:31370",
                source_version="UrbIS Land Cover 1.0; live WFS checked 2026-07-22",
                observation_label="Current UrbIS land-cover WFS",
                authority_level="authoritative",
                catalog_url="https://urbisdownload.datastore.brussels/UrbIS/TechSpec/LandCover_TechSpec_NL20240401.pdf",
                attribution="Paradigm Brussels - UrbIS Land Cover",
                license_note="UrbIS Land Cover is available through the official download and WFS service; retain source attribution.",
                limitation_message=(
                    "UrbIS blocks describe physical and biological land cover. They are not zoning, ownership or legal land use. "
                    "The WFS does not expose a separate observation date per feature."
                ),
                source="UrbIS WFS",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "land_cover_area",
                    "method": "intersection_area",
                    "label": "Landbedekking",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "land_cover_block_count",
                        "method": "feature_count",
                        "label": "Landbedekkingsblokken",
                        "unit": "objecten",
                        "geometry_dimension": 2,
                    },
                ),
                coverage_zones=("brussels",),
                endpoint_kind="urbis_wfs",
                response_crs="EPSG:31370",
                identity_field="INSPIRE_ID",
                requires_coverage_area=True,
            ),
            OfficialVectorProduct(
                key="urbis_forest_parks",
                display_name="UrbIS forests and parks",
                theme="forest",
                provider="Paradigm Brussels",
                source_name="urbis",
                reference_layer_name="forest",
                service_type="WFS 2.0",
                collection="urbisvector:Blocks",
                source_crs="EPSG:31370",
                source_version="UrbIS Land Cover 1.0; live WFS checked 2026-07-22",
                observation_label="Current UrbIS land-cover WFS",
                authority_level="authoritative",
                catalog_url="https://urbisdownload.datastore.brussels/UrbIS/TechSpec/LandCover_TechSpec_NL20240401.pdf",
                attribution="Paradigm Brussels - UrbIS Land Cover",
                license_note="UrbIS Land Cover is available through the official download and WFS service; retain source attribution.",
                limitation_message="Includes only UrbIS block types FO (forest/woodland) and GB (parks); street trees and smaller green elements are not inferred.",
                source="UrbIS WFS",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "forest_park_area",
                    "method": "intersection_area",
                    "label": "Bos- en parkoppervlakte",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "forest_park_count",
                        "method": "feature_count",
                        "label": "Bos- en parkzones",
                        "unit": "objecten",
                        "geometry_dimension": 2,
                    },
                ),
                coverage_zones=("brussels",),
                endpoint_kind="urbis_wfs",
                response_crs="EPSG:31370",
                identity_field="INSPIRE_ID",
                requires_coverage_area=True,
                property_filter={"TYPE": ("FO", "GB")},
            ),
            OfficialVectorProduct(
                key="urbis_water_surfaces",
                display_name="UrbIS permanent water surfaces",
                theme="water",
                provider="Paradigm Brussels",
                source_name="urbis",
                reference_layer_name="water",
                service_type="WFS 2.0",
                collection="urbisvector:Blocks",
                source_crs="EPSG:31370",
                source_version="UrbIS Land Cover 1.0; live WFS checked 2026-07-22",
                observation_label="Current UrbIS land-cover WFS",
                authority_level="authoritative",
                catalog_url="https://urbisdownload.datastore.brussels/UrbIS/TechSpec/LandCover_TechSpec_NL20240401.pdf",
                attribution="Paradigm Brussels - UrbIS Land Cover",
                license_note="UrbIS Land Cover is available through the official download and WFS service; retain source attribution.",
                limitation_message="Includes only UrbIS block type WB: canals, lakes and watercourses with predominantly permanent water.",
                source="UrbIS WFS",
                observed_at=None,
                valid_from=None,
                valid_to=None,
                primary_metric={
                    "metric_key": "water_surface_area",
                    "method": "intersection_area",
                    "label": "Permanent wateroppervlak",
                    "unit": "ha",
                    "geometry_dimension": 2,
                    "is_estimate": False,
                },
                selection_metrics=(
                    {
                        "metric_key": "water_surface_count",
                        "method": "feature_count",
                        "label": "Waterzones",
                        "unit": "objecten",
                        "geometry_dimension": 2,
                    },
                ),
                coverage_zones=("brussels",),
                endpoint_kind="urbis_wfs",
                response_crs="EPSG:31370",
                identity_field="INSPIRE_ID",
                requires_coverage_area=True,
                property_filter={"TYPE": ("WB",)},
            ),
        )
        return {product.key: product for product in products}

    @staticmethod
    def list_products() -> list[dict[str, Any]]:
        return [
            OfficialVectorProductRead(
                key=product.key,
                display_name=product.display_name,
                theme=product.theme,
                provider=product.provider,
                source_name=product.source_name,
                reference_layer_name=product.reference_layer_name,
                service_type=product.service_type,
                collection=product.collection,
                geometry_types=list(product.geometry_types),
                source_crs=product.source_crs,
                source_version=product.source_version,
                observation_label=product.observation_label,
                authority_level=product.authority_level,
                catalog_url=product.catalog_url,
                attribution=product.attribution,
                license_note=product.license_note,
                limitation_message=product.limitation_message,
                coverage_zones=list(product.coverage_zones),
            ).model_dump()
            for product in OfficialVectorAcquisitionService._products().values()
            if product.endpoint_kind != "ngi_topography" or ngi_topography_snapshot.configured(get_settings())
        ]

    @staticmethod
    def _product(product_key: str) -> OfficialVectorProduct:
        product = OfficialVectorAcquisitionService._products().get(product_key.strip().lower())
        if product is None:
            raise AppError(
                code="OFFICIAL_VECTOR_PRODUCT_NOT_SUPPORTED",
                message="Select a governed official vector product",
                details={"product_key": product_key},
                status_code=422,
            )
        return product

    @staticmethod
    def _polygonal(geometry: Any) -> Any | None:
        return OfficialVectorAcquisitionService._dimensional(geometry, 2)

    @staticmethod
    def _dimensional(geometry: Any, dimension: int) -> Any | None:
        """The valid areas (or lines) of a geometry as one geometry, or ``None``."""

        if geometry is None or geometry.is_empty:
            return None
        valid = bool(geometry.is_valid)
        whole = valid and isinstance(geometry, Polygon | MultiPolygon)
        if not valid:
            geometry = make_valid(geometry)
        parts: list[Any] = []

        def collect(item: Any) -> None:
            if item is None or item.is_empty:
                return
            if dimension == 2 and isinstance(item, Polygon):
                parts.append(item)
            elif dimension == 2 and isinstance(item, MultiPolygon):
                parts.extend(part for part in item.geoms if not part.is_empty)
            elif dimension == 1 and isinstance(item, LineString):
                parts.append(item)
            elif dimension == 1 and isinstance(item, MultiLineString):
                parts.extend(part for part in item.geoms if not part.is_empty)
            elif hasattr(item, "geoms"):
                for part in item.geoms:
                    collect(part)

        collect(geometry)
        if not parts:
            return None
        result = unary_union(parts)
        # Checking a flood-hazard polygon with thousands of holes takes
        # seconds. A union that returned the parts of a valid geometry
        # unchanged is that geometry, and needs no second check.
        if whole and sorted(shapely.to_wkb(shapely.get_parts(result))) == sorted(shapely.to_wkb(parts)):
            return result
        if not result.is_valid:
            result = make_valid(result)
            if not result.is_valid:
                return None
        return None if result.is_empty else result

    @staticmethod
    def _metric_geometries(
        geometries: np.ndarray,
        dimension: int,
        *,
        already_metric: bool,
        checks: list[Any] | None = None,
        scope_metric: Any = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Source geometries in Lambert 72, ready to clip.

        Returns the geometries, a mask of those that are ready (valid, or
        repaired as the per-feature path does) and a mask of the repaired
        ones. The others need the per-feature path. ``checks`` holds what
        ``checked_geometries`` found earlier, so stored objects are not
        checked again for every selection. With ``scope_metric``, an area
        whose bounding box misses the selection is not repaired.
        """

        count = len(geometries)
        checks = checks if checks is not None else [None] * count
        metric = np.empty(count, dtype=object)
        repaired = np.array([isinstance(check, BaseGeometry) for check in checks], dtype=bool)
        known = np.array([check is True for check in checks], dtype=bool)
        for slot in np.flatnonzero(repaired):
            metric[slot] = checks[slot]
        usable = np.array([geometry is not None for geometry in geometries], dtype=bool)
        usable[usable] = np.isin(shapely.get_type_id(geometries[usable]), _FAST_TYPE_IDS[dimension])
        usable[usable] &= ~shapely.is_empty(geometries[usable]) & ~shapely.has_z(geometries[usable])
        projected = usable & ~repaired
        if already_metric:
            metric[projected] = geometries[projected]
        elif projected.any():
            metric[projected] = shapely.transform(geometries[projected], _BULK_TO_LAMBERT72)
        ready = repaired | (projected & known)
        unknown = projected & ~known
        for candidates in (geometries,) if already_metric else (geometries, metric):
            unknown[unknown] &= shapely.is_valid(candidates[unknown]) & ~shapely.is_empty(candidates[unknown])
            if dimension == 1:
                unknown[unknown] &= shapely.is_simple(candidates[unknown])
        ready |= unknown
        if dimension == 2:
            for slot in np.flatnonzero(projected & ~ready):
                if scope_metric is not None and OfficialVectorAcquisitionService._envelope_misses_scope(
                    metric[slot], scope_metric, already_metric=True
                ):
                    continue
                area = OfficialVectorAcquisitionService._repaired_metric(geometries[slot], already_metric=already_metric)
                if area is not None:
                    metric[slot] = area
                    ready[slot] = repaired[slot] = True
        return metric, ready, repaired

    @staticmethod
    def _repaired_metric(geometry: Any, *, already_metric: bool) -> Any | None:
        """The area of a polygon that needs repair, in Lambert 72.

        ``None`` when it has no area or cannot be repaired; the per-feature
        path then decides, and raises its errors.
        """

        try:
            area = OfficialVectorAcquisitionService._polygonal(geometry)
            if area is not None and not already_metric:
                area = OfficialVectorAcquisitionService._polygonal(shapely.transform(area, _BULK_TO_LAMBERT72))
        except Exception:
            return None
        return area if area is not None and area.area > 0 else None

    @staticmethod
    def _is_regional(product: OfficialVectorProduct) -> bool:
        return (
            product.endpoint_kind in _ARCGIS_ENDPOINT_KINDS
            or product.endpoint_kind in _BRUSSELS_ENVIRONMENT_ENDPOINTS
            or product.endpoint_kind in {"urbis_wfs", "ngi_topography"}
        )

    @staticmethod
    def _page_dimension(product: OfficialVectorProduct) -> int:
        regional = OfficialVectorAcquisitionService._is_regional(product)
        return 2 if not regional or any("Polygon" in item for item in product.geometry_types) else 1

    @staticmethod
    def checked_geometries(product: OfficialVectorProduct, geometries: list[Any]) -> list[Any]:
        """What clipping needs to know about source geometries, for the stock.

        ``True`` for a geometry that is valid, also in Lambert 72; the repaired
        Lambert 72 area for one that needs repair; ``None`` for one that the
        per-feature path has to handle.
        """

        source = np.empty(len(geometries), dtype=object)
        source[:] = geometries
        metric, ready, repaired = OfficialVectorAcquisitionService._metric_geometries(
            source,
            OfficialVectorAcquisitionService._page_dimension(product),
            already_metric=OfficialVectorAcquisitionService._is_regional(product)
            and product.response_crs == "EPSG:31370",
        )
        return [
            metric[slot] if repaired[slot] else (True if ready[slot] else None)
            for slot in range(len(geometries))
        ]

    @staticmethod
    def _validate_scope(
        db,
        project_id: UUID,
        payload: OfficialVectorAcquireRequest,
        settings: Settings,
        product: OfficialVectorProduct,
        *,
        aoi_scope_geometry: Any | None = None,
    ) -> tuple[Any, Any, list[float], list[float]]:
        if not settings.official_vector_enabled:
            raise AppError(
                code="OFFICIAL_VECTOR_NOT_CONFIGURED",
                message="Bounded official vector acquisition is disabled",
                status_code=503,
            )
        if product.endpoint_kind == "spw_arcgis" and not settings.spw_picc_enabled:
            raise AppError(
                code="SPW_PICC_NOT_CONFIGURED",
                message="Bounded SPW PICC acquisition is disabled",
                status_code=503,
            )
        if product.endpoint_kind == "spw_flood_arcgis" and not settings.spw_flood_hazard_enabled:
            raise AppError(
                code="SPW_FLOOD_HAZARD_NOT_CONFIGURED",
                message="Bounded SPW flood-hazard acquisition is disabled",
                status_code=503,
            )
        if product.endpoint_kind == "urbis_wfs" and not settings.urbis_enabled:
            raise AppError(
                code="URBIS_NOT_CONFIGURED",
                message="Bounded UrbIS acquisition is disabled",
                status_code=503,
            )
        if not db.get(Project, project_id):
            raise AppError(code="PROJECT_NOT_FOUND", message="Project niet gevonden.", status_code=404)
        if payload.bbox.crs.upper() != "EPSG:4326":
            raise AppError(
                code="OFFICIAL_VECTOR_INVALID_CRS",
                message="Official vector acquisition requires EPSG:4326",
                status_code=400,
            )
        values = (payload.bbox.min_x, payload.bbox.min_y, payload.bbox.max_x, payload.bbox.max_y)
        if (
            not all(math.isfinite(value) for value in values)
            or values[0] >= values[2]
            or values[1] >= values[3]
            or values[0] < -180
            or values[2] > 180
            or values[1] < -90
            or values[3] > 90
        ):
            raise AppError(
                code="OFFICIAL_VECTOR_INVALID_BBOX",
                message="Bounding box is invalid for EPSG:4326",
                status_code=400,
            )
        metric_bounds = _TO_LAMBERT72.transform_bounds(*values, densify_pts=21)
        width_m = metric_bounds[2] - metric_bounds[0]
        height_m = metric_bounds[3] - metric_bounds[1]
        if width_m < settings.official_vector_min_side_m or height_m < settings.official_vector_min_side_m:
            raise AppError(
                code="OFFICIAL_VECTOR_SELECTION_TOO_SMALL",
                message=f"Kies voor deze bron een gebied van minstens {settings.official_vector_min_side_m:g} bij "
                f"{settings.official_vector_min_side_m:g} meter.",
                status_code=422,
            )
        if width_m > settings.official_vector_max_side_m or height_m > settings.official_vector_max_side_m:
            raise AppError(
                code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                message=f"Kies voor deze bron een gebied van hoogstens {settings.official_vector_max_side_m:g} bij "
                f"{settings.official_vector_max_side_m:g} meter.",
                details={"width_m": width_m, "height_m": height_m},
                status_code=422,
            )
        scope_wgs84 = box(*values)
        area = None
        if payload.area_id:
            area = db.get(Area, payload.area_id)
            if area is None:
                raise AppError(code="AREA_NOT_FOUND", message="Gebied niet gevonden.", status_code=404)
            if area.project_id != project_id:
                raise AppError(
                    code="INVALID_DATASET_SCOPE",
                    message="Area does not belong to this project",
                    status_code=400,
                )
            scope_wgs84 = OfficialVectorAcquisitionService._polygonal(
                scope_wgs84.intersection(to_shape(area.geometry))
            )
            if scope_wgs84 is None:
                raise AppError(
                    code="OFFICIAL_VECTOR_SCOPE_EMPTY",
                    message="The selection does not intersect the selected area",
                    status_code=400,
                )
        if aoi_scope_geometry is not None:
            scope_wgs84 = OfficialVectorAcquisitionService._polygonal(scope_wgs84.intersection(aoi_scope_geometry))
            if scope_wgs84 is None:
                raise AppError(
                    code="OFFICIAL_VECTOR_OUTSIDE_COVERAGE",
                    message="The planned request does not intersect the canonical Walloon scope.",
                    status_code=422,
                )
        elif product.requires_coverage_area:
            required_zones = [zone for zone in product.coverage_zones if zone in SCOPE_AREA_NAMES]
            coverage_rows = CoverageBoundaryService.canonical_areas(db, required_zones)
            coverage_geometries = [
                CoverageBoundaryService.geometry(item) for item in coverage_rows.values()
            ]
            coverage_geometry = (
                OfficialVectorAcquisitionService._polygonal(unary_union(coverage_geometries))
                if coverage_geometries
                else None
            )
            if coverage_geometry is None:
                raise AppError(
                    code="OFFICIAL_VECTOR_COVERAGE_NOT_READY",
                    message="The official regional coverage boundary is not available in the national workbench",
                    details={"required_areas": [SCOPE_AREA_NAMES[zone] for zone in required_zones]},
                    status_code=409,
                )
            scope_wgs84 = OfficialVectorAcquisitionService._polygonal(
                scope_wgs84.intersection(coverage_geometry)
            )
            if scope_wgs84 is None:
                raise AppError(
                    code="OFFICIAL_VECTOR_OUTSIDE_COVERAGE",
                    message="The selection does not intersect the official product coverage",
                    details={"coverage_zones": list(product.coverage_zones)},
                    status_code=422,
                )
        scope_metric = OfficialVectorAcquisitionService._polygonal(
            project_selection(_TO_LAMBERT72.transform, scope_wgs84)
        )
        if scope_metric is None:
            raise AppError(
                code="OFFICIAL_VECTOR_SCOPE_INVALID",
                message="The selection could not be transformed to EPSG:31370",
                status_code=400,
            )
        return scope_wgs84, scope_metric, [float(value) for value in values], [
            float(value) for value in scope_metric.bounds
        ]

    @staticmethod
    def _read_page(
        url: str,
        settings: Settings,
        opener: Callable[..., Any] | None,
        *,
        json_listing: bool = False,
        hits_listing: bool = False,
    ) -> tuple[dict[str, Any], str, int]:
        request = Request(
            url,
            headers={
                "Accept": "text/xml, application/xml" if hits_listing else "application/geo+json, application/vnd.geo+json, application/json",
                "User-Agent": "GeoIntel/1.0 bounded-official-vector-acquisition",
            },
        )
        cadastral = url.startswith(_ARCGIS_THEMATIC_ENDPOINTS["aapd_cadastral_parcels"] + "/")
        try:
            with (opener or guarded_opener(url, allow_redirect=False))(
                request,
                timeout=min(settings.official_vector_timeout_seconds, 20) if cadastral else settings.official_vector_timeout_seconds,
            ) as response:
                content_type = ""
                if hasattr(response, "getheader"):
                    content_type = str(response.getheader("Content-Type") or "")
                elif hasattr(response, "headers"):
                    content_type = str(response.headers.get("Content-Type") or "")
                allowed_formats = (
                    ("text/xml", "application/xml", "application/gml+xml") if hits_listing
                    else ("application/json", "application/geo+json", "application/vnd.geo+json")
                )
                if content_type and not any(allowed in content_type.lower() for allowed in allowed_formats):
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_INVALID_CONTENT_TYPE",
                        message="The official vector provider returned an unsupported content type",
                        details={"content_type": content_type},
                        status_code=502,
                    )
                limit = 65536 if hits_listing else settings.official_vector_max_response_mb * 1024 * 1024
                content = response.read(limit + 1)
        except HTTPError as exc:
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_HTTP_ERROR",
                message="The official vector provider returned an HTTP error",
                details={"status_code": exc.code},
                status_code=502,
            ) from exc
        except (TimeoutError, URLError, OSError) as exc:
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_UNAVAILABLE",
                message="De perceeldienst van de AAPD is niet bereikbaar." if cadastral else "The official vector provider is unavailable",
                status_code=502,
            ) from exc
        if len(content) > limit:
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_RESPONSE_TOO_LARGE",
                message="An official vector response page exceeded the configured limit",
                status_code=502,
            )
        if hits_listing:
            return OfficialVectorAcquisitionService._read_wfs_hits(content), hashlib.sha256(content).hexdigest(), len(content)
        try:
            payload = json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                message="The official vector provider returned invalid GeoJSON",
                status_code=502,
            ) from exc
        if (
            not isinstance(payload, dict)
            or "error" in payload
            or (not json_listing and payload.get("type") != "FeatureCollection")
        ):
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                message="The official vector provider returned an invalid response",
                status_code=502,
            )
        return payload, hashlib.sha256(content).hexdigest(), len(content)

    @staticmethod
    def _read_wfs_hits(content: bytes) -> dict[str, int]:
        try:
            document = content.decode("utf-8")
            if "<!DOCTYPE" in document.upper() or "<!ENTITY" in document.upper():
                raise ValueError("WFS hits must not declare XML entities")
            root = ElementTree.fromstring(document)
            count_attributes = {
                "{http://www.opengis.net/wfs}FeatureCollection": "numberOfFeatures",
                "{http://www.opengis.net/wfs/2.0}FeatureCollection": "numberMatched",
            }
            count = int(root.attrib[count_attributes[root.tag]])
            if count < 0:
                raise ValueError("Invalid WFS FeatureCollection hits count")
        except (ElementTree.ParseError, KeyError, ValueError) as exc:
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                message="The Brussels WFS did not return an exact feature count",
                status_code=502,
            ) from exc
        return {"numberMatched": count}

    @staticmethod
    def _brussels_wfs_url(
        product: OfficialVectorProduct, metric_bbox: tuple[float, ...], count: int | None = None,
    ) -> str:
        query = {
            "service": "WFS",
            "version": "1.1.0",
            "request": "GetFeature",
            "typeName": product.collection,
            "srsName": "EPSG:31370",
            "bbox": ",".join(f"{value:.3f}" for value in metric_bbox) + ",EPSG:31370",
        }
        if count is None:
            query["resultType"] = "hits"
        else:
            query.update(maxFeatures=str(count), outputFormat="GeoJSON", sortBy=product.identity_field or "")
        return f"{_BRUSSELS_ENVIRONMENT_ENDPOINTS[product.endpoint_kind]}?{urlencode(query)}"

    @staticmethod
    def _brussels_tiles(
        product: OfficialVectorProduct,
        bounds: tuple[float, ...],
        matched: int,
        settings: Settings,
        opener: Callable[..., Any] | None,
        request_urls: list[str],
        response_hashes: list[str],
        total_bytes: int,
    ) -> tuple[list[tuple[tuple[float, ...], int]], int]:
        """Split a Brussels WFS selection until every part fits one request.

        The Leefmilieu Brussel services answer one bounded GetFeature request
        without paging. A rectangle whose verified hits exceed that request is
        divided into quadrants, each counted again; features on a seam are
        requested in both parts and kept once by their identity.
        """
        limit = min(settings.official_vector_page_size, settings.official_vector_max_features, 1000)
        pending: list[tuple[tuple[float, ...], int, int]] = [(tuple(bounds), matched, 0)]
        tiles: list[tuple[tuple[float, ...], int]] = []
        while pending:
            tile_bounds, count, depth = pending.pop(0)
            if count == 0:
                continue
            if count <= limit:
                tiles.append((tile_bounds, count))
                continue
            if depth >= _BRUSSELS_MAX_SPLIT_DEPTH:
                raise AppError(
                    code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                    message="The Brussels selection exceeds the verified single-request feature limit",
                    details={"max_features_per_request": limit},
                    status_code=422,
                )
            min_x, min_y, max_x, max_y = tile_bounds
            mid_x, mid_y = (min_x + max_x) / 2, (min_y + max_y) / 2
            quadrant_counts: list[tuple[tuple[float, ...], int]] = []
            for quadrant in (
                (min_x, min_y, mid_x, mid_y), (mid_x, min_y, max_x, mid_y),
                (min_x, mid_y, mid_x, max_y), (mid_x, mid_y, max_x, max_y),
            ):
                if len(request_urls) >= settings.official_vector_max_pages:
                    raise AppError(
                        code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                        message="Official vector acquisition exceeded the configured page limit",
                        status_code=422,
                    )
                url = OfficialVectorAcquisitionService._brussels_wfs_url(product, quadrant)
                OfficialVectorAcquisitionService._validate_page_url(url, product, settings)
                listing, listing_hash, size = OfficialVectorAcquisitionService._read_page(
                    url, settings, opener, json_listing=False, hits_listing=True,
                )
                request_urls.append(url)
                response_hashes.append(listing_hash)
                total_bytes += size
                if total_bytes > settings.official_vector_max_total_response_mb * 1024 * 1024:
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_RESPONSE_TOO_LARGE",
                        message="The complete official vector response exceeded the configured transfer limit",
                        status_code=502,
                    )
                quadrant_counts.append((quadrant, listing["numberMatched"]))
            # When no quadrant holds fewer features than its parent, the
            # features span the whole rectangle and splitting cannot help.
            if all(quadrant_count >= count for _, quadrant_count in quadrant_counts):
                raise AppError(
                    code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                    message="The Brussels selection exceeds the verified single-request feature limit",
                    details={"max_features_per_request": limit},
                    status_code=422,
                )
            pending.extend((quadrant, quadrant_count, depth + 1) for quadrant, quadrant_count in quadrant_counts)
        return tiles, total_bytes

    @staticmethod
    def _nature_url(
        settings: Settings,
        metric_bbox: tuple[float, ...],
        after: int | None = None,
        up_to: int | None = None,
        *,
        hits: bool = False,
    ) -> str:
        """A page of the BWK map: an exact window, by key instead of by offset.

        The ``bbox`` filter of the service is approximate, and which objects
        outside the window it adds differs per request. Pages by offset then
        skip objects inside the window (81 of 4,867 for 8 x 8 km, measured on
        2026-12-24). ``INTERSECTS`` always selects the same objects, so pages
        after the last UIDN are complete and a count can prove it. ``hits``
        asks only for that count.
        """

        # A metre of margin for the rounding between coordinate systems.
        min_x, min_y, max_x, max_y = metric_bbox
        west, south, east, north = (
            f"{value:.2f}" for value in (min_x - 1, min_y - 1, max_x + 1, max_y + 1)
        )
        ring = f"{west} {south},{east} {south},{east} {north},{west} {north},{west} {south}"
        conditions = [f"INTERSECTS(SHAPE,POLYGON(({ring})))"]
        if after is not None:
            conditions.append(f"UIDN > {after}")
        if up_to is not None:
            conditions.append(f"UIDN <= {up_to}")
        query = urlencode(
            {
                "service": "WFS",
                "version": "2.0.0",
                "request": "GetFeature",
                "typeNames": "BWK:Bwkhab",
                "srsName": "EPSG:4326",
                "cql_filter": " AND ".join(conditions),
                **(
                    {"resultType": "hits"}
                    if hits
                    else {
                        "count": settings.official_vector_page_size,
                        "sortBy": "UIDN",
                        "outputFormat": "application/json",
                    }
                ),
            }
        )
        return f"{settings.bwk_wfs_url.rstrip('?')}?{query}"

    @staticmethod
    def _nature_count_ranges(
        pages: list[tuple[int, int]], page_size: int
    ) -> list[tuple[int | None, int | None, int]]:
        """Key ranges ``(after, up to, objects read)`` to count at the source.

        The service counts no further than 10,000, so each range holds at most
        9,000 objects. The last range is open, which also proves that nothing
        follows the last page.
        """

        step = max(1, 9000 // page_size)
        ranges: list[tuple[int | None, int | None, int]] = []
        after = None
        for start in range(0, max(1, len(pages)), step):
            block = pages[start : start + step]
            last = start + step >= len(pages)
            ranges.append((after, None if last else block[-1][1], sum(count for count, _ in block)))
            after = block[-1][1] if block else None
        return ranges

    @staticmethod
    def _soil_url(settings: Settings, metric_bbox: tuple[float, ...], start_index: int) -> str:
        query = urlencode(
            {
                "service": "WFS",
                "version": "2.0.0",
                "request": "GetFeature",
                "typeNames": "bodemkaart:bodemtypes",
                "srsName": "EPSG:4326",
                "bbox": ",".join(f"{value:.3f}" for value in metric_bbox) + ",EPSG:31370",
                "count": settings.official_vector_page_size,
                "startIndex": start_index,
                "sortBy": "gid",
                "outputFormat": "application/json",
            }
        )
        return f"{settings.dov_soil_wfs_url.rstrip('?')}?{query}"

    @staticmethod
    def _arcgis_query_endpoint(product: OfficialVectorProduct, settings: Settings) -> str:
        if product.endpoint_kind == "spw_flood_arcgis":
            base = settings.spw_flood_hazard_mapserver_url
        else:
            base = _ARCGIS_THEMATIC_ENDPOINTS.get(product.endpoint_kind, settings.spw_picc_mapserver_url)
        return f"{base.rstrip('/')}/{product.collection}/query"

    @staticmethod
    def _spw_url(
        settings: Settings,
        product: OfficialVectorProduct,
        bbox_values: tuple[float, ...],
        start_index: int,
        *,
        count_only: bool = False,
    ) -> str:
        habitat_inventory = product.endpoint_kind == "spw_natura_habitats"
        if habitat_inventory:
            bbox_values = _TO_LAMBERT2008.transform_bounds(*bbox_values)
        query = urlencode(
            {
                "where": "1=1",
                "geometry": ",".join(f"{value:.8f}" for value in bbox_values),
                "geometryType": "esriGeometryEnvelope",
                "inSR": "3812" if habitat_inventory else "4326",
                "spatialRel": "esriSpatialRelIntersects",
                **({"returnCountOnly": "true", "f": "json"} if count_only else {
                    "outSR": "4326",
                    "outFields": "*",
                    "returnGeometry": "true",
                    "returnZ": "false",
                    "returnM": "false",
                    "resultOffset": start_index,
                    "resultRecordCount": min(settings.official_vector_page_size, 2000),
                    "orderByFields": "ID_UNIQUE" if habitat_inventory else "OBJECTID",
                    "f": "geojson",
                }),
            }
        )
        return f"{OfficialVectorAcquisitionService._arcgis_query_endpoint(product, settings)}?{query}"

    @staticmethod
    def _arcgis_exact_count(payload: dict[str, Any]) -> int:
        count = payload.get("count")
        if type(count) is not int or count < 0 or payload.get("exceededTransferLimit", False) is not False:
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                message="The official ArcGIS provider did not return an exact feature count",
                status_code=502,
            )
        return count

    @staticmethod
    def _precheck_arcgis_volume(
        product: OfficialVectorProduct,
        settings: Settings,
        scope_wgs84: Any,
        opener: Callable[..., Any] | None,
        request_urls: list[str],
        response_hashes: list[str],
    ) -> tuple[int, int]:
        """Refuse an ArcGIS selection that cannot fit before paging through it.

        A dense partition used to page until the feature or page limit and
        only then fail, so the scheduler split it after minutes of discarded
        downloads (548 s for one PICC building partition around Charleroi).
        One bounded count answers the same question first. A count that
        understates only leaves the paging limits in charge, as before. The
        count request is recorded with the other requests and is compared
        with the pages afterwards. Returns the count and the response size for
        the transfer budget.
        """

        count_url = OfficialVectorAcquisitionService._spw_url(
            settings, product, scope_wgs84.bounds, 0, count_only=True,
        )
        OfficialVectorAcquisitionService._validate_page_url(count_url, product, settings)
        listing, listing_hash, size = OfficialVectorAcquisitionService._read_page(
            count_url, settings, opener, json_listing=True,
        )
        request_urls.append(count_url)
        response_hashes.append(listing_hash)
        count = OfficialVectorAcquisitionService._arcgis_exact_count(listing)
        page_size = min(settings.official_vector_page_size, 2000)
        if (
            count > settings.official_vector_max_features
            or math.ceil(count / page_size) + len(request_urls) > settings.official_vector_max_pages
        ):
            raise AppError(
                code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                message="The selection exceeds the configured feature or page limit; draw a smaller rectangle",
                details={"source_count": count, "max_features": settings.official_vector_max_features},
                status_code=422,
            )
        return count, size

    @staticmethod
    def _arcgis_ids_url(product: OfficialVectorProduct, bbox: tuple[float, ...], settings: Settings) -> str:
        query = urlencode({
            "where": "1=1",
            "geometry": ",".join(f"{value:.8f}" for value in bbox),
            "geometryType": "esriGeometryEnvelope",
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "returnIdsOnly": "true",
            "f": "json",
        })
        return f"{OfficialVectorAcquisitionService._arcgis_query_endpoint(product, settings)}?{query}"

    @staticmethod
    def _arcgis_object_ids(payload: dict[str, Any]) -> list[int]:
        object_ids = payload.get("objectIds")
        if "objectIds" in payload and object_ids is None:
            object_ids = []
        if (
            payload.get("objectIdFieldName") != "OBJECTID"
            or not isinstance(object_ids, list)
            or any(type(object_id) is not int or object_id <= 0 for object_id in object_ids)
            or len(object_ids) != len(set(object_ids))
            or payload.get("exceededTransferLimit") is True
        ):
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                message="The official ArcGIS provider did not return a complete, unique OBJECTID list",
                status_code=502,
            )
        return object_ids

    @staticmethod
    def _arcgis_page_ids(source_features: list) -> list[int]:
        """The OBJECTIDs of a page, needed to prove that paging was complete."""

        object_ids = []
        for feature in source_features:
            properties = feature.get("properties") if isinstance(feature, dict) else None
            object_id = properties.get("OBJECTID") if isinstance(properties, dict) else None
            if type(object_id) is not int:
                raise AppError(
                    code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                    message="An ArcGIS feature has no OBJECTID, so the completeness of the pages cannot be verified",
                    status_code=502,
                )
            object_ids.append(object_id)
        return object_ids

    @staticmethod
    def _arcgis_id_pages(
        product: OfficialVectorProduct, settings: Settings, payload: dict[str, Any],
    ) -> Iterator[tuple[str, list[int]]]:
        object_ids = OfficialVectorAcquisitionService._arcgis_object_ids(payload)
        batch_size = min(settings.official_vector_page_size, 150)
        if (
            len(object_ids) > settings.official_vector_max_features
            or math.ceil(len(object_ids) / batch_size) + 1 > settings.official_vector_max_pages
        ):
            raise AppError(
                code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                message="The selection exceeds the configured feature or page limit; draw a smaller rectangle",
                status_code=422,
            )
        object_ids = sorted(object_ids)
        base = OfficialVectorAcquisitionService._arcgis_query_endpoint(product, settings)
        for start_index in range(0, len(object_ids), batch_size):
            batch = object_ids[start_index : start_index + batch_size]
            query = urlencode({
                "objectIds": ",".join(map(str, batch)),
                "outSR": "4326",
                "outFields": "*",
                "returnGeometry": "true",
                "returnZ": "false",
                "returnM": "false",
                "orderByFields": "OBJECTID",
                "f": "geojson",
            })
            yield f"{base}?{query}", batch

    @staticmethod
    def _verified_arcgis_id_page(
        product: OfficialVectorProduct,
        source_features: list,
        requested_ids: list[int],
        seen_identities: set[str],
    ) -> list[dict[str, Any]]:
        actual_ids = []
        for feature in source_features:
            properties = feature.get("properties") if isinstance(feature, dict) else None
            stable_identity = (
                properties.get(product.identity_field or "OBJECTID") if isinstance(properties, dict) else None
            )
            if (
                not isinstance(properties, dict)
                or type(properties.get("OBJECTID")) is not int
                or not isinstance(stable_identity, (str, int))
                or isinstance(stable_identity, bool)
                or not str(stable_identity).strip()
                or (
                    product.endpoint_kind == "spw_sigec"
                    and str(properties.get("CAMPAGNE")) != product.source_version
                )
            ):
                raise AppError(
                    code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                    message="An ArcGIS feature is missing its expected source identity or edition",
                    status_code=502,
                )
            identity = str(stable_identity).strip()
            if identity in seen_identities:
                raise AppError(
                    code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                    message="The official ArcGIS provider returned a duplicate stable feature identity",
                    status_code=502,
                )
            seen_identities.add(identity)
            actual_ids.append(properties["OBJECTID"])
        if sorted(actual_ids) != requested_ids:
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                message="The official ArcGIS provider did not return exactly the requested OBJECTIDs",
                status_code=502,
            )
        return sorted(source_features, key=lambda feature: feature["properties"]["OBJECTID"])

    @staticmethod
    def _urbis_url(
        settings: Settings,
        product: OfficialVectorProduct,
        metric_bbox: tuple[float, ...],
        start_index: int,
        *,
        hits: bool = False,
    ) -> str:
        bounds = ",".join(f"{value:.3f}" for value in metric_bbox)
        query: dict[str, str | int] = {
            "service": "WFS",
            "version": "2.0.0",
            "request": "GetFeature",
            "typeNames": product.collection,
            "srsName": "EPSG:31370",
        }
        if product.property_filter:
            # Class names and values come from the fixed UrbIS product definitions.
            clauses = [f"BBOX(geom,{bounds},'EPSG:31370')"]
            for name, classes in product.property_filter.items():
                values = ",".join(f"'{value}'" for value in classes)
                clauses.append(f"{name} IN ({values})")
            query["CQL_FILTER"] = " AND ".join(clauses)
        else:
            query["bbox"] = bounds + ",EPSG:31370"
        if hits:
            query["resultType"] = "hits"
        else:
            query.update(
                count=settings.official_vector_page_size, startIndex=start_index,
                sortBy=product.identity_field or "INSPIRE_ID", outputFormat="application/json",
            )
        return f"{settings.urbis_wfs_url.rstrip('?')}?{urlencode(query)}"

    @staticmethod
    def _page_url(
        product: OfficialVectorProduct,
        settings: Settings,
        scope_wgs84: Any,
        scope_metric: Any,
        start_index: int,
    ) -> str:
        if product.endpoint_kind == "bwk_wfs":
            return OfficialVectorAcquisitionService._nature_url(settings, tuple(scope_metric.bounds))
        if product.endpoint_kind == "dov_wfs":
            return OfficialVectorAcquisitionService._soil_url(
                settings,
                tuple(scope_metric.bounds),
                start_index,
            )
        if product.endpoint_kind in _ARCGIS_ENDPOINT_KINDS:
            return OfficialVectorAcquisitionService._spw_url(
                settings,
                product,
                tuple(scope_wgs84.bounds),
                start_index,
            )
        if product.endpoint_kind == "urbis_wfs":
            return OfficialVectorAcquisitionService._urbis_url(
                settings,
                product,
                tuple(scope_metric.bounds),
                start_index,
            )
        raise AppError(
            code="OFFICIAL_VECTOR_PRODUCT_NOT_SUPPORTED",
            message="The official vector product has no governed acquisition adapter",
            status_code=422,
        )

    @staticmethod
    def _validate_page_url(
        url: str,
        product: OfficialVectorProduct,
        settings: Settings,
    ) -> None:
        parsed = urlparse(url)
        configured_url = {
            "bwk_wfs": settings.bwk_wfs_url,
            "dov_wfs": settings.dov_soil_wfs_url,
            "spw_arcgis": settings.spw_picc_mapserver_url,
            "spw_flood_arcgis": settings.spw_flood_hazard_mapserver_url,
            "urbis_wfs": settings.urbis_wfs_url,
            **_ARCGIS_THEMATIC_ENDPOINTS,
            **_BRUSSELS_ENVIRONMENT_ENDPOINTS,
        }.get(product.endpoint_kind)
        if configured_url is None:
            raise AppError(
                code="OFFICIAL_VECTOR_PRODUCT_NOT_SUPPORTED",
                message="The official vector product has no configured endpoint",
                status_code=422,
            )
        base = urlparse(configured_url)
        expected_path = (
            f"{base.path.rstrip('/')}/{product.collection}/query"
            if product.endpoint_kind in _ARCGIS_ENDPOINT_KINDS
            else base.path
        )
        if (
            parsed.scheme != "https"
            or base.scheme != "https"
            or parsed.netloc.casefold() != base.netloc.casefold()
            or parsed.path != expected_path
            or parsed.username
            or parsed.password
            or parsed.fragment
        ):
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INVALID_PAGINATION",
                message="The official vector request escaped the governed HTTPS endpoint",
                status_code=502,
            )

    @staticmethod
    def _habitat_breakdown(properties: dict[str, Any]) -> tuple[list[dict[str, Any]], float, float, float]:
        entries: list[dict[str, Any]] = []
        natura_share = regional_share = uncertain_share = 0.0
        for index in range(1, 6):
            code = str(properties.get(f"HAB{index}") or "").strip()
            if not code:
                continue
            raw_share = properties.get(f"PHAB{index}")
            try:
                share = max(0.0, min(100.0, float(raw_share or 0)))
            except (TypeError, ValueError):
                share = 0.0
            entries.append({"code": code, "share_percent": share})
            lowered = code.lower()
            if re.match(r"^\d", code):
                natura_share += share
            elif lowered.startswith("rbb"):
                regional_share += share
            elif lowered.startswith("ohab"):
                uncertain_share += share
        if str(properties.get("HABLEGENDE") or "").strip().lower() == "ohab" and uncertain_share <= 0:
            uncertain_share = 100.0
        return entries, min(100.0, natura_share), min(100.0, regional_share), min(100.0, uncertain_share)

    @staticmethod
    def _normalize_regional_feature(
        product: OfficialVectorProduct,
        feature: dict[str, Any],
        scope_metric: Any,
        coverage_scope: str,
    ) -> dict[str, Any] | None:
        raw = dict(feature.get("properties") or {})
        if product.property_filter and any(
            str(raw.get(property_name) or "") not in allowed_values
            for property_name, allowed_values in product.property_filter.items()
        ):
            return None
        dimension = 2 if any("Polygon" in item for item in product.geometry_types) else 1
        try:
            source_geometry = _source_shape(feature.get("geometry"))
        except Exception as exc:
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INVALID_GEOMETRY",
                message=f"{product.display_name} returned invalid geometry",
                status_code=502,
            ) from exc
        if product.response_crs == "EPSG:31370":
            source_metric = OfficialVectorAcquisitionService._dimensional(
                source_geometry,
                dimension,
            )
        else:
            source_wgs84 = OfficialVectorAcquisitionService._dimensional(
                source_geometry,
                dimension,
            )
            source_metric = (
                OfficialVectorAcquisitionService._dimensional(
                    transform(_TO_LAMBERT72.transform, source_wgs84),
                    dimension,
                )
                if source_wgs84 is not None
                else None
            )
        if source_metric is None or not source_metric.intersects(scope_metric):
            return None
        clipped_metric = OfficialVectorAcquisitionService._dimensional(
            source_metric.intersection(scope_metric),
            dimension,
        )
        if clipped_metric is None:
            return None
        clipped_wgs84 = OfficialVectorAcquisitionService._dimensional(
            transform(_TO_WGS84.transform, clipped_metric),
            dimension,
        )
        if clipped_wgs84 is None:
            return None
        return OfficialVectorAcquisitionService._finish_regional_feature(
            product,
            feature,
            raw,
            covered=scope_metric.covers(source_metric),
            dimension=dimension,
            clipped_metric=clipped_metric,
            clipped_wgs84=clipped_wgs84,
            coverage_scope=coverage_scope,
        )

    @staticmethod
    def source_feature_id(product: OfficialVectorProduct, feature: dict[str, Any]) -> str:
        """The official identity of a source feature, prefixed with its collection."""

        raw = feature.get("properties") or {}
        identity = raw.get(product.identity_field or "") or feature.get("id") or raw.get("OBJECTID")
        if identity in (None, ""):
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                message=f"{product.display_name} returned a feature without an official identity",
                status_code=502,
            )
        return f"{product.collection}:{str(identity).strip() if product.identity_manifest else identity}"

    @staticmethod
    def _finish_regional_feature(
        product: OfficialVectorProduct,
        feature: dict[str, Any],
        raw: dict[str, Any],
        *,
        covered: bool,
        dimension: int,
        clipped_metric: Any,
        clipped_wgs84: Any,
        coverage_scope: str,
    ) -> dict[str, Any]:
        feature_id = OfficialVectorAcquisitionService.source_feature_id(product, feature)
        properties = {
            **raw,
            "source_name": product.source_name,
            "source_collection": product.collection,
            "source_feature_id": feature_id,
            "reference_layer_name": product.reference_layer_name,
            "theme": product.theme,
            "authority_level": product.authority_level,
            "coverage_scope": coverage_scope,
            "coverage_zones": list(product.coverage_zones),
            "source_version": product.source_version,
            "attribution": product.attribution,
            "geometry_clipped_to_selection": not covered,
        }
        if dimension == 2:
            properties["clipped_area_ha"] = round(float(clipped_metric.area) / 10_000.0, 8)
        else:
            properties["clipped_length_km"] = round(float(clipped_metric.length) / 1_000.0, 8)
        if product.endpoint_kind == "spw_sigec":
            properties.update({
                "crop_class": raw.get("CROP"),
                "crop_class_id": raw.get("CROP_ID"),
                "crop_code": raw.get("CULT_CODE"),
                "crop_label": raw.get("CULT_NOM"),
            })
        elif product.endpoint_kind == "brussels_green_wfs":
            evaluation = str(raw.get("eval_new") or "").strip().lower()
            properties.update({
                "bwk_evaluation_code": evaluation or None,
                "bwk_evaluation_label": OfficialVectorAcquisitionService._BWK_EVALUATION_LABELS.get(evaluation),
            })
        elif product.endpoint_kind == "brussels_soil_wfs":
            properties.update({
                "soil_quality_index": raw.get("iqsb_ibkb"),
                "soil_quality_class": raw.get("iqsb_ibkb_cat"),
            })
        elif product.endpoint_kind == "brussels_profiles_wfs":
            fiche = properties.pop("fiche", None)
            if isinstance(fiche, str):
                document = re.search(
                    r"""href=["'](https://app\.bruxellesenvironnement\.be/geodata/water/atlas/[A-Za-z0-9_-]+\.pdf)["']""",
                    fiche,
                    re.IGNORECASE,
                )
                if document:
                    properties["profile_pdf_url"] = document.group(1)
            z_min, z_max = raw.get("z_min"), raw.get("z_max")
            valid_heights = all(
                isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)
                for value in (z_min, z_max)
            )
            if not valid_heights or z_min > z_max:
                properties.pop("z_min", None)
                properties.pop("z_max", None)
        return {
            "type": "Feature",
            "id": feature_id,
            "geometry": mapping(clipped_wgs84),
            "properties": properties,
        }

    @staticmethod
    def _normalize_page(
        product: OfficialVectorProduct,
        features: list[Any],
        scope_metric: Any,
        coverage_scope: str,
        proven_outside: list[int] | None = None,
        checks: list[Any] | None = None,
    ) -> list[dict[str, Any] | None]:
        """Normalise one page of features, in feature order.

        When ``proven_outside`` is given, one entry is appended per feature
        that provably does not belong to the selection: excluded by the
        product's property filter, or a valid or repaired geometry that does
        not intersect the selection. Features dropped for any other reason are
        not counted.

        Equivalent to ``_normalize_feature`` per feature. The page is
        reprojected with one pyproj call, tested against the selection and
        clipped in bulk; polygons that need repair are repaired once and then
        join the others. Features that do not parse, have a Z or cannot be
        repaired take the per-feature path, which also raises its errors in
        feature order.

        ``checks`` holds the result of ``checked_geometries`` per feature.
        """

        regional = OfficialVectorAcquisitionService._is_regional(product)
        results: list[dict[str, Any] | None] = [None] * len(features)
        dimension = OfficialVectorAcquisitionService._page_dimension(product)
        already_metric = regional and product.response_crs == "EPSG:31370"
        candidates: list[int] = []
        raws: dict[int, dict[str, Any]] = {}
        parsed: list[Any] = []
        for position, feature in enumerate(features):
            if not isinstance(feature, dict):
                continue
            raw = dict(feature.get("properties") or {})
            if regional and product.property_filter and any(
                str(raw.get(property_name) or "") not in allowed_values
                for property_name, allowed_values in product.property_filter.items()
            ):
                if proven_outside is not None:
                    proven_outside.append(position)
                continue
            try:
                geometry = _source_shape(feature.get("geometry"))
            except Exception:
                geometry = None
            candidates.append(position)
            raws[position] = raw
            parsed.append(geometry)

        count = len(candidates)
        geometries = np.empty(count, dtype=object)
        geometries[:] = parsed
        metric, fast, _ = OfficialVectorAcquisitionService._metric_geometries(
            geometries,
            dimension,
            already_metric=already_metric,
            checks=None if checks is None else [checks[position] for position in candidates],
            scope_metric=scope_metric,
        )
        shapely.prepare(scope_metric)
        hits = np.zeros(count, dtype=bool)
        inside = np.zeros(count, dtype=bool)
        hits[fast] = shapely.intersects(scope_metric, metric[fast])
        inside[hits] = shapely.covers(scope_metric, metric[hits])
        # A feature wholly inside needs no clipping. One crossing the edge is
        # clipped once; when the cut is a valid geometry of the product's
        # dimension it is kept as it is.
        clipped = np.empty(count, dtype=object)
        clipped[inside] = metric[inside]
        crossing = hits & ~inside
        if crossing.any():
            clipped[crossing] = shapely.intersection(metric[crossing], scope_metric)
            crossing[crossing] &= np.isin(shapely.get_type_id(clipped[crossing]), _FAST_TYPE_IDS[dimension])
            crossing[crossing] &= ~shapely.is_empty(clipped[crossing])
            crossing[crossing] &= shapely.is_valid(clipped[crossing])
            if dimension == 2:
                crossing[crossing] &= shapely.area(clipped[crossing]) > 0
        kept = inside | crossing
        back = np.empty(count, dtype=object)
        if kept.any():
            back[kept] = shapely.transform(clipped[kept], _BULK_TO_WGS84)
            kept[kept] &= shapely.is_valid(back[kept]) & ~shapely.is_empty(back[kept])
        # A cut that is not clean (it also holds points or lines, or lost its
        # validity in WGS84) is repaired from here, not from the source again.
        for slot in np.flatnonzero(hits & ~kept):
            clipped[slot] = OfficialVectorAcquisitionService._dimensional(clipped[slot], dimension)
            if clipped[slot] is None or (dimension == 2 and clipped[slot].area <= 0):
                continue
            back[slot] = OfficialVectorAcquisitionService._dimensional(
                shapely.transform(clipped[slot], _BULK_TO_WGS84), dimension
            )
            kept[slot] = back[slot] is not None
        # A fast feature that missed the selection is dropped, a kept one is
        # finished here, one without a usable cut only touches the selection,
        # and everything else takes the per-feature path.
        for slot, position in enumerate(candidates):
            feature = features[position]
            if fast[slot] and not hits[slot]:
                if proven_outside is not None:
                    proven_outside.append(position)
                continue
            if fast[slot] and not kept[slot]:
                continue
            if kept[slot] and regional:
                results[position] = OfficialVectorAcquisitionService._finish_regional_feature(
                    product,
                    feature,
                    raws[position],
                    covered=bool(inside[slot]),
                    dimension=dimension,
                    clipped_metric=clipped[slot],
                    clipped_wgs84=back[slot],
                    coverage_scope=coverage_scope,
                )
            elif kept[slot]:
                results[position] = OfficialVectorAcquisitionService._finish_polygonal_feature(
                    product,
                    feature,
                    covered=bool(inside[slot]),
                    clipped_metric=clipped[slot],
                    clipped_wgs84=back[slot],
                    coverage_scope=coverage_scope,
                )
            else:
                results[position] = OfficialVectorAcquisitionService._normalize_feature(
                    product, feature, scope_metric, coverage_scope
                )
                if (
                    results[position] is None
                    and proven_outside is not None
                    and (
                        OfficialVectorAcquisitionService._envelope_misses_scope(
                            parsed[slot], scope_metric, already_metric=already_metric
                        )
                        or (
                            not regional
                            and OfficialVectorAcquisitionService._repaired_polygon_misses_scope(parsed[slot], scope_metric)
                        )
                    )
                ):
                    proven_outside.append(position)
        return results

    @staticmethod
    def _repaired_polygon_misses_scope(geometry: Any, scope_metric: Any) -> bool:
        """Whether a polygonal feature, after the same repair the per-feature
        path applies, is a non-empty area that does not touch the selection.

        A provider polygon can be invalid (for example self-intersecting) while
        its bounding box still overlaps the selection. Repair keeps all of its
        linework, so a repaired area that misses the selection proves the
        feature lies outside it. A geometry that cannot be repaired proves
        nothing.
        """
        if geometry is None:
            return False
        try:
            source = OfficialVectorAcquisitionService._polygonal(geometry)
            if source is None:
                return False
            metric = OfficialVectorAcquisitionService._polygonal(transform(_TO_LAMBERT72.transform, source))
        except Exception:
            return False
        return metric is not None and not metric.is_empty and metric.area > 0 and not metric.intersects(scope_metric)

    @staticmethod
    def _envelope_misses_scope(geometry: Any, scope_metric: Any, *, already_metric: bool) -> bool:
        """Whether a geometry, valid or not, provably lies outside the selection.

        Every part of a feature lies inside the bounding box of its
        coordinates, also when the geometry itself is invalid. When that box,
        taken in Lambert 72, does not touch the selection, the feature cannot
        belong to it. A missing or empty geometry proves nothing.
        """
        if geometry is None or shapely.is_empty(geometry):
            return False
        try:
            metric = geometry if already_metric else shapely.transform(geometry, _BULK_TO_LAMBERT72)
            bounds = shapely.bounds(metric)
        except Exception:
            return False
        if not np.all(np.isfinite(bounds)):
            return False
        return not shapely.box(*bounds).intersects(scope_metric)

    @staticmethod
    def _normalize_feature(
        product: OfficialVectorProduct,
        feature: dict[str, Any],
        scope_metric: Any,
        coverage_scope: str,
    ) -> dict[str, Any] | None:
        if OfficialVectorAcquisitionService._is_regional(product):
            return OfficialVectorAcquisitionService._normalize_regional_feature(
                product,
                feature,
                scope_metric,
                coverage_scope,
            )
        try:
            source_wgs84 = OfficialVectorAcquisitionService._polygonal(shape(feature.get("geometry")))
        except Exception as exc:
            raise AppError(
                code="OFFICIAL_VECTOR_PROVIDER_INVALID_GEOMETRY",
                message=f"{product.display_name} returned invalid geometry",
                status_code=502,
            ) from exc
        if source_wgs84 is None:
            return None
        source_metric = OfficialVectorAcquisitionService._polygonal(
            transform(_TO_LAMBERT72.transform, source_wgs84)
        )
        if source_metric is None or not source_metric.intersects(scope_metric):
            return None
        clipped_metric = OfficialVectorAcquisitionService._polygonal(source_metric.intersection(scope_metric))
        if clipped_metric is None or clipped_metric.area <= 0:
            return None
        clipped_wgs84 = OfficialVectorAcquisitionService._polygonal(
            transform(_TO_WGS84.transform, clipped_metric)
        )
        if clipped_wgs84 is None:
            return None
        return OfficialVectorAcquisitionService._finish_polygonal_feature(
            product,
            feature,
            covered=scope_metric.covers(source_metric),
            clipped_metric=clipped_metric,
            clipped_wgs84=clipped_wgs84,
            coverage_scope=coverage_scope,
        )

    @staticmethod
    def _finish_polygonal_feature(
        product: OfficialVectorProduct,
        feature: dict[str, Any],
        *,
        covered: bool,
        clipped_metric: Any,
        clipped_wgs84: Any,
        coverage_scope: str,
    ) -> dict[str, Any]:
        raw = dict(feature.get("properties") or {})
        if product.theme == "nature_value":
            raw_id = str(feature.get("id") or raw.get("UIDN") or raw.get("OIDN") or "").strip()
            if not raw_id:
                raw_id = hashlib.sha256(json.dumps(feature.get("geometry"), sort_keys=True).encode()).hexdigest()
            feature_id = f"BWK:Bwkhab:{raw.get('UIDN') or raw_id}"
            evaluation = str(raw.get("EVAL") or "").strip().lower()
            habitats, natura_share, regional_share, uncertain_share = (
                OfficialVectorAcquisitionService._habitat_breakdown(raw)
            )
            area_ha = float(clipped_metric.area) / 10_000.0
            properties = {
                **raw,
                "source_name": product.source_name,
                "source_collection": product.collection,
                "source_feature_id": feature_id,
                "reference_layer_name": product.reference_layer_name,
                "theme": product.theme,
                "authority_level": product.authority_level,
                "coverage_scope": coverage_scope,
                "source_version": product.source_version,
                "attribution": product.attribution,
                "bwk_evaluation_code": evaluation or "unknown",
                "bwk_evaluation_label": OfficialVectorAcquisitionService._BWK_EVALUATION_LABELS.get(
                    evaluation, "Onbekende of ontbrekende BWK-waardering"
                ),
                "bwk_label": str(raw.get("BWKLABEL") or "").strip(),
                "bwk_units": ", ".join(
                    str(raw.get(f"EENH{index}") or "").strip()
                    for index in range(1, 9)
                    if str(raw.get(f"EENH{index}") or "").strip()
                ),
                "habitat_entries": habitats,
                "clipped_area_ha": round(area_ha, 8),
                "natura2000_share_percent": natura_share,
                "regional_biotope_share_percent": regional_share,
                "uncertain_habitat_share_percent": uncertain_share,
                "natura2000_area_ha": round(area_ha * natura_share / 100.0, 8),
                "regional_biotope_area_ha": round(area_ha * regional_share / 100.0, 8),
                "uncertain_habitat_area_ha": round(area_ha * uncertain_share / 100.0, 8),
                "geometry_clipped_to_selection": not covered,
            }
        else:
            gid = raw.get("gid")
            map_polygon_id = raw.get("id_kaartvlak")
            feature_id = str(feature.get("id") or f"{product.collection}:{gid or map_polygon_id}").strip()
            if not feature_id:
                raise AppError(
                    code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                    message="DOV returned a soil polygon without an official identity",
                    status_code=502,
                )
            properties = {
                **raw,
                "source_name": product.source_name,
                "source_collection": product.collection,
                "source_feature_id": feature_id,
                "source_gid": gid,
                "source_map_polygon_id": map_polygon_id,
                "reference_layer_name": product.reference_layer_name,
                "theme": product.theme,
                "authority_level": product.authority_level,
                "coverage_scope": coverage_scope,
                "source_version": product.source_version,
                "survey_period": "1949-1971",
                "soil_type_code": raw.get("Bodemtype"),
                "unified_soil_type_code": raw.get("Unibodemtype"),
                "soil_series_code": raw.get("Bodemserie"),
                "soil_series_description": raw.get("Beknopte_omschrijving_bodemserie"),
                "soil_generalized_legend": raw.get("Gegeneraliseerde_legende"),
                "soil_texture_class_code": raw.get("Textuurklasse_code"),
                "soil_texture_class": raw.get("Textuurklasse"),
                "soil_drainage_class_code": raw.get("Drainageklasse_code"),
                "soil_drainage_class": raw.get("Drainageklasse"),
                "soil_profile_group_code": raw.get("Profielontwikkelingsgroep_code"),
                "soil_profile_group": raw.get("Profielontwikkelingsgroep"),
                "soil_substrate_code": raw.get("Substraat_code"),
                "soil_substrate": raw.get("Substraat_Vlaanderen") or raw.get("Substraat_legende"),
                "soil_region": raw.get("Streek"),
                "classification_type": raw.get("Type_classificatie"),
                "soil_map_title": raw.get("Eenduidige_legende_titel"),
                "clipped_area_ha": round(float(clipped_metric.area) / 10_000.0, 8),
                "attribution": product.attribution,
                "geometry_clipped_to_selection": not covered,
                "historical_drainage_limitation": (
                    "Drainage class derives from field data collected between 1949 and 1971 and may differ today."
                ),
            }
        return {
            "type": "Feature",
            "id": feature_id,
            "geometry": mapping(clipped_wgs84),
            "properties": properties,
        }

    @staticmethod
    def _fetch_features(
        product: OfficialVectorProduct,
        scope_wgs84: Any,
        scope_metric: Any,
        coverage_scope: str,
        settings: Settings,
        opener: Callable[..., Any] | None,
        stock: StockSelection | None = None,
        raw_sink: list[dict[str, Any]] | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Fetch and clip the features of a selection.

        ``stock`` replaces the requests by objects stored earlier. With
        ``raw_sink``, the source features are appended there as received and
        nothing is clipped: that fills the stock.
        """

        if stock is not None:
            return OfficialVectorAcquisitionService._stock_features(
                product, stock, scope_metric, coverage_scope, settings,
            )
        if product.endpoint_kind == "ngi_topography":
            candidates = ngi_topography_snapshot.read_constructions(
                settings, scope_wgs84, settings.official_vector_max_features,
            )
            outside: list[int] = []
            retained = [
                feature
                for feature in OfficialVectorAcquisitionService._normalize_page(
                    product, candidates, scope_metric, coverage_scope, outside
                )
                if feature is not None
            ]
            return retained, {
                "request_urls": [ngi_topography_snapshot.DOWNLOAD_URL],
                "response_sha256": [ngi_topography_snapshot.SOURCE_SHA256],
                "response_size_bytes": 0,
                "page_count": 1,
                "candidate_feature_count": len(candidates),
                "feature_count": len(retained),
                "empty_evidence_kind": (
                    "gpkg_spatial_index"
                    if not candidates
                    else "candidates_outside_selection"
                    if not retained and len(outside) == len(candidates)
                    else None
                ),
            }
        retained: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        seen_manifest_identities: set[str] = set()
        request_urls: list[str] = []
        response_hashes: list[str] = []
        total_bytes = candidate_count = 0
        proven_outside: list[int] = []
        expected_total: int | None = None
        id_pages = None
        precount: int | None = None
        paged_object_ids: set[int] = set()
        upcoming_id_urls: list[str] = []
        requested_ids = None
        brussels_count = None
        brussels_tiles: list[tuple[tuple[float, ...], int]] = []
        brussels_tile_count = 0
        empty_evidence_kind = None
        brussels_wfs = product.endpoint_kind in _BRUSSELS_ENVIRONMENT_ENDPOINTS
        filtered_urbis = product.property_filter if product.endpoint_kind == "urbis_wfs" else None
        habitat_inventory = product.endpoint_kind == "spw_natura_habitats"
        last_habitat_id = ""
        nature_map = product.endpoint_kind == "bwk_wfs"
        nature_pages: list[tuple[int, int]] = []
        if product.identity_manifest or brussels_wfs or filtered_urbis or habitat_inventory:
            if habitat_inventory:
                listing_url = OfficialVectorAcquisitionService._spw_url(
                    settings, product, scope_wgs84.bounds, 0, count_only=True,
                )
            elif product.identity_manifest:
                listing_url = OfficialVectorAcquisitionService._arcgis_ids_url(product, scope_wgs84.bounds, settings)
            elif filtered_urbis:
                listing_url = OfficialVectorAcquisitionService._urbis_url(settings, product, scope_metric.bounds, 0, hits=True)
            else:
                listing_url = OfficialVectorAcquisitionService._brussels_wfs_url(product, scope_metric.bounds)
            OfficialVectorAcquisitionService._validate_page_url(listing_url, product, settings)
            wfs_hits = brussels_wfs or bool(filtered_urbis)
            listing, listing_hash, total_bytes = OfficialVectorAcquisitionService._read_page(
                listing_url, settings, opener, json_listing=not wfs_hits, hits_listing=wfs_hits,
            )
            request_urls.append(listing_url)
            response_hashes.append(listing_hash)
            if total_bytes > settings.official_vector_max_total_response_mb * 1024 * 1024:
                raise AppError(
                    code="OFFICIAL_VECTOR_PROVIDER_RESPONSE_TOO_LARGE",
                    message="The complete official vector response exceeded the configured transfer limit",
                    status_code=502,
                )
            if habitat_inventory:
                expected_total = OfficialVectorAcquisitionService._arcgis_exact_count(listing)
                if expected_total > settings.official_vector_max_features:
                    raise AppError(
                        code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                        message="The habitat inventory exceeds the feature limit; draw a smaller rectangle",
                        status_code=422,
                    )
                next_url = OfficialVectorAcquisitionService._spw_url(settings, product, scope_wgs84.bounds, 0)
            elif product.identity_manifest:
                manifest_pages = list(OfficialVectorAcquisitionService._arcgis_id_pages(product, settings, listing))
                upcoming_id_urls = [url for url, _ in manifest_pages]
                id_pages = iter(manifest_pages)
                next_url, requested_ids = next(id_pages, (None, None))
                # SPW flood counts can understate positive selections. For an empty
                # ID manifest we still require independent agreement from the count.
                if next_url is None and product.endpoint_kind != "spw_flood_arcgis":
                    empty_evidence_kind = "arcgis_object_ids"
            elif filtered_urbis:
                expected_total = listing["numberMatched"]
                if expected_total > settings.official_vector_max_features:
                    raise AppError(
                        code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                        message="The filtered UrbIS selection exceeds the feature limit",
                        status_code=422,
                    )
                next_url = OfficialVectorAcquisitionService._urbis_url(settings, product, scope_metric.bounds, 0)
                if expected_total == 0:
                    empty_evidence_kind = "wfs_hits"
            else:
                brussels_count = listing["numberMatched"]
                if brussels_count == 0:
                    empty_evidence_kind = "wfs_hits"
                brussels_tiles, total_bytes = OfficialVectorAcquisitionService._brussels_tiles(
                    product, scope_metric.bounds, brussels_count, settings, opener,
                    request_urls, response_hashes, total_bytes,
                )
                brussels_tile_count = len(brussels_tiles)
                next_url = None
                if brussels_tiles:
                    tile_bounds, brussels_count = brussels_tiles.pop(0)
                    next_url = OfficialVectorAcquisitionService._brussels_wfs_url(product, tile_bounds, brussels_count)
        else:
            if product.endpoint_kind in _ARCGIS_ENDPOINT_KINDS:
                precount, precount_bytes = OfficialVectorAcquisitionService._precheck_arcgis_volume(
                    product, settings, scope_wgs84, opener, request_urls, response_hashes,
                )
                total_bytes += precount_bytes
            next_url = OfficialVectorAcquisitionService._page_url(
                product, settings, scope_wgs84, scope_metric, 0,
            )
        start_index = 0
        # Pages download ahead of normalisation: the next page in general, and
        # up to ``_PREFETCH_ID_PAGES`` pages when the OBJECTID manifest already
        # fixes every page URL.
        prefetch = ThreadPoolExecutor(
            max_workers=OfficialVectorAcquisitionService._PREFETCH_ID_PAGES,
            thread_name_prefix="official-vector-prefetch",
        )
        ahead: dict[str, Future[tuple[dict[str, Any], str, int]]] = {}
        try:
            seen_pages: set[str] = set()
            while next_url:
                OfficialVectorAcquisitionService._validate_page_url(
                    next_url,
                    product,
                    settings,
                )
                if next_url in seen_pages:
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_PAGINATION_LOOP",
                        message="The official provider repeated a pagination URL",
                        status_code=502,
                    )
                if len(request_urls) >= settings.official_vector_max_pages:
                    raise AppError(
                        code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                        message="Official vector acquisition exceeded the configured page limit",
                        status_code=422,
                    )
                seen_pages.add(next_url)
                pending_page = ahead.pop(next_url, None)
                if pending_page is not None:
                    payload, response_hash, response_size = pending_page.result()
                else:
                    payload, response_hash, response_size = OfficialVectorAcquisitionService._read_page(
                        next_url, settings, opener
                    )
                request_urls.append(next_url)
                response_hashes.append(response_hash)
                total_bytes += response_size
                if total_bytes > settings.official_vector_max_total_response_mb * 1024 * 1024:
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_RESPONSE_TOO_LARGE",
                        message="The complete official vector response exceeded the configured transfer limit",
                        status_code=502,
                    )
                source_features = payload.get("features")
                if not isinstance(source_features, list):
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                        message="The official FeatureCollection has no feature list",
                        status_code=502,
                    )
                if habitat_inventory:
                    for feature in source_features:
                        properties = feature.get("properties") if isinstance(feature, dict) else None
                        identity = properties.get("ID_UNIQUE") if isinstance(properties, dict) else None
                        if not isinstance(identity, str) or not identity.strip() or identity <= last_habitat_id:
                            raise AppError(
                                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                                message="The SPW habitat inventory returned a missing, duplicated or unordered ID_UNIQUE",
                                status_code=502,
                            )
                        last_habitat_id = identity
                if nature_map and source_features:
                    last_uidn = nature_pages[-1][1] if nature_pages else None
                    for feature in source_features:
                        properties = feature.get("properties") if isinstance(feature, dict) else None
                        uidn = properties.get("UIDN") if isinstance(properties, dict) else None
                        if type(uidn) is not int or (last_uidn is not None and uidn <= last_uidn):
                            raise AppError(
                                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                                message="The BWK WFS returned a missing, duplicated or unordered UIDN",
                                status_code=502,
                            )
                        last_uidn = uidn
                    nature_pages.append((len(source_features), last_uidn))
                if requested_ids is not None:
                    source_features = OfficialVectorAcquisitionService._verified_arcgis_id_page(
                        product, source_features, requested_ids, seen_manifest_identities,
                    )
                    if payload.get("exceededTransferLimit") is True:
                        raise AppError(
                            code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                            message="The official ArcGIS provider reported a truncated OBJECTID response",
                            status_code=502,
                        )
                if brussels_count is not None:
                    if len(source_features) != brussels_count or payload.get("exceededTransferLimit") is True:
                        raise AppError(
                            code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                            message="The Brussels WFS feature response did not match the verified feature count",
                            status_code=502,
                        )
                if brussels_count is not None or (filtered_urbis and source_features):
                    crs = payload.get("crs")
                    crs_properties = crs.get("properties") if isinstance(crs, dict) else None
                    if not isinstance(crs_properties, dict) or crs_properties.get("name") not in {
                        "EPSG:31370", "urn:ogc:def:crs:EPSG::31370",
                    }:
                        raise AppError(
                            code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                            message="The Brussels WFS did not return the expected EPSG:31370 geometry",
                            status_code=502,
                        )
                    # A Brussels part is one request: identities are unique within
                    # it, while a feature on a seam also appears in the next part.
                    page_identities = set() if brussels_count is not None else seen_manifest_identities
                    for feature in source_features:
                        properties = feature.get("properties") if isinstance(feature, dict) else None
                        identity = properties.get(product.identity_field or "") if isinstance(properties, dict) else None
                        if filtered_urbis and (not isinstance(properties, dict) or any(
                            properties.get(name) not in values for name, values in filtered_urbis.items()
                        )):
                            raise AppError(
                                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                                message="The official UrbIS WFS returned an unexpected land-cover class",
                                status_code=502,
                            )
                        if (
                            not isinstance(identity, (str, int)) or isinstance(identity, bool)
                            or not str(identity).strip() or str(identity).strip() in page_identities
                        ):
                            raise AppError(
                                code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                                message="The Brussels WFS returned a missing or duplicate feature identity",
                                status_code=502,
                            )
                        page_identities.add(str(identity).strip())
                raw_matched = payload.get("numberMatched", payload.get("totalFeatures"))
                if raw_matched not in (None, "unknown"):
                    if type(raw_matched) is int and raw_matched >= 0:
                        matched = raw_matched
                    elif isinstance(raw_matched, str) and re.fullmatch(r"[0-9]{1,20}", raw_matched):
                        matched = int(raw_matched)
                    else:
                        raise AppError(
                            code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                            message="The official WFS returned an invalid numberMatched value",
                            status_code=502,
                        )
                    if brussels_count is not None:
                        if matched != brussels_count:
                            raise AppError(
                                code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                                message="The Brussels WFS feature response did not match the verified feature count",
                                status_code=502,
                            )
                    elif expected_total is None:
                        expected_total = matched
                    elif expected_total != matched:
                        raise AppError(
                            code="OFFICIAL_VECTOR_PROVIDER_UNSTABLE_PAGINATION",
                            message="The official WFS numberMatched changed during pagination",
                            status_code=502,
                        )
                returned = payload.get("numberReturned", len(source_features))
                try:
                    returned_count = int(returned)
                except (TypeError, ValueError) as exc:
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                        message="The official WFS returned an invalid numberReturned value",
                        status_code=502,
                    ) from exc
                if returned_count != len(source_features):
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_INVALID_RESPONSE",
                        message="The official WFS numberReturned does not match its feature payload",
                        status_code=502,
                    )
                start_index += returned_count
                if filtered_urbis and (type(expected_total) is not int or start_index > expected_total):
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                        message="The filtered UrbIS features disagree with the official hits count",
                        status_code=502,
                    )
                arcgis_has_more = payload.get("exceededTransferLimit") is True
                if habitat_inventory:
                    if start_index > expected_total or (not returned_count and (start_index < expected_total or arcgis_has_more)):
                        raise AppError(
                            code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                            message="The SPW habitat features disagree with the count for the native selection",
                            status_code=502,
                        )
                    # ArcGIS may mark a full final page as truncated. Probe the next
                    # offset to distinguish an exact page boundary from an undercount.
                    full_page = returned_count >= min(settings.official_vector_page_size, 2000)
                    next_url = (
                        OfficialVectorAcquisitionService._spw_url(settings, product, scope_wgs84.bounds, start_index)
                        if start_index < expected_total or full_page or arcgis_has_more else None
                    )
                    if expected_total == 0:
                        empty_evidence_kind = "arcgis_count"
                elif nature_map:
                    next_url = (
                        OfficialVectorAcquisitionService._nature_url(
                            settings, tuple(scope_metric.bounds), nature_pages[-1][1]
                        )
                        if returned_count >= settings.official_vector_page_size
                        else None
                    )
                elif brussels_count is not None:
                    next_url = None
                    if brussels_tiles:
                        tile_bounds, brussels_count = brussels_tiles.pop(0)
                        next_url = OfficialVectorAcquisitionService._brussels_wfs_url(product, tile_bounds, brussels_count)
                elif id_pages is not None:
                    next_url, requested_ids = next(id_pages, (None, None))
                elif product.endpoint_kind in _ARCGIS_ENDPOINT_KINDS:
                    if arcgis_has_more and returned_count == 0:
                        raise AppError(
                            code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                            message="The SPW provider reported more records but returned an empty page",
                            status_code=502,
                        )
                    page_ids = set(OfficialVectorAcquisitionService._arcgis_page_ids(source_features))
                    brought_new = not page_ids <= paged_object_ids
                    paged_object_ids |= page_ids
                    # The SPW server at times leaves ``exceededTransferLimit``
                    # out of a full first page: 1,000 of 18,782 buildings, and
                    # no sign of the rest. Paging therefore ends at a page that
                    # is not full once the count is reached, or at a page that
                    # brings nothing new; the check after the loop decides
                    # whether everything arrived.
                    next_url = (
                        OfficialVectorAcquisitionService._page_url(
                            product,
                            settings,
                            scope_wgs84,
                            scope_metric,
                            start_index,
                        )
                        if brought_new and (
                            arcgis_has_more
                            or returned_count >= min(settings.official_vector_page_size, 2000)
                            or start_index < precount
                        )
                        else None
                    )
                elif returned_count == 0 or (
                    expected_total is not None and start_index >= expected_total
                ) or (expected_total is None and returned_count < settings.official_vector_page_size):
                    if expected_total is not None and start_index != expected_total:
                        raise AppError(
                            code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                            message="The official WFS did not return every matched feature",
                            details={"received": start_index, "expected": expected_total},
                            status_code=502,
                        )
                    next_url = None
                else:
                    next_url = OfficialVectorAcquisitionService._page_url(
                        product,
                        settings,
                        scope_wgs84,
                        scope_metric,
                        start_index,
                    )
                # The next page downloads while this one is normalised. Only an
                # allowlisted, new URL within the page budget is requested early.
                if next_url:
                    if id_pages is not None and next_url in upcoming_id_urls:
                        position = upcoming_id_urls.index(next_url)
                        wanted = upcoming_id_urls[position : position + OfficialVectorAcquisitionService._PREFETCH_ID_PAGES]
                    else:
                        wanted = [next_url]
                    for url in wanted:
                        if (
                            url in ahead
                            or url in seen_pages
                            or len(request_urls) + len(ahead) >= settings.official_vector_max_pages
                        ):
                            continue
                        OfficialVectorAcquisitionService._validate_page_url(url, product, settings)
                        ahead[url] = prefetch.submit(OfficialVectorAcquisitionService._read_page, url, settings, opener)
                candidate_count += len(source_features)
                if raw_sink is not None:
                    raw_sink.extend(source_features)
                    continue
                for normalized in OfficialVectorAcquisitionService._normalize_page(
                    product, source_features, scope_metric, coverage_scope, proven_outside
                ):
                    if normalized is None or normalized["id"] in seen_ids:
                        continue
                    seen_ids.add(normalized["id"])
                    if len(retained) >= settings.official_vector_max_features:
                        raise AppError(
                            code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                            message="The selection exceeds the configured feature limit; draw a smaller rectangle",
                            details={"max_features": settings.official_vector_max_features},
                            status_code=422,
                        )
                    retained.append(normalized)
        finally:
            prefetch.shutdown(wait=False, cancel_futures=True)
        if nature_map:
            for after, up_to, read in OfficialVectorAcquisitionService._nature_count_ranges(
                nature_pages, settings.official_vector_page_size
            ):
                hits_url = OfficialVectorAcquisitionService._nature_url(
                    settings, tuple(scope_metric.bounds), after, up_to, hits=True
                )
                OfficialVectorAcquisitionService._validate_page_url(hits_url, product, settings)
                hits, hits_hash, hits_size = OfficialVectorAcquisitionService._read_page(
                    hits_url, settings, opener, hits_listing=True
                )
                request_urls.append(hits_url)
                response_hashes.append(hits_hash)
                total_bytes += hits_size
                if hits["numberMatched"] != read:
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                        message="The BWK WFS did not return every matched feature",
                        details={"received": read, "expected": hits["numberMatched"]},
                        status_code=502,
                    )
            if candidate_count == 0:
                empty_evidence_kind = "wfs_hits"
        if candidate_count and precount is not None and len(paged_object_ids) != precount:
            # The count can be one off in either direction, and dense pages can
            # repeat a feature. The OBJECTID list decides whether one is missing.
            ids_url = OfficialVectorAcquisitionService._arcgis_ids_url(product, scope_wgs84.bounds, settings)
            OfficialVectorAcquisitionService._validate_page_url(ids_url, product, settings)
            listing, listing_hash, listing_size = OfficialVectorAcquisitionService._read_page(
                ids_url, settings, opener, json_listing=True,
            )
            request_urls.append(ids_url)
            response_hashes.append(listing_hash)
            total_bytes += listing_size
            listed = set(OfficialVectorAcquisitionService._arcgis_object_ids(listing))
            missing = listed - paged_object_ids
            if missing:
                raise AppError(
                    code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                    message="The official ArcGIS provider did not return every listed feature",
                    details={"received": len(paged_object_ids), "expected": len(listed), "missing": len(missing)},
                    status_code=502,
                )
        if candidate_count == 0 and not empty_evidence_kind:
            if product.endpoint_kind in _ARCGIS_ENDPOINT_KINDS and precount == 0:
                # The bounded zero count taken before paging agrees with the
                # empty feature response.
                empty_evidence_kind = "arcgis_count"
            elif product.endpoint_kind in _ARCGIS_ENDPOINT_KINDS:
                if len(request_urls) >= settings.official_vector_max_pages:
                    raise AppError(
                        code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                        message="Official vector acquisition exceeded the configured page limit",
                        status_code=422,
                    )
                count_url = OfficialVectorAcquisitionService._spw_url(
                    settings, product, scope_wgs84.bounds, 0, count_only=True,
                )
                OfficialVectorAcquisitionService._validate_page_url(count_url, product, settings)
                count_response, count_hash, count_size = OfficialVectorAcquisitionService._read_page(
                    count_url, settings, opener, json_listing=True,
                )
                total_bytes += count_size
                if total_bytes > settings.official_vector_max_total_response_mb * 1024 * 1024:
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_RESPONSE_TOO_LARGE",
                        message="The complete official vector response exceeded the configured transfer limit",
                        status_code=502,
                    )
                count = OfficialVectorAcquisitionService._arcgis_exact_count(count_response)
                if count:
                    raise AppError(
                        code="OFFICIAL_VECTOR_PROVIDER_INCOMPLETE_RESPONSE",
                        message="The official ArcGIS feature page was empty but its bounded count was positive",
                        details={"expected": count},
                        status_code=502,
                    )
                request_urls.append(count_url)
                response_hashes.append(count_hash)
                empty_evidence_kind = "arcgis_count"
            elif expected_total == 0 and payload.get("exceededTransferLimit", False) is False:
                empty_evidence_kind = "wfs_matched_count"
        elif not retained and not empty_evidence_kind and len(proven_outside) == candidate_count:
            # Every page was read, and every candidate the service returned for
            # the bounding box is a valid geometry outside the exact selection
            # (or excluded by the product filter). That is proof of zero, for
            # example along the coast where envelopes overlap the sea.
            empty_evidence_kind = "candidates_outside_selection"
        return retained, {
            "empty_evidence_kind": empty_evidence_kind,
            "candidate_feature_count": candidate_count,
            "feature_count": len(retained),
            "page_count": len(request_urls),
            **({"brussels_request_parts": brussels_tile_count} if brussels_tile_count > 1 else {}),
            "request_urls": request_urls,
            "response_sha256": response_hashes,
            "response_size_bytes": total_bytes,
            "reference_truncated": False,
        }

    @staticmethod
    def _stock_features(
        product: OfficialVectorProduct,
        stock: StockSelection,
        scope_metric: Any,
        coverage_scope: str,
        settings: Settings,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Clip stored source objects exactly as fetched ones."""

        prefix = f"{product.collection}:"
        features = [
            {
                "type": "Feature",
                "id": feature_id.removeprefix(prefix),
                "geometry": geometry,
                "properties": properties,
            }
            for _, feature_id, properties, geometry, _ in stock.objects
        ]
        checks = [item.checked for item in stock.objects]
        retained: list[dict[str, Any]] = []
        proven_outside: list[int] = []
        for start in range(0, len(features), _STOCK_PAGE_FEATURES):
            retained.extend(
                feature
                for feature in OfficialVectorAcquisitionService._normalize_page(
                    product,
                    features[start : start + _STOCK_PAGE_FEATURES],
                    scope_metric,
                    coverage_scope,
                    proven_outside,
                    checks[start : start + _STOCK_PAGE_FEATURES],
                )
                if feature is not None
            )
            if len(retained) > settings.official_vector_max_features:
                raise AppError(
                    code="OFFICIAL_VECTOR_SELECTION_TOO_LARGE",
                    message="The selection exceeds the configured feature limit; draw a smaller rectangle",
                    details={"max_features": settings.official_vector_max_features},
                    status_code=422,
                )
        empty_evidence_kind = None
        if not features:
            empty_evidence_kind = "source_stock_tiles"
        elif not retained and len(proven_outside) == len(features):
            empty_evidence_kind = "candidates_outside_selection"
        return retained, {
            "empty_evidence_kind": empty_evidence_kind,
            "candidate_feature_count": len(features),
            "feature_count": len(retained),
            "page_count": sum(tile["page_count"] for tile in stock.tiles),
            "request_urls": [url for tile in stock.tiles for url in tile["request_urls"]],
            "response_sha256": [digest for tile in stock.tiles for digest in tile["response_sha256"]],
            "response_size_bytes": sum(tile["response_size_bytes"] for tile in stock.tiles),
            "reference_truncated": False,
        }

    @staticmethod
    def _cached_dataset(
        db,
        project_id: UUID,
        product: OfficialVectorProduct,
        request_hash: str,
        settings: Settings,
    ) -> Dataset | None:
        if settings.official_vector_cache_ttl_hours <= 0:
            return None
        candidates = (
            db.query(Dataset)
            .filter(
                Dataset.project_id == project_id,
                Dataset.source_name == product.source_name,
                Dataset.reference_layer_name == product.reference_layer_name,
                Dataset.status == "ready",
            )
            .order_by(Dataset.imported_at.desc())
            .all()
        )
        cutoff = datetime.now(UTC) - timedelta(hours=settings.official_vector_cache_ttl_hours)
        for candidate in candidates:
            provenance = candidate.provenance_metadata if isinstance(candidate.provenance_metadata, dict) else {}
            if (
                provenance.get("request_hash") == request_hash
                and candidate.storage_path
                and Path(candidate.storage_path).is_file()
                and candidate.imported_at is not None
                and candidate.imported_at >= cutoff
            ):
                return candidate
        return None

    @staticmethod
    def _result(
        dataset: Dataset,
        product: OfficialVectorProduct,
        *,
        reused: bool,
        bbox_values: list[float],
    ) -> dict[str, Any]:
        source_metadata = dataset.source_metadata if isinstance(dataset.source_metadata, dict) else {}
        provenance = dataset.provenance_metadata if isinstance(dataset.provenance_metadata, dict) else {}
        metadata = dataset.metadata_json if isinstance(dataset.metadata_json, dict) else {}
        return OfficialVectorAcquisitionResult(
            output_dataset_id=dataset.id,
            reused=reused,
            product_key=product.key,
            display_name=product.display_name,
            theme=product.theme,
            provider=product.provider,
            source_name=product.source_name,
            reference_layer_name=product.reference_layer_name,
            service_type=product.service_type,
            collection=product.collection,
            feature_count=int(metadata.get("feature_count", source_metadata.get("feature_count", 0))),
            candidate_feature_count=int(provenance.get("candidate_feature_count", 0)),
            page_count=int(provenance.get("page_count", 0)),
            bbox_epsg4326=bbox_values,
            source_version=str(dataset.source_version or product.source_version),
            attribution=product.attribution,
            limitation_message=product.limitation_message,
        ).model_dump(mode="json")

    @staticmethod
    def acquire(
        db,
        project_id: UUID,
        payload: OfficialVectorAcquireRequest,
        *,
        settings: Settings | None = None,
        opener: Callable[..., Any] | None = None,
        aoi_partition_identity: dict[str, str] | None = None,
        aoi_scope_geometry: Any | None = None,
    ) -> dict[str, Any]:
        resolved_settings = settings or get_settings()
        product = OfficialVectorAcquisitionService._product(payload.product_key)
        timing = {}
        limitation = product.limitation_message
        if aoi_scope_geometry is not None and product.source_name == "spw_picc":
            timing = {
                "source_version_basis": "configured_adapter_reference",
                "observed_at_basis": "acquisition_timestamp",
            }
            limitation += (
                " The source version is the configured adapter reference. "
                "The provider edition and update time are unverified."
            )
        scope_wgs84, scope_metric, bbox_values, metric_bounds = (
            OfficialVectorAcquisitionService._validate_scope(
                db, project_id, payload, resolved_settings, product,
                **({"aoi_scope_geometry": aoi_scope_geometry} if aoi_scope_geometry is not None else {}),
            )
        )
        request_identity = {
            **(aoi_partition_identity or {}),
            "product_key": product.key,
            "bbox_epsg4326": [round(value, 8) for value in bbox_values],
            "area_id": str(payload.area_id) if payload.area_id else None,
            "source_version": product.source_version,
        }
        geometry_hash = hashlib.sha256(scope_wgs84.normalize().wkb).hexdigest()
        if payload.area_id and aoi_partition_identity is None:
            request_identity["scope_sha256"] = geometry_hash
        request_hash = hashlib.sha256(
            json.dumps(request_identity, sort_keys=True).encode()
        ).hexdigest()
        evidence_key = None
        if aoi_partition_identity is None:
            # A saved Area or regional boundary can change independently of its ID.
            evidence_key = hashlib.sha256(
                json.dumps([request_hash, bbox_values, geometry_hash]).encode()
            ).hexdigest()
            if not payload.force_refresh and resolved_settings.official_vector_cache_ttl_hours > 0:
                cutoff = datetime.now(UTC) - timedelta(hours=resolved_settings.official_vector_cache_ttl_hours)
                previous = db.query(Job).filter(
                    Job.project_id == project_id, Job.job_type == "vector.official.acquire",
                    Job.status == "success", Job.created_at >= cutoff,
                    Job.result_json["selection_evidence_key"].as_string() == evidence_key,
                    Job.result_json["reused"].as_boolean().is_(False),
                ).order_by(Job.created_at.desc(), Job.id.desc()).limit(1).all()
                if previous and (previous[0].result_json or {}).get("verified_empty") is True:
                    return {**previous[0].result_json, "reused": True, "evidence_job_id": str(previous[0].id)}
        if product.endpoint_kind == "spw_flood_arcgis":
            # Reuse prior verified zero receipts, but revalidate positive materializations
            # from before the bounded OBJECTID manifest was required.
            request_hash = hashlib.sha256(f"{request_hash}:arcgis_object_ids_v1".encode()).hexdigest()
        elif product.endpoint_kind == "bwk_wfs":
            # Results from before the exact window and the key pages can miss objects.
            request_hash = hashlib.sha256(f"{request_hash}:uidn_pages_v1".encode()).hexdigest()
        elif (
            product.endpoint_kind in _ARCGIS_ENDPOINT_KINDS
            and product.endpoint_kind != "spw_natura_habitats"
            and not product.identity_manifest
        ):
            # Results from before the pages were checked can stop at a full page.
            request_hash = hashlib.sha256(f"{request_hash}:checked_pages_v1".encode()).hexdigest()
        if aoi_partition_identity is not None:
            cached = AoiOperationService.find_partition_output(
                db, project_id,
                source_name=product.source_name,
                request_hash=request_hash,
                partition_identity=aoi_partition_identity,
            )
            if cached is not None:
                return OfficialVectorAcquisitionService._result(cached, product, reused=True, bbox_values=bbox_values)
        elif not payload.force_refresh:
            cached = OfficialVectorAcquisitionService._cached_dataset(
                db, project_id, product, request_hash, resolved_settings
            )
            if cached is not None:
                return OfficialVectorAcquisitionService._result(
                    cached, product, reused=True, bbox_values=bbox_values
                )
        area = db.get(Area, payload.area_id) if payload.area_id else None
        coverage_scope = (
            product.coverage_zones[0]
            if product.requires_coverage_area
            else (
                "municipality"
                if area is not None and area.name.strip().lower().startswith("gemeente ")
                else "bounded_selection"
            )
        )
        stock = SourceStockService.selection(
            db,
            SourceStockService.product(OFFICIAL_VECTOR, product.key),
            scope_wgs84,
            settings=resolved_settings,
            opener=opener,
            force_refresh=payload.force_refresh,
        )
        stock_provenance = stock.provenance() if stock is not None else {}
        features, transfer = OfficialVectorAcquisitionService._fetch_features(
            product,
            scope_wgs84,
            scope_metric,
            coverage_scope,
            resolved_settings,
            opener,
            **({"stock": stock} if stock is not None else {}),
        )
        if aoi_scope_geometry is not None:
            # The metric clipping above bounds provider data. Clip again in
            # storage CRS because inverse projection can move a feature
            # microscopically across the retained jurisdiction boundary.
            dimension = product.primary_metric["geometry_dimension"]
            clipped_features = []
            for feature in features:
                geometry = shape(feature["geometry"])
                if not scope_wgs84.covers(geometry):
                    geometry = OfficialVectorAcquisitionService._dimensional(
                        geometry.intersection(scope_wgs84), dimension
                    )
                    if geometry is None:
                        continue
                    feature["geometry"] = mapping(geometry)
                    feature["properties"]["geometry_clipped_to_selection"] = True
                    metric_geometry = transform(_TO_LAMBERT72.transform, geometry)
                    if dimension == 2:
                        feature["properties"]["clipped_area_ha"] = round(metric_geometry.area / 10_000.0, 8)
                    else:
                        feature["properties"]["clipped_length_km"] = round(metric_geometry.length / 1000.0, 8)
                clipped_features.append(feature)
            features = clipped_features
            transfer["feature_count"] = len(features)
        acquired_at = datetime.now(UTC)
        source_version = product.source_version
        # A stock result is as old as its oldest tile.
        observed_at = product.observed_at or (
            datetime.fromisoformat(stock.oldest_fetched_at) if stock is not None else acquired_at
        )
        if product.source_name == "brussels_flood_hazard":
            observed_at = None
            timing.update(source_version_basis="declared_model_vintage", observed_at_basis="unverified")
        if product.endpoint_kind == "spw_natura_habitats":
            observed_at = None
            timing.update(source_version_basis="catalogue_edition", observed_at_basis="per_feature")
        if product.endpoint_kind == "brussels_profiles_wfs":
            observed_at = None
            timing.update(source_version_basis="configured_adapter_reference", observed_at_basis="per_feature")
        if product.endpoint_kind == "ngi_topography":
            observed_at = None
            timing.update(source_version_basis="validated_geopackage", observed_at_basis="unverified")
        empty_evidence_kind = transfer.get("empty_evidence_kind")
        proof_of_zero = bool(empty_evidence_kind) and (
            transfer["candidate_feature_count"] == 0 or empty_evidence_kind == "candidates_outside_selection"
        )
        if evidence_key and not features and proof_of_zero:
            return {
                "verified_empty": True, "reused": False, "selection_evidence_key": evidence_key,
                "evidence_kind": empty_evidence_kind, "response_sha256": transfer["response_sha256"],
                "request_urls": transfer["request_urls"], "request_hash": request_hash, "page_count": transfer["page_count"],
                "bbox_epsg4326": bbox_values, "area_id": str(payload.area_id) if payload.area_id else None,
                "product_key": product.key, "display_name": product.display_name, "theme": product.theme,
                "source_name": product.source_name, "provider": product.provider, "source_version": source_version,
                "catalog_url": product.catalog_url, "attribution": product.attribution,
                "acquired_at": acquired_at.isoformat(), "feature_count": 0,
                "candidate_feature_count": transfer["candidate_feature_count"],
                **stock_provenance,
            }
        if not features and not proof_of_zero and (
            aoi_partition_identity is None or transfer["candidate_feature_count"] == 0
        ):
            raise AppError(
                code="OFFICIAL_VECTOR_SELECTION_UNVERIFIED_EMPTY",
                message="The official vector response yielded no usable features without proving zero matches",
                status_code=502,
            )
        if product.key == "aapd_cadastral_parcels":
            versions = {feature["properties"].get("id_versionId") for feature in features}
            if len(versions) == 1 and all(isinstance(version, str) and version.strip() for version in versions):
                source_version = next(iter(versions))
            observed_at = None
            timing.update(source_version_basis="id_versionId", observed_at_basis="per_feature")
        if aoi_partition_identity is not None and not features:
            return {
                **aoi_partition_identity,
                **timing,
                "empty": True,
                "candidate_feature_count": transfer["candidate_feature_count"],
                "empty_evidence_kind": empty_evidence_kind,
                **stock_provenance,
                "display_name": product.display_name,
                "acquired_at": acquired_at.isoformat(),
                "source_name": product.source_name,
                "source_version": product.source_version,
                "response_sha256": transfer["response_sha256"],
                "bbox_epsg4326": bbox_values,
                "request_hash": request_hash,
            }
        artifact = json.dumps(
            {
                "type": "FeatureCollection",
                "name": product.display_name,
                "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
                "features": features,
                **({"geointel_aoi_partition": aoi_partition_identity} if aoi_partition_identity is not None else {}),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        filename = (
            f"{product.source_name}_{product.key}_{request_hash[:12]}.geojson"
        )
        source_metadata = {
            **({"aoi_vector_partition": True, **aoi_partition_identity} if aoi_partition_identity is not None else {}),
            **timing,
            "provider": product.provider,
            "service": product.service_type,
            "product_key": product.key,
            "product_display_name": product.display_name,
            "source_collection": product.collection,
            "authority_level": product.authority_level,
            "theme": product.theme,
            "layer_type": product.reference_layer_name,
            "coverage_scope": coverage_scope,
            "coverage_zones": list(product.coverage_zones),
            "geometry_clipped_to_area": payload.area_id is not None and aoi_scope_geometry is None,
            "geometry_clipped_to_selection": True,
            "bbox_epsg4326": bbox_values,
            "bbox_epsg31370": metric_bounds,
            "feature_count": len(features),
            "identity_stable": True,
            "source_storage_crs": product.source_crs,
            "persisted_crs": "EPSG:4326",
            "selection_aggregation": product.primary_metric,
            "selection_metrics": list(product.selection_metrics),
            "attribution": product.attribution,
            "license_note": product.license_note,
            "catalog_url": product.catalog_url,
            "limitation_message": limitation,
        }
        if product.endpoint_kind == "spw_natura_habitats":
            source_metadata["temporal_unknown_reason"] = "Field surveys and updates have separate dates per mapped unit."
            source_metadata["source_scale"] = "1:10,000"
        if product.theme == "soil" and product.valid_from and product.valid_to:
            source_metadata.update(
                {
                    "survey_period": f"{product.valid_from.year}-{product.valid_to.year}",
                    "source_scale": "1:20,000",
                    "semantic_metrics": False,
                }
            )
        if product.endpoint_kind == "ngi_topography":
            source_metadata["temporal_unknown_reason"] = "Source modification dates do not establish acquisition dates"
            source_metadata["clipped_to_coverage_zone"] = True
        provenance_metadata = {
            **(aoi_partition_identity or {}),
            **timing,
            "acquisition": (
                "source_stock_tiles"
                if stock is not None
                else f"explicit_bounded_{product.service_type.lower().replace(' ', '_')}"
            ),
            "acquired_at": acquired_at.isoformat(),
            **stock_provenance,
            "request_hash": request_hash,
            "request_urls": transfer["request_urls"],
            "response_sha256": transfer["response_sha256"],
            "response_size_bytes": transfer["response_size_bytes"],
            "page_count": transfer["page_count"],
            "candidate_feature_count": transfer["candidate_feature_count"],
            "exact_feature_count": transfer["feature_count"],
            **({"positive_evidence_kind": "arcgis_object_ids"} if product.endpoint_kind == "spw_flood_arcgis" else {}),
            "reference_truncated": False,
            "artifact_sha256": hashlib.sha256(artifact).hexdigest(),
            "clipped_to_area_id": str(payload.area_id) if payload.area_id else None,
            "scope_geometry_type": scope_wgs84.geom_type,
            **({"coverage_geometry": scope_wgs84.__geo_interface__} if payload.area_id and aoi_scope_geometry is None else {}),
            "catalog_url": product.catalog_url,
            "limitation_message": limitation,
        }
        if product.endpoint_kind == "ngi_topography":
            provenance_metadata["coverage_geometry"] = scope_wgs84.__geo_interface__
            provenance_metadata["source_geopackage_sha256"] = ngi_topography_snapshot.SOURCE_SHA256
        try:
            dataset_response = DatasetService.import_vector_bytes(
                db,
                project_id=project_id,
                area_id=payload.area_id,
                filename=filename,
                content=artifact,
                source=product.source,
                source_name=product.source_name,
                dataset_role="reference",
                reference_layer_name=product.reference_layer_name,
                temporal_series_key=f"{product.source_name}:{product.key}:{request_hash[:24]}" if observed_at else None,
                observed_at=observed_at,
                valid_from=product.valid_from,
                valid_to=product.valid_to,
                temporal_granularity="period" if product.valid_from else "snapshot",
                source_version=source_version,
                source_metadata=source_metadata,
                provenance_metadata=provenance_metadata,
            )
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                code="OFFICIAL_VECTOR_PERSISTENCE_FAILED",
                message="The validated official vector selection could not be persisted",
                details={"reason": str(exc)},
                status_code=500,
            ) from exc
        persisted = db.get(Dataset, dataset_response.id)
        if persisted is None:
            raise AppError(
                code="OFFICIAL_VECTOR_PERSISTENCE_FAILED",
                message="The persisted official vector dataset could not be reloaded",
                status_code=500,
            )
        result = OfficialVectorAcquisitionService._result(
            persisted, product, reused=False, bbox_values=bbox_values
        )
        if evidence_key:
            result["selection_evidence_key"] = evidence_key
        return result
