# Arrival QA

Cars sometimes navigate to the wrong place: the loading dock instead of the main entrance, the wrong driveway, or the opposite side of the street. Arrival QA finds those failures, helps engineers work out why they happened, and checks whether a new routing version fixes them or makes them worse.

It does this in four steps:

1. **Collect.** Cars send their trips to the application, and owners can report a bad arrival themselves.
2. **Judge.** Each arrival is compared with the known entrances of the destination. The result is successful, acceptable alternate, incorrect or unknown, with a written reason.
3. **Investigate.** Every incorrect arrival becomes an incident that engineers can view on a map, assign and work through. Incidents that keep happening at one spot are grouped together.
4. **Retest.** Past failures become regression tests: saved trips that are routed again with an old and a new routing setup, to see what broke and what was fixed.

> This is an independent portfolio project, not affiliated with any vehicle manufacturer. The hospitals, entrances and streets come from OpenStreetMap. **All vehicle trips are simulated** and labelled that way in the application.

**Contents:** [How it works for each role](#how-it-works-for-each-role) · [Run the project](#run-the-project) · [Tests](#tests) · [API](#api) · [Assumptions and limitations](#assumptions-and-limitations) · [Repository layout](#repository-layout)

For how the system is built, see [docs/architecture.md](docs/architecture.md).

## How it works for each role

There are four roles. Each sees only the pages and buttons it can use, and the server checks the same rules on every request.

| | Vehicle owner | Navigation engineer | QA engineer | Engineering manager |
|---|---|---|---|---|
| Report an incident | Yes | – | – | – |
| See incidents and trips | Own only | All | All | All |
| Overview, failure map and regression results | – | Yes | Yes | Yes |
| Assign incidents and change their status | – | Yes | Yes | – |
| Update clusters and replay routes | – | Yes | Yes | – |
| Create regression tests and run comparisons | – | – | Yes | – |

### Vehicle owner

*"My car took me to the wrong entrance. I want to report it and see what happens next."*

1. **Add your car.** The first time you open **Report an incident**, you enter the car's identification number (VIN), model and software version. The VIN is turned into a scrambled code before it is saved, so the original can't be read back.
2. **Say where you wanted to go.** Pick a known destination, or type a name and click the map.
3. **Say where you ended up.** Click the map or enter the coordinates.
4. **Describe the problem.** Choose what went wrong (address, entrance, driveway, parking location or side of the road), when it happened, and add a description.
5. **Send it.** The application checks the report straight away and shows its verdict, for example: *"The car stopped 0 m from 'Side entrance, Fulton Street', a known wrong arrival point."*
6. **Follow it.** **Incidents** lists your reports, plus wrong arrivals the application detected on your cars by itself. Opening one shows its status, every status change so far and any notes engineers left.

If your connection drops while sending, press send again: the same report is stored only once. If your login expires, you enter your password again and keep what you typed.

You only see your own cars and trips, your own reports, and incidents detected on your cars.

### Navigation engineer

*"Arrivals are failing somewhere. I want to find out where, and whether the route or the last few metres is to blame."*

1. **Start at the Overview.** It shows the failure rate, the open incidents, and **Recurring failure locations**: places where at least three open incidents of the same kind happened within 25 m of each other. Press **Update clusters** to include the latest incidents.
2. **Open the Failure map.** Every incident is a dot where the car actually stopped, and clusters are numbered circles. Select one to see the details, or filter by status, failure type or destination.
3. **Open an incident.** The map shows where the car should have stopped, where it did stop, the GPS track and the destination's known entrances. The verdict explains which rule decided the result. It also says whether the planned route already ended in the wrong place, or the route was right and the car stopped elsewhere.
4. **Replay the route.** Choose a routing configuration (a saved set of routing settings) and press **Recompute route**. The new route is drawn next to the recorded track, with a verdict on where it would have ended.
5. **Move the incident along.** Assign it, change its status and leave a note:

   `Reported → Under investigation → Confirmed → Pending validation → Resolved`

   An incident can also be resolved early as a duplicate, not reproducible or expected behaviour, and a resolved one can be reopened. "Fixed" can only be chosen after "Pending validation", so nothing is marked fixed without a check.

If two engineers change the same incident at once, the second is shown the newer version and asked to try again.

### QA engineer

*"A new routing build is ready. I want to know what it breaks before drivers do."*

QA engineers can do everything a navigation engineer can, and they also own regression testing.

1. **Turn a failure into a test.** On an incident's page, press **Create regression test**. The test saves the starting point, the destination, its entrances and the expected result. These are copied, so later map edits don't change what the test checks. You can also create a test from any starting point and destination.
2. **Compare two configurations.** On **Regression testing**, choose a *baseline* (the version you trust) and a *candidate* (the version you are checking), then press **Run all active tests**.
3. **Read the result.** Each test is routed with both versions and marked as a **new failure**, a **resolved failure** or **unchanged**. New failures are listed first, and each one shows both verdicts and why they differ.
4. **Retire old tests.** A test can't be edited, so old results keep their meaning. It can be retired and brought back.
5. **Close the loop.** When a fix passes, move the incident from "Pending validation" to "Resolved" with the reason "Fixed".

To see it work with the demo data, compare `sim-nav-fixture 2026.44.0` with `sim-nav-fixture 2026.48.2`. The newer build was given two faults on purpose, and the run finds 8 new failures at the two affected hospitals.

### Engineering manager

*"Is navigation getting better or worse, and where are the problems?"*

Managers can read everything and change nothing. The **Overview** answers most questions:

- **Failure rate.** Incorrect arrivals divided by the trips that could be judged. Trips without enough data are left out and counted separately as "Unknown", so missing data can't make the rate look better or worse. The definition is printed under the number.
- **Failure rate by software version.** In the demo data, version 2026.48.2 fails 60.4% of the time, compared with 29.6% for the version before it.
- **Open and resolved incidents**, with a count for each status.
- **Recurring failure locations**, with the number of incidents and cars, the software versions affected, and the first and most recent dates.

You can limit the figures to the last 30 or 90 days, and to simulated or real data. From there you can open the failure map, any incident, and the regression results to see whether a new version is ready.

## Run the project

### What you need

- [Docker](https://docs.docker.com/get-docker/) with Docker Compose version 2 (included in Docker Desktop and OrbStack)
- `make` (already on most Linux systems; on a Mac, run `xcode-select --install` if it's missing)
- An internet connection for the first build and for the background map

You don't need to install Python, Node or PostgreSQL. They run inside Docker.

### 1. Start the application

From the project folder:

```bash
make env   # creates .env, the settings file, from .env.example
make up    # builds and starts the database, the API and the website
```

The placeholder passwords and keys in `.env` work on your own computer. Replace every value that contains `change-me` before running this anywhere other people can reach.

The database tables are created automatically. After a few seconds, http://localhost:8000/api/v1/health/ready should answer with `"status":"ok"`.

### 2. Load the demo data

Run these in this order. All of them are safe to run again.

```bash
make seed-users          # one demo account per role
make seed-destinations   # 12 San Francisco hospitals and their 54 arrival points
make simulate            # 300 simulated trips, each judged as it arrives
make cluster             # groups the incidents that keep happening in one place
make seed-regression     # 5 routing configurations and 34 regression tests
```

### 3. Log in

Open http://localhost:5173 and use one of these accounts:

| Email | Role |
|---|---|
| `owner@example.com` | Vehicle owner |
| `nav.engineer@example.com` | Navigation engineer |
| `qa.engineer@example.com` | QA engineer |
| `manager@example.com` | Engineering manager |

All four use the password set as `SEED_USER_PASSWORD` in `.env`, which is `change-me-demo-password` unless you changed it. To change it later, edit `.env`, then run `make up` and `make seed-users`.

The owner account starts empty, because simulated cars don't belong to anyone. Add a car and send a report to see the owner's side.

### 4. Turn on real routing (optional)

Route replay and regression tests work without this, using saved example routes. To calculate routes on real streets with the Valhalla routing engine:

1. In `.env`, set `VALHALLA_URL=http://valhalla:8002`.
2. Run `make up-routing`.

The first start downloads the map of Northern California and prepares it. That takes a while and needs several gigabytes of disk space; later starts take seconds. It's ready when http://localhost:8000/api/v1/health/ready shows `"routing_engine":"ok"`. Then choose `valhalla-auto-same-side` as a routing configuration. It is also the baseline to compare other Valhalla configurations against.

### Stop, restart or start over

```bash
make down                # stop everything; the data is kept
make up                  # start again
make logs                # watch the API's log
docker compose down -v   # stop and permanently delete the database
```

`docker compose down -v` deletes the demo data and anything you added. If you use Valhalla, stop it first with `make down`; run `docker compose --profile routing down -v` only if you also want to delete the prepared map.

### If something goes wrong

| Problem | What to do |
|---|---|
| "Port is already allocated" | Change the matching `..._HOST_PORT` value in `.env` and run `make up` again. |
| Login is refused with the password in `.env` | Run `make up`, then `make seed-users`, to apply the password. |
| The overview is empty | Load the demo data (step 2). |
| The map has a plain background | The background map couldn't be loaded, usually because there is no internet. The project's own data is still drawn. |
| "Routing engine unavailable" when replaying | Valhalla isn't running or is still preparing its map. Choose a `sim-nav-fixture` configuration, or see step 4. |
| New frontend packages aren't found | Use `make up` rather than `docker compose up`. It refreshes the installed packages. |

`make help` lists every command.

## Tests

`make up` must have been run first, except for `make test-e2e`, which starts its own copy.

| Command | What it checks |
|---|---|
| `make test` | The backend, 374 tests, in a separate test database |
| `make coverage` | The same, and fails if less than 95% of the code is covered |
| `make test-frontend` | The website's logic, 17 tests |
| `make test-e2e` | The whole application in a real browser, 19 tests, in a temporary copy that is removed afterwards. The first run downloads a 3.6 GB browser image. |
| `make lint` | Code style and types |

GitHub Actions is set up to run the same checks on every pull request and every push to `main` ([.github/workflows/ci.yml](.github/workflows/ci.yml)).

## API

The website uses a REST API, and you can call it yourself. With the application running, http://localhost:8000/docs lists every endpoint and lets you try it: press **Authorize** and enter a demo email as the username.

```bash
# Log in, then read the failure rate
TOKEN=$(curl -s http://localhost:8000/api/v1/auth/login \
  -d "username=manager@example.com" -d "password=change-me-demo-password" \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['access_token'])")

curl -s -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/analytics/overview
```

The endpoints, with example requests and responses, are described in [docs/architecture.md](docs/architecture.md#4-api-design-flow-and-documentation).

## Assumptions and limitations

**Assumptions**

- A destination's entrances are known in advance. An arrival can only be judged against entrances that are in the database.
- An arrival counts as correct within 20 to 60 m of an entrance, depending on its type. These distances were chosen for San Francisco hospitals.
- Cars drive on the right, so a car following a route stops at the right-hand curb. On a one-way street it can also stop at the left one.

**Known limitations**

- The demo failure rates describe the simulator, not any real car. Some failures were built in so the application has something to find.
- Stops on the wrong side of the road can't be detected at San Francisco General's main entrance, because it is too far from any named street.
- Simulated GPS tracks are simple L-shaped paths and don't follow real streets. Only the end of a trip affects its verdict.
- Clusters are updated when an engineer asks, not automatically.
- The website has no sign-up page or user management. Owners can sign up through the API, and the other roles come from `make seed-users`.
- Login attempts aren't limited, there is no HTTPS, and the website runs on a development server. It's set up for local use, not for the public internet. [What to add before going live](docs/architecture.md#what-is-not-protected-yet) is listed in the architecture document.
- The browser tests run in Chromium only.

## Repository layout

```
backend/    the API (FastAPI), database migrations, demo data, trip simulator and tests
frontend/   the website (React and TypeScript)
e2e/        browser tests
infra/      database setup script
docs/       architecture.md   how the system works
            requirements.md   what it was asked to do
            decisions.md      every design decision, with the reason
```

Map data © OpenStreetMap contributors, available under the [Open Database License](https://www.openstreetmap.org/copyright).
