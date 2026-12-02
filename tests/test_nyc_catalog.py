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
from src.agents.coordinator_agent import call_mcp_tool, discover_tools, mcp_session, qualification_evidence, screening_tool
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
        self.assertNotIn("name", schema["properties"])

    def test_qualification_review_preserves_uncovered_alternative_and_rejects_invented_evidence(self):
        degree = "1. A degree and three years of research; or"
        alternative = "2. Equivalent experience."
        shared = "A license is required for either path."
        source = "  ".join((degree, alternative, shared))
        rows = [
            {"requirement": degree, "status": "supported", "evidence": "I hold a degree."},
            {"requirement": shared, "status": "gap", "evidence": "I do not hold the license."},
            {"requirement": "A fabricated requirement.", "status": "supported", "evidence": "I do not hold the license."},
        ]
        recruiter = {"assessment": "<qualification_evidence>" + json.dumps(rows) + "</qualification_evidence>"}
        evidence = qualification_evidence(recruiter, "I do not hold the license.", source)
        result = run_compliance_checks({"job_id": "NYC-1234", "minimum_qualifications": source,
                                        "qualification_evidence": evidence})
        self.assertEqual(result.qualification_review, [
            {"requirement": degree, "status": "insufficient_evidence"},
            {"requirement": alternative, "status": "insufficient_evidence"},
            {"requirement": shared, "status": "gap"},
        ])
        self.assertIsNone(result.eligible)
        self.assertEqual(len(evidence), 2)
        self.assertTrue(all("evidence" not in row for row in evidence))


@unittest.skipUnless(database_configured(), "Start and load the frozen NYC PostgreSQL snapshot.")
class NycIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_retrieves_snapshot_fields_and_reports_unknown_id(self):
        posting = nyc_postings()[0]
        async with mcp_session() as session:
            tools = await session.list_tools()
            self.assertEqual([tool.name for tool in tools.tools], ["get_job_requirements"])
            exposed = await discover_tools(session)
            self.assertEqual([tool["function"]["name"] for tool in exposed], ["get_job_requirements"])
            fetched = await call_mcp_tool(session, "get_job_requirements", {"job_id": posting["job_id"]})
            self.assertEqual(fetched["source"], "NYC Open Data")
            self.assertEqual(fetched["snapshot_id"], snapshot_id())
            for field in NYC_POLICY_FIELDS:
                self.assertEqual(fetched[field], posting[field])
            absent = await call_mcp_tool(session, "get_job_requirements", {"job_id": "NYC-000000"})
            self.assertEqual(absent["code"], "job_not_found")
            outside = await call_mcp_tool(session, "get_job_requirements", {"job_id": "OUTSIDE-SNAPSHOT"})
            self.assertEqual(outside["code"], "job_not_found")

    async def test_matching_uses_real_career_and_employment_labels(self):
        with patch.dict(os.environ, {"SILICONFLOW_API_KEY": "local-fixture"}), patch(
            "profile_match.web.extract_profile", AsyncMock(return_value=Profile(skills=["python"], salary_usd=95000))
        ), TestClient(app) as client:
            self.assertEqual(client.get("/profile/catalog").json()["companies"][0]["postings"], 40)
            response = client.post("/profile/match", json={"text": "I use Python and want $95,000.",
                                                           "career_level": "Entry-Level", "employment_type": "Full-time"})
        self.assertEqual(response.status_code, 200, response.text)
        matches = response.json()["jobs"]
        self.assertTrue(matches)
        expected = {job["job_id"] for job in nyc_postings()
                    if job["career_level"] == "Entry-Level" and job["employment_type"] == "Full-time"}
        self.assertEqual({job["job_id"] for job in matches}, expected)
        for job in matches:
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

    async def test_required_title_and_annual_pay_floor_use_posted_values(self):
        posting = next(job for job in nyc_postings() if job["job_id"] == "NYC-806317")
        with TestClient(app) as client:
            request = {"profile": {"skills": ["QGIS"], "salary_usd": 999999},
                       "title": posting["title"], "minimum_salary_usd": posting["salary_range_usd"][1]}
            response = client.post("/profile/match", json=request)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn(posting["job_id"], {row["job_id"] for row in response.json()["jobs"]})
            request["minimum_salary_usd"] += 1
            response = client.post("/profile/match", json=request)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn(posting["job_id"], {row["job_id"] for row in response.json()["jobs"]})
