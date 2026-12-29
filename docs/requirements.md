Role

Act as a senior full-stack software engineer with experience in backend systems, REST APIs, geospatial databases, and automotive navigation software.

Help me build a production-quality, backend-focused full-stack application called Arrival QA, targeted toward Tesla's Maps and Navigation Validation engineering domain.

1. Project Overview

Tesla owners experience recurring navigation failures where their vehicles route them to incorrect addresses, driveways, entrances, or parking locations.

Arrival QA is a navigation validation platform that allows vehicle owners to report navigation failures and engineers to detect, investigate, reproduce, and track these failures.

The long-term objective is to improve navigation reliability and help engineers identify regressions introduced by software updates.

This is an independent portfolio project using public mapping data, open-source routing engines, and simulated vehicle telemetry.

2. Phase 1 Objective

Build a fully functional MVP that supports the complete workflow from incident reporting to navigation failure detection, investigation, and basic regression testing.

Prioritize backend correctness, maintainability, reproducibility, and a clean user experience.

3. Technology Stack

Frontend

React

TypeScript

Vite

Tailwind CSS

MapLibre GL JS

Backend

Python

FastAPI

Pydantic

SQLAlchemy

Alembic

Database

PostgreSQL

PostGIS

Navigation and geospatial data

Valhalla routing engine

OpenStreetMap

Development and testing

Docker

Docker Compose

Pytest

GitHub Actions

4. Architecture

Use a modular monolith architecture with clearly defined responsibilities.

Organize the backend into modules for:

Authentication and authorization

Vehicle management

Trip management

Telemetry ingestion

Navigation incident management

Arrival validation

Geographic clustering

Regression testing

Analytics

Keep the architecture extensible so Kafka, Redis, Celery, AWS S3, and AI-based investigation capabilities can be introduced in future phases.

5. User Roles

Implement four role-based user types:

Vehicle Owner

Report navigation incidents.

Submit intended destinations and actual arrival locations.

View previously submitted incidents and their statuses.

Navigation Engineer

View and investigate reported and automatically detected navigation failures.

Inspect trip metadata, coordinates, route data, and software versions.

Identify recurring failures at geographic locations.

QA Engineer

Create reproducible navigation test scenarios.

Execute tests against available routing configurations.

Compare test results and identify regressions.

Update incident resolution statuses.

Engineering Manager

View aggregate navigation reliability metrics.

Monitor recurring failure locations.

6. Functional Requirements

FR-01 — Authentication

Implement secure authentication using JWT access tokens, password hashing, and role-based authorization.

Enforce permissions on the backend.

FR-02 — Navigation Incident Reporting

Allow vehicle owners to submit incidents containing:

Intended destination

Intended arrival coordinates

Actual arrival coordinates

Vehicle model

Software version

Incident timestamp

Incident description

Navigation failure category

Support categories including:

Incorrect address

Incorrect entrance

Incorrect driveway

Incorrect parking location

Incorrect side of the road

FR-03 — Vehicle Telemetry Simulation

Build a Python-based simulator that generates realistic navigation trip records using public geographic data.

Each trip should include:

Unique trip identifier

Anonymized vehicle identifier

Vehicle software version

Trip origin

Requested destination

Planned route endpoint

Actual arrival coordinates

Timestamped GPS coordinates

Trip completion status

Generate successful trips, incorrect arrivals, recurring failures, and legitimate alternate arrivals.

Ensure simulated data is clearly identified.

FR-04 — Arrival Validation Engine

Implement a deterministic backend service that evaluates navigation outcomes.

The engine must:

Calculate geographic distance using PostGIS.

Compare actual arrivals against acceptable destination arrival points.

Detect discrepancies between requested destinations, planned endpoints, and actual arrivals.

Support multiple acceptable arrival points per destination.

Support configurable distance thresholds.

Return an unknown result when insufficient destination or location data is available.

Explain the reason behind every validation result.

Possible outcomes:

Successful arrival

Incorrect arrival

Acceptable alternate arrival

Unknown

Account for situations where two nearby points belong to different properties or entrances.

FR-05 — Geographic Incident Clustering

Use PostGIS to identify recurring navigation failures based on geographic proximity, destination identity, and failure category.

Allow engineers to inspect:

Cluster location

Number of incidents

Affected vehicles

Affected software versions

First and most recent occurrence

Make the geographic clustering distance configurable.

FR-06 — Navigation Scenario Replay

Integrate Valhalla through a dedicated routing service abstraction.

Allow engineers to reconstruct navigation scenarios using stored trip origins and destinations.

Store route geometries, endpoint coordinates, routing configuration, and available map version identifiers.

Implement graceful error handling when the routing service is unavailable.

Distinguish historical trip visualization from route recomputation.

FR-07 — Regression Testing

Allow QA engineers to create navigation test cases from historical incidents.

Each test case should contain:

Origin

Intended destination

Acceptable arrival points

Expected validation outcome

Routing configuration

Associated incident, if applicable

Support comparison of baseline and candidate routing results.

Identify newly introduced failures, resolved failures, and unchanged results.

Use versioned open-source routing configurations or simulated fixtures to demonstrate regression testing. Preserve the inputs and results required for reproducibility.

FR-08 — Engineering Dashboard

Create a responsive dashboard containing:

Total completed trips

Confirmed successful arrivals

Confirmed navigation failures

Navigation failure rate

Unknown validation outcomes

Open incidents

Resolved incidents

Recurring geographic failure clusters

Navigation failure trends by software version

Clearly define the denominator used for failure-rate calculations.

FR-09 — Interactive Map

Use MapLibre GL JS to display:

Trip origins

Intended destinations

Actual arrival locations

Acceptable arrival points

Route geometries

Geographic incident clusters

Allow engineers to select map markers and inspect associated incident information.

FR-10 — Incident Lifecycle Management

Support the following incident statuses:

Reported

Under investigation

Confirmed

Pending validation

Resolved

Maintain a timestamped history of status changes and the responsible user.

7. Database Requirements

Design a normalized relational database schema with appropriate foreign keys, constraints, uniqueness rules, and indexes.

Include entities for:

users

vehicles

destinations

destination_arrival_points

trips

telemetry_events

incidents

incident_clusters

incident_history

regression_tests

test_results

Use PostGIS spatial data types and spatial indexes where appropriate.

Use Alembic for all database schema migrations.

Handle duplicate telemetry submissions and incident processing safely.

8. API Requirements

Design versioned RESTful APIs under /api/v1/.

Provide endpoints for:

Authentication

Users

Vehicles

Trips

Telemetry ingestion

Incidents

Destinations

Arrival validation

Incident clusters

Regression tests

Dashboard analytics

Use appropriate HTTP methods, status codes, request validation, error responses, pagination, and filtering.

Provide interactive API documentation through FastAPI's Swagger UI.

9. Frontend Design Requirements

Create a professional automotive engineering dashboard with a modern, clean design.

Implement the following pages:

Login

Overview dashboard

Navigation incidents

Incident details

Geographic failure map

Trip explorer

Regression testing

Incident reporting

Include loading states, empty states, error handling, filtering, and responsive layouts.

Use reusable components and strictly typed API responses.

10. Seed Data

Provide reproducible seed data based on public locations in San Francisco, initially focusing on hospitals and other destinations with multiple entrances.

Include at least:

30 navigation test scenarios

10 destinations

Multiple acceptable arrival points

Multiple simulated software versions

Successful and failed trips

Recurring navigation failures

Legitimate alternate arrivals

Deliberately introduced regression scenarios

Clearly distinguish verified public geographic information from simulated vehicle behavior.

11. Engineering Standards

Use clean, human-readable code with meaningful variable and function names.

Include natural comments where they help explain non-obvious logic.

Follow separation of concerns and SOLID principles where appropriate.

Use type hints throughout the Python backend.

Avoid unnecessary abstractions and dependencies.

Use environment variables for configuration.

Never hardcode credentials or API keys.

Implement structured logging and consistent error handling.

Protect sensitive vehicle and user location information.

Use database transactions for related operations.

Make processing idempotent where necessary.

Write unit and integration tests for critical backend functionality.

12. Expected Deliverables

Working FastAPI backend.

Working React and TypeScript frontend.

PostgreSQL and PostGIS database with migrations.

Valhalla routing integration.

Vehicle telemetry simulator.

Navigation arrival validation engine.

Geographic incident clustering.

Basic regression testing functionality.

Engineering dashboard with interactive maps.

Docker Compose development environment.

Automated test suite.

GitHub Actions CI pipeline.

README with setup instructions, architecture overview, API documentation, assumptions, and known limitations.

Example environment configuration file.

13. Implementation Process

Before writing code:

Inspect the existing repository.

Review all project requirements.

Identify dependencies between features.

Propose the repository structure.

Design the database schema and relationships.

Define the API contracts.

Create a phased implementation plan and acceptance criteria.

Then implement the application incrementally:

Step 1: Project scaffolding and Docker environment

Step 2: Database models and migrations

Step 3: Authentication and authorization

Step 4: Trip management and telemetry simulator

Step 5: Incident reporting and arrival validation

Step 6: Geographic clustering

Step 7: Routing integration and regression testing

Step 8: Frontend dashboard and interactive maps

Step 9: Automated testing and CI

Step 10: End-to-end verification and documentation

After each step, run the relevant tests, diagnose failures, and fix them before proceeding.

14. Acceptance Criteria

Phase 1 is complete when I can:

Start the development environment through Docker Compose.

Log in using the supported user roles.

Generate and ingest simulated vehicle trips.

Submit and investigate navigation incidents.

Automatically detect incorrect arrivals.

Identify recurring failures geographically.

Visualize trips and incidents on an interactive map.

Replay navigation scenarios.

Compare baseline and candidate regression results.

View accurate dashboard metrics.

Successfully run the automated test suite.

Focus exclusively on Phase 1. Defer Kafka, Redis, Celery, cloud infrastructure, and AI agents to subsequent phases.

Begin by reviewing the requirements and designing the implementation plan. Then proceed with implementation and verification.