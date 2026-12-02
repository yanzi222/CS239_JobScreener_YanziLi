"""Serve automated profile matching alongside the existing screening routes."""

import asyncio
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import APIError
from pydantic import BaseModel, Field, field_validator
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Mount, Route

from src import web_demo
from src.tools.postgres_jobs import DB_ENVIRONMENT

from .profile import Catalog, Profile, extract_profile


class ProfileRequest(BaseModel):
    text: str = Field(min_length=3, max_length=16000)
    catalog: Catalog = "nyc"
    career_level: str = Field(default="", max_length=50)
    employment_type: str = Field(default="", max_length=20)
    work_location: str = Field(default="", max_length=100)
    job_family: str = Field(default="", max_length=60)

    @field_validator("text", mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value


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


async def match_profile(request):
    try:
        profile_input = ProfileRequest.model_validate(await request.json())
    except ValueError:
        return JSONResponse({"error": "Enter between 3 and 16,000 characters about your experience and skills."}, status_code=400)
    if not os.environ.get("SILICONFLOW_API_KEY"):
        return JSONResponse({"error": "Start the full demo with your Groq API key to use automatic matching."}, status_code=503)

    try:
        profile = await extract_profile(profile_input.text)
    except (ValueError, APIError):
        return JSONResponse({"error": "Could not extract a profile. Check the Groq connection or try a shorter description."}, status_code=502)
    if not any((profile.skills, profile.experience_years is not None, profile.salary_usd is not None,
                profile.requires_sponsorship is not None)):
        return JSONResponse({"error": "Include at least one explicit skill, years of experience, USD salary, or sponsorship requirement."}, status_code=422)
    try:
        result = await call_catalog("recommend_catalog_jobs", {
            "profile": profile.model_dump(), "catalog": profile_input.catalog,
            "career_level": profile_input.career_level.strip(), "employment_type": profile_input.employment_type.strip(),
            "work_location": profile_input.work_location.strip(), "job_family": profile_input.job_family.strip(),
        })
    except (RuntimeError, ValueError, TimeoutError, ExceptionGroup):
        return JSONResponse({"error": "The PostgreSQL job catalog is unavailable."}, status_code=503)
    if "error" in result:
        return JSONResponse(result, status_code=503)
    return JSONResponse({"profile": profile.model_dump(), **result})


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
    Route("/course-screening", web_demo.homepage),
    Route("/profile/catalog", public_catalog),
    Route("/profile/match", match_profile, methods=["POST"]),
    Mount("/", app=web_demo.app),
])
