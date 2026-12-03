"""Serve automated profile matching alongside the existing screening routes."""

import asyncio
import json
import os
from pathlib import Path
import sys
from typing import Literal

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import APIError
from pydantic import BaseModel, Field, field_validator, model_validator
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from src import web_demo
from src.tools.postgres_jobs import DB_ENVIRONMENT

from .profile import Profile, extract_profile


class ProfileRequest(BaseModel):
    text: str = Field(default="", max_length=16000)
    catalog: Literal["nyc"] = "nyc"
    profile: Profile | None = None
    job_id: str | None = Field(default=None, pattern=r"^NYC-[0-9]+$", max_length=30)
    career_level: str = Field(default="", max_length=50)
    employment_type: str = Field(default="", max_length=20)
    work_location: str = Field(default="", max_length=100)
    job_family: str = Field(default="", max_length=60)
    title: str = Field(default="", max_length=100)
    minimum_salary_usd: int | None = Field(default=None, ge=1, le=10_000_000)

    @field_validator("text", mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_input(self):
        if self.profile is None:
            if len(self.text) < 3:
                raise ValueError("Enter a description of your experience.")
        elif not (self.text or self.profile.skills or self.profile.experience_years is not None
                  or self.profile.salary_usd is not None or self.profile.requires_sponsorship is not None):
            raise ValueError("Fill in at least one applicant field.")
        return self

    def applicant_text(self) -> str:
        if self.profile is None:
            return self.text
        fields = []
        if self.profile.skills:
            fields.append(f"My skills: {', '.join(self.profile.skills)}.")
        if self.profile.experience_years is not None:
            fields.append(f"I have {self.profile.experience_years:g} years of experience.")
        if self.profile.salary_usd is not None:
            fields.append(f"My target annual salary is ${self.profile.salary_usd:,} USD.")
        if self.profile.requires_sponsorship is not None:
            fields.append("I need visa sponsorship." if self.profile.requires_sponsorship else
                          "I do not need visa sponsorship.")
        return "\n".join(filter(None, (*fields, self.text)))


async def call_catalog(tool: str, arguments: dict) -> dict:
    base_app = Path(web_demo.__file__).resolve().parent.parent
    extension = Path(__file__).resolve().parent.parent
    env = {name: os.environ[name] for name in DB_ENVIRONMENT if name in os.environ}
    env["PYTHONPATH"] = os.pathsep.join((str(base_app), str(extension)))
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "profile_match.catalog_mcp"], cwd=base_app, env=env,
    )
    async with asyncio.timeout(12):
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                result = await session.call_tool(tool, arguments)
    if result.is_error:
        raise RuntimeError("The catalog service could not rank postings.")
    return result.structured_content or json.loads(result.content[0].text)


async def review_job(job: dict, applicant: str) -> dict:
    specialists = {}
    authoritative = False
    completed = ""
    try:
        async with asyncio.timeout(120):
            async for chunk in web_demo.sse_run(job["job_id"], applicant):
                event = json.loads(chunk.removeprefix("data: ").strip())
                if event["type"] == "done":
                    completed = event.get("final_response", "")
                if event["type"] != "step":
                    continue
                step = event["step"]
                content = step["content"]
                if step["type"] == "tool_result" and content["tool"] == "get_job_requirements":
                    result = content["result"]
                    authoritative = ("error" not in result and result.get("job_id") == job["job_id"]
                                     and result.get("snapshot_id") == job["snapshot_id"])
                if step["type"] == "a2a_receive" and isinstance(content, dict):
                    specialists[step["role"].split("→", 1)[0]] = content
    except TimeoutError:
        pass

    compliance = specialists.get("compliance", {})
    recruiter = specialists.get("recruiter", {}).get("assessment", "")
    culture = specialists.get("culture", {}).get("assessment", "")
    rules = compliance.get("triggered_rules", [])
    qualifications = compliance.get("qualification_review", [])
    expected = "".join(job.get("minimum_qualifications", "").split())
    covered = "".join("".join(row["requirement"].split()) for row in qualifications
                      if isinstance(row, dict) and isinstance(row.get("requirement"), str)) if isinstance(qualifications, list) else ""
    compliance_ok = ("error" not in compliance and compliance.get("eligible", False) is None
                     and isinstance(rules, list) and "NYC-QUALIFICATIONS-REVIEW" in rules
                     and "COMPLIANCE-ERROR" not in rules and bool(expected) and covered == expected)
    recruiter_ok = isinstance(recruiter, str) and bool(recruiter.strip()) and not recruiter.lstrip().lower().startswith("error:")
    culture_ok = isinstance(culture, str) and bool(culture.strip()) and not culture.lstrip().lower().startswith("error:")
    missing = [name for name, ok in (("NYC lookup", authoritative), ("Compliance", compliance_ok),
                                    ("Recruiter", recruiter_ok), ("Culture Fit", culture_ok),
                                    ("Coordinator", completed)) if not ok]
    return {"job": job, "missing": missing, "compliance_reasons": compliance.get("reasons", []) if compliance_ok else [],
            "compliance_flags": compliance.get("flags", []) if compliance_ok else [],
            "qualification_review": qualifications if compliance_ok else [],
            "recruiter": recruiter.partition("<qualification_evidence>")[0].strip() if recruiter_ok else "",
            "culture": culture if culture_ok else "",
            "summary": completed if not missing else ""}


async def match_profile(request):
    try:
        profile_input = ProfileRequest.model_validate(await request.json())
    except ValueError:
        return JSONResponse({"error": "Check your experience, form values or selected NYC job."}, status_code=400)
    if profile_input.profile is None and not os.environ.get("SILICONFLOW_API_KEY"):
        return JSONResponse({"error": "Start the full demo with your Groq API key or use the manual form."}, status_code=503)

    try:
        profile = profile_input.profile if profile_input.profile is not None else await extract_profile(profile_input.text)
    except (ValueError, APIError):
        return JSONResponse({"error": "Could not extract a profile. Check the Groq connection or try a shorter description."}, status_code=502)
    try:
        result = await call_catalog("list_nyc_jobs", {
            "career_level": profile_input.career_level.strip(),
            "employment_type": profile_input.employment_type.strip() or profile.employment_type or "",
            "work_location": profile_input.work_location.strip(), "job_family": profile_input.job_family.strip(),
            "title": profile_input.title.strip(), "minimum_salary_usd": profile_input.minimum_salary_usd,
        })
    except (RuntimeError, ValueError, TimeoutError, ExceptionGroup):
        return JSONResponse({"error": "The PostgreSQL job catalog is unavailable."}, status_code=503)
    if "error" in result:
        return JSONResponse(result, status_code=503)
    return JSONResponse({"profile": profile.model_dump(), "employment_filter": profile_input.employment_type.strip()
                         or profile.employment_type, **result})


async def assess_profile(request):
    try:
        profile_input = ProfileRequest.model_validate(await request.json())
        if not profile_input.job_id:
            raise ValueError("Select a job.")
    except ValueError:
        return JSONResponse({"error": "Select an NYC job and enter your experience."}, status_code=400)
    try:
        result = await call_catalog("list_nyc_jobs", {"job_id": profile_input.job_id})
    except (RuntimeError, ValueError, TimeoutError, ExceptionGroup):
        return JSONResponse({"error": "The PostgreSQL job catalog is unavailable."}, status_code=503)
    if "error" in result:
        return JSONResponse(result, status_code=503)
    if not result["jobs"]:
        return JSONResponse({"error": "This job is outside the NYC evaluation snapshot."}, status_code=404)
    if not os.environ.get("SILICONFLOW_API_KEY"):
        return JSONResponse({"error": "Start the full demo with your Groq API key to run the specialist assessments."}, status_code=503)
    return JSONResponse(await review_job(result["jobs"][0], profile_input.applicant_text()))


async def homepage(request):
    return HTMLResponse(Path(__file__).with_name("index.html").read_text(encoding="utf-8"))


async def public_catalog(request):
    try:
        result = await call_catalog("catalog_overview", {})
    except (RuntimeError, ValueError, TimeoutError, ExceptionGroup):
        return JSONResponse({"error": "The public job catalog is unavailable."}, status_code=503)
    return JSONResponse(result, status_code=503 if "error" in result else 200)


app = Starlette(routes=[
    Route("/", homepage),
    Route("/profile", homepage),
    Route("/profile/catalog", public_catalog),
    Route("/profile/match", match_profile, methods=["POST"]),
    Route("/profile/assess", assess_profile, methods=["POST"]),
    Route("/run", web_demo.run_endpoint, methods=["POST"]),
])
