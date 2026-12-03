"""MCP listing and source overview for the configured NYC snapshot."""

from mcp.server.mcpserver import MCPServer
import psycopg

from src.tools.nyc_catalog import lookup_nyc_posting, nyc_postings, snapshot_id
from src.tools.postgres_jobs import database_configured


server = MCPServer("JobScreener-NYC-Catalog")


@server.tool()
def catalog_overview() -> dict:
    """Summarize the NYC snapshot shown on the profile page."""
    listing = list_nyc_jobs()
    if "error" in listing:
        return listing
    return {"source": "NYC Open Data", "snapshot_id": listing["snapshot_id"],
            "companies": [{"company": "NYC Open Data cohort", "postings": listing["total"]}]}


@server.tool()
def list_nyc_jobs(
    career_level: str = "", employment_type: str = "", work_location: str = "",
    job_family: str = "", job_id: str = "", title: str = "", minimum_salary_usd: int | None = None,
) -> dict:
    """List every posting that satisfies explicit filters, or fetch one snapshot posting by ID."""
    if not database_configured():
        return {"error": "The PostgreSQL job catalog is not configured."}
    try:
        if job_id:
            posting = lookup_nyc_posting(job_id)
            return {"jobs": [posting] if posting else []}
        postings = sorted(nyc_postings(), key=lambda row: (row["title"].casefold(), row["job_id"]))
        jobs = [row for row in postings
                if (not career_level or row["career_level"].casefold() == career_level.casefold())
                and (not employment_type or row["employment_type"].casefold() == employment_type.casefold())
                and (not job_family or row["selection_group"].casefold() == job_family.casefold())
                and (not title or title.casefold() in row["title"].casefold())
                and (minimum_salary_usd is None or (row["salary_frequency"] == "Annual"
                     and row["salary_range_usd"][1] >= minimum_salary_usd))
                and (not work_location or work_location.casefold() in
                     (row["work_location"] + " " + row["specific_location"]).casefold())]
        return {"jobs": jobs, "total": len(postings), "snapshot_id": snapshot_id()}
    except (OSError, ValueError, KeyError, psycopg.Error):
        return {"error": "The NYC job snapshot is unavailable."}


if __name__ == "__main__":
    server.run()
