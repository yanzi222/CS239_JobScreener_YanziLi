"""Test that incomplete public posting metadata remains unknown."""

import unittest

from profile_match.import_live_jobs import posting_row, published_salary
from profile_match.profile import Profile, score_live_job, skill_pattern


class LivePostingTests(unittest.TestCase):
    def test_public_job_with_exact_annual_range_and_requirements(self):
        job = {
            "id": 101, "title": "Backend engineer", "absolute_url": "https://stripe.com/jobs/101",
            "content": "&lt;li&gt;At least 2 years of software engineering experience&lt;/li&gt;"
                       "&lt;p&gt;We do not offer visa sponsorship.&lt;/p&gt;",
            "pay_input_ranges": [{"min_cents": 12_000_000, "max_cents": 16_000_000, "title": "Annual salary", "currency_type": "USD"}],
        }
        row = posting_row("stripe", job)
        self.assertEqual(row[0], "GH-STRIPE-101")
        self.assertEqual(row[-4:], (120000, 160000, 2, False))
        self.assertIsNone(row[7])

    def test_conflicting_or_hourly_compensation_is_unknown(self):
        job = {"pay_input_ranges": [
            {"min_cents": 12_000_000, "max_cents": 16_000_000, "title": "Annual Zone A", "currency_type": "USD"},
            {"min_cents": 10_000_000, "max_cents": 14_000_000, "title": "Annual Zone B", "currency_type": "USD"},
        ]}
        self.assertEqual(published_salary(job), (None, None))
        job["pay_input_ranges"][0]["title"] = "Hourly"
        self.assertEqual(published_salary({"pay_input_ranges": job["pay_input_ranges"][:1]}), (None, None))

    def test_posting_matches_preserve_unknown_columns(self):
        job = {"title": "Platform developer", "posting_text": "The team uses Python and SQL.",
               "min_experience_years": None, "salary_range_usd": None, "job_offers_sponsorship": None,
               "source_url": "https://stripe.com/jobs/101"}
        profile = Profile(skills=["python", "javascript"], experience_years=2, salary_usd=140000)
        result = score_live_job(profile, job, {skill: skill_pattern(skill) for skill in profile.skills})
        self.assertEqual(result["matched_skills"], ["python"])
        self.assertIsNone(result["experience_gap_years"])
        self.assertIsNone(result["salary_gap_usd"])
        self.assertIsNone(result["job"]["job_offers_sponsorship"])
        self.assertNotIn("posting_text", result["job"])
