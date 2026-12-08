from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel


class DemoWorkflowResponse(BaseModel):
    project_id: UUID
    area_id: UUID
    reference_dataset_id: UUID
    candidate_dataset_id: UUID
    raster_dataset_id: UUID | None = None
    quality_check_id: UUID
    metric_count: int
    status: str
    message: str
    created: bool
