"""Read the authoritative job catalog with a dedicated PostgreSQL reader."""

import os

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, field_validator


DB_ENVIRONMENT = (
    "JOBSCREENER_DATABASE_URL", "JOBSCREENER_DB_PASSWORD", "JOBSCREENER_DB_PORT"
)

JOB_COLUMNS = """
    job_id, title, company, team, required_skills, preferred_skills,
    min_experience_years, ARRAY[salary_min_usd, salary_max_usd] AS salary_range_usd,
    job_offers_sponsorship, description, requirements_version, 'postgresql' AS source
"""


class JobSearch(BaseModel):
    query: str = Field(default="", max_length=200)
    skills: list[str] = Field(default_factory=list, max_length=12)
    minimum_salary_usd: int | None = Field(default=None, ge=0, le=10_000_000)
    maximum_experience_years: int | None = Field(default=None, ge=0, le=80)
    sponsorship_only: bool = False
    max_results: int = Field(default=3, ge=1, le=25)

    @field_validator("skills")
    @classmethod
    def normalize_skills(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip().lower() for value in values if value.strip()]
        if any(len(value) > 80 for value in cleaned):
            raise ValueError("Each skill must be at most 80 characters.")
        return list(dict.fromkeys(cleaned))


def database_configured() -> bool:
    return bool(os.environ.get("JOBSCREENER_DATABASE_URL") or os.environ.get("JOBSCREENER_DB_PASSWORD"))


def connect_catalog():
    url = os.environ.get("JOBSCREENER_DATABASE_URL")
    connection_options = dict(connect_timeout=4, row_factory=dict_row)
    if url:
        connection = psycopg.connect(url, **connection_options)
    else:
        connection = psycopg.connect(
            host="127.0.0.1", port=os.environ.get("JOBSCREENER_DB_PORT", "55432"),
            dbname="jobscreener", user="jobscreener_reader",
            password=os.environ["JOBSCREENER_DB_PASSWORD"], **connection_options,
        )
    connection.read_only = True
    return connection


def lookup_catalog_job(job_id: str) -> dict | None:
    with connect_catalog() as conn:
        return conn.execute(
            f"SELECT {JOB_COLUMNS} FROM jobscreener.jobs WHERE job_id = %s",
            (job_id.strip().upper(),),
        ).fetchone()


def search_catalog(search: JobSearch) -> list[dict]:
    with connect_catalog() as conn:
        return conn.execute(
            f"""
            SELECT {JOB_COLUMNS} FROM jobscreener.jobs AS job
            WHERE NOT EXISTS (
                SELECT FROM unnest(%s::text[]) AS words(term)
                WHERE strpos(lower(concat_ws(' ', title, company, team, description, job_id)), term) = 0
            )
            AND NOT EXISTS (
                SELECT FROM unnest(%s::text[]) AS requested(skill)
                WHERE NOT EXISTS (
                    SELECT FROM unnest(job.required_skills || job.preferred_skills) AS catalog(skill)
                    WHERE lower(catalog.skill) = requested.skill
                )
            )
            AND (%s::integer IS NULL OR salary_max_usd >= %s::integer)
            AND (%s::integer IS NULL OR min_experience_years <= %s::integer)
            AND (NOT %s OR job_offers_sponsorship)
            ORDER BY job_id LIMIT %s
            """,
            (search.query.lower().split(), search.skills,
             search.minimum_salary_usd, search.minimum_salary_usd,
             search.maximum_experience_years, search.maximum_experience_years,
             search.sponsorship_only, search.max_results),
        ).fetchall()
