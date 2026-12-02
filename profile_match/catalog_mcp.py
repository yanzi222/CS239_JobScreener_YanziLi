"""Rank catalog rows in a read-only MCP subprocess."""

from heapq import nsmallest

from mcp.server.mcpserver import MCPServer
import psycopg

from src.tools.postgres_jobs import JOB_COLUMNS, connect_catalog, database_configured

from .profile import Catalog, Profile, score_job, score_live_job, score_nyc_job, skill_pattern


server = MCPServer("JobScreener-ProfileCatalog")

LIVE_QUERY = """
    SELECT job_id, title, company, location, posting_text, source_url, fetched_at::text AS fetched_at,
           published_at::text AS published_at, min_experience_years, job_offers_sponsorship,
           CASE WHEN salary_min_usd IS NOT NULL THEN ARRAY[salary_min_usd, salary_max_usd] END AS salary_range_usd
    FROM jobscreener.live_jobs
    WHERE active AND (NOT %s OR job_offers_sponsorship IS DISTINCT FROM false)
"""


@server.tool()
def catalog_overview(catalog: Catalog = "nyc") -> dict:
    """Return the imported employer counts and a sample of current postings."""
    if not database_configured():
        return {"error": "The PostgreSQL job catalog is not configured."}
    try:
        if catalog == "nyc":
            from src.tools.nyc_catalog import nyc_postings, snapshot_id

            postings = nyc_postings()
            recent = sorted(postings, key=lambda row: row["published_at"], reverse=True)[:3]
            return {"source": "NYC Open Data", "snapshot_id": snapshot_id(),
                    "companies": [{"company": "NYC Open Data cohort", "postings": len(postings)}],
                    "recent": [{**{key: row[key] for key in ("job_id", "title", "source_url")}, "company": row["agency"]}
                               for row in recent]}
        with connect_catalog() as conn:
            companies = conn.execute("""
                SELECT company, count(*) AS postings FROM jobscreener.live_jobs
                WHERE active GROUP BY company ORDER BY company
            """).fetchall()
            recent = conn.execute("""
                SELECT job_id, title, company, location, source_url FROM jobscreener.live_jobs
                WHERE active ORDER BY published_at DESC NULLS LAST, job_id LIMIT 3
            """).fetchall()
    except psycopg.Error:
        return {"error": "The public job catalog is unavailable."}
    return {"source": "postgresql", "companies": companies, "recent": recent}


@server.tool()
def recommend_catalog_jobs(
    profile: Profile, catalog: Catalog = "nyc", career_level: str = "",
    employment_type: str = "", work_location: str = "", job_family: str = "",
) -> dict:
    """Return up to three matching jobs, with requirements read from PostgreSQL."""
    if not database_configured():
        return {"error": "The PostgreSQL job catalog is not configured."}
    try:
        if catalog == "nyc":
            from src.tools.nyc_catalog import nyc_postings

            patterns = {skill: skill_pattern(skill) for skill in profile.skills}
            ranked = (score_nyc_job(profile, row, patterns) for row in nyc_postings()
                      if (not career_level or row["career_level"].casefold() == career_level.casefold())
                      and (not employment_type or row["employment_type"].casefold() == employment_type.casefold())
                      and (not job_family or row["selection_group"].casefold() == job_family.casefold())
                      and (not work_location or work_location.casefold() in
                           (row["work_location"] + " " + row["specific_location"]).casefold()))
            results = nsmallest(3, ranked, key=lambda item: (-(item["score"] or 0), item["job"]["job_id"]))
            return {"source": "postgresql", "catalog": "nyc", "recommendations": results}
        with connect_catalog() as conn, conn.cursor(name="profile_catalog") as cursor:
            conn.execute("SET LOCAL statement_timeout = '4000ms'")
            sponsorship_required = profile.requires_sponsorship is True
            if catalog == "live":
                patterns = {skill: skill_pattern(skill) for skill in profile.skills}
                cursor.execute(LIVE_QUERY, (sponsorship_required,))
                options = (score_live_job(profile, job, patterns) for job in cursor)
            else:
                cursor.execute(f"SELECT {JOB_COLUMNS} FROM jobscreener.jobs "
                               "WHERE (NOT %s OR job_offers_sponsorship)", (sponsorship_required,))
                options = (score_job(profile, job) for job in cursor)

            def rank(result):
                job, score = result["job"], result["score"]
                return (sponsorship_required and job["job_offers_sponsorship"] is None,
                        -(score if score is not None else -1), job["job_id"])

            recommendations = nsmallest(3, options, key=rank)
    except psycopg.Error:
        return {"error": "The PostgreSQL job catalog is unavailable."}
    return {"source": "postgresql", "catalog": catalog, "recommendations": recommendations}


if __name__ == "__main__":
    server.run()
