"""Test evidence handling and the full HTTP-to-PostgreSQL matching path."""

import json
import os
import unittest
from unittest.mock import patch

import httpx
from openai import AsyncOpenAI
from starlette.testclient import TestClient

from profile_match.profile import Extraction, validate_evidence
from profile_match.web import app
from src.tools.postgres_jobs import database_configured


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
            "salary_usd": 135000, "requires_sponsorship": None,
        })

    def test_ambiguous_sponsorship_is_unknown(self):
        data = Extraction.model_validate({
            "skills": [], "experience_years": None, "salary_usd": None,
            "requires_sponsorship": {"value": True, "quote": "need visa sponsorship"},
        })
        self.assertIsNone(validate_evidence("I am not sure if I need visa sponsorship.", data).requires_sponsorship)


@unittest.skipUnless(database_configured(), "Start the PostgreSQL catalog first.")
class ProfileMatchTests(unittest.TestCase):
    def model_client(self, expected_text, extraction):
        def reply(request):
            self.assertEqual(request.url.path, "/openai/v1/chat/completions")
            payload = json.loads(request.content)
            self.assertEqual(payload["messages"][-1]["content"], expected_text)
            self.assertTrue(payload["response_format"]["json_schema"]["strict"])
            return httpx.Response(200, json={
                "id": "fixture", "object": "chat.completion", "created": 0, "model": "test",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {
                    "role": "assistant", "content": json.dumps(extraction),
                }}],
            })
        return lambda **kw: AsyncOpenAI(**kw, http_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)))

    def test_natural_language_to_ranked_real_rows(self):
        text = "I use Python, SQL and REST APIs. I have 1.5 years of experience and want $135,000."
        extraction = dict(
            skills=[{"value": skill, "quote": skill} for skill in ("Python", "SQL", "REST APIs")],
            experience_years={"value": 1.5, "quote": "1.5 years of experience"},
            salary_usd={"value": 135000, "quote": "$135,000"}, requires_sponsorship=None,
        )
        with patch.dict(os.environ, {"SILICONFLOW_API_KEY": "fixture", "SILICONFLOW_BASE_URL": "https://api.groq.com/openai/v1"}), \
                patch("profile_match.profile.AsyncOpenAI", self.model_client(text, extraction)), TestClient(app) as client:
            self.assertEqual(client.get("/profile").status_code, 200)
            self.assertEqual(client.get("/").status_code, 200)
            response = client.post("/profile/match", json={"text": text, "catalog": "demo"})
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        best = report["recommendations"][0]
        self.assertEqual(report["source"], "postgresql")
        self.assertEqual(len(report["recommendations"]), 3)
        self.assertIsNone(report["profile"]["requires_sponsorship"])
        self.assertEqual(best["job"]["job_id"], "SWE-001")
        self.assertEqual(best["job"]["min_experience_years"], 2)
        self.assertEqual(best["experience_gap_years"], 0.5)

    def test_explicit_sponsorship_filters_the_real_catalog(self):
        text = "I use Python and I need visa sponsorship."
        extraction = dict(skills=[{"value": "Python", "quote": "Python"}], experience_years=None,
                          salary_usd=None, requires_sponsorship={"value": True, "quote": "need visa sponsorship"})
        with patch.dict(os.environ, {"SILICONFLOW_API_KEY": "fixture", "SILICONFLOW_BASE_URL": "https://api.groq.com/openai/v1"}), \
                patch("profile_match.profile.AsyncOpenAI", self.model_client(text, extraction)), TestClient(app) as client:
            response = client.post("/profile/match", json={"text": text, "catalog": "demo"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item["job"]["job_id"] for item in response.json()["recommendations"]], ["DS-003"])
