"""Aggregates every module router under /api/v1. New modules register here."""

from fastapi import APIRouter

from app.modules.analytics.router import router as analytics_router
from app.modules.auth.router import router as auth_router
from app.modules.clustering.router import router as clustering_router
from app.modules.destinations.router import router as destinations_router
from app.modules.health.router import router as health_router
from app.modules.incidents.router import router as incidents_router
from app.modules.regression.router import router as regression_router
from app.modules.routing.router import router as routing_router
from app.modules.telemetry.router import router as telemetry_router
from app.modules.trips.router import router as trips_router
from app.modules.users.router import router as users_router
from app.modules.validation.router import router as validation_router
from app.modules.vehicles.router import router as vehicles_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(users_router)
api_v1_router.include_router(vehicles_router)
api_v1_router.include_router(trips_router)
api_v1_router.include_router(telemetry_router)
api_v1_router.include_router(destinations_router)
api_v1_router.include_router(incidents_router)
api_v1_router.include_router(validation_router)
api_v1_router.include_router(clustering_router)
api_v1_router.include_router(routing_router)
api_v1_router.include_router(regression_router)
api_v1_router.include_router(analytics_router)
