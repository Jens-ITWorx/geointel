from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas import Envelope
from app.schemas.source_stock import SourceStockStatus
from app.services.source_stock_service import SourceStockService
from app.utils.response import envelope


router = APIRouter(tags=["system"])


@router.get("/system/source-stock", response_model=Envelope[SourceStockStatus])
def source_stock_status(db: Session = Depends(get_db)) -> dict:
    return envelope(SourceStockService.status(db))
