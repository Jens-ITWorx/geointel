from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import json
import logging

from pyproj import Transformer, CRS
from pyproj.exceptions import CRSError
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union
from shapely.ops import transform as _transform_geometry
from shapely.validation import make_valid


logger = logging.getLogger(__name__)

# RFC 7946 section 4: a GeoJSON document without a CRS member uses WGS 84
# longitude/latitude. The default is mandated, but it is still an assumption
# about the producer, so it is recorded on the metadata rather than applied
# silently.
RFC7946_DEFAULT_CRS = "EPSG:4326"
RFC7946_CRS_ASSUMPTION = (
    "No CRS member was present; coordinates were interpreted as EPSG:4326 "
    "(WGS 84 lon/lat) as mandated by RFC 7946 section 4."
)


def parse_geojson_payload(raw_text: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw_text, dict):
        payload = raw_text
    else:
        try:
            payload = json.loads(raw_text)
        except Exception as exc:
            raise ValueError("Uploaded dataset is not valid JSON") from exc

    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ValueError("Upload must be a GeoJSON FeatureCollection")

    features = payload.get("features") or []
    if not isinstance(features, list):
        raise ValueError("FeatureCollection features is invalid")

    geometry_types: set[str] = set()
    geometries = []
    invalid_features = 0
    z_dimension_features = 0
    polygon_area_m2: float | None = None
    crs_assumed = None
    for feature in features:
        if not isinstance(feature, dict):
            continue
        geometry = feature.get("geometry")
        if not geometry:
            continue
        try:
            geom = shape(geometry)
        except Exception as exc:
            raise ValueError("Invalid feature geometry") from exc
        if not geom.is_valid:
            geom = make_valid(geom)
            if not geom.is_valid:
                invalid_features += 1
                raise ValueError("Invalid geometry remains after repair")
        if geom.has_z:
            z_dimension_features += 1
        geometry_types.add(str(geom.geom_type))
        geometries.append(geom)

    if geometries:
        unioned = unary_union(geometries)
        bounds = unioned.bounds
        bounds_json = {
            "min_x": float(bounds[0]),
            "min_y": float(bounds[1]),
            "max_x": float(bounds[2]),
            "max_y": float(bounds[3]),
        }
    else:
        bounds_json = None

    crs = None
    crs_assumed = False
    raw_crs = payload.get("crs")
    if isinstance(raw_crs, dict):
        raw_name = raw_crs.get("properties", {}).get("name")
        if isinstance(raw_name, str):
            crs = raw_name
    elif isinstance(raw_crs, str):
        crs = raw_crs
    crs_assumption: str | None = None
    if not crs:
        crs = RFC7946_DEFAULT_CRS
        crs_assumed = True
        crs_assumption = RFC7946_CRS_ASSUMPTION

    warnings: list[str] = []
    polygon_area_m2, area_warning = _approximate_polygon_area_m2_with_reason(geometries, crs)
    if area_warning:
        warnings.append(area_warning)

    return {
        "feature_count": len(features),
        "geometry_types": sorted(geometry_types),
        "bounds_json": bounds_json,
        "approximate_area_m2": polygon_area_m2,
        "invalid_features": invalid_features,
        "z_dimension_feature_count": z_dimension_features,
        "canonical_storage_dimension": "2D",
        "crs": crs,
        "crs_assumed": crs_assumed,
        "crs_assumption": crs_assumption,
        "warnings": warnings,
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "feature_geometry_count": len(geometries),
    }


def load_dataset_text(file_path: str) -> str:
    return Path(file_path).read_text(encoding="utf-8")


def _approximate_polygon_area_m2(geometries: list[BaseGeometry], crs: str | None) -> float | None:
    return _approximate_polygon_area_m2_with_reason(geometries, crs)[0]


def _approximate_polygon_area_m2_with_reason(
    geometries: list[BaseGeometry],
    crs: str | None,
) -> tuple[float | None, str | None]:
    """Return the Lambert 72 polygon area and, when it is unavailable, why."""

    if not geometries:
        return 0.0, None
    polygons = [geometry for geometry in geometries if geometry.geom_type.lower() in {"polygon", "multipolygon"}]
    if not polygons:
        return None, None
    try:
        source_crs = _crs_to_epsg(crs)
    except ValueError as exc:
        logger.warning("GeoJSON area not computed: %s", exc)
        return None, f"Approximate area not computed: {exc}"
    try:
        transformer = Transformer.from_crs(source_crs, CRS.from_epsg(31370), always_xy=True)
        projected = [_transform_polygon_for_area(geometry, transformer) for geometry in polygons]
        area = sum(item.area for item in projected)
    except Exception as exc:
        logger.warning("GeoJSON area reprojection from %s to EPSG:31370 failed", source_crs, exc_info=True)
        return None, (
            f"Approximate area not computed: reprojection from {source_crs} to EPSG:31370 failed "
            f"({type(exc).__name__})."
        )
    if area != area or area in (float("inf"), float("-inf")):
        return None, f"Approximate area not computed: reprojection from {source_crs} produced non-finite coordinates."
    return float(max(area, 0.0)), None


def _crs_to_epsg(value: str | None) -> str | CRS:
    """Resolve a GeoJSON CRS member; raise ValueError instead of guessing.

    Missing values follow the RFC 7946 default. Anything present but not
    understood (for example an unknown URN) used to fall back to EPSG:4326,
    silently treating projected coordinates as degrees.
    """

    if not value:
        return RFC7946_DEFAULT_CRS
    normalized = value.upper().strip().replace(" ", "")
    if normalized.startswith("EPSG:"):
        return normalized
    if normalized.replace("-", "").isdigit():
        return f"EPSG:{normalized}"
    try:
        return CRS.from_user_input(value)
    except CRSError as exc:
        raise ValueError(f"CRS {value!r} is not recognised") from exc


def _transform_polygon_for_area(geometry: BaseGeometry, transformer: Transformer):
    if geometry.is_empty:
        return geometry
    if geometry.geom_type.lower() in {"polygon", "multipolygon"}:
        return _transform_geometry(transformer.transform, geometry)
    return geometry
