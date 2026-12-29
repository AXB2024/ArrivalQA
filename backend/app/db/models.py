"""Imports every model so `Base.metadata` is complete (Alembic autogenerate, string
relationship targets). Import this module, not individual model files, when you need all tables."""

from app.db.base import Base
from app.modules.clustering.models import ClusteringRun, IncidentCluster, IncidentClusterMember
from app.modules.destinations.models import Destination, DestinationArrivalPoint
from app.modules.incidents.models import Incident, IncidentHistory
from app.modules.regression.models import (
    RegressionRun,
    RegressionTest,
    RegressionTestArrivalPoint,
    TestResult,
)
from app.modules.routing.models import RouteComputation, RoutingConfiguration
from app.modules.telemetry.models import TelemetryEvent
from app.modules.trips.models import Trip
from app.modules.users.models import User
from app.modules.validation.models import ArrivalValidation
from app.modules.vehicles.models import SoftwareVersion, Vehicle

__all__ = [
    "ArrivalValidation",
    "Base",
    "ClusteringRun",
    "Destination",
    "DestinationArrivalPoint",
    "Incident",
    "IncidentCluster",
    "IncidentClusterMember",
    "IncidentHistory",
    "RegressionRun",
    "RegressionTest",
    "RegressionTestArrivalPoint",
    "RouteComputation",
    "RoutingConfiguration",
    "SoftwareVersion",
    "TelemetryEvent",
    "TestResult",
    "Trip",
    "User",
    "Vehicle",
]
