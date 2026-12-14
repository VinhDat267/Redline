import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session


logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health")
def health_check():
    return {"data": {"status": "ok", "service": "redline-backend"}}


@router.get("/ready")
def readiness_check(database: Session = Depends(get_db_session)):
    try:
        database.execute(text("SELECT 1"))
    except Exception as exc:
        logger.exception("Readiness check failed: database query raised an error.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        ) from exc
    return {"data": {"status": "ready"}}
