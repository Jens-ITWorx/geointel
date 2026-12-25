from __future__ import annotations

import gzip
import hashlib
import math
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request
from uuid import UUID
from xml.etree import ElementTree

import numpy as np
from app.core.errors import AppError
from app.models import Area, Dataset, Project
from app.schemas.bathymetry import MarineBathymetryAcquireRequest
from app.services.coverage_boundary_service import CoverageBoundaryService
from app.services.dataset_consumption_gate_service import DatasetConsumptionGate
from app.services.dataset_service import DatasetService
from app.services.outbound_request_guard import guarded_opener
from rasterio.crs import CRS
from rasterio.errors import RasterioError
from rasterio.io import MemoryFile
from rasterio.mask import mask
from shapely import get_parts, normalize
from shapely.geometry import box, mapping
from shapely.ops import unary_union

EMODNET_SOURCE = "emodnet_bathymetry"
EMODNET_PRODUCT = "emodnet_mean_lat_2024"
EMODNET_CRS = "EPSG:4326"
EMODNET_ATTRIBUTION = "EMODnet Bathymetry Consortium (2024)"
EMODNET_LICENSE = "CC BY 4.0. Vermeld EMODnet Bathymetry Consortium (2024) en de uitsnede."
EMODNET_LIMITATION = (
    "Samengesteld zeebodemmodel met verschillende meetjaren en geïnterpoleerde cellen. "
    "Hoogtes zijn in meter ten opzichte van LAT. Ongeschikt voor navigatie of het afleiden van waterstand."
)
EMODNET_ZONES = ("belgian_north_sea", "territorial_sea", "exclusive_economic_zone", "continental_shelf")
_EDITION = "cf51df64-56f9-4a99-b1aa-36b8d7b743a1"
EMODNET_CATALOG = f"https://doi.org/10.12770/{_EDITION}"
_SERVICE = "https://ows.emodnet-bathymetry.eu/wcs"
_COVERAGE = "emodnet__mean"
_WCS = "{http://www.opengis.net/wcs/2.0}"
_GRID_FACTOR = 960
_NODATA = -99999.0


def _url(operation: str, **params) -> str:
    query = dict(service="WCS", version="2.0.1", request=operation, coverageId=_COVERAGE, **params)
    return f"{_SERVICE}?{urlencode(query, doseq=True)}"


def _coverage_url(bounds: tuple[float, ...]) -> str:
    # Trim the native WCS grid by its advertised axes, without resampling.
    return _url(
        "GetCoverage", format="image/tiff",
        subset=[f"Lat({bounds[1]:.12f},{bounds[3]:.12f})", f"Long({bounds[0]:.12f},{bounds[2]:.12f})"],
    )


def _fetch(url: str, limit: int, opener=None) -> bytes:
    try:
        if opener is None:
            opener = guarded_opener(url, allow_redirect=False)
        request = Request(url, headers={"Accept-Encoding": "identity", "User-Agent": "GeoIntel/1.0"})
        with opener(request, timeout=30) as response:
            if response.headers.get("Content-Encoding", "").lower() == "gzip":
                with gzip.GzipFile(fileobj=response) as decoded:
                    content = decoded.read(limit + 1)
            else:
                content = response.read(limit + 1)
    except (OSError, EOFError, URLError, ValueError) as exc:
        raise AppError(code="EMODNET_SOURCE_UNAVAILABLE", message="De EMODnet-bron kon niet veilig worden opgehaald.", status_code=502) from exc
    if not content or len(content) > limit:
        raise AppError(code="EMODNET_RESPONSE_SIZE", message="Het EMODnet-antwoord valt buiten de ingestelde limiet.", status_code=502)
    return content


def _validate_edition(content: bytes) -> None:
    try:
        document = ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise AppError(code="EMODNET_INVALID_DESCRIPTION", message="Ongeldige beschrijving van het EMODnet-model.", status_code=502) from exc
    descriptions = document.findall(f"{_WCS}CoverageDescription")
    if (
        document.tag == f"{_WCS}CoverageDescriptions"
        and len(descriptions) == 1
        and descriptions[0].findtext(f"{_WCS}CoverageId") == _COVERAGE
    ):
        for node in descriptions[0].iter("{http://www.opengis.net/ows/2.0}Metadata"):
            record = urlsplit(node.get("{http://www.w3.org/1999/xlink}href", ""))
            if (
                record.scheme == "https"
                and record.netloc == "sextant.ifremer.fr"
                and parse_qs(record.query).get("id") == [_EDITION]
            ):
                return
    raise AppError(code="EMODNET_EDITION_UNVERIFIED", message="De WCS bevestigt de verwachte EMODnet-editie 2024 niet.", status_code=502)


def _bounded_grid(scope) -> tuple[tuple[float, ...], int, int]:
    west, south, east, north = scope.bounds
    left, bottom = math.floor(west * _GRID_FACTOR), math.floor(south * _GRID_FACTOR)
    right, top = math.ceil(east * _GRID_FACTOR), math.ceil(north * _GRID_FACTOR)
    width, height = right - left, top - bottom
    if max(width, height) > 800 or width * height > 250_000:
        raise AppError(code="EMODNET_SELECTION_TOO_LARGE", message="Kies een kleiner kader voor zeebodemhoogtes.", status_code=422)
    return tuple(value / _GRID_FACTOR for value in (left, bottom, right, top)), width, height


def _clip_raster(content: bytes, bounds, width: int, height: int, scope) -> bytes:
    try:
        with MemoryFile(content) as src, src.open() as raster:
            if (
                raster.driver != "GTiff"
                or raster.crs != CRS.from_epsg(4326)
                or raster.count != 1
                or raster.dtypes != ("float32",)
                or (raster.width, raster.height) != (width, height)
                or not raster.transform.is_rectilinear
                or raster.transform.a <= 0
                or raster.transform.e >= 0
                or not np.allclose(raster.bounds, bounds, atol=1e-8, rtol=0)
                or not np.allclose(raster.res, (1 / _GRID_FACTOR, 1 / _GRID_FACTOR), atol=1e-8, rtol=0)
            ):
                raise ValueError("Unexpected EMODnet grid")
            values, transform = mask(raster, [mapping(scope)], all_touched=True, crop=True, filled=False, indexes=[1])
    except (RasterioError, ValueError) as exc:
        raise AppError(code="EMODNET_INVALID_GRID", message="De EMODnet-rastergeometrie wijkt af van het verwachte bronraster.", status_code=502) from exc
    valid = ~np.ma.getmaskarray(values) & np.isfinite(values.data) & (values.data >= -12_000) & (values.data <= 10_000)
    if not valid.any():
        raise AppError(code="EMODNET_NO_VALID_CELLS", message="EMODnet leverde geen geldige cellen binnen het zeekader.", status_code=422)
    with MemoryFile() as output:
        with output.open(
            driver="GTiff", width=values.shape[2], height=values.shape[1], count=1,
            dtype="float32", crs=EMODNET_CRS, transform=transform, nodata=_NODATA, compress="deflate",
        ) as raster:
            raster.write(np.where(valid, values.data, _NODATA).astype(np.float32))
        return output.read()


class EmodnetBathymetryAcquisitionService:
    @staticmethod
    def acquire(db, project_id: UUID, payload: MarineBathymetryAcquireRequest, *, opener=None) -> dict:
        if not db.get(Project, project_id):
            raise AppError(code="PROJECT_NOT_FOUND", message="Project niet gevonden.", status_code=404)
        bbox = payload.bbox
        requested = (bbox.min_x, bbox.min_y, bbox.max_x, bbox.max_y)
        west, south, east, north = requested
        if not all(map(math.isfinite, requested)) or not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise AppError(code="EMODNET_INVALID_BBOX", message="Ongeldige coördinaten voor het zeekader.", status_code=422)
        scope = box(*requested)
        if payload.area_id:
            area = db.get(Area, payload.area_id)
            if not area or area.project_id != project_id:
                raise AppError(code="INVALID_DATASET_SCOPE", message="Werkgebied hoort niet bij dit project.", status_code=404)
            area_geometry = CoverageBoundaryService.geometry(area)
            if area_geometry is None or not area_geometry.is_valid:
                raise AppError(code="INVALID_DATASET_SCOPE", message="Het werkgebied heeft geen geldige geometrie.", status_code=422)
            scope = scope.intersection(area_geometry)
        boundaries = CoverageBoundaryService.canonical_areas(db, ("belgian_north_sea",))
        if "belgian_north_sea" not in boundaries:
            raise AppError(code="EMODNET_BOUNDARY_UNAVAILABLE", message="De officiële Belgische zeegrens ontbreekt.", status_code=503)
        scope = scope.intersection(CoverageBoundaryService.geometry(boundaries["belgian_north_sea"]))
        scope = unary_union([geometry for geometry in get_parts(scope) if geometry.geom_type in {"Polygon", "MultiPolygon"}])
        if scope.is_empty or scope.area <= 0:
            raise AppError(code="EMODNET_OUTSIDE_COVERAGE", message="Het kader overlapt het Belgische deel van de Noordzee niet.", status_code=422)
        scope = normalize(scope)
        bounds, width, height = _bounded_grid(scope)
        description_url = _url("DescribeCoverage")
        request_url = _coverage_url(bounds)
        signature = EMODNET_PRODUCT.encode() + str(payload.area_id).encode() + scope.wkb
        request_hash = hashlib.sha256(signature).hexdigest()
        filename = f"emodnet_bathymetry_{request_hash}.tif"
        if not payload.force_refresh:
            cached = db.query(Dataset).filter_by(
                project_id=project_id, source_name=EMODNET_SOURCE, original_filename=filename, status="ready",
            ).order_by(Dataset.created_at.desc()).first()
            if cached and cached.storage_path and Path(cached.storage_path).is_file() and DatasetConsumptionGate.eligible_for_authoritative_coverage(cached):
                return {"output_dataset_id": str(cached.id), "reused": True, "provider": EMODNET_SOURCE}
        description = _fetch(description_url, 512 * 1024, opener)
        _validate_edition(description)
        content = _fetch(request_url, 8 * 1024 * 1024, opener)
        dataset = DatasetService.import_raster_bytes(
            db, project_id=project_id, area_id=payload.area_id, filename=filename,
            content=_clip_raster(content, bounds, width, height, scope), source=EMODNET_ATTRIBUTION,
            source_name=EMODNET_SOURCE, source_version="2024",
            source_metadata={
                "provider": EMODNET_SOURCE, "theme": "bathymetry", "product_key": EMODNET_PRODUCT,
                "source_version": "2024", "source_url": EMODNET_CATALOG, "source_crs": EMODNET_CRS,
                "coverage_zones": list(EMODNET_ZONES), "clipped_to_coverage_zone": True,
                "bbox_epsg4326": list(scope.bounds), "native_resolution_degrees": 1 / _GRID_FACTOR,
                "attribution": EMODNET_ATTRIBUTION, "license": EMODNET_LICENSE, "vertical_reference": "LAT",
                "units": "m", "value_semantics": "bed_elevation", "limitation_message": EMODNET_LIMITATION,
                "temporal_unknown_reason": "Composite DTM with source-dependent survey dates",
            },
            provenance_metadata={
                "acquisition": "bounded_wcs_get_coverage", "acquired_at": datetime.now(UTC).isoformat(),
                "request_url": request_url, "request_hash": request_hash, "description_url": description_url,
                "coverage_sha256": hashlib.sha256(content).hexdigest(),
                "description_sha256": hashlib.sha256(description).hexdigest(),
                "coverage_geometry": mapping(scope), "requested_bbox_epsg4326": list(requested),
            },
        )
        return {"output_dataset_id": str(dataset.id), "reused": False, "provider": EMODNET_SOURCE}
