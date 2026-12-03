"""Test evidence handling and the full HTTP-to-PostgreSQL matching path."""

import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from openai import AsyncOpenAI
from starlette.testclient import TestClient

from profile_match.profile import Extraction, validate_evidence
from profile_match.web import app



class ProfileEvidenceTests(unittest.TestCase):
    def test_valid_evidence_and_unknowns(self):
        data = Extraction.model_validate({
            "skills": [{"value": "Python", "quote": "Python"}, {"value": "Java", "quote": "JavaScript"}],
            "experience_years": {"value": 1.5, "quote": "1.5 年后端经验"},
            "salary_usd": {"value": 135000, "quote": "13.5 万美元"},
            "requires_sponsorship": {"value": True, "quote": "中国籍"},
        })
        result = validate_evidence("我用Python和JavaScript，有 1.5 年后端经验，年薪目标 13.5 万美元。我是中国籍。", data)
        self.assertEqual(result.model_dump(), {
            "skills": ["python"], "experience_years": 1.5,
            "salary_usd": 135000, "requires_sponsorship": None, "employment_type": None,
        })

    def test_ambiguous_sponsorship_is_unknown(self):
        data = Extraction.model_validate({
            "skills": [], "experience_years": None, "salary_usd": None,
            "requires_sponsorship": {"value": True, "quote": "need visa sponsorship"},
        })
        self.assertIsNone(validate_evidence("I am not sure if I need visa sponsorship.", data).requires_sponsorship)


class ProfileWorkflowTests(unittest.TestCase):
    def model_client(self, expected_text, extraction):
        def reply(request):
            payload = json.loads(request.content)
            self.assertEqual(payload["messages"][-1]["content"], 
                             f"<applicant_profile>\n{expected_text}\n</applicant_profile>")
            self.assertTrue(payload["response_format"]["json_schema"]["strict"])
            return httpx.Response(200, json={
                "id": "fixture", "object": "chat.completion", "created": 0, "model": "test",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {
                    "role": "assistant", "content": json.dumps(extraction),
                }}],
            })
        return lambda **kw: AsyncOpenAI(**kw, http_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)))

    def test_listing_extracts_explicit_restriction_without_screening(self):
        text = "I use Python. I only consider full-time jobs."
        extraction = dict(
            skills=[{"value": "Python", "quote": "Python"}],
            experience_years=None, salary_usd=None, requires_sponsorship=None,
            employment_type={"value": "Full-time", "quote": "I only consider full-time jobs."},
        )
        result = {"jobs": [{"job_id": "NYC-806317"}], "total": 40, "snapshot_id": "test"}
        with patch.dict(os.environ, {"SILICONFLOW_API_KEY": "fixture"}), \
                patch("profile_match.profile.AsyncOpenAI", self.model_client(text, extraction)), \
                patch("profile_match.web.call_catalog", AsyncMock(return_value=result)) as catalog, \
                patch("profile_match.web.review_job", new_callable=AsyncMock) as review, TestClient(app) as client:
            self.assertEqual(client.get("/profile").status_code, 200)
            response = client.post("/profile/match", json={"text": text})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["employment_filter"], "Full-time")
        self.assertEqual(response.json()["jobs"], result["jobs"])
        self.assertEqual(catalog.await_args.args[1]["employment_type"], "Full-time")
        review.assert_not_awaited()

    def test_selected_job_receives_original_or_form_evidence(self):
        job = {"job_id": "NYC-806317", "snapshot_id": "test"}
        result = {"jobs": [job]}
        with patch.dict(os.environ, {"SILICONFLOW_API_KEY": "fixture"}), \
                patch("profile_match.web.call_catalog", AsyncMock(return_value=result)) as catalog, \
                patch("profile_match.web.extract_profile", new_callable=AsyncMock) as extract, \
                patch("profile_match.web.review_job", AsyncMock(return_value={"job": job})) as review, TestClient(app) as client:
            payload = {"job_id": job["job_id"], "text": "I built a transit dashboard."}
            self.assertEqual(client.post("/profile/assess", json=payload).status_code, 200)
            review.assert_awaited_once_with(job, payload["text"])
            payload["profile"] = {"skills": ["Python"], "experience_years": 2}
            self.assertEqual(client.post("/profile/assess", json=payload).status_code, 200)
            self.assertEqual(review.await_args.args[1], "My skills: Python.\nI have 2 years of experience.\nI built a transit dashboard.")
            self.assertEqual(client.post("/profile/match", json=payload | {"catalog": "live"}).status_code, 400)
        self.assertEqual(catalog.await_args.args, ("list_nyc_jobs", {"job_id": job["job_id"]}))
        extract.assert_not_awaited()

    def test_unknown_selected_job_is_rejected_before_screening(self):
        with patch("profile_match.web.call_catalog", AsyncMock(return_value={"jobs": []})), \
                patch("profile_match.web.review_job", new_callable=AsyncMock) as review, TestClient(app) as client:
            response = client.post("/profile/assess", json={"job_id": "NYC-000000", "text": "I use Python."})
        self.assertEqual(response.status_code, 404)
        review.assert_not_awaited()
