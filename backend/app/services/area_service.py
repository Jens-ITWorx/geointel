from __future__ import annotations

import uuid

from app.core.errors import AppError
from app.models import Area, Dataset, Project, VectorFeature
from app.schemas.area import AreaCreate, AreaRead, AreaUpdate
from app.utils.geometry import (
    area_m2,
    geometry_bbox_polygon,
    normalize_area_to_epsg4326,
)
from geoalchemy2.shape import from_shape, to_shape
import shapely
from shapely.geometry import MultiPolygon, Polygon, mapping
from sqlalchemy import or_
from sqlalchemy.orm import Session


# Official NGI AdminVector layers an operator can turn into a work area. The
# NIS codes of a province and a region can coincide (Brussels), so a unit is
# always addressed by its kind and its code together.
ADMIN_UNIT_LAYERS: dict[str, str] = {
    "municipality": "belgium_municipalities",
    "province": "belgium_provinces",
    "region": "belgium_regions",
}
_ADMIN_UNIT_ORDER = {"region": 0, "province": 1, "municipality": 2}
_NAME_KEYS = ("namedut", "namefre", "nameger")


class AreaService:
    @staticmethod
    def _admin_unit_dataset(db: Session, project_id: uuid.UUID, kind: str) -> Dataset | None:
        return (
            db.query(Dataset)
            .filter(
                Dataset.project_id == project_id,
                Dataset.reference_layer_name == ADMIN_UNIT_LAYERS[kind],
                Dataset.status == "ready",
            )
            .order_by(Dataset.created_at.desc())
            .first()
        )

    @staticmethod
    def _municipality_dataset(db: Session, project_id: uuid.UUID) -> Dataset | None:
        return AreaService._admin_unit_dataset(db, project_id, "municipality")

    @staticmethod
    def _display_name(properties: dict, fallback: str) -> str:
        return next(
            (str(properties.get(key) or "").strip() for key in _NAME_KEYS if str(properties.get(key) or "").strip()),
            fallback,
        )

    @staticmethod
    def _filter_municipality_properties(properties_items: list[dict], query: str, limit: int) -> tuple[list[dict], int]:
        normalized = query.strip().casefold()
        matches: list[dict] = []
        for properties in properties_items:
            names = [str(properties.get(key) or "").strip() for key in ("namedut", "namefre", "nameger")]
            niscode = str(properties.get("niscode") or "").strip()
            if normalized and normalized not in " ".join([niscode, *names]).casefold():
                continue
            display_name = next((name for name in names if name), niscode)
            matches.append({
                "niscode": niscode,
                "name": display_name,
                "name_nl": names[0] or None,
                "name_fr": names[1] or None,
                "name_de": names[2] or None,
            })
        matches.sort(key=lambda item: (item["name"].casefold(), item["niscode"]))
        return matches[:limit], len(matches)

    @staticmethod
    def search_municipalities(db: Session, project_id: uuid.UUID, query: str, limit: int = 20) -> tuple[list[dict], int]:
        dataset = AreaService._municipality_dataset(db, project_id)
        if dataset is None:
            return [], 0
        property_rows = (
            db.query(VectorFeature.properties_json)
            .filter(VectorFeature.dataset_id == dataset.id)
            .all()
        )
        properties_items = [row[0] for row in property_rows if isinstance(row[0], dict)]
        return AreaService._filter_municipality_properties(properties_items, query, limit)

    @staticmethod
    def _require_admin_kind(kind: str) -> str:
        if kind not in ADMIN_UNIT_LAYERS:
            raise AppError(
                code="ADMIN_UNIT_KIND_UNKNOWN",
                message="Unknown administrative unit kind",
                details={"kind": kind, "allowed": sorted(ADMIN_UNIT_LAYERS)},
                status_code=400,
            )
        return kind

    @staticmethod
    def _admin_unit_properties(db: Session, project_id: uuid.UUID, kind: str) -> list[dict]:
        dataset = AreaService._admin_unit_dataset(db, project_id, kind)
        if dataset is None:
            return []
        rows = db.query(VectorFeature.properties_json).filter(VectorFeature.dataset_id == dataset.id).all()
        return [row[0] for row in rows if isinstance(row[0], dict)]

    @staticmethod
    def search_admin_units(
        db: Session,
        project_id: uuid.UUID,
        query: str,
        kinds: list[str] | None = None,
        limit: int = 20,
    ) -> tuple[list[dict], int]:
        """Search municipalities, provinces and regions of the official NGI layers.

        Regions come first, then provinces, then municipalities, so that a
        query such as "Namur" offers the province before the municipality.
        """
        selected = [AreaService._require_admin_kind(kind) for kind in (kinds or list(ADMIN_UNIT_LAYERS))]
        matches: list[dict] = []
        for kind in sorted(set(selected), key=_ADMIN_UNIT_ORDER.__getitem__):
            properties_items = AreaService._admin_unit_properties(db, project_id, kind)
            found, _ = AreaService._filter_municipality_properties(properties_items, query, len(properties_items) or 1)
            matches.extend({**item, "kind": kind} for item in found)
        return matches[:limit], len(matches)

    @staticmethod
    def activate_admin_unit(db: Session, project_id: uuid.UUID, kind: str, niscode: str) -> Area:
        AreaService._require_admin_kind(kind)
        if kind == "municipality":
            return AreaService.activate_municipality(db, project_id, niscode)
        normalized_code = niscode.strip()
        dataset = AreaService._admin_unit_dataset(db, project_id, kind)
        feature = None
        if dataset is not None:
            feature = (
                db.query(VectorFeature)
                .filter(
                    VectorFeature.dataset_id == dataset.id,
                    VectorFeature.properties_json["niscode"].as_string() == normalized_code,
                )
                .first()
            )
        if feature is None:
            raise AppError(
                code="ADMIN_UNIT_NOT_FOUND",
                message="Administrative unit is not available in the official NGI administrative layer",
                details={"kind": kind, "niscode": normalized_code},
                status_code=404,
            )
        properties = feature.properties_json if isinstance(feature.properties_json, dict) else {}
        # NGI names already carry the unit ("Provincie Namen", "Waals Gewest").
        area_name = f"{AreaService._display_name(properties, normalized_code)} - NIS {normalized_code}"
        existing = db.query(Area).filter(Area.project_id == project_id, Area.name == area_name).first()
        if existing is not None:
            return existing
        return AreaService.create_area(
            db,
            project_id,
            AreaCreate(name=area_name, geometry=mapping(to_shape(feature.geometry)), crs="EPSG:4326"),
        )

    @staticmethod
    def activate_municipality(db: Session, project_id: uuid.UUID, niscode: str) -> Area:
        normalized_code = niscode.strip()
        dataset = AreaService._municipality_dataset(db, project_id)
        if dataset is None:
            raise AppError(code="MUNICIPALITY_NOT_FOUND", message="Municipality is not available in the official NGI administrative layer", status_code=404)
        feature = (
            db.query(VectorFeature)
            .filter(
                VectorFeature.dataset_id == dataset.id,
                VectorFeature.properties_json["niscode"].as_string() == normalized_code,
            )
            .first()
        )
        if feature is not None:
            properties = feature.properties_json if isinstance(feature.properties_json, dict) else {}
            display_name = next(
                (str(properties.get(key) or "").strip() for key in ("namedut", "namefre", "nameger") if str(properties.get(key) or "").strip()),
                normalized_code,
            )
            area_name = f"Gemeente {display_name} - NIS {normalized_code}"
            existing = db.query(Area).filter(Area.project_id == project_id, Area.name == area_name).first()
            if existing is not None:
                return existing
            geometry = to_shape(feature.geometry)
            return AreaService.create_area(
                db,
                project_id,
                AreaCreate(name=area_name, geometry=mapping(geometry), crs="EPSG:4326"),
            )
        raise AppError(code="MUNICIPALITY_NOT_FOUND", message="Municipality is not available in the official NGI administrative layer", status_code=404)

    # The workspace loads the area list each time it opens. Region and
    # province outlines hold tens of thousands of vertices at full float
    # precision (about 10 MB for 17 areas), while the workspace only draws
    # them. With ``geometry=display`` the list returns outlines above this
    # many vertices simplified to about 2 m and rounded to 1e-6 degrees. The
    # default list, the detail and every analysis use the stored geometry.
    LIST_SIMPLIFY_MIN_VERTICES = 1000
    LIST_SIMPLIFY_TOLERANCE_DEGREES = 0.00002
    LIST_COORDINATE_GRID_DEGREES = 0.000001

    @staticmethod
    def _display_geometry(geometry):
        """A lighter outline of the same polygonal type, or None to keep the exact one."""
        if shapely.get_num_coordinates(geometry) <= AreaService.LIST_SIMPLIFY_MIN_VERTICES:
            return None
        try:
            simplified = shapely.set_precision(
                geometry.simplify(AreaService.LIST_SIMPLIFY_TOLERANCE_DEGREES, preserve_topology=True),
                AreaService.LIST_COORDINATE_GRID_DEGREES,
            )
        except Exception:
            return None
        if isinstance(geometry, MultiPolygon) and isinstance(simplified, Polygon):
            simplified = MultiPolygon([simplified])
        if (
            simplified.is_empty
            or not simplified.is_valid
            or simplified.geom_type != geometry.geom_type
            or shapely.get_num_coordinates(simplified) >= shapely.get_num_coordinates(geometry)
        ):
            return None
        return simplified

    @staticmethod
    def serialize_area(area: Area, *, display: bool = False) -> dict:
        geometry = to_shape(area.geometry) if area.geometry else None
        shown = AreaService._display_geometry(geometry) if display and geometry is not None else None
        return AreaRead.model_validate(
            {
                "id": area.id,
                "project_id": area.project_id,
                "name": area.name,
                "original_crs": area.original_crs,
                "area_m2": area.area_m2,
                "created_at": area.created_at,
                "geometry_type": geometry.geom_type if geometry else None,
                "geometry": mapping(shown if shown is not None else geometry) if geometry else None,
                "bbox": [float(value) for value in geometry.bounds] if geometry and not geometry.is_empty else None,
                "geometry_simplified": shown is not None,
            }
        ).model_dump()

    @staticmethod
    def list_areas(db: Session, project_id: uuid.UUID, limit: int = 50, offset: int = 0) -> tuple[list[Area], int]:
        total = db.query(Area).filter(Area.project_id == project_id).count()
        areas = (
            db.query(Area)
            .filter(Area.project_id == project_id)
            .order_by(Area.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return areas, total

    @staticmethod
    def create_area(db: Session, project_id: uuid.UUID, payload: AreaCreate) -> Area:
        if not db.get(Project, project_id):
            raise AppError(code="PROJECT_NOT_FOUND", message="Project niet gevonden.", status_code=404)

        try:
            multipolygon, original_crs = normalize_area_to_epsg4326(
                payload.geometry,
                payload.crs or "EPSG:4326",
            )
            metric_area = area_m2(multipolygon)
        except ValueError as exc:
            raise AppError(code="INVALID_GEOMETRY", message=str(exc), status_code=400) from exc

        area = Area(
            project_id=project_id,
            name=payload.name.strip() or "Unnamed area",
            geometry=from_shape(multipolygon, srid=4326),
            original_crs=original_crs,
            area_m2=metric_area,
            bbox=from_shape(geometry_bbox_polygon(multipolygon), srid=4326),
        )
        db.add(area)
        db.commit()
        db.refresh(area)
        return area

    @staticmethod
    def get_area(db: Session, area_id: uuid.UUID) -> Area:
        area = db.get(Area, area_id)
        if not area:
            raise AppError(code="AREA_NOT_FOUND", message="Gebied niet gevonden.", status_code=404)
        return area

    @staticmethod
    def update_area(db: Session, area_id: uuid.UUID, payload: AreaUpdate) -> Area:
        area = db.get(Area, area_id, with_for_update=True, populate_existing=True)
        if not area:
            raise AppError(code="AREA_NOT_FOUND", message="Gebied niet gevonden.", status_code=404)

        changed = False
        name_changed = False
        geometry_changed = False
        if payload.name is not None and payload.name.strip():
            name_changed = area.name != payload.name.strip()
            area.name = payload.name.strip() or area.name
            changed = True
        if payload.crs is not None and payload.geometry is None:
            raise AppError(
                code="INVALID_AREA_CRS_UPDATE",
                message="crs can only be supplied together with replacement geometry",
                status_code=422,
            )
        if payload.geometry is not None:
            try:
                multipolygon, original_crs = normalize_area_to_epsg4326(
                    payload.geometry,
                    payload.crs or "EPSG:4326",
                )
                metric_area = area_m2(multipolygon)
            except ValueError as exc:
                raise AppError(code="INVALID_GEOMETRY", message=str(exc), status_code=400) from exc
            geometry_changed = not to_shape(area.geometry).equals(multipolygon)
            area.geometry = from_shape(multipolygon, srid=4326)
            area.original_crs = original_crs
            area.area_m2 = metric_area
            area.bbox = from_shape(geometry_bbox_polygon(multipolygon), srid=4326)
            changed = True
        if not changed:
            raise AppError(code="NO_CHANGES", message="No updatable fields provided", status_code=422)

        if geometry_changed or name_changed:
            scope = Dataset.provenance_metadata["aoi_partition_manifest"]["vector_coverage_scope"]
            affected = scope["boundary_area_id"].as_string() == str(area.id)
            if geometry_changed:
                affected = or_(Dataset.area_id == area.id, affected)
            published_layers = db.query(Dataset).filter(
                affected,
                Dataset.source_metadata["aoi_vector_layer_complete"].as_boolean().is_(True),
            ).all()
            for dataset in published_layers:
                dataset.source_metadata = {**dataset.source_metadata, "aoi_vector_area_changed": True}

        db.add(area)
        db.commit()
        db.refresh(area)
        return area
