"""Integration checks for the Docker PostgreSQL catalog, MCP and HTTP search."""

import os
import unittest

from starlette.testclient import TestClient

from src.agents.coordinator_agent import call_mcp_tool, mcp_session
from src.tools.postgres_jobs import connect_catalog, database_configured
from src.web_demo import app


@unittest.skipUnless(database_configured(), "Start the PostgreSQL catalog first.")
class CatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_search_then_lookup(self):
        async with mcp_session() as session:
            matches = await call_mcp_tool(session, "search_jobs", {
                "query": "data scientist", "skills": [" PYTHON ", "statistics"],
                "minimum_salary_usd": 155000, "maximum_experience_years": 2,
                "sponsorship_only": True,
            })
            self.assertEqual(matches["source"], "postgresql")
            self.assertEqual([job["job_id"] for job in matches["results"]], ["DS-003"])
            job = await call_mcp_tool(session, "get_job_requirements", {"job_id": "DS-003"})
            self.assertEqual(job["salary_range_usd"], [125000, 165000])
            self.assertEqual(job["min_experience_years"], 2)
            self.assertEqual(job["requirements_version"], 1)
            missing = await call_mcp_tool(session, "get_job_requirements", {"job_id": "MISSING"})
            self.assertEqual(missing["code"], "job_not_found")

    async def test_web_search_validates_and_filters(self):
        with TestClient(app) as client:
            home = client.get("/")
            self.assertIn('id="job-search"', home.text)
            response = client.post("/jobs/search", json={"query": "backend", "skills": ["SQL"]})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["results"][0]["job_id"], "SWE-001")
            empty = client.post("/jobs/search", json={"minimum_salary_usd": 500000})
            self.assertEqual(empty.json()["results"], [])
            invalid = client.post("/jobs/search", json={"maximum_experience_years": -1})
            self.assertEqual(invalid.status_code, 400)

    async def test_local_database_reader_has_read_only_grant(self):
        if os.environ.get("JOBSCREENER_DATABASE_URL"):
            self.skipTest("This check targets the role created by local Compose.")
        with connect_catalog() as conn:
            row = conn.execute("""
                SELECT current_user AS role, current_setting('transaction_read_only') AS read_only,
                       has_table_privilege('jobscreener.jobs', 'SELECT') AS can_read,
                       has_table_privilege('jobscreener.jobs', 'INSERT,UPDATE,DELETE') AS can_write
            """).fetchone()
        self.assertEqual(row, {"role": "jobscreener_reader", "read_only": "on", "can_read": True, "can_write": False})
