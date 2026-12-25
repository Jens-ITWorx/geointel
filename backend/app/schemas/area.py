from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class AreaCreate(BaseModel):
    name: str
    geometry: dict
    crs: str | None = "EPSG:4326"


class AreaUpdate(BaseModel):
    name: str | None = None
    geometry: dict | None = None
    crs: str | None = None


class AreaRead(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    original_crs: str | None
    area_m2: float | None
    created_at: datetime | None = None
    geometry_type: str | None = None
    geometry: dict | None = None
    # Bounds of the exact stored geometry, [min_x, min_y, max_x, max_y] in
    # EPSG:4326. Also exact when the list returns a display geometry.
    bbox: list[float] | None = None
    # True when ``geometry`` is a simplified display outline, which only the
    # area list returns and only when asked with ``geometry=display``.
    geometry_simplified: bool = False

    model_config = {"from_attributes": True}


class AreaListItem(AreaRead):
    pass


class AreaList(BaseModel):
    items: list[AreaRead]
    total: int
    limit: int
    offset: int


class MunicipalitySearchItem(BaseModel):
    niscode: str
    name: str
    name_nl: str | None = None
    name_fr: str | None = None
    name_de: str | None = None


class MunicipalitySearchList(BaseModel):
    items: list[MunicipalitySearchItem]
    total: int


class AdminUnitSearchItem(MunicipalitySearchItem):
    kind: Literal["municipality", "province", "region"]


class AdminUnitSearchList(BaseModel):
    items: list[AdminUnitSearchItem]
    total: int


class LocationSearch(BaseModel):
    region: Literal["flanders_brussels", "wallonia"] = "flanders_brussels"
    query: str = Field(min_length=2, max_length=120, pattern=r"^[^\r\n]+$")


class LocationMatch(BaseModel):
    label: str
    center: tuple[float, float]
    zoom: int
