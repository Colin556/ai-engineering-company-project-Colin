#!/bin/bash
# Start Celery worker for async task processing

set -e

LOGLEVEL=${LOGLEVEL:-info}
CONCURRENCY=${CONCURRENCY:-2}
QUEUE=${QUEUE:-incident_analysis,reporting}

echo "Starting Celery worker..."
echo "  Log level: $LOGLEVEL"
echo "  Concurrency: $CONCURRENCY"
echo "  Queues: $QUEUE"

cd "$(dirname "$0")"

exec celery -A celery_app worker \
  --loglevel=$LOGLEVEL \
  --concurrency=$CONCURRENCY \
  --queues=$QUEUE \
  --hostname=worker@%h \
  --logfile=-
