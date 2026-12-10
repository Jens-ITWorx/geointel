from collections import Counter
from collections.abc import Iterable

from geoalchemy2.shape import to_shape
from sqlalchemy.orm import Session

from app.models import Area, Project

NATIONAL_COVERAGE_PROJECT = "Belgium and North Sea Workbench"
SCOPE_AREA_NAMES = {
    "belgium": "Belgium land",
    "flanders": "Flanders",
    "wallonia": "Wallonia",
    "brussels": "Brussels-Capital Region",
    "belgian_north_sea": "Belgian part of the North Sea",
    "territorial_sea": "Belgian territorial sea (0-12 nautical miles)",
    "exclusive_economic_zone": "Belgian exclusive economic zone beyond territorial sea",
    "continental_shelf": "Belgian continental shelf beyond territorial sea",
}


class CoverageBoundaryService:
    @staticmethod
    def geometry(area: Area):
        geometry = area.geometry
        return geometry if geometry is None or hasattr(geometry, "__geo_interface__") else to_shape(geometry)

    @staticmethod
    def canonical_areas(db: Session, zones: Iterable[str] = SCOPE_AREA_NAMES) -> dict[str, Area]:
        """Read geographic references independently of the user's work project."""
        names = {SCOPE_AREA_NAMES[zone]: zone for zone in zones}
        projects = db.query(Project).filter(
            Project.name == NATIONAL_COVERAGE_PROJECT,
            Project.status == "active",
        ).limit(2).all()
        if len(projects) != 1 or not names:
            return {}

        rows = db.query(Area).filter(Area.project_id == projects[0].id, Area.name.in_(tuple(names))).all()
        counts = Counter(row.name for row in rows)
        areas = {}
        for row in rows:
            if counts[row.name] != 1:
                continue
            geometry = CoverageBoundaryService.geometry(row)
            if geometry is not None and geometry.is_valid and not geometry.is_empty and geometry.area > 0:
                areas[names[row.name]] = row
        return areas
