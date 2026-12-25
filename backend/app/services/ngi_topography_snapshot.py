from __future__ import annotations

from contextlib import closing
from functools import lru_cache
from hashlib import file_digest
from pathlib import Path
from sqlite3 import Error as SqliteError, connect
from typing import Any
from uuid import UUID

import shapely
from numpy import column_stack
from pyproj import Transformer
from shapely import force_2d, from_wkb
from shapely.errors import GEOSException

from app.core.config import Settings
from app.core.errors import AppError

SOURCE_NAME = "ngi_top10vector"
PRODUCT_KEY = "ngi_top10vector_constructions_2026"
LAYER = "CO_constructions"
SOURCE_CRS = "EPSG:3812"
SOURCE_VERSION = "2026-01-22"
CATALOG_URL = "https://publish.geo.be/geonetwork/srv/api/records/1f4296b0-76f6-4f1b-8880-315406b367e1"
DOWNLOAD_URL = (
    "https://ac.ngi.be/remoteclient-open/ngi-standard-open/Vectordata/Top10Vector/Top10Vector-Constructions/"
    "1f4296b0-76f6-4f1b-8880-315406b367e1_geopackage+sqlite3_3812.zip"
)
SOURCE_SHA256 = "ef49d7e435846f026bcba0cfc817902bf020d125c5268423a868fe721af1ae0b"
ATTRIBUTION = "© NGI–IGN, Top10Vector Constructies, editie 2026"
LICENSE_NOTE = "CC BY 4.0. Vermeld het NGI, de editie en de bewerking."
LIMITATION = (
    "Landelijke topografische constructievlakken uit één vaste NGI-editie. "
    "De wijzigingsdatum van een bronobject is geen opnamedatum. "
    "Leg regionale gebouwregisters en NGI-constructies afzonderlijk uit."
)
_SIZE = 2_210_537_472
_TO_NATIVE = Transformer.from_crs(4326, 3812, always_xy=True)
_TO_WGS84 = Transformer.from_crs(3812, 4326, always_xy=True)


def source_path(settings: Settings) -> Path:
    return Path(settings.storage_root) / "official-sources" / "ngi-topography" / "constructions_3812.gpkg"


def configured(settings: Settings) -> bool:
    try:
        path = source_path(settings)
        return path.is_file() and path.stat().st_size == _SIZE
    except OSError:
        return False


def _file_identity(path: Path) -> tuple[int, int, int]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_ino


@lru_cache(maxsize=4)
def _verify_snapshot(path: Path, identity: tuple[int, int, int]) -> None:
    with path.open("rb") as source:
        actual = file_digest(source, "sha256").hexdigest()
    if actual != SOURCE_SHA256 or _file_identity(path) != identity:
        raise AppError(code="NGI_TOPOGRAPHY_CHECKSUM_MISMATCH", message="De NGI-editie komt niet overeen met de gevalideerde bron.", status_code=409)
    with closing(connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        definition = db.execute(
            "SELECT srs_id, column_name FROM gpkg_geometry_columns WHERE table_name = ?", (LAYER,),
        ).fetchone()
        index = db.execute(
            "SELECT 1 FROM gpkg_extensions WHERE table_name = ? AND column_name = 'shape' AND extension_name = 'gpkg_rtree_index'",
            (LAYER,),
        ).fetchone()
    if definition != (3812, "shape") or not index:
        raise AppError(code="NGI_TOPOGRAPHY_SCHEMA_MISMATCH", message="De NGI-laag of ruimtelijke index wijkt af van het broncontract.", status_code=409)


def _read_geometry(blob: bytes):
    if not isinstance(blob, bytes) or len(blob) < 9 or blob[:3] != b"GP\x00":
        raise ValueError("Invalid GeoPackage geometry header")
    flags = blob[3]
    envelope_kind = (flags >> 1) & 7
    envelope_length = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}.get(envelope_kind)
    if flags & 0xF0 or envelope_length is None:
        raise ValueError("Unsupported GeoPackage geometry flags")
    if int.from_bytes(blob[4:8], "little" if flags & 1 else "big", signed=True) != 3812:
        raise ValueError("GeoPackage geometry CRS differs from layer CRS")
    return force_2d(from_wkb(blob[8 + envelope_length:]))


def read_constructions(settings: Settings, scope, limit: int) -> list[dict[str, Any]]:
    if not configured(settings):
        raise AppError(code="NGI_TOPOGRAPHY_NOT_CONFIGURED", message="De gevalideerde NGI GeoPackage-editie ontbreekt.", status_code=503)

    path = source_path(settings)
    try:
        identity = _file_identity(path)
        _verify_snapshot(path, identity)
        west, south, east, north = _TO_NATIVE.transform_bounds(*scope.bounds, densify_pts=21)
        with closing(connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute(
                """SELECT feature.tgid, feature.modifdate, feature.buildform, feature.builduse, feature.shape
                FROM rtree_CO_constructions_shape AS bounds
                JOIN CO_constructions AS feature ON feature.fid = bounds.id
                WHERE bounds.maxx >= ? AND bounds.maxy >= ? AND bounds.minx <= ? AND bounds.miny <= ?
                ORDER BY bounds.id LIMIT ?""",
                (west, south, east, north, limit + 1),
            ).fetchall()
        if _file_identity(path) != identity:
            raise AppError(code="NGI_TOPOGRAPHY_SOURCE_CHANGED", message="Het NGI-bestand veranderde tijdens de selectie.", status_code=409)
    except (OSError, SqliteError) as exc:
        raise AppError(code="NGI_TOPOGRAPHY_READ_FAILED", message="De gevalideerde NGI-bron kon niet worden uitgelezen.", status_code=502) from exc
    if len(rows) > limit:
        raise AppError(code="NGI_TOPOGRAPHY_SELECTION_TOO_LARGE", message="Kies een kleiner kader voor de landelijke NGI-constructies.", status_code=422)
    records = []
    geometries = []
    identities: set[str] = set()
    for tgid, modified_at, form_code, use_code, blob in rows:
        try:
            identity_key = str(UUID(tgid))
            geometry = _read_geometry(blob)
        except (AttributeError, GEOSException, TypeError, ValueError) as exc:
            raise AppError(code="NGI_TOPOGRAPHY_INVALID_FEATURE", message="De NGI-constructie heeft ongeldige geodata.", status_code=502) from exc
        if identity_key in identities or geometry.is_empty or geometry.geom_type not in {"Polygon", "MultiPolygon"}:
            raise AppError(code="NGI_TOPOGRAPHY_INVALID_FEATURE", message="De selectie bevat dubbele of ongeldige NGI-constructies.", status_code=502)
        identities.add(identity_key)
        geometries.append(geometry)
        records.append({
            "tgid": identity_key,
            "source_modification_date": modified_at,
            "construction_form_code": form_code,
            "construction_use_code": use_code,
        })
    # One projection call for the whole selection instead of one per object.
    projected = (
        shapely.transform(geometries, lambda points: column_stack(_TO_WGS84.transform(points[:, 0], points[:, 1])))
        if geometries
        else []
    )
    return [
        {"type": "Feature", "id": record["tgid"], "geometry": geometry, "properties": record}
        for record, geometry in zip(records, projected, strict=True)
    ]
