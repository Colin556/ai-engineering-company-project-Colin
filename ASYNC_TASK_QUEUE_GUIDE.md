# Async Task Queue with Redis and Celery — Quick Start

This guide covers running the async task queue infrastructure with Docker Compose, starting workers, and monitoring with Flower.

## Infrastructure Overview

The async task system consists of three main components:

- **Redis**: Message broker and result backend (port 6379)
- **API**: FastAPI backend that enqueues tasks (port 8000)
- **Workers**: Celery workers that process tasks (independent processes)
- **Flower**: Web UI for monitoring (port 5555)

## Step 1: Start Infrastructure with Docker Compose

```bash
cd /workspaces/ai-engineering-company-project-Colin

docker-compose up -d redis flower

# Verify services are running
docker-compose ps
```

You should see:
```
NAME                COMMAND                  SERVICE             STATUS
brasaland-redis     redis-server ...         redis               Up (healthy)
brasaland-flower    mher/flower:2.0 ...      flower              Up (healthy)
```

## Step 2: Install Dependencies (First Time Only)

If you haven't already, install Celery, Redis client, and Flower:

```bash
cd /workspaces/ai-engineering-company-project-Colin/services/api

# Using uv
uv pip install celery[redis]>=5.3 redis>=5.0 flower>=2.0

# Or using pip
pip install celery[redis]>=5.3 redis>=5.0 flower>=2.0
```

## Step 3: Start the API

In one terminal:

```bash
cd /workspaces/ai-engineering-company-project-Colin/services/api
DATABASE_URL="sqlite:///./data/test.db" REDIS_URL="redis://localhost:6379/0" uvicorn main:app --reload --port 8000
```

Expected output:
```
INFO:     Uvicorn running on http://0.0.0.0:8000
INFO:     Application startup complete
```

## Step 4: Start a Celery Worker

In another terminal:

```bash
cd /workspaces/ai-engineering-company-project-Colin/services

# Using the provided script
bash ./start_worker.sh

# Or manually
celery -A celery_app worker --loglevel=info --concurrency=2
```

Expected output:
```
 -------------- celery@worker-hostname v5.x.x (...)
 ------------ [queues]
 --- ** active_queues **
   - incident_analysis
   - reporting
...
 [*] Ready to accept tasks!
```

## Step 5: Monitor with Flower

Open your browser and visit:

```
http://localhost:5555
```

Flower's dashboard shows:
- **Tasks**: Enqueued, in-progress, and completed tasks
- **Workers**: Worker status and task history
- **Queue**: Message count per queue
- **Pool**: Worker concurrency and task pool status

## Testing: Async Incident Analysis

### 5a. Create a test CSV file

```bash
cat > /tmp/test_incidents.csv << 'EOF'
incident_id,customer_id,customer_name,email,category,status,created_at,phone,satisfaction_score
INC001,CUST001,Alice Smith,alice@example.com,billing,closed,2024-01-15,+1234567890,4.5
INC002,CUST002,Bob Jones,bob@example.com,technical,open,2024-01-16,,
INC003,CUST003,Charlie Brown,charlie@example.com,shipping,closed,2024-01-17,+1987654321,3.8
EOF
```

### 5b. Upload for async analysis

```bash
# Replace <auth_token> with a valid JWT token from your auth system
curl -X POST http://localhost:8000/api/incidents/analyze \
  -H "Authorization: Bearer <auth_token>" \
  -F "file=@/tmp/test_incidents.csv"
```

Expected response (202 Accepted):
```json
{
  "task_id": "a1b2c3d4-e5f6-4a5b-9c8d-7e6f5a4b3c2d",
  "status": "pending"
}
```

### 5c. Check task status

```bash
curl -X GET http://localhost:8000/api/tasks/a1b2c3d4-e5f6-4a5b-9c8d-7e6f5a4b3c2d \
  -H "Authorization: Bearer <auth_token>"
```

While processing (status: started):
```json
{
  "task_id": "a1b2c3d4-e5f6-4a5b-9c8d-7e6f5a4b3c2d",
  "status": "started"
}
```

After completion (status: success):
```json
{
  "task_id": "a1b2c3d4-e5f6-4a5b-9c8d-7e6f5a4b3c2d",
  "status": "success",
  "result": {
    "summary": {
      "total_valid": 3,
      "total_invalid": 0,
      "total_rows": 3
    },
    "category_breakdown": {
      "billing": 1,
      "shipping": 1,
      "technical": 1
    },
    "status_breakdown": {
      "closed": 2,
      "open": 1
    },
    "satisfaction_metrics": {
      "avg_satisfaction": 4.15
    }
  }
}
```

If a task fails (status: failure):
```json
{
  "task_id": "a1b2c3d4-e5f6-4a5b-9c8d-7e6f5a4b3c2d",
  "status": "failure",
  "error": "Could not parse CSV file: Error details..."
}
```

## Testing: Async Pipeline Trigger

### 6a. Trigger a pipeline run

```bash
curl -X POST http://localhost:8000/reporting/pipeline-runs \
  -H "Authorization: Bearer <auth_token>" \
  -H "Content-Type: application/json" \
  -d '{
    "week_start": "2024-01-08"
  }'
```

Expected response (202 Accepted):
```json
{
  "run_id": "run-uuid-1234",
  "status": "scheduled"
}
```

### 6b. Monitor the pipeline run

Watch the Flower dashboard at http://localhost:5555, or poll the task status:

```bash
# The pipeline run uses the internal task_id from Celery
# You can find it in Flower's task list
curl -X GET http://localhost:8000/api/tasks/{celery_task_id} \
  -H "Authorization: Bearer <auth_token>"
```

## Dead Letter Queue (DLQ)

Tasks that fail more than 3 times are automatically recorded in the `task_dead_letter_queue` table.

Query failed tasks:

```bash
sqlite3 /workspaces/ai-engineering-company-project-Colin/services/api/data/test.db

# Inside SQLite:
SELECT task_id, task_name, attempt_number, error_message, created_at 
FROM task_dead_letter_queue 
ORDER BY created_at DESC 
LIMIT 10;
```

## Operational Commands

### Stop all services

```bash
docker-compose down redis flower
```

### Restart a worker with higher concurrency

```bash
cd /workspaces/ai-engineering-company-project-Colin/services
CONCURRENCY=4 bash ./start_worker.sh
```

### View worker logs in real-time

```bash
docker-compose logs -f redis
```

### Purge all queued tasks

```bash
celery -A celery_app purge
```

### Inspect Celery app configuration

```bash
python3 << 'EOF'
from celery_app import app
print("Broker:", app.conf.broker_url)
print("Result Backend:", app.conf.result_backend)
print("Task Routes:", app.conf.task_routes)
print("Queues:", app.conf.task_queues)
EOF
```

## Troubleshooting

### Worker doesn't connect to Redis

**Problem**: `ConnectionError: Error -2 connecting to localhost:6379`

**Solution**: Ensure Redis is running:
```bash
docker-compose up -d redis
docker-compose logs redis
```

### Tasks stuck in "pending" state

**Problem**: Task status never changes from "pending"

**Solution**: Check if workers are running and connected:
```bash
# In Flower, check "Workers" tab for active connections
# Or manually start a worker:
bash services/start_worker.sh
```

### Task results not found

**Problem**: `AsyncResult.get()` returns `None`

**Solution**: Results expire after 1 hour by default. Check if the task is recent and completed. Query Flower for task history.

### High memory usage by workers

**Problem**: Worker process grows unbounded

**Solution**: Worker configuration already limits tasks per child:
- `worker_max_tasks_per_child=1000`: Restart worker after 1000 tasks
- `task_soft_time_limit=25min`: Kill tasks exceeding 25 minutes
- Adjust `CONCURRENCY` to control parallelism

## Verification Checklist

After running these tests, confirm:

- [ ] Redis running and healthy (docker-compose ps)
- [ ] Flower dashboard accessible at http://localhost:5555
- [ ] API accepts incident analysis upload and returns task_id (202)
- [ ] Task status endpoint returns pending → started → success progression
- [ ] Result contains correct analysis metrics
- [ ] Worker logs show successful task execution
- [ ] Pipeline trigger returns run_id (202)
- [ ] Failed tasks appear in DLQ table after 3 retries
- [ ] Can query task history in Flower

---

**Next Steps**: Deploy workers to production using the provided Docker configuration or Kubernetes manifests.
