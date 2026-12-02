\set ON_ERROR_STOP on
\getenv reader_password JOBSCREENER_DB_PASSWORD

CREATE ROLE jobscreener_reader LOGIN PASSWORD :'reader_password';
REVOKE CONNECT, TEMPORARY ON DATABASE jobscreener FROM PUBLIC;
GRANT CONNECT ON DATABASE jobscreener TO jobscreener_reader;
CREATE SCHEMA jobscreener;
GRANT USAGE ON SCHEMA jobscreener TO jobscreener_reader;

CREATE TABLE jobscreener.jobs (
    job_id text PRIMARY KEY,
    title text NOT NULL,
    company text NOT NULL,
    team text NOT NULL DEFAULT '',
    required_skills text[] NOT NULL,
    preferred_skills text[] NOT NULL DEFAULT '{}',
    min_experience_years integer NOT NULL CHECK (min_experience_years >= 0),
    salary_min_usd integer NOT NULL CHECK (salary_min_usd >= 0),
    salary_max_usd integer NOT NULL CHECK (salary_max_usd >= salary_min_usd),
    job_offers_sponsorship boolean NOT NULL,
    description text NOT NULL DEFAULT '',
    requirements_version integer NOT NULL DEFAULT 1 CHECK (requirements_version > 0)
);

CREATE FUNCTION jobscreener.bump_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.requirements_version := OLD.requirements_version + 1;
    RETURN NEW;
END;
$$;

CREATE TRIGGER advance_job_version BEFORE UPDATE ON jobscreener.jobs
FOR EACH ROW EXECUTE FUNCTION jobscreener.bump_version();

GRANT SELECT ON jobscreener.jobs TO jobscreener_reader;

INSERT INTO jobscreener.jobs (
    job_id, title, company, team, required_skills, preferred_skills,
    min_experience_years, salary_min_usd, salary_max_usd, job_offers_sponsorship, description
) VALUES
    ('SWE-001', 'Software Engineer, Backend', 'TechCorp (fictional)', 'Platform',
     ARRAY['Python', 'SQL', 'REST APIs'], ARRAY['Kubernetes', 'Go', 'PostgreSQL'],
     2, 120000, 160000, false, 'Build and maintain scalable backend services.'),
    ('PM-002', 'Product Manager', 'TechCorp (fictional)', 'Growth',
     ARRAY['product strategy', 'stakeholder management', 'data analysis'], ARRAY['SQL', 'A/B testing', 'Figma'],
     3, 130000, 175000, false, 'Define and drive the product roadmap.'),
    ('DS-003', 'Data Scientist', 'TechCorp (fictional)', 'Analytics',
     ARRAY['Python', 'machine learning', 'statistics'], ARRAY['PyTorch', 'Spark', 'causal inference'],
     2, 125000, 165000, true, 'Build ML models to improve recommendations.');
