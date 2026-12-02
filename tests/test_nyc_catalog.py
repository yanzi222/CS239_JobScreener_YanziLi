"""Verify the fixed NYC snapshot, protected fields and matching entry point."""

import gzip
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

from starlette.testclient import TestClient

from profile_match.profile import Profile
from profile_match.web import app
from src.agents.compliance_agent import run_compliance_checks
from src.agents.coordinator_agent import call_mcp_tool, mcp_session, screening_tool
from src.tools.nyc_catalog import ARCHIVE, NYC_POLICY_FIELDS, nyc_postings, snapshot_id
from src.tools.postgres_jobs import connect_catalog, database_configured


class SnapshotTests(unittest.TestCase):
    def test_each_record_has_all_shared_fields(self):
        with gzip.open(ARCHIVE, "rt", encoding="utf-8") as f:
            snapshot = json.load(f)
        jobs = snapshot["postings"]
        self.assertEqual(len(jobs), 40)
        self.assertEqual(len({job["job_id"] for job in jobs}), 40)
        self.assertEqual(len(snapshot["shared_fields"]), 20)
        for job in jobs:
            self.assertTrue(all(job[field] for field in snapshot["shared_fields"]))
            self.assertEqual(job["posting_type"], "External")
            self.assertEqual(job["salary_frequency"], "Annual")

    def test_nyc_salary_is_advisory_and_eligibility_is_pending(self):
        result = run_compliance_checks({"job_id": "NYC-1234", "salary_range_usd": [80000, 90000],
                                        "expected_salary_usd": 100000, "candidate_skills": []})
        self.assertIsNone(result.eligible)
        self.assertIn("NYC-QUALIFICATIONS-REVIEW", result.triggered_rules)
        self.assertIn("NYC-SALARY-PREFERENCE", result.triggered_rules)
        schema = screening_tool("NYC-1234")["function"]["parameters"]
        self.assertEqual(set(schema["required"]), set(NYC_POLICY_FIELDS))
        self.assertNotIn("job_offers_sponsorship", schema["properties"])


@unittest.skipUnless(database_configured(), "Start and load the frozen NYC PostgreSQL snapshot.")
class NycIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_retrieves_snapshot_fields_and_reports_unknown_id(self):
        posting = nyc_postings()[0]
        async with mcp_session() as session:
            fetched = await call_mcp_tool(session, "get_job_requirements", {"job_id": posting["job_id"]})
            self.assertEqual(fetched["source"], "NYC Open Data")
            self.assertEqual(fetched["snapshot_id"], snapshot_id())
            for field in NYC_POLICY_FIELDS:
                self.assertEqual(fetched[field], posting[field])
            absent = await call_mcp_tool(session, "get_job_requirements", {"job_id": "NYC-000000"})
            self.assertEqual(absent["code"], "job_not_found")

    async def test_matching_uses_real_career_and_employment_labels(self):
        with patch.dict(os.environ, {"SILICONFLOW_API_KEY": "local-fixture"}), patch(
            "profile_match.web.extract_profile", AsyncMock(return_value=Profile(skills=["python"], salary_usd=95000))
        ), TestClient(app) as client:
            self.assertEqual(client.get("/profile/catalog").json()["companies"][0]["postings"], 40)
            response = client.post("/profile/match", json={"text": "I use Python and want $95,000.",
                                                           "career_level": "Entry-Level", "employment_type": "Full-time"})
        self.assertEqual(response.status_code, 200, response.text)
        matches = response.json()["recommendations"]
        self.assertTrue(matches)
        for result in matches:
            job = result["job"]
            self.assertTrue(job["job_id"].startswith("NYC-"))
            self.assertEqual(job["career_level"], "Entry-Level")
            self.assertEqual(job["employment_type"], "Full-time")
            self.assertEqual(job["posting_type"], "External")

    async def test_catalog_reader_cannot_change_nyc_snapshot(self):
        with connect_catalog() as conn:
            privileges = conn.execute("""
                SELECT has_table_privilege('jobscreener.nyc_snapshot_jobs','SELECT') AS readable,
                    has_table_privilege('jobscreener.nyc_snapshot_jobs','INSERT,UPDATE,DELETE') AS writable
            """).fetchone()
        self.assertEqual(privileges, {"readable": True, "writable": False})
