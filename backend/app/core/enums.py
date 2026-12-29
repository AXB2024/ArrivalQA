"""Domain enumerations shared by models, schemas and services.

They are stored as text columns guarded by CHECK constraints (not native PostgreSQL enums),
so adding a value is a one-line migration instead of an ALTER TYPE dance.
"""

from enum import StrEnum


class UserRole(StrEnum):
    VEHICLE_OWNER = "vehicle_owner"
    NAVIGATION_ENGINEER = "navigation_engineer"
    QA_ENGINEER = "qa_engineer"
    ENGINEERING_MANAGER = "engineering_manager"


class VehicleModel(StrEnum):
    MODEL_3 = "model_3"
    MODEL_Y = "model_y"
    MODEL_S = "model_s"
    MODEL_X = "model_x"
    CYBERTRUCK = "cybertruck"


class DataSource(StrEnum):
    """Provenance of geographic data, so verified public data is never confused with
    simulated or hand-placed points."""

    OSM_VERIFIED = "osm_verified"
    MANUALLY_CURATED = "manually_curated"
    SIMULATED = "simulated"


class DestinationCategory(StrEnum):
    HOSPITAL = "hospital"
    MEDICAL_OFFICE = "medical_office"
    TRANSIT = "transit"
    RETAIL = "retail"
    VENUE = "venue"
    OTHER = "other"


class ArrivalPointKind(StrEnum):
    MAIN_ENTRANCE = "main_entrance"
    EMERGENCY_ENTRANCE = "emergency_entrance"
    DROP_OFF = "drop_off"
    PARKING_ENTRANCE = "parking_entrance"
    PARKING_LOT = "parking_lot"
    SIDE_ENTRANCE = "side_entrance"
    LOADING_DOCK = "loading_dock"


class OsmElementType(StrEnum):
    NODE = "node"
    WAY = "way"
    RELATION = "relation"


class RoutingEngine(StrEnum):
    VALHALLA = "valhalla"
    FIXTURE = "fixture"


class PreferredSide(StrEnum):
    """Valhalla's side-of-street preference for reaching the destination."""

    SAME = "same"
    OPPOSITE = "opposite"
    EITHER = "either"


class TripStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    ABORTED = "aborted"


class SimulationLabel(StrEnum):
    """Ground truth the simulator intended for a trip. Used to check the validation engine,
    never as an input to it."""

    SUCCESS = "success"
    INCORRECT_ARRIVAL = "incorrect_arrival"
    RECURRING_FAILURE = "recurring_failure"
    ALTERNATE_ARRIVAL = "alternate_arrival"
    REGRESSION = "regression"
    INSUFFICIENT_DATA = "insufficient_data"


class TelemetryEventType(StrEnum):
    GPS_FIX = "gps_fix"
    ROUTE_PLANNED = "route_planned"
    REROUTE = "reroute"
    ARRIVED = "arrived"
    PARKED = "parked"


class ValidationSubject(StrEnum):
    TRIP = "trip"
    INCIDENT = "incident"


class ValidationOutcome(StrEnum):
    SUCCESS = "success"
    INCORRECT = "incorrect"
    ACCEPTABLE_ALTERNATE = "acceptable_alternate"
    UNKNOWN = "unknown"


class FailureAttribution(StrEnum):
    ROUTING_ENDPOINT = "routing_endpoint"
    FINAL_APPROACH = "final_approach"
    INDETERMINATE = "indeterminate"


class FailureCategory(StrEnum):
    INCORRECT_ADDRESS = "incorrect_address"
    INCORRECT_ENTRANCE = "incorrect_entrance"
    INCORRECT_DRIVEWAY = "incorrect_driveway"
    INCORRECT_PARKING_LOCATION = "incorrect_parking_location"
    INCORRECT_SIDE_OF_ROAD = "incorrect_side_of_road"


class IncidentSource(StrEnum):
    OWNER_REPORT = "owner_report"
    AUTO_DETECTED = "auto_detected"


class IncidentStatus(StrEnum):
    REPORTED = "reported"
    UNDER_INVESTIGATION = "under_investigation"
    CONFIRMED = "confirmed"
    PENDING_VALIDATION = "pending_validation"
    RESOLVED = "resolved"


class ResolutionReason(StrEnum):
    FIXED = "fixed"
    NOT_REPRODUCIBLE = "not_reproducible"
    DUPLICATE = "duplicate"
    EXPECTED_BEHAVIOR = "expected_behavior"


class RouteComputationStatus(StrEnum):
    OK = "ok"
    NO_ROUTE = "no_route"
    ENGINE_UNAVAILABLE = "engine_unavailable"
    ENGINE_ERROR = "engine_error"


class RegressionRunStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ResultSide(StrEnum):
    BASELINE = "baseline"
    CANDIDATE = "candidate"


class RegressionChange(StrEnum):
    """How a test's result moved from baseline to candidate. Derived, never stored."""

    NEW_FAILURE = "new_failure"
    RESOLVED_FAILURE = "resolved_failure"
    UNCHANGED = "unchanged"
