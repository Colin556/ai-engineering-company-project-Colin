-- Nightly orchestration log (distinct from pipeline_runs, which tracks ETL phases).
-- Status flow: pending -> processing -> completed | failed.
CREATE TABLE IF NOT EXISTS job_runs (
    id BIGSERIAL PRIMARY KEY,
    job_name VARCHAR(100) NOT NULL,
    target_date DATE NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'completed', 'failed')),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_job_runs_job_target_date ON job_runs (job_name, target_date);

-- The 'processing' status is the lock: the database itself rejects a second
-- processing row for the same job, closing the check-then-act race.
CREATE UNIQUE INDEX IF NOT EXISTS uq_job_runs_single_processing
    ON job_runs (job_name) WHERE status = 'processing';
