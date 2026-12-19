# KitchenQueue – Package, Deploy and Observe

[![CI/CD](https://github.com/melihzsy/kitchenqueue/actions/workflows/ci.yml/badge.svg)](https://github.com/melihzsy/kitchenqueue/actions/workflows/ci.yml)

KitchenQueue is a small API that tracks orders in a restaurant kitchen. A waiter
creates an order for a table, and the kitchen moves it through
`received → preparing → ready → served`. The service measures how long each order
takes to prepare.

The application is intentionally small. The point of the project is everything around it:

| Phase | Tool | What it does here |
|---|---|---|
| Packaging | **Docker + Docker Compose** | Builds the API image and starts the whole system with one command |
| Deployment (CI/CD) | **GitHub Actions** | build → test → package → push the image to GitHub Container Registry |
| Monitoring | **Prometheus + Grafana** | Scrapes `/metrics`, evaluates alert rules, shows a dashboard |
| Logging (bonus) | **Grafana Loki + Grafana Alloy** | Collects the JSON logs of the API; search and filter by level in Grafana |

> ESOF401 Software Deployment and Maintenance – Final Assignment · Melih Özsoy · 20222022377

## Architecture

![Architecture](docs/architecture.png)

The same flows as a Mermaid diagram (the PNG is generated from `docs/architecture.html`;
screenshots of the running system are in `docs/screenshots/`):

```mermaid
flowchart LR
    dev[Developer] -- git push --> gh[GitHub repo]
    gh -- triggers --> gha[GitHub Actions<br/>build → test → package]
    gha -- docker push --> ghcr[(GitHub Container<br/>Registry)]

    subgraph compose[docker compose]
        traffic[scripts/traffic.py] -- HTTP --> app[KitchenQueue API<br/>:8000]
        prom[Prometheus<br/>:9090] -- scrape /metrics every 5s --> app
        app -- JSON logs on stdout --> docker[(Docker engine)]
        alloy[Grafana Alloy] -- read container logs --> docker
        alloy -- push --> loki[Loki<br/>:3100]
        graf[Grafana<br/>:3000] -- PromQL --> prom
        graf -- LogQL --> loki
    end
```

## Quick start

Requirements: Docker Desktop (or Docker Engine + Compose v2). About 2 GB of free RAM is enough.

```bash
git clone https://github.com/melihzsy/kitchenqueue.git
cd kitchenqueue

# optional: put your own name / student id into the logs
cp .env.example .env        # then edit .env

docker compose up -d --build
```

Wait about 20 seconds, then open:

| URL | What |
|---|---|
| http://localhost:8000/docs | API (interactive Swagger UI) |
| http://localhost:8000/health | Health check |
| http://localhost:8000/metrics | Raw Prometheus metrics |
| http://localhost:9090 | Prometheus (Status → Targets, Alerts) |
| http://localhost:3000 | Grafana: login `admin` / `admin` (or the values in `.env`), then Dashboards → KitchenQueue |
| http://localhost:12345 | Grafana Alloy pipeline UI |

Generate traffic (needs only Python, no extra packages):

```bash
python scripts/traffic.py                 # 3 minutes of normal dinner service, including some errors
python scripts/traffic.py --rush --rate 1 # the kitchen stops processing -> KitchenBacklogHigh alert after ~1 min
```

Stop everything:

```bash
docker compose down          # keep stored metrics/logs
docker compose down -v       # also delete the stored data
```

## API

| Method & path | Description | Possible errors |
|---|---|---|
| `POST /orders` | Create an order: `{"table": 4, "items": ["adana_kebab", "ayran"]}` | 422 unknown item, 503 kitchen printer failure (simulated) |
| `GET /orders?status=preparing` | List orders, optionally filtered by status | 422 invalid status |
| `PATCH /orders/{id}/status` | Move an order to the next status: `{"status": "preparing"}` | 404 unknown order, 409 invalid transition |
| `GET /health` | Status, version, uptime | – |
| `GET /metrics` | Prometheus metrics | – |

Menu keys: `lentil_soup`, `adana_kebab`, `chicken_wrap`, `lamb_tandir`, `baklava`, `ayran`.
Orders with `lamb_tandir` call a (simulated) supplier stock check that takes 0.8–1.8 s,
which produces realistic slow requests on the latency panel.

Example with curl:

```bash
curl -X POST localhost:8000/orders -H "Content-Type: application/json" -d '{"table": 4, "items": ["lamb_tandir", "ayran"]}'
curl -X PATCH localhost:8000/orders/1/status -H "Content-Type: application/json" -d '{"status": "preparing"}'
curl "localhost:8000/orders?status=preparing"
```

## Observability

### Metrics (Prometheus)

| Metric | Type | Meaning |
|---|---|---|
| `http_requests_total{method,path,status}` | counter | Requests per route and status code |
| `http_request_duration_seconds{method,path}` | histogram | Request latency |
| `orders_created_total` | counter | Accepted orders |
| `order_items_total{item}` | counter | Ordered menu items |
| `orders_current{status}` | gauge | Orders currently in each status |
| `order_prep_seconds` | histogram | Time from `received` to `ready` |
| `order_status_transitions_total{from_status,to_status}` | counter | Status changes |
| `order_invalid_transitions_total` | counter | Rejected status changes |
| `orders_failed_total` | counter | Orders lost to the simulated printer failure |

Alert rules (`prometheus/alerts.yml`): `KitchenQueueDown`, `KitchenBacklogHigh`, `HighServerErrorRate`.

### Logs (Loki)

Each log line is one JSON object:

```json
{"timestamp": "2026-12-19T18:02:11.412+00:00", "level": "WARNING", "logger": "kitchenqueue",
 "message": "invalid status transition rejected", "service": "kitchenqueue",
 "student_id": "20222022377", "student_name": "Melih Özsoy",
 "event": "invalid_transition", "order_id": 17, "from": "served", "to": "preparing"}
```

Useful LogQL queries in Grafana → Explore → Loki:

```logql
{service="kitchenqueue"}                                    # all logs
{service="kitchenqueue", level="ERROR"}                     # filter by level
{service="kitchenqueue"} |= "lamb"                          # text search
{service="kitchenqueue"} | json | event="order_created" | table > 10
sum by (level) (count_over_time({service="kitchenqueue"}[1m]))
```

## CI/CD

`.github/workflows/ci.yml` runs on every push and pull request to `main`:

1. **Build**: install dependencies, compile and import the app.
2. **Test**: run `pytest` and upload the JUnit report.
3. **Package**: build the Docker image, start it and smoke-test `/health`, then push
   `ghcr.io/<owner>/<repo>:latest` and `:sha-xxxxxxx` (not for pull requests).

The registry login uses the automatic `GITHUB_TOKEN`; no secret is stored in the repository.

Run the tests locally:

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements-dev.txt
pytest -v
```

## Repository layout

```
app/                    FastAPI application (main.py, metrics.py, logging_config.py)
tests/                  pytest tests
scripts/traffic.py      traffic generator
Dockerfile              API image
docker-compose.yml      API + Prometheus + Grafana + Loki + Alloy
.github/workflows/      CI/CD pipeline
prometheus/             scrape config and alert rules
grafana/                data sources, dashboard provider, dashboard JSON
                        (kitchenqueue.json is generated by gen_dashboard.py:
                         python grafana/gen_dashboard.py "KitchenQueue - Name (ID)" > grafana/dashboards/kitchenqueue.json)
loki/                   Loki config
alloy/                  log collection pipeline
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `STUDENT_ID`, `STUDENT_NAME` | `20222022377`, `Melih Özsoy` | Added to every log line |
| `FAILURE_RATE` | `0.05` | Share of orders that fail with 503 (simulated kitchen printer failure) |
| `SLOW_MIN_SECONDS` / `SLOW_MAX_SECONDS` | `0.8` / `1.8` | Duration of the supplier stock check |
| `LOG_LEVEL` | `INFO` | Python log level |
| `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` | `admin` / `admin` | Grafana login |

## Troubleshooting

* **No logs in Grafana:** check http://localhost:12345 (Alloy) and run `docker compose logs alloy`.
  Alloy needs access to `/var/run/docker.sock`; Docker Desktop provides it on Windows and macOS.
* **Prometheus target is DOWN:** open http://localhost:9090/targets and check `docker compose ps`.
* **Port already in use:** change the left side of the port mapping in `docker-compose.yml`, for example `"8080:8000"`.
