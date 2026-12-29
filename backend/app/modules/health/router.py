"""Liveness and readiness probes.

Readiness requires the database. The routing engine is reported but optional: when
Valhalla is down the API keeps serving and only replay degrades (FR-06).
"""

import logging
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import Settings, get_settings
from app.core.database import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])

ComponentStatus = Literal["ok", "unavailable", "not_configured"]


class LivenessResponse(BaseModel):
    status: Literal["ok"]
    version: str


class ReadinessResponse(BaseModel):
    status: Literal["ok", "degraded", "unavailable"]
    database: ComponentStatus
    routing_engine: ComponentStatus


@router.get("", response_model=LivenessResponse, summary="Liveness probe")
def liveness() -> LivenessResponse:
    return LivenessResponse(status="ok", version=__version__)


def _check_database(db: Session) -> ComponentStatus:
    try:
        db.execute(text("SELECT 1"))
        return "ok"
    except SQLAlchemyError:
        logger.warning("Readiness: database check failed", exc_info=True)
        return "unavailable"


def _check_routing_engine(settings: Settings) -> ComponentStatus:
    if not settings.valhalla_url:
        return "not_configured"
    try:
        response = httpx.get(f"{settings.valhalla_url.rstrip('/')}/status", timeout=2.0)
        return "ok" if response.status_code == 200 else "unavailable"
    except httpx.HTTPError:
        return "unavailable"


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe (database required, routing engine optional)",
    responses={503: {"model": ReadinessResponse}},
)
def readiness(
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ReadinessResponse:
    database = _check_database(db)
    routing_engine = _check_routing_engine(settings)

    if database != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        overall: Literal["ok", "degraded", "unavailable"] = "unavailable"
    elif routing_engine == "unavailable":
        overall = "degraded"
    else:
        overall = "ok"

    return ReadinessResponse(status=overall, database=database, routing_engine=routing_engine)
