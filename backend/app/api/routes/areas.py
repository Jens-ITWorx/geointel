from __future__ import annotations

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Area
from app.schemas import Envelope
from app.schemas.area import (
    AdminUnitSearchList,
    AreaCreate,
    AreaList,
    AreaRead,
    AreaUpdate,
    LocationMatch,
    LocationSearch,
    MunicipalitySearchList,
)
from app.services.area_service import AreaService
from app.services.location_search import search_locations
from app.utils.response import envelope

router = APIRouter(prefix="/projects/{project_id}/areas", tags=["areas"])


@router.get("", response_model=Envelope[AreaList])
def list_areas(
    project_id: UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    geometry: Literal["exact", "display"] = Query(default="exact"),
    db: Session = Depends(get_db),
):
    areas, total = AreaService.list_areas(db, project_id=project_id, limit=limit, offset=offset)
    display = geometry == "display"
    return envelope({"items": [AreaService.serialize_area(area, display=display) for area in areas], "total": total, "limit": limit, "offset": offset})


@router.post("", status_code=201, response_model=Envelope[AreaRead])
def create_area(project_id: UUID, payload: AreaCreate, db: Session = Depends(get_db)):
    area = AreaService.create_area(db, project_id, payload)
    return envelope(AreaService.serialize_area(area))


@router.post("/locations", response_model=Envelope[list[LocationMatch]])
def locations(project_id: UUID, payload: LocationSearch):
    return envelope(search_locations(payload.query, payload.region))


@router.get("/municipalities", response_model=Envelope[MunicipalitySearchList])
def search_municipalities(
    project_id: UUID,
    query: str = Query(default="", max_length=120),
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
):
    items, total = AreaService.search_municipalities(db, project_id, query, limit)
    return envelope({"items": items, "total": total})


@router.post("/municipalities/{niscode}/activate", response_model=Envelope[AreaRead])
def activate_municipality(project_id: UUID, niscode: str, db: Session = Depends(get_db)):
    area = AreaService.activate_municipality(db, project_id, niscode)
    return envelope(AreaService.serialize_area(area))


@router.get("/admin-units", response_model=Envelope[AdminUnitSearchList])
def search_admin_units(
    project_id: UUID,
    query: str = Query(default="", max_length=120),
    kind: list[str] | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
):
    items, total = AreaService.search_admin_units(db, project_id, query, kind, limit)
    return envelope({"items": items, "total": total})


@router.post("/admin-units/{kind}/{niscode}/activate", response_model=Envelope[AreaRead])
def activate_admin_unit(project_id: UUID, kind: str, niscode: str, db: Session = Depends(get_db)):
    area = AreaService.activate_admin_unit(db, project_id, kind, niscode)
    return envelope(AreaService.serialize_area(area))


@router.get("/{area_id}", response_model=Envelope[AreaRead])
def get_area(
    project_id: UUID,
    area_id: UUID,
    db: Session = Depends(get_db),
):
    area = AreaService.get_area(db, area_id)
    if area.project_id != project_id:
        raise HTTPException(status_code=404, detail="Gebied niet gevonden.")
    return envelope(AreaService.serialize_area(area))


@router.patch("/{area_id}", response_model=Envelope[AreaRead])
def update_area(
    project_id: UUID,
    area_id: UUID,
    payload: AreaUpdate,
    db: Session = Depends(get_db),
):
    existing = db.get(Area, area_id)
    if not existing or existing.project_id != project_id:
        raise HTTPException(status_code=404, detail="Gebied niet gevonden.")
    area = AreaService.update_area(db, area_id, payload)
    return envelope(AreaService.serialize_area(area))
