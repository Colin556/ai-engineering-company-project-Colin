-- Migration: Create Dead Letter Queue table for failed async tasks
-- This table records tasks that exceed max retries for monitoring and debugging

CREATE TABLE IF NOT EXISTS task_dead_letter_queue (
    id SERIAL PRIMARY KEY,
    task_id VARCHAR(255) NOT NULL UNIQUE,
    task_name VARCHAR(255) NOT NULL,
    attempt_number INTEGER NOT NULL CHECK (attempt_number >= 1),
    error_message TEXT NOT NULL,
    error_traceback TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Index for querying failures by task_id
CREATE INDEX IF NOT EXISTS idx_task_dlq_task_id ON task_dead_letter_queue(task_id);

-- Index for recent failures
CREATE INDEX IF NOT EXISTS idx_task_dlq_created_at ON task_dead_letter_queue(created_at);

-- Index for filtering by task type
CREATE INDEX IF NOT EXISTS idx_task_dlq_task_name ON task_dead_letter_queue(task_name);
