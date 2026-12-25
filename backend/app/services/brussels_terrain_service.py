from __future__ import annotations

import hashlib
import io
import json
import math
import re
import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request
from uuid import UUID
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import numpy as np
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.errors import NotGeoreferencedWarning, RasterioError
from rasterio.features import geometry_mask
from rasterio.io import MemoryFile
from rasterio.transform import Affine, from_origin
from rasterio.warp import reproject
from shapely.geometry import box, mapping
from shapely.ops import transform, unary_union

from app.core.errors import AppError
from app.models import Area, Dataset, Project
from app.schemas.spw_terrain import SpwTerrainAcquireRequest, SpwTerrainProductRead
from app.services.coverage_boundary_service import CoverageBoundaryService
from app.services.dataset_service import DatasetService
from app.services.outbound_request_guard import guarded_opener


class BrusselsTerrainService:
    PROVIDER = "brussels_terrain"
    PRODUCT_KEY = "urbis_dtm_2021"
    DISPLAY_NAME = "UrbIS terreinmodel 2021"
    SOURCE_CRS = "EPSG:31370"
    VERTICAL_REFERENCE = "TAW / DNG (EPSG:5710)"
    OBSERVED_AT = datetime(2021, 10, 9, tzinfo=UTC)
    RESOLUTION_M = 2.0
    NATIVE_RESOLUTION_M = 0.5
    MAX_SIDE_M = 2000.0
    MAX_TILES = 9
    MAX_ARCHIVE_BYTES = 18_000_000
    NODATA = -9999.0
    ATOM_NS = "{http://www.w3.org/2005/Atom}"
    HOST = "https://urbisdownload.datastore.brussels"
    CATALOG_ID = "1d7bd49d-fe83-4388-af85-6f5dc8ec7909"
    CATALOG_URL = "https://datastore.brussels/web/data/dataset/" + CATALOG_ID
    FEED_URL = f"{HOST}/atomfeed/{CATALOG_ID}-en.xml"
    TILE_ROOT = f"{HOST}/UrbIS/Grid/DTM/DTM2021/TIFF/"
    TILE_PATTERN = re.compile(r"DTM_31370_TIFF_(\d{3})(\d{3})_20211009_50\.zip")
    ATTRIBUTION = "Paradigm / Brussels UrbIS"
    LICENSE_NOTE = "CC0 1.0. Paradigm / Brussels UrbIS and clipping/resampling remain recorded as provenance."
    LIMITATION = (
        "Maaiveldhoogte uit de Brusselse LiDAR-vlucht van 9 oktober 2021, in m TAW. "
        "De afgeleide gebruikt uitsluitend beschikbare rastercellen binnen het gewest en de selectie."
    )

    @classmethod
    def list_products(cls) -> list[dict[str, Any]]:
        return [
            SpwTerrainProductRead(
                key=cls.PRODUCT_KEY,
                display_name=cls.DISPLAY_NAME,
                surface_model="terrain",
                source_filename="UrbDTM_2021_*.tif",
                native_resolution_m=cls.NATIVE_RESOLUTION_M,
                analysis_resolution_m=cls.RESOLUTION_M,
                source_crs=cls.SOURCE_CRS,
                vertical_reference=cls.VERTICAL_REFERENCE,
                acquisition_period=cls.OBSERVED_AT.date().isoformat(),
                catalog_url=cls.CATALOG_URL,
                attribution=cls.ATTRIBUTION,
                license_note=cls.LICENSE_NOTE,
                limitation_message=cls.LIMITATION,
                coverage_zones=["brussels"],
                configured=True,
                status="configured",
            ).model_dump()
        ]

    @staticmethod
    def _fetch(url: str, max_bytes: int) -> bytes:
        request = Request(url, headers={"User-Agent": "GeoIntel/1.0"})
        with guarded_opener(url, allow_redirect=False)(request, timeout=30) as response:
            data = response.read(max_bytes + 1)
        if not data or len(data) > max_bytes:
            raise ValueError("UrbIS response exceeded its transfer budget or was empty")
        return data

    @classmethod
    def _select_tiles(cls, manifest: bytes, bounds: tuple[float, ...]) -> dict[str, tuple[int, int, str]]:
        if b"<!DOCTYPE" in manifest.upper() or b"<!ENTITY" in manifest.upper():
            raise ValueError("UrbIS manifest must contain only regular ATOM data")
        document = ElementTree.fromstring(manifest)
        if document.tag != f"{cls.ATOM_NS}feed":
            raise ValueError("UrbIS returned a non-ATOM manifest")
        selection = box(*bounds).buffer(2)
        tiles: dict[str, tuple[int, int, str]] = {}
        for item in document.findall(f".//{cls.ATOM_NS}link[@rel='section']"):
            href = item.get("href", "")
            if (
                item.get("sectionID") == "04000"
                and href == cls.TILE_ROOT + "DTM_31370_TIFF_04000_20211009_50.zip"
            ):
                # The provider includes an aggregate Brussels download beside the tile links.
                continue
            match = cls.TILE_PATTERN.fullmatch(href.removeprefix(cls.TILE_ROOT))
            if not href.startswith(cls.TILE_ROOT) or not match:
                raise ValueError("UrbIS manifest lists an unexpected tile URL")
            if item.get("resolution") != "50" or item.get("time") != "2021-10-09T00:00:00Z":
                raise ValueError("UrbIS manifest changed its native resolution or edition")
            left, bottom = (int(value) * 1000 for value in match.groups())
            if selection.intersects(box(left, bottom, left + 1000, bottom + 1000)):
                key = "".join(match.groups())
                if key in tiles:
                    raise ValueError("UrbIS manifest repeats a tile")
                tiles[key] = (left, bottom, href)
        if not tiles or len(tiles) > cls.MAX_TILES:
            raise ValueError("UrbIS manifest does not describe a supported tile selection")
        return dict(sorted(tiles.items()))

    @classmethod
    def _warp_tile(
        cls, archive: bytes, tile_id: str, left: int, bottom: int,
        target: np.ndarray, output_transform: Affine,
    ) -> None:
        basename = f"UrbDTM_2021_{tile_id}"
        tif_name, tfw_name = f"{basename}.tif", f"{basename}.tfw"
        with ZipFile(io.BytesIO(archive)) as zipped:
            if sorted(zipped.namelist()) != sorted((tif_name, tfw_name)):
                raise ValueError("UrbIS ZIP must contain the advertised TIFF and its world file")
            if zipped.getinfo(tfw_name).file_size > 256 or zipped.getinfo(tif_name).file_size > 17_000_000:
                raise ValueError("UrbIS ZIP exceeds its uncompressed raster budget")
            a, d, b, e, c, f = map(float, zipped.read(tfw_name).split())
            if (a, d, b, e) != (0.5, 0, 0, -0.5) or not (
                abs(c - (left + 0.25)) <= 1 and abs(f - (bottom + 999.75)) <= 1
            ):
                raise ValueError("UrbIS world file conflicts with the published tile grid")
            native_transform = Affine(a, b, c - a / 2, d, e, f - e / 2)
            with MemoryFile(zipped.read(tif_name)) as memory:
                with warnings.catch_warnings():
                    # The official tiles provide their georeference as a separate TFW.
                    warnings.simplefilter("ignore", NotGeoreferencedWarning)
                    dataset = memory.open()
                with dataset:
                    if (
                        dataset.count != 1
                        or (dataset.width, dataset.height) != (2000, 2000)
                        or dataset.dtypes != ("float32",)
                        or dataset.nodata != np.finfo(np.float32).min
                        or (dataset.crs is not None and dataset.crs.to_string() != cls.SOURCE_CRS)
                        or dataset.transform not in (Affine.identity(), native_transform)
                    ):
                        raise ValueError("UrbIS TIFF does not match the published 0.5 m elevation raster")
                    band = dataset.read(1)
                    if not np.isfinite(band).all():
                        raise ValueError("UrbIS TIFF contains non-finite elevations")
                    piece = np.full_like(target, cls.NODATA)
                    reproject(
                        band, piece,
                        src_transform=native_transform, src_crs=cls.SOURCE_CRS, src_nodata=dataset.nodata,
                        dst_transform=output_transform, dst_crs=cls.SOURCE_CRS, dst_nodata=cls.NODATA,
                        resampling=Resampling.bilinear,
                    )
                    available = (target == cls.NODATA) & (piece != cls.NODATA)
                    target[available] = piece[available]

    @classmethod
    def _read_selection(cls, scope_metric, resolution: float) -> tuple[bytes, dict[str, Any]]:
        left, bottom, right, top = scope_metric.bounds
        if right - left > cls.MAX_SIDE_M + 0.01 or top - bottom > cls.MAX_SIDE_M + 0.01:
            raise AppError(
                code="BRUSSELS_TERRAIN_SELECTION_TOO_LARGE",
                message="UrbIS terrain acquisition is limited to 2 km per side",
                status_code=422,
            )
        west, north = math.floor(left / resolution) * resolution, math.ceil(top / resolution) * resolution
        width, height = math.ceil((right - west) / resolution), math.ceil((north - bottom) / resolution)
        output_transform = from_origin(west, north, resolution, resolution)
        target = np.full((height, width), cls.NODATA, dtype=np.float32)
        try:
            feed = cls._fetch(cls.FEED_URL, 200_000)
            tiles = cls._select_tiles(feed, scope_metric.bounds)
            receipts = []
            for tile_id, (tile_left, tile_bottom, url) in tiles.items():
                archive = cls._fetch(url, cls.MAX_ARCHIVE_BYTES)
                cls._warp_tile(archive, tile_id, tile_left, tile_bottom, target, output_transform)
                receipts.append({"tile_id": tile_id, "url": url, "sha256": hashlib.sha256(archive).hexdigest()})
            selected = geometry_mask([mapping(scope_metric)], target.shape, output_transform, invert=True)
            target[~selected] = cls.NODATA
            valid = int(np.count_nonzero(target != cls.NODATA))
            if valid == 0:
                raise ValueError("UrbIS has no valid cells within the selected geometry")
            if valid != int(selected.sum()):
                raise ValueError("UrbIS did not cover every selected raster cell")
            with MemoryFile() as output:
                with output.open(
                    driver="GTiff", width=width, height=height, count=1, dtype="float32",
                    crs=cls.SOURCE_CRS, transform=output_transform, nodata=cls.NODATA, compress="deflate",
                ) as dataset:
                    dataset.write(target, 1)
                return output.read(), {
                    "width": width, "height": height, "valid_pixel_count": valid,
                    "feed_sha256": hashlib.sha256(feed).hexdigest(), "tiles": receipts,
                }
        except (ValueError, KeyError, OSError, URLError, RuntimeError, BadZipFile, ElementTree.ParseError, RasterioError) as exc:
            raise AppError(
                code="BRUSSELS_TERRAIN_SOURCE_UNAVAILABLE",
                message="The official UrbIS terrain did not provide a complete validated raster window",
                details={"reason": str(exc)},
                status_code=502,
            ) from exc

    @classmethod
    def acquire(cls, db, project_id: UUID, payload: SpwTerrainAcquireRequest) -> dict[str, Any]:
        if not db.get(Project, project_id):
            raise AppError(code="PROJECT_NOT_FOUND", message="Project niet gevonden.", status_code=404)
        if payload.product_key != cls.PRODUCT_KEY:
            raise AppError(code="BRUSSELS_TERRAIN_PRODUCT_NOT_SUPPORTED", message="Select the governed UrbIS DTM", status_code=422)
        bounds = (payload.bbox.min_x, payload.bbox.min_y, payload.bbox.max_x, payload.bbox.max_y)
        if (
            payload.bbox.crs.upper() != "EPSG:4326"
            or not all(math.isfinite(value) for value in bounds)
            or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]
        ):
            raise AppError(code="INVALID_BBOX", message="Use a finite EPSG:4326 rectangle", status_code=422)
        boundary = CoverageBoundaryService.canonical_areas(db, ["brussels"]).get("brussels")
        if boundary is None:
            raise AppError(code="BRUSSELS_TERRAIN_BOUNDARY_MISSING", message="Canonical Brussels boundary unavailable", status_code=503)
        scope = box(*bounds).intersection(CoverageBoundaryService.geometry(boundary))
        if payload.area_id is not None:
            area = db.get(Area, payload.area_id)
            if area is None or area.project_id != project_id:
                raise AppError(code="AREA_NOT_FOUND", message="Gebied niet gevonden.", status_code=404)
            scope = scope.intersection(CoverageBoundaryService.geometry(area))
        if scope.geom_type == "GeometryCollection":
            scope = unary_union([part for part in scope.geoms if part.area > 0])
        if scope.is_empty or scope.area <= 0:
            raise AppError(
                code="BRUSSELS_TERRAIN_SELECTION_OUTSIDE_AREA",
                message="Selection does not overlap Brussels and the selected work area",
                status_code=422,
            )
        resolution = float(payload.resolution_m or cls.RESOLUTION_M)
        scope_metric = transform(Transformer.from_crs("EPSG:4326", cls.SOURCE_CRS, always_xy=True).transform, scope)
        identity = {
            "bbox_epsg4326": list(bounds), "area_id": str(payload.area_id) if payload.area_id else None,
            "scope_sha256": hashlib.sha256(scope.normalize().wkb).hexdigest(),
            "product_key": cls.PRODUCT_KEY, "analysis_resolution_m": resolution,
        }
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        filename = f"urbis_dtm_2021_{digest[:24]}_31370.tif"
        if not payload.force_refresh:
            cached = db.query(Dataset).filter(
                Dataset.project_id == project_id, Dataset.source_name == cls.PROVIDER,
                Dataset.name == filename, Dataset.status == "ready", Dataset.provenance_status == "complete",
            ).order_by(Dataset.imported_at.desc()).first()
            if cached and cached.storage_path and Path(cached.storage_path).is_file():
                return {"output_dataset_id": str(cached.id), "product_key": cls.PRODUCT_KEY, "reused": True}
        content, validation = cls._read_selection(scope_metric, resolution)
        dataset = DatasetService.import_raster_bytes(
            db, project_id=project_id, area_id=payload.area_id, filename=filename, content=content,
            source=cls.ATTRIBUTION, source_name=cls.PROVIDER, source_version="UrbDTM_2021",
            temporal_series_key=f"urbis:terrain:{digest[:24]}", observed_at=cls.OBSERVED_AT,
            temporal_granularity="day",
            source_metadata={
                **identity, "bbox_epsg4326": list(scope.bounds), "product_display_name": cls.DISPLAY_NAME,
                "provider": cls.PROVIDER, "theme": "elevation", "surface_model": "terrain",
                "source_crs": cls.SOURCE_CRS, "source_resolution_m": cls.NATIVE_RESOLUTION_M,
                "coverage_zones": ["brussels"], "coverage_scope": "bounded_selection", "clipped_to_coverage_zone": True,
                "vertical_reference": cls.VERTICAL_REFERENCE, "vertical_unit": "m", "vertical_unit_label": "m TAW",
                "acquisition_period": cls.OBSERVED_AT.date().isoformat(), "catalog_url": cls.CATALOG_URL,
                "attribution": cls.ATTRIBUTION, "license_note": cls.LICENSE_NOTE, "limitation_message": cls.LIMITATION,
                "valid_pixel_count": validation["valid_pixel_count"],
            },
            provenance_metadata={
                "acquisition": "official_atom_zip_tiff_world_file_bounded_window",
                "acquired_at": datetime.now(UTC).isoformat(), "request_hash": digest, "feed_url": cls.FEED_URL,
                "coverage_geometry": mapping(scope),
                "derived_sha256": hashlib.sha256(content).hexdigest(), "resampling": "bilinear",
                "validation": validation,
            },
        )
        return {"output_dataset_id": str(dataset.id), "product_key": cls.PRODUCT_KEY, "reused": False}
