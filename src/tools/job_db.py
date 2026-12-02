"""MCP lookup for the configured NYC Open Data snapshot."""

import re

from mcp.server.mcpserver import MCPServer
import psycopg

from src.tools.nyc_catalog import lookup_nyc_posting
from src.tools.postgres_jobs import database_configured


server = MCPServer("JobScreener-NYC-Requirements")


@server.tool()
def get_job_requirements(job_id: str) -> dict:
    """Get the published requirements for an exact job ID in the NYC snapshot."""
    job_id = job_id.strip().upper()
    if not re.fullmatch(r"NYC-[0-9]+", job_id):
        return {"error": "Select a job ID from the NYC evaluation snapshot.", "code": "job_not_found"}
    if not database_configured():
        return {"error": "The NYC PostgreSQL snapshot is not configured.", "code": "catalog_not_configured"}
    try:
        posting = lookup_nyc_posting(job_id)
    except (psycopg.Error, OSError, ValueError, KeyError):
        return {"error": "The NYC PostgreSQL snapshot is unavailable.", "code": "catalog_unavailable"}
    return posting if posting is not None else {"error": "That NYC job is not in the frozen snapshot.", "code": "job_not_found"}


if __name__ == "__main__":
    server.run()
