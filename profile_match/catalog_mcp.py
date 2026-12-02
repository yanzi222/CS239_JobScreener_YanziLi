"""Rank catalog rows in a read-only MCP subprocess."""

from heapq import nsmallest

from mcp.server.mcpserver import MCPServer
import psycopg

from src.tools.postgres_jobs import JOB_COLUMNS, connect_catalog, database_configured

from .profile import Profile, score_job


server = MCPServer("JobScreener-ProfileCatalog")


@server.tool()
def recommend_catalog_jobs(profile: Profile) -> dict:
    """Return up to three matching jobs, with requirements read from PostgreSQL."""
    if not database_configured():
        return {"error": "The PostgreSQL job catalog is not configured."}
    try:
        with connect_catalog() as conn, conn.cursor(name="profile_catalog") as cursor:
            conn.execute("SET LOCAL statement_timeout = '4000ms'")
            cursor.execute(
                f"SELECT {JOB_COLUMNS} FROM jobscreener.jobs "
                "WHERE (NOT %s OR job_offers_sponsorship)",
                (profile.requires_sponsorship is True,),
            )
            recommendations = nsmallest(3, (score_job(profile, job) for job in cursor),
                key=lambda result: (-(result["score"] if result["score"] is not None else -1),
                                    result["job"]["job_id"]))
    except psycopg.Error:
        return {"error": "The PostgreSQL job catalog is unavailable."}
    return {"source": "postgresql", "recommendations": recommendations}


if __name__ == "__main__":
    server.run()
