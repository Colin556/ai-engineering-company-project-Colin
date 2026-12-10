# `services` folder

This folder contains **all the backend services** (APIs and background workers) related to the company for the cross-functional AI Engineering project.

Each subfolder inside `services/` must correspond to **one specific service** (for example: `admin-api`, `data-processor-worker`) and include its own technical and functional documentation.

- **Main purpose**: to centralize all the backend logic, APIs, and queue consumers that support the company's use cases.
- **Recommendation**: document in this file (or in sub-READMEs) the services you add, their objective, the technology used, and how to run them.

---

## Services

### `api/` — Brasaland Backoffice API

FastAPI backend serving:
- Authentication & user management (accounts)
- Incident analysis (CSV upload)
- Inventory management
- Reporting & pipeline coordination
- Telemetry event ingestion

**Start the API:**
```bash
cd api
DATABASE_URL="sqlite:///./data/test.db" REDIS_URL="redis://localhost:6379/0" uvicorn main:app --reload --port 8000
```

**OpenAPI Docs:** http://localhost:8000/docs

---

### `celery_app.py` — Async Task Configuration

Celery application configuration for distributed task processing.

**Features:**
- Two task queues: `incident_analysis` and `reporting`
- Automatic retries with exponential backoff (up to 3 attempts)
- Dead Letter Queue (DLQ) for tasks exceeding max retries
- Task logging with attempt tracking
- Redis broker and result backend

**Key Celery Tasks:**
- `analyze_incidents_task`: Process CSV incident data asynchronously
- `trigger_pipeline_run_task`: Execute reporting pipelines without blocking the API

---

### `start_worker.sh` — Celery Worker Startup Script

Starts a Celery worker to process tasks from the queue.

**Start a single worker:**
```bash
bash ./start_worker.sh
```

**Start with custom concurrency (default: 2):**
```bash
CONCURRENCY=4 bash ./start_worker.sh
```

**Start with custom log level (default: info):**
```bash
LOGLEVEL=debug bash ./start_worker.sh
```

**Stop the worker:** `Ctrl+C` or use `docker-compose` if running in a container.

**Expected output:**
```
Starting Celery worker...
  Log level: info
  Concurrency: 2
  Queues: incident_analysis,reporting

[*] Ready to accept tasks!
```

---

## Infrastructure: Redis & Flower

The async system requires Redis (message broker) and optionally Flower (web UI for monitoring).

**Start infrastructure with Docker Compose:**
```bash
docker-compose up -d redis flower
```

| Service  | Port | Purpose                          |
| -------- | ---- | -------------------------------- |
| Redis    | 6379 | Message broker & result backend  |
| Flower   | 5555 | Web UI for task monitoring       |

**Monitor tasks:**
- Open http://localhost:5555 in a browser
- View queued, in-progress, and completed tasks
- Monitor worker connections and task history

---

## Full Example: Running the Stack

### Terminal 1: Infrastructure
```bash
docker-compose up -d redis flower
```

### Terminal 2: API
```bash
cd api
DATABASE_URL="sqlite:///./data/test.db" REDIS_URL="redis://localhost:6379/0" \
  uvicorn main:app --reload --port 8000
```

### Terminal 3: Worker
```bash
bash ./start_worker.sh
```

### Terminal 4: Test
```bash
# Upload CSV for async analysis
curl -X POST http://localhost:8000/api/incidents/analyze \
  -H "Authorization: Bearer <token>" \
  -F "file=@/tmp/test.csv"

# Check task status
curl -X GET http://localhost:8000/api/tasks/{task_id} \
  -H "Authorization: Bearer <token>"
```

**Monitor in real-time:** http://localhost:5555 (Flower dashboard)

---

## Database Migrations

New migrations are located in `api/migrations/`:

- `003_create_task_dlq.sql` — Dead Letter Queue table for failed tasks

Run migrations as part of your deployment pipeline or manually:
```bash
cd api
psql "$DATABASE_URL" < migrations/003_create_task_dlq.sql
```

---

## Configuration

Environment variables:
- `REDIS_URL` — Redis connection string (default: `redis://localhost:6379/0`)
- `DATABASE_URL` — PostgreSQL/SQLite connection
- `LOGLEVEL` — Celery worker log level (`debug`, `info`, `warning`, `error`)
- `CONCURRENCY` — Number of parallel workers (default: 2)

---

> _Spanish version: [README.es.md](./README.es.md)._
