CREATE TABLE IF NOT EXISTS jobscreener.nyc_snapshot_jobs (
    snapshot_id text NOT NULL,
    job_id text NOT NULL,
    posting jsonb NOT NULL,
    PRIMARY KEY (snapshot_id, job_id),
    CHECK (job_id = posting->>'job_id'),
    CHECK (posting->>'posting_type' = 'External')
);

GRANT SELECT ON jobscreener.nyc_snapshot_jobs TO jobscreener_reader;
