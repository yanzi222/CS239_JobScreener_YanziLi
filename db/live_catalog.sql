CREATE TABLE IF NOT EXISTS jobscreener.live_jobs (
    job_id text PRIMARY KEY,
    board text NOT NULL,
    title text NOT NULL,
    company text NOT NULL,
    location text NOT NULL,
    posting_text text NOT NULL,
    source_url text NOT NULL,
    published_at timestamptz,
    salary_min_usd integer,
    salary_max_usd integer,
    min_experience_years integer,
    job_offers_sponsorship boolean,
    active boolean NOT NULL DEFAULT true,
    fetched_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((salary_min_usd IS NULL) = (salary_max_usd IS NULL)),
    CHECK (salary_min_usd >= 0 AND salary_max_usd >= salary_min_usd),
    CHECK (min_experience_years >= 0)
);

GRANT SELECT ON jobscreener.live_jobs TO jobscreener_reader;
