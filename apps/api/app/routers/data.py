"""How fresh is our data? (docs/contracts.md section 12)"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.base import get_db
from app.models.schemas import DataStatusResponse
from app.services.daily_refresh import get_data_status, get_today

router = APIRouter(prefix="/data", tags=["data"])


@router.get("/status", response_model=DataStatusResponse)
async def data_status(
    db: Session = Depends(get_db), today: date = Depends(get_today)
) -> DataStatusResponse:
    """The newest price date we hold, whether it is fresh, and when we last refreshed."""
    status = get_data_status(db, today)
    return DataStatusResponse(
        status=status.status,
        data_as_of=status.data_as_of.isoformat() if status.data_as_of else None,
        last_refresh_at=status.last_refresh_at.isoformat() if status.last_refresh_at else None,
        last_refresh_status=status.last_refresh_status,
        active_funds=status.active_funds,
        funds_with_history=status.funds_with_history,
        stale_funds=status.stale_funds,
        message=status.message,
    )
