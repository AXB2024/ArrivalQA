# Arrival QA: Architecture

This document explains how Arrival QA is built and why. It describes the system as it exists today. Anything that is a recommendation or isn't built yet is marked that way.

It is based on [requirements.md](requirements.md) (what was asked for) and [decisions.md](decisions.md) (every design decision with its reason). References such as D-5.13 point to a row in decisions.md.

**Contents**

1. [System overview and architecture diagram](#1-system-overview-and-architecture-diagram)
2. [Tech stack and rationale](#2-tech-stack-and-rationale)
3. [Data models and database schema](#3-data-models-and-database-schema)
4. [API design flow and documentation](#4-api-design-flow-and-documentation)
5. [Authentication and security](#5-authentication-and-security)
6. [Key architectural trade-offs](#6-key-architectural-trade-offs)
7. [Error handling, logging and edge cases](#7-error-handling-logging-and-edge-cases)
8. [Key metrics](#8-key-metrics)

**Words used throughout**

| Word | Meaning |
|---|---|
| Arrival point | A known place to arrive at a destination, such as the main entrance or a car park. One is the *primary* point. Some are marked as known wrong places, such as a staff-only door. |
| Verdict | The result of judging an arrival: success, acceptable alternate, incorrect or unknown. |
| Incident | A navigation failure being worked on. It comes from an owner's report or from an incorrect verdict. |
| Cluster | A group of open incidents of the same kind, at the same destination, close to each other. |
| Routing configuration | A saved set of routing settings. It never changes once created. |
| Fixture | A file of saved example routes, used in place of a real routing engine. |
| Baseline and candidate | The routing configuration you trust, and the one you are checking against it. |

---

## 1. System overview and architecture diagram

Arrival QA has three main parts: a website that runs in the browser, one backend application that holds all the rules, and one PostgreSQL database. A separate routing engine, Valhalla, calculates routes and is optional.

```mermaid
flowchart TB
    subgraph people["People"]
        users["Vehicle owner, navigation engineer,<br/>QA engineer, engineering manager"]
    end

    subgraph client["Client: the browser"]
        web["Website<br/>React + TypeScript"]
        map["Map view<br/>MapLibre GL JS"]
        web --- map
    end

    sim["Trip simulator<br/>Python program standing in for cars"]

    subgraph backend["Backend: one FastAPI application"]
        api["REST API /api/v1<br/>login, role checks, input checks"]
        logic["Business logic<br/>trips, incidents, clusters,<br/>regression tests, metrics"]
        engine["Validation engine<br/>judges each arrival"]
        router["Routing service<br/>one interface, two engines"]
        api --> logic
        logic --> engine
        logic --> router
    end

    db[("PostgreSQL 16 + PostGIS<br/>19 tables")]
    fixtures["Fixture files<br/>saved example routes"]

    subgraph external["External services"]
        valhalla["Valhalla routing engine<br/>optional, runs in its own container"]
        tiles["OpenFreeMap<br/>background map"]
        osm["OpenStreetMap<br/>hospitals, entrances, streets"]
    end

    users --> web
    web -->|"JSON over HTTP, login token"| api
    sim -->|"JSON, ingest key"| api
    logic -->|SQL| db
    engine -->|"distance queries"| db
    router -->|HTTP| valhalla
    router --> fixtures
    map -->|"map images and styles"| tiles
    osm -.->|"fetched once, saved in the repository"| db
    osm -.->|"Northern California map file"| valhalla
```

**How the parts work together**

1. The simulator sends finished trips to the API. In a real deployment, cars would do this.
2. The backend stores each trip, measures where the car stopped compared with the destination's arrival points, and saves a verdict.
3. If the verdict is *incorrect*, the backend opens an incident. The trip, verdict and incident are saved together, so one never exists without the others.
4. Engineers use the website to group incidents into clusters, investigate them, and recalculate routes through Valhalla or a fixture.
5. QA engineers turn incidents into regression tests and compare two routing configurations.

**Inside the backend**

The backend is a *modular monolith*: one application split into separate packages, one per business area. Each package follows the same pattern (D-1.1, D-1.2):

```mermaid
flowchart LR
    request["HTTP request"] --> r["router.py<br/>URL, input format, allowed roles"]
    r --> s["service.py<br/>business rules, saves changes"]
    s --> p["repository.py<br/>SQL queries"]
    p --> d[("Database")]
```

| Package in `backend/app/modules/` | Responsibility |
|---|---|
| `auth`, `users` | Login, accounts and roles |
| `vehicles`, `trips`, `telemetry` | Cars, their trips and GPS points, and receiving trips |
| `destinations` | Places and their arrival points (read-only through the API) |
| `validation` | Measuring and judging arrivals |
| `incidents` | Reports, status changes and history |
| `clustering` | Finding places where failures repeat |
| `routing` | Routing configurations, Valhalla, fixtures and route replay |
| `regression` | Regression tests, runs and comparisons |
| `analytics` | Figures for the overview page |
| `health` | Reports whether the application and its dependencies are working |

---

## 2. Tech stack and rationale

The project is built for a small engineering team and one city: hundreds to thousands of trips and a few dozen users. The tools were chosen to be easy to run and to handle location data well at that size.

### In use today

| Part | Technology | Why it fits |
|---|---|---|
| Website | React 18, TypeScript in strict mode, Vite 6 | The website is a set of interactive pages behind a login, so it doesn't need pages rendered on the server. Strict TypeScript catches missing values before the code runs (D-1.17). |
| Styling | Tailwind CSS 4 | Styles stay next to the components that use them, without a separate component library (D-8.5). |
| Maps | MapLibre GL JS with OpenFreeMap | Free, open source and needs no account or key (D-8.9). |
| Backend | Python 3.12, FastAPI, Pydantic | FastAPI checks every request against a typed definition and produces the interactive API documentation from the same code. |
| Database access | SQLAlchemy, Alembic | Queries are type-checked. Every change to the tables is a versioned script that can be applied and undone. |
| Database | PostgreSQL 16 with PostGIS 3.4 | PostGIS measures real distances in metres, finds points near each other and checks whether a point is inside a property. Keeping locations beside the other data means one place to query and back up (D-2.1). |
| Routing | Valhalla, pinned to one exact version | Open source, runs on our own machine and uses OpenStreetMap. Pinning stops routes changing without anyone noticing (D-7.14). |
| Map data | OpenStreetMap | Public data that includes building entrances, with an open licence. |
| Running it | Docker Compose | One command starts the same versions on every computer (D-1.3). |
| Testing | Pytest, Vitest, Playwright, GitHub Actions | Covers the backend, the website's logic, and the whole application in a real browser (D-9.1, D-9.6). |

### Recommended hosting (not built)

The project currently runs only on a developer's computer. The requirements leave cloud hosting to a later phase, and no provider has been chosen. If it is deployed, this is the recommended setup:

| Part | Recommendation | Why |
|---|---|---|
| Website | Built files on Amazon S3, served through CloudFront | The built website is only static files. Today's container runs a development server, which isn't meant for public use. |
| Backend | AWS ECS on Fargate, starting with two copies | It runs the existing container without servers to maintain. Two copies keep the API available when one restarts. |
| Database | Amazon RDS for PostgreSQL | It supports PostGIS and handles backups, updates and encrypted storage. |
| Routing | Valhalla in its own container with a permanent disk | It needs several gigabytes of prepared map data that should survive restarts. |
| Keys and passwords | AWS Secrets Manager | Values stay out of files and can be changed in one place. |

AWS is suggested because the requirements already name S3 for a later phase. With more than one backend copy, database changes should run as a separate step before each release. Setting `SKIP_MIGRATIONS=1` turns off the automatic update at startup.

---

## 3. Data models and database schema

There are 19 tables. The diagrams show the main fields. "Optional" means the value can be empty.

### Conventions

- **Ids** are random UUIDs, so nobody can guess another record's address. GPS points use a plain counting number because there are so many of them (D-2.12).
- **Locations** use PostGIS's `geography` type, which stores longitude and latitude and measures in metres (D-2.1).
- **Times** are stored with a time zone (D-2.13).
- **Fixed lists of values**, such as roles and statuses, are text columns that the database checks (D-2.11).
- **Origin of data.** Places record whether they come from OpenStreetMap or were placed by hand. Cars, trips, incidents and software versions record whether they are simulated (D-2.20, D-2.21).

### People, cars, places and trips

```mermaid
erDiagram
    users ||--o{ vehicles : owns
    software_versions ||--o{ vehicles : "currently runs on"
    software_versions ||--o{ trips : "was running during"
    vehicles ||--o{ trips : makes
    destinations ||--o{ destination_arrival_points : has
    destinations ||--o{ trips : "is requested by"
    trips ||--o{ telemetry_events : records

    users {
        uuid id PK
        citext email UK "upper and lower case count as the same"
        text password_hash
        varchar full_name
        varchar role "one of four roles"
        boolean is_active
    }
    vehicles {
        uuid id PK
        varchar anonymized_vehicle_id UK "never the real VIN"
        uuid owner_id FK "optional, empty for simulated cars"
        varchar model
        uuid software_version_id FK
        boolean is_simulated
    }
    software_versions {
        uuid id PK
        varchar version UK
        boolean is_simulated
    }
    destinations {
        uuid id PK
        varchar name
        varchar category
        text address
        geography location "point"
        geography footprint "optional, property outline"
        varchar data_source
        text source_attribution
    }
    destination_arrival_points {
        uuid id PK
        uuid destination_id FK
        varchar label
        varchar kind "main entrance, car park, and so on"
        geography location "point"
        boolean is_primary "at most one active per destination"
        boolean is_acceptable "false for a known wrong place"
        float acceptance_radius_m "optional, 30 m if empty"
        geography frontage_line "optional, street in front"
        boolean is_active
    }
    trips {
        uuid id PK
        varchar external_trip_id UK "id given by the sender"
        varchar payload_hash "detects changed resends"
        uuid vehicle_id FK
        uuid software_version_id FK
        uuid requested_destination_id FK "optional"
        geography origin "point"
        geography requested_point "point"
        geography planned_endpoint "optional, where the route ended"
        geography actual_arrival "optional, where the car stopped"
        float arrival_accuracy_m "optional"
        timestamptz started_at
        timestamptz ended_at "optional"
        varchar status
        varchar simulation_label "optional, simulated trips only"
        boolean is_simulated
    }
    telemetry_events {
        bigint id PK
        uuid trip_id FK
        int sequence_no "unique within a trip"
        timestamptz recorded_at
        varchar event_type
        geography location "point"
        float speed_mps "optional"
        float heading_deg "optional"
        float accuracy_m "optional"
    }
```

### Verdicts, incidents and clusters

```mermaid
erDiagram
    trips ||--o{ arrival_validations : "is judged by"
    incidents ||--o{ arrival_validations : "is judged by"
    trips ||--o{ incidents : "can lead to"
    vehicles ||--o{ incidents : "is involved in"
    destinations ||--o{ incidents : "is the target of"
    software_versions ||--o{ incidents : "was running during"
    users ||--o{ incidents : "reports or is assigned"
    incidents ||--o{ incident_history : has
    clustering_runs ||--o{ incident_clusters : finds
    incident_clusters ||--|{ incident_cluster_members : contains
    incidents ||--o{ incident_cluster_members : "belongs to"

    arrival_validations {
        uuid id PK
        varchar subject_type "trip or incident"
        uuid trip_id FK "optional, one of these two is set"
        uuid incident_id FK "optional"
        varchar outcome
        varchar reason_code
        text explanation "plain English"
        uuid matched_arrival_point_id FK "optional"
        varchar inferred_category "optional"
        varchar attribution "optional, route or final approach"
        jsonb metrics "every measured distance"
        jsonb thresholds "distances used"
        varchar engine_version
        varchar facts_hash "fingerprint of the measured facts"
        boolean is_current "one per trip or incident"
        boolean is_latest_run "one per subject, engine version and thresholds"
    }
    incidents {
        uuid id PK
        varchar source "owner report or detected"
        uuid reporter_id FK "optional"
        varchar client_request_id "optional, prevents duplicates"
        uuid trip_id FK "optional"
        uuid vehicle_id FK
        uuid destination_id FK "optional"
        uuid software_version_id FK
        geography intended_arrival "point"
        geography actual_arrival "point"
        timestamptz occurred_at
        varchar category
        text description
        varchar status
        varchar resolution_reason "optional, only when resolved"
        uuid assigned_to FK "optional"
        int lock_version "prevents lost changes"
        boolean is_simulated
    }
    incident_history {
        uuid id PK
        uuid incident_id FK
        varchar from_status "optional"
        varchar to_status
        uuid changed_by FK "optional, empty if automatic"
        text note "optional"
        timestamptz changed_at
    }
    clustering_runs {
        uuid id PK
        float eps_m "clustering distance"
        int min_points "smallest group"
        varchar_array included_statuses
        varchar input_hash "which incidents were used"
    }
    incident_clusters {
        uuid id PK
        uuid clustering_run_id FK
        uuid destination_id FK "optional"
        varchar category
        geography centroid "point"
        geography hull "optional, outline"
        float radius_m
        int incident_count
        int affected_vehicle_count
        varchar_array affected_software_versions
        timestamptz first_occurred_at
        timestamptz last_occurred_at
    }
    incident_cluster_members {
        uuid cluster_id PK, FK
        uuid incident_id PK, FK
    }
```

### Routing and regression testing

```mermaid
erDiagram
    routing_configurations ||--o{ route_computations : produces
    trips ||--o{ route_computations : "is replayed as"
    incidents ||--o{ regression_tests : "can become"
    destinations ||--o{ regression_tests : "is the target of"
    regression_tests ||--|{ regression_test_arrival_points : "keeps a copy of"
    routing_configurations ||--o{ regression_runs : "is baseline or candidate in"
    regression_runs ||--o{ test_results : has
    regression_tests ||--o{ test_results : "is measured by"
    route_computations ||--o{ test_results : "is judged in"

    routing_configurations {
        uuid id PK
        varchar name "unique with version"
        varchar version
        varchar engine "valhalla or fixture"
        varchar costing "how routes are weighed, e.g. auto"
        jsonb costing_options
        varchar preferred_side "optional"
        text fixture_ref "optional, fixture file name"
        varchar config_hash UK
    }
    route_computations {
        uuid id PK
        uuid trip_id FK "optional"
        uuid routing_configuration_id FK
        varchar request_hash "reuses identical routes"
        varchar status "ok, no route, unavailable, error"
        geography geometry "optional, line"
        geography endpoint "optional, point"
        float distance_m "optional"
        float duration_s "optional"
        varchar map_data_version "optional"
        varchar engine_version "optional"
        text error_detail "optional"
    }
    regression_tests {
        uuid id PK
        varchar name UK
        geography origin "point"
        uuid destination_id FK
        geography intended_point "point"
        varchar expected_outcome "never unknown"
        jsonb thresholds
        uuid incident_id FK "optional"
        boolean is_active
        uuid created_by FK
    }
    regression_test_arrival_points {
        uuid id PK
        uuid regression_test_id FK
        varchar label
        varchar kind
        geography location "point"
        boolean is_primary
        boolean is_acceptable
        float acceptance_radius_m "optional"
        geography frontage_line "optional, street in front"
    }
    regression_runs {
        uuid id PK
        uuid baseline_config_id FK
        uuid candidate_config_id FK
        varchar status "running, completed, failed"
        jsonb summary "optional, counts, or the error"
        uuid triggered_by FK
        timestamptz started_at
        timestamptz finished_at "optional"
    }
    test_results {
        uuid id PK
        uuid regression_run_id FK
        uuid regression_test_id FK
        varchar side "baseline or candidate"
        uuid route_computation_id FK "optional"
        varchar outcome
        text explanation
        boolean passed
        jsonb input_snapshot "everything needed to repeat it"
        jsonb metrics
    }
```

### Rules the database enforces itself

These hold even if two requests arrive at the same moment or a program has a bug (D-5.25, D-2.32):

- A trip is stored once per `external_trip_id`, and a GPS point once per position in the trip.
- A trip can cause at most one automatically detected incident.
- An owner's report is stored once per retry key.
- A destination has at most one active primary arrival point.
- A trip or incident has at most one current verdict.
- The same engine version, thresholds and measured facts store one verdict per trip or incident.
- An incident has a resolution reason exactly when it is resolved.
- A regression run can't compare a configuration with itself.

Location columns that are searched have a spatial index, which lets the database find nearby points without reading the whole table. GPS points have none, because they are only read one trip at a time (D-2.3).

---

## 4. API design flow and documentation

The API is REST: standard HTTP requests and JSON, with every address starting with `/api/v1`. GraphQL and WebSockets aren't used. The pages need a small number of fixed data shapes, and nothing has to update on screen second by second.

Interactive documentation, always matching the running code, is at http://localhost:8000/docs.

### Shared rules

- **Login:** send `Authorization: Bearer <token>`. Only the health checks, sign-up and login work without credentials. Trip ingest uses its own key.
- **Lists** accept `page` and `page_size` (25 by default, 100 at most) and return `{"items": [...], "page": 1, "page_size": 25, "total": 300}`.
- **Locations** are `{"lon": -122.42, "lat": 37.78}`. Lines and areas use GeoJSON, which map libraries can draw directly.
- **Status codes:** 200 success, 201 created, 401 not logged in, 403 role not allowed, 404 not found, 409 conflicts with existing data, 422 invalid input, 502 or 503 routing engine problem. Section 7 shows the error format.

### Primary endpoints

"Engineers" means navigation and QA engineers. "Staff" means engineers and managers.

| Endpoint | Purpose | Who |
|---|---|---|
| `POST /auth/login`, `GET /auth/me` | Log in; the current user | Anyone; logged in |
| `POST /auth/register` | Create a vehicle owner account | Anyone |
| `GET /users`, `GET /users/engineers` | All users; names for assigning work | Managers; staff |
| `GET /vehicles`, `POST /vehicles`, `PATCH /vehicles/{id}` | List; add or edit a car | Logged in (owners: own); owners |
| `POST /telemetry/trips` | Send one complete trip | Ingest key |
| `GET /trips`, `/trips/{id}`, `/trips/{id}/track` | Trips and their GPS tracks | Logged in (owners: own) |
| `GET /destinations`, `/destinations/{id}` | Places and arrival points | Logged in |
| `GET /trips/{id}/validation` | A trip's current verdict | Logged in (owners: own) |
| `POST /trips/{id}/validation` | Judge again, with other distances if wanted | Engineers |
| `GET /validations`, `/validations/simulation-agreement` | All verdicts; how often they match the simulator | Staff |
| `POST /incidents` | Report an incident | Owners |
| `GET /incidents`, `/incidents/{id}` | Incidents with history and verdicts | Logged in (owners: own reports, and detected on own cars) |
| `PATCH /incidents/{id}` | Change status or assignee | Engineers |
| `POST /clustering/runs` | Group open incidents now | Engineers |
| `GET /clustering/runs/latest`, `/clusters`, `/clusters/{id}` | Clusters and their incidents | Staff |
| `POST /trips/{id}/replays` | Calculate the route again | Engineers |
| `GET /routing/configurations` | Routing configurations | Staff |
| `POST /routing/configurations` | Add a routing configuration | QA engineers |
| `POST /regression/tests`, `PATCH /regression/tests/{id}` | Create a test; retire or reactivate it | QA engineers |
| `POST /regression/runs` | Compare baseline and candidate | QA engineers |
| `GET /regression/runs/{id}/comparisons` | Results per test, new failures first | Staff |
| `GET /analytics/overview` | Failure rate and incident counts | Staff |
| `GET /health`, `/health/ready` | Is it running; can it do its work | Anyone |

### Flow 1: a trip arrives and is judged

```mermaid
sequenceDiagram
    participant C as Car or simulator
    participant A as API
    participant V as Validation engine
    participant D as Database

    C->>A: POST /telemetry/trips with ingest key
    A->>A: Check key and input, scramble vehicle id
    A->>D: Save trip and GPS points
    alt Same trip was already stored
        D-->>A: Trip id already exists
        A-->>C: 200 if identical, 409 if different
    else New trip
        A->>V: Judge the arrival
        V->>D: Measure distances with PostGIS
        V->>D: Save verdict and explanation
        opt Verdict is incorrect
            A->>D: Open an incident
        end
        A->>D: Commit everything together
        A-->>C: 201 with verdict and incident id
    end
```

The examples in this section are shortened, and some of their ids and coordinates are made up. A trip request, which would normally have a GPS event about every five seconds:

```json
{
  "external_trip_id": "sim-s42-00164",
  "vehicle": {"vehicle_identifier": "SIM-VEH-0001", "model": "model_y"},
  "software_version": "2026.48.2",
  "is_simulated": true,
  "origin": {"lon": -122.4312, "lat": 37.7689},
  "requested_destination_id": "52f61a98-6425-578d-9513-cb77fb486b0c",
  "requested_destination_text": "CPMC Van Ness Campus",
  "requested_point": {"lon": -122.4216, "lat": 37.7862},
  "planned_endpoint": {"lon": -122.4217, "lat": 37.7855},
  "actual_arrival": {"lon": -122.4217, "lat": 37.7855},
  "arrival_accuracy_m": 4.0,
  "started_at": "2026-12-01T17:00:00Z",
  "ended_at": "2026-12-01T17:12:00Z",
  "status": "completed",
  "events": [
    {
      "sequence_no": 0,
      "recorded_at": "2026-12-01T17:00:00Z",
      "event_type": "gps_fix",
      "location": {"lon": -122.4312, "lat": 37.7689},
      "speed_mps": 0,
      "accuracy_m": 4.0
    }
  ]
}
```

Response, `201 Created`:

```json
{
  "trip_id": "46778330-192b-48f2-9843-fef759a446f3",
  "external_trip_id": "sim-s42-00164",
  "created": true,
  "events_received": 1,
  "events_inserted": 1,
  "validation_outcome": "incorrect",
  "validation_reason": "WRONG_SIDE_OF_ROAD",
  "incident_id": "8f0c2a51-6d3e-4b7a-9c1f-2e5d7a904b16"
}
```

**How the engine decides.** The rules run in a fixed order, and the first one that applies gives the verdict (D-5.3):

```mermaid
flowchart TB
    start(["Where did the car stop?"]) --> q1{"Is there enough<br/>data to judge?"}
    q1 -->|"no: trip cancelled, no location,<br/>or GPS worse than 50 m"| unknown["Unknown"]
    q1 -->|yes| q2{"Did it stop at<br/>another property?"}
    q2 -->|yes| address["Incorrect:<br/>wrong address"]
    q2 -->|no| q3{"Within the radius of an arrival<br/>point, on the same side<br/>of the street?"}
    q3 -->|"primary point"| success["Success"]
    q3 -->|"another acceptable point"| alternate["Acceptable alternate"]
    q3 -->|"known wrong point"| wrong["Incorrect: wrong entrance,<br/>driveway or parking"]
    q3 -->|"too close to tell a right<br/>point from a wrong one"| unknown
    q3 -->|no| q4{"Just across the street<br/>from an entrance?"}
    q4 -->|yes| side["Incorrect:<br/>wrong side of road"]
    q4 -->|no| q5{"Off the property and more than<br/>100 m from every entrance?"}
    q5 -->|yes| address
    q5 -->|no| entrance["Incorrect:<br/>wrong entrance"]
```

For every incorrect arrival, the engine also judges where the planned route ended. This separates "the route was wrong" from "the route was right, but the car stopped elsewhere" (D-5.9).

### Flow 2: an owner reports an incident and an engineer works on it

```mermaid
sequenceDiagram
    actor O as Vehicle owner
    actor E as Engineer
    participant W as Website
    participant A as API
    participant D as Database

    O->>W: Fill in and send the report
    W->>A: POST /incidents with Idempotency-Key
    A->>D: Check the car belongs to the owner
    A->>D: Save report, first history entry and verdict
    A-->>W: 201, or 200 if this report was already stored
    W-->>O: Show the report and its verdict
    E->>W: Open the incident
    W->>A: GET /incidents/{id}
    A-->>W: Incident with lock_version 1
    E->>W: Change the status
    W->>A: PATCH /incidents/{id} with lock_version 1
    alt Nobody changed it in the meantime
        A->>D: Save status and history entry together
        A-->>W: 200 with lock_version 2
    else Someone else changed it first
        A-->>W: 409 INCIDENT_VERSION_CONFLICT
        W-->>E: Show the newer version, ask to try again
    end
```

Report request:

```json
{
  "vehicle_id": "9430abc4-0028-4d4d-bf07-d710f1c09c59",
  "destination_id": "5b0f6c1e-93d7-5a42-8c66-0d2b7e41f3a8",
  "intended_destination_text": "Saint Mary's Medical Center",
  "intended_arrival": {"lon": -122.4541, "lat": 37.7739},
  "actual_arrival": {"lon": -122.4536, "lat": 37.7746},
  "occurred_at": "2026-12-29T16:12:30Z",
  "description": "Stopped at the wrong door.",
  "category": "incorrect_entrance"
}
```

The response is the stored incident with its `status`, `lock_version`, `history` and `validation` (the verdict). The car's model and software version are copied from the car's record, so they can't be mistyped.

Status change request and the allowed moves:

```json
{"lock_version": 1, "status": "under_investigation", "note": "Checking the route."}
```

```mermaid
stateDiagram-v2
    state "Under investigation" as UnderInvestigation
    state "Pending validation" as PendingValidation
    [*] --> Reported
    Reported --> UnderInvestigation
    UnderInvestigation --> Confirmed
    Confirmed --> PendingValidation
    PendingValidation --> Resolved: fixed or other reason
    Confirmed --> UnderInvestigation
    PendingValidation --> UnderInvestigation
    Reported --> Resolved: not fixed
    UnderInvestigation --> Resolved: not fixed
    Confirmed --> Resolved: not fixed
    Resolved --> UnderInvestigation: reopened
```

"Not fixed" means closed as a duplicate, not reproducible or expected behaviour. "Fixed" is only accepted after "Pending validation" (D-5.18).

### Flow 3: a QA engineer compares two routing configurations

```mermaid
sequenceDiagram
    actor Q as QA engineer
    participant A as API
    participant R as Routing service
    participant X as Valhalla or fixture
    participant V as Validation engine
    participant D as Database

    Q->>A: POST /regression/runs with baseline and candidate
    A->>D: Load active tests and their saved arrival points
    loop Each test, with both configurations
        A->>R: Route from origin to destination
        R->>D: Look for the same route already calculated
        opt Not found
            R->>X: Calculate the route
            R->>D: Save the route
        end
        A->>V: Judge where the route ends
        V-->>A: Verdict
    end
    alt Routing engine stopped working
        A->>D: Discard partial results, save the run as failed
        A-->>Q: 503 or 502
    else Finished
        A->>D: Save results and summary
        A-->>Q: 201 with new, resolved and unchanged counts
    end
```

Request:

```json
{
  "baseline_configuration_id": "04a3d461-6a2b-430c-a940-1ab21e94468f",
  "candidate_configuration_id": "d58c03bc-9e27-434c-91be-1df2bacbda6d"
}
```

The `summary` in the response, from comparing demo builds 2026.44.0 and 2026.48.2:

```json
{
  "tests": 34,
  "baseline_passed": 22,
  "candidate_passed": 14,
  "new_failures": 8,
  "resolved_failures": 0,
  "unchanged_passing": 14,
  "unchanged_failing": 12
}
```

`GET /regression/runs/{id}/comparisons` then returns both verdicts and explanations for each test.

---

## 5. Authentication and security

### User sessions

- **Logging in** returns a signed token (a JWT) that the browser sends with each request. It expires after 30 minutes, and there is no automatic renewal (D-3.1, D-3.2).
- **The server doesn't store sessions**, but it does load the user from the database on every request. Deactivating someone or changing their role takes effect immediately (D-3.10).
- **The browser keeps the token** in `sessionStorage`, which is cleared when the tab closes. When a token expires, a box asks for the password again without losing what is on the page (D-8.6).
- **Passwords** need at least 12 characters and are stored as bcrypt hashes, which are slow to guess. Every failed login gives the same message and takes about the same time, so it doesn't reveal which emails have accounts (D-3.6 to D-3.9).

### Permissions

Each endpoint lists the roles it accepts, and the server checks them. The website hides buttons a role can't use, but only as a convenience (D-3.13, D-8.7). An automated test checks that every endpoint outside a short public list refuses callers without credentials (D-9.5).

Owners can only read their own cars and trips, their own reports, and incidents detected on their cars (D-5.28). Asking for someone else's returns "not found" rather than "forbidden", so the answer doesn't confirm that the record exists. Signing up always creates an owner account; nobody can give themselves another role (D-3.14).

### Keys and secrets

| Secret | Used for | If it leaks |
|---|---|---|
| `JWT_SECRET_KEY` | Signing login tokens (at least 32 characters) | Change it. Everyone has to log in again. |
| `TELEMETRY_INGEST_KEY` | Sending trips to `POST /telemetry/trips` | Change it here and in every sender. |
| `VEHICLE_ID_HMAC_SECRET` | Scrambling vehicle ids | Changing it makes every known car look new, so plan a data update first. |
| `POSTGRES_PASSWORD` | Database access | Change it in the database and in the settings. |

All four come from environment variables or the `.env` file, which git ignores. The application won't start without them. It never uses a built-in value (D-1.7).

### Sensitive data

- **Vehicle ids.** The real VIN is never stored or logged. It is replaced by a keyed hash (HMAC-SHA256): the same car always gets the same code, and the code can't be matched to a VIN without the secret (D-4.3).
- **Locations.** Exact positions are needed to judge an arrival, so they are stored, and access is limited by role. They are kept out of the logs, and rejected input is never repeated in error messages (D-1.11, D-1.13).
- **Clusters.** Owners can't see them, because they would show where other people's cars stopped (D-6.12).
- **Background map.** The browser loads it directly from OpenFreeMap, whose server can see which area is being viewed. `VITE_MAP_STYLE_URL` can point to a different server.

### What is not protected yet

These don't matter for local use with simulated data. They need to be done before the system handles real cars or is reachable from the internet:

| Gap | What to add |
|---|---|
| No HTTPS | A load balancer or web server in front that only accepts HTTPS |
| No limit on login attempts | A limit at that same server; see section 7 |
| One ingest key for all senders | A separate key per car or sender, so one can be cancelled alone |
| Locations are kept forever | A retention period, and a job that deletes or blurs older GPS points |
| A single token can't be cancelled | A list of cancelled tokens. Each token already has its own id for this (D-3.3). |
| Database storage isn't encrypted by the project | Encrypted storage from the hosting provider |

---

## 6. Key architectural trade-offs

### Trade-off 1: one application instead of several services

**Decision:** one backend application and one database, split into packages (D-1.1).

**Alternative considered:** separate services for ingest, validation, incidents and routing, each deployed alone.

**Why this wins here:** saving a trip, its verdict and its incident has to succeed or fail as a whole. In one database this is a single transaction. Across services it would need extra messaging and code to repair half-finished work. The project is also built and run by a very small team, and one application is much easier to test and debug.

**What it costs:** all parts are released together and share the same computing power. If one part grows much faster than the rest, its package is a clear starting point for moving it into a service of its own.

### Trade-off 2: judge each trip while it is being received

**Decision:** the verdict and incident are created in the same request that stores the trip (D-5.13).

**Alternative considered:** store the trip, place it in a queue (with Kafka, or Redis and Celery), and let a background worker judge it later.

**Why this wins here:** every stored trip has a verdict straight away, and the sender gets it in the response. Judging is fast: receiving, storing and judging a trip took about 17 ms at the median. A queue would add another system to run and a period in which trips have no verdict. The requirements also leave these tools to a later phase.

**What it costs:** a bug in the validation engine would stop trips from being stored until it is fixed. Senders can safely resend, so nothing is lost if they keep their data. If volume grows beyond what one request can handle, the same validation code can be called by a worker.

### Trade-off 3: fixed rules instead of a score or a trained model

**Decision:** PostGIS measures the distances, then plain Python applies rules in a fixed order (D-5.2, D-5.3).

**Alternatives considered:** a score that combines all distances, or a machine learning model trained on past trips.

**Why this wins here:** the requirements ask for the same answer every time and a reason for every result. With fixed rules, each verdict names the one rule that decided it, and an engineer can check it by hand. Regression testing depends on this too: if the judge changed its mind between runs, a "new failure" might not be the route's fault. There is also no real, labelled data to train a model on.

**What it costs:** arrival points have to be entered for each destination, and unusual places may need a new rule. Any change to a rule needs a new engine version, so old and new verdicts aren't mixed up. Changed destination data gives a new verdict the next time a trip is validated; `make validate` finds every trip this affects (D-5.24, D-5.26).

### Trade-off 4: real mapped entrances instead of computed ones

**Decision:** every arrival point comes from an OpenStreetMap element. Where the map had no main entrance (San Francisco General, Chinese Hospital and Saint Francis), this project added the door to OpenStreetMap and fetched it from there (D-4.22).

**Alternatives considered:** keep an approximate entrance, computed as the building corner nearest the street in the address, or type the coordinates into the seed code.

**Why this wins here:** a verdict is only as good as the entrance it is measured against. At San Francisco General the computed corner was about 200 m from the mapped door, while the acceptance radius is 25 m, so a car at the real door would not have matched the main entrance. Using the public map also means that anyone can check a point.

**What it costs:** the data depends on the map being right, and nobody else has checked the three added doors yet. San Francisco General's door is about 95 m from the nearest named street, too far for a frontage line, so the application can't detect a stop on the wrong side of the road there. Moving an entrance also changes the simulated trips, so existing demo data has to be recreated.

---

## 7. Error handling, logging and edge cases

### One error format

Every error has the same shape, so the website needs only one way to read them (D-1.9):

```json
{
  "error": {
    "code": "INCIDENT_VERSION_CONFLICT",
    "message": "The incident was changed by someone else; reload it and try again.",
    "details": {"current_lock_version": 5},
    "request_id": "6785c125a27d4c16a66d4cdd1267efa8"
  }
}
```

`code` is for programs, `message` is for people, and `request_id` finds the matching lines in the log. Unexpected errors return a general message, with the details written only to the log (D-1.10).

### When something fails

| What fails | What happens |
|---|---|
| Database | Requests that need it fail with a general 500 error, and `/health/ready` returns 503 so that traffic can be stopped. |
| Valhalla | Only replays and comparisons that use it fail, with 503 or 502. Everything else works, fixtures included. `/health/ready` reports "degraded" but stays at 200 (D-1.14). |
| Valhalla, partway through a regression run | Partial results are discarded and the run is stored as failed with the reason, because half a comparison would mislead (D-7.11). |
| Background map | After 8 seconds, the map uses a plain background and still draws the project's data (D-8.9). |
| Any step while saving | The whole change is undone, so nothing is left half-saved. |
| Loading data on a page | An error message with a "Try again" button. |

### Retries

A request can fail after the server has already saved it, so resending must never create a duplicate:

- **Trips** are recognised by their id and a hash of their content. The same trip sent again returns 200 and stores nothing. The same id with different content returns 409 (D-4.5).
- **Incident reports** carry an `Idempotency-Key`. The website keeps the same key until the report is edited (D-5.16, D-8.13).
- **The simulator** tries up to three times after a connection error or a server error, waiting a little longer each time (D-4.20).
- **Valhalla** isn't retried automatically. A call gives up after 10 seconds by default, the failure is stored, and the engineer can try again.

### Edge cases

| Situation | Handling |
|---|---|
| GPS is too inaccurate, or the trip was cancelled | The verdict is "unknown" and doesn't count in the failure rate (D-5.4, D-8.2). |
| Two entrances are closer together than GPS can tell apart | If one is primary and one is an alternate, the primary wins. If one is right and one is wrong, the verdict is "unknown" (D-5.5). |
| The car is close to the entrance but across the street | The engine checks whether a line from the entrance to the car crosses the street (D-5.6). |
| Two engineers edit the same incident | The second gets a 409 and sees the newer version (D-5.19). |
| An engineer tries different distances on one trip | A separate verdict is stored. It doesn't change the dashboard or open an incident (D-5.13, D-8.3). |
| The map data or routing engine is updated | Saved routes from the old version are no longer reused (D-7.4). |
| No route exists between two points | It is recorded as a result, not as an engine failure (D-7.6). |

### Rate limiting (not built)

There is no rate limiting today. Counting requests reliably across several copies of the application needs shared storage, which was left to a later phase (D-3.22). The slow password check makes guessing harder but doesn't replace a limit.

Before going live, limits belong at the load balancer or web server in front of the application. Suggested starting values:

| Endpoint | Suggested limit |
|---|---|
| `POST /auth/login` | 5 per minute per address |
| `POST /auth/register` | 5 per hour per address |
| `POST /telemetry/trips` | 60 per minute per sender |
| Everything else | 300 per minute per user |

### Logging and monitoring

**Built:** the backend writes one JSON object per line. Each request is logged with its id, method, path, status code and duration:

```json
{
  "timestamp": "2026-12-29T16:12:37.957234+00:00",
  "level": "INFO",
  "logger": "app.access",
  "message": "request",
  "request_id": "90a905da57274913a73fc24502026721",
  "method": "POST",
  "path": "/api/v1/auth/login",
  "status_code": 200,
  "duration_ms": 168.5
}
```

Login attempts are logged by user id. Passwords, emails, vehicle ids and coordinates are not logged (D-1.12, D-1.13, D-3.20). `/health` shows that the application is running, and `/health/ready` that it can do its work.

**Recommended, not built:** collect the logs in one place and send an alert when:

- `/health/ready` fails for more than one minute.
- More than 1% of requests return a 5xx status over five minutes.
- Failed logins rise well above their usual level.
- No trips have arrived for longer than expected.

---

## 8. Key metrics

**How to read the baselines.** They were measured on 29 December 2026, on a new installation with the standard demo data (300 simulated trips, seed 42). Failure figures therefore describe faults that were put into the demo data on purpose, not real cars. Response times come from one Mac with one user at a time, so they will be higher on shared servers.

**The targets are proposals.** The requirements don't set any numbers, so the team should confirm or change them.

### Navigation outcomes

| Metric | How it's measured | Target and impact |
|---|---|---|
| **Navigation failure rate** | Incorrect arrivals ÷ (success + acceptable alternate + incorrect), for completed trips. Shown on the overview; `failure_rate` in `GET /analytics/overview`. | **Baseline:** 32.4% (89 of 275). **Target:** falls with each release. This is the main measure of whether drivers reach the right place. |
| **Failure rate change between versions** | Failure rate of the newest version minus that of the version before it, from `by_software_version` in the same response. | **Baseline:** up 30.8 percentage points (29.6% to 60.4%), from the built-in faults. **Target:** no increase of more than 1 point. Shows a bad release from real trips. |
| **New failures per candidate** | `summary.new_failures` of a completed regression run. | **Baseline:** 8 of 34 tests for build 2026.48.2. **Target:** 0 before release. Finds a bad build before drivers use it. |
| **Failures at recurring locations** | Sum of `incident_count` over the latest run's clusters ÷ open incidents when it ran. | **Baseline:** 74% (66 of 89, in 6 places). **Target:** below 40%. A high share means that fixing a few places removes most failures. |

### Quality of the verdicts

| Metric | How it's measured | Target and impact |
|---|---|---|
| **Verdict agreement** | Trips where the verdict matches what the simulator intended ÷ all labelled trips. `agreement_rate` in `GET /validations/simulation-agreement`, or `make validate`. | **Baseline:** 99.3% (298 of 300). **Target:** at least 99% after every rule change. The other figures are only as good as this one. |
| **Unknown rate** | Completed trips with an "unknown" verdict ÷ all completed trips. `unknown` and `completed_trips` in `GET /analytics/overview`. | **Baseline:** 7.4% (22 of 297). **Target:** below 5%. Fewer unknowns mean fewer failures missed for lack of data. |

### Team and system

| Metric | How it's measured | Target and impact |
|---|---|---|
| **Median time to resolve an incident** | Time from the incident's creation to its last change to "resolved". Not on the dashboard yet; use the query below. | **Baseline:** none, because the demo incidents are all open. **Target:** under 14 days. Shows whether finding failures leads to fixing them. |
| **API response time** | 95th percentile of `duration_ms` in the request log: 95 of 100 requests are at least this fast. | **Baseline:** 2 to 4 ms for common pages' data, 173 ms for login (slow on purpose), 29 ms for receiving a trip. **Target:** under 300 ms on shared servers, so pages feel immediate. |
| **Regression run time** | `finished_at` minus `started_at` of a run. | **Baseline:** about 1.4 s for 34 tests with Valhalla. **Target:** under 30 s. Beyond that, move runs to a background worker so the request doesn't time out. |

```sql
-- Median time to resolve
SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY h.changed_at - i.created_at)
FROM incidents i
JOIN LATERAL (
    SELECT max(changed_at) AS changed_at
    FROM incident_history
    WHERE incident_id = i.id AND to_status = 'resolved'
) h ON true
WHERE i.status = 'resolved';
```

---

## What comes later

The requirements leave these to later phases, and the package structure leaves room for them:

- **Background workers** (Celery with Redis) for scheduled clustering and large regression runs.
- **Kafka** for receiving trips continuously from many cars.
- **AWS S3** for storing raw GPS data outside the database.
- **AI-assisted investigation** that suggests causes to engineers. The fixed rules would still give the verdict.

Unanswered design questions are listed at the end of [decisions.md](decisions.md#open-questions).
