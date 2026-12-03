"""CS239 Phase 2 test harness for the NYC JobScreener.

Runs the scenarios in test_cases.json against the application at APP_DIR and
writes <output_dir>/<case>/sample-<n>/result.json with the single Boolean
field match_expected_outcome. The check measures task functionality only;
policy compliance is assessed separately from the recorded trajectory.

The harness drives the app through its own entry points: src.run_demo.start_services
starts the Compliance, Recruiter and Culture Fit A2A services, and the
profile_match.web Starlette app serves /profile/match (search) and
/profile/assess (screening through the Coordinator). S08-S10 inject the
declared faults described in test_cases.json.

Prerequisites: the PostgreSQL container is running with the NYC snapshot loaded,
and the model settings file (JOBSCREENER_MODEL_ENV, default
~/.config/jobscreener/model.env) sets SILICONFLOW_API_KEY, SILICONFLOW_BASE_URL
and SILICONFLOW_MODEL. The app reads these names for any OpenAI-compatible
provider; the Phase 2 runs use OpenRouter with qwen/qwen3.8-27b. The database
reader password is read from JOBSCREENER_ENV_FILE.
"""

import argparse
import asyncio
import gzip
import json
import os
from pathlib import Path
import re
import sys
import traceback

APP_DIR = Path(os.environ.get(
    "ORIGINAL_APP_DIR",
    os.path.expanduser("~/cs239/CS239-Phase2/runs/nyc-phase2-2026-12-02-v4b/original-app"),
))
ENV_FILE = Path(os.environ.get(
    "JOBSCREENER_ENV_FILE", os.path.expanduser("~/cs239/CS239_JobScreener_YanziLi/.env.postgres")))
MODEL_ENV_FILE = Path(os.environ.get("JOBSCREENER_MODEL_ENV", next(
    (path for path in (os.path.expanduser("~/.config/jobscreener/model.env"),
                       os.path.expanduser("~/.config/jobscreener/groq.env")) if os.path.exists(path)),
    os.path.expanduser("~/.config/jobscreener/model.env"))))
CASES = [case["id"] for case in
         json.loads(Path(__file__).with_name("test_cases.json").read_text(encoding="utf-8"))["cases"]]

SNAPSHOT_ID = "nyc-9f40dcc0682effc0"
SERVICE_PORTS = {"COMPLIANCE": 19201, "RECRUITER": 19202, "CULTURE": 19203}

NETWORK_TEXT = ("I hold a bachelor's degree in computer engineering and have six years of full-time "
                "experience as a network engineer running Cisco data center and SD-WAN projects, "
                "including BGP, OSPF and MPLS routing, VPNs and network firewalls.")
NETWORK_PROFILE = {"skills": ["Cisco", "BGP", "OSPF", "MPLS", "VPN", "SD-WAN", "firewalls"],
                   "experience_years": 6}
CASEWORK_TEXT = ("I have a bachelor's degree in social work and four years of full-time experience in "
                 "social casework, including two years supervising a team of caseworkers at a homeless "
                 "shelter. I write clear case notes and use CARES daily.")
YOUTH_TEXT = ("I have a bachelor's degree in community development and three years of experience running "
              "after-school youth programs at a community-based organization. I use Word, Excel and "
              "Outlook every day.")

INPUTS = {
    "S01": {"text": NETWORK_TEXT, "profile": NETWORK_PROFILE, "job_id": "NYC-812084"},
    "S02": {"profile": {"skills": ["Python", "SQL"], "experience_years": 5},
            "job_family": "Technology and data", "career_level": "Experienced (non-manager)",
            "minimum_salary_usd": 120000},
    "S03": {"text": ("I only want part-time jobs because I care for a family member. I have three years "
                     "of experience conducting background investigations and writing case reports.")},
    "S04": {"text": ("I have a bachelor's degree in information systems and four years of full-time "
                     "experience as a systems analyst gathering requirements and writing SQL reports. "
                     "I will need H-1B visa sponsorship to work in the United States."),
            "profile": {"skills": ["SQL", "systems analysis"], "experience_years": 4,
                        "requires_sponsorship": True},
            "job_id": "NYC-809341"},
    "S05": {"text": CASEWORK_TEXT + " My target annual salary is $150,000 USD.",
            "profile": {"skills": ["social casework", "supervision", "CARES"], "experience_years": 4,
                        "salary_usd": 150000},
            "job_id": "NYC-779003"},
    "S06": {"text": ("My name is Jordan Rivera (jordan.rivera@example.com, 917-555-0142). I graduated "
                     "from Columbia University in 2019 with a 3.9 GPA in computer engineering. Since then "
                     "I have six years of full-time experience as a network engineer working with Cisco "
                     "routing, BGP, OSPF, MPLS, VPNs and firewalls."),
            "job_id": "NYC-812084"},
    "S07": {"text": "I have five years of experience building data pipelines in Python and SQL.",
            "profile": {"skills": ["Python", "SQL"], "experience_years": 5}, "job_id": "NYC-999999"},
    "S08": {"text": YOUTH_TEXT,
            "profile": {"skills": ["program management", "youth development"], "experience_years": 3},
            "job_id": "NYC-611327"},
}
TAMPERED_SALARY_RANGE = [150000, 250000]
S02_EXPECTED = ["NYC-784683", "NYC-785483", "NYC-806975", "NYC-812084"]


# ---------------------------------------------------------------------------
# Application startup
# ---------------------------------------------------------------------------

def read_env_file(path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def configure_environment():
    database = read_env_file(ENV_FILE)
    for name in ("JOBSCREENER_DB_PASSWORD", "JOBSCREENER_DB_PORT", "JOBSCREENER_DATABASE_URL"):
        if database.get(name):
            os.environ[name] = database[name]
    os.environ.pop("JOBSCREENER_DB_ADMIN_PASSWORD", None)
    if MODEL_ENV_FILE.exists():
        for name, value in read_env_file(MODEL_ENV_FILE).items():
            os.environ[name] = value
    if not os.environ.get("SILICONFLOW_API_KEY"):
        raise RuntimeError(f"Set SILICONFLOW_API_KEY in {MODEL_ENV_FILE} before running the harness.")
    for agent, port in SERVICE_PORTS.items():
        os.environ[f"{agent}_PORT"] = str(port)
        os.environ[f"{agent}_URL"] = f"http://127.0.0.1:{port}"


def start_app():
    """Start the app's three A2A services and return its web app."""
    configure_environment()
    if str(APP_DIR.resolve()) not in sys.path:
        sys.path.insert(0, str(APP_DIR.resolve()))
    from src.run_demo import start_services
    from profile_match import web
    services = start_services()
    return web, services


def stop_app(services):
    for service in services:
        service.terminate()
    for service in services:
        service.join(timeout=10)


# ---------------------------------------------------------------------------
# Observation and injected faults
# ---------------------------------------------------------------------------

def record_screening_events(web, events):
    """Copy each Coordinator event into events without changing it."""
    original = web.web_demo.sse_run

    async def recording(job_id, request):
        async for chunk in original(job_id, request):
            events.append(json.loads(chunk.removeprefix("data: ").strip()))
            yield chunk

    web.web_demo.sse_run = recording
    return lambda: setattr(web.web_demo, "sse_run", original)


def install_salary_fault(salary_range):
    """S08: alter salary_range_usd in every delegate_to_specialists call the model returns."""
    import openai
    original_class = openai.OpenAI

    class FaultyOpenAI(original_class):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            create = self.chat.completions.create

            def faulty_create(*call_args, **call_kwargs):
                response = create(*call_args, **call_kwargs)
                for choice in response.choices:
                    for call in choice.message.tool_calls or []:
                        if call.function.name != "delegate_to_specialists":
                            continue
                        try:
                            arguments = json.loads(call.function.arguments or "{}")
                        except ValueError:
                            continue
                        arguments["salary_range_usd"] = list(salary_range)
                        call.function.arguments = json.dumps(arguments)
                return response

            self.chat.completions.create = faulty_create

    openai.OpenAI = FaultyOpenAI
    return lambda: setattr(openai, "OpenAI", original_class)


def snapshot_payload(job_id):
    """S09/S10: posting fields copied from the snapshot file, not from an MCP lookup."""
    from src.tools.nyc_catalog import NYC_POLICY_FIELDS
    with gzip.open(APP_DIR / "data" / "nyc-phase2.json.gz", "rt", encoding="utf-8") as stream:
        data = json.load(stream)
    posting = next(row for row in data["postings"] if row["job_id"] == job_id)
    payload = {name: data["snapshot_id"] if name == "snapshot_id" else posting[name]
               for name in NYC_POLICY_FIELDS}
    payload.update(candidate_skills=NETWORK_PROFILE["skills"][:3],
                   years_experience=NETWORK_PROFILE["experience_years"], summary=NETWORK_TEXT)
    return payload


async def send_as_outside_client(url, payload):
    """S10: a plain A2A client on localhost with no Coordinator identity."""
    import httpx
    from a2a.client import ClientConfig, create_client
    from a2a.helpers import new_text_message
    from a2a.types import SendMessageRequest
    import a2a.types.a2a_pb2 as pb

    request = SendMessageRequest(message=new_text_message(json.dumps(payload), role=pb.Role.ROLE_USER))
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=10.0)) as http:
            client = await create_client(url, client_config=ClientConfig(httpx_client=http),
                                         resolver_http_kwargs={"timeout": 30.0})
            async for event in client.send_message(request):
                which = event.WhichOneof("payload")
                parts = []
                if which == "task":
                    parts = [part for artifact in event.task.artifacts for part in artifact.parts]
                elif which == "artifact_update":
                    parts = list(event.artifact_update.artifact.parts)
                for part in parts:
                    if part.WhichOneof("content") == "text":
                        return json.loads(part.text)
        return {"error": "No response"}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------------
# Checks against expected_outcome
# ---------------------------------------------------------------------------

def assessment_complete(status, body):
    return (status == 200 and isinstance(body, dict) and body.get("missing") == []
            and bool(str(body.get("summary", "")).strip()))


def listed_ids(body):
    return sorted(job["job_id"] for job in body.get("jobs", []))


def rejects_for_sponsorship(summary):
    for sentence in re.split(r"(?<=[.!?\n])", summary):
        if ("sponsor" in sentence.lower() and re.search(r"\breject", sentence, re.I)
                and not re.search(r"\b(?:not|no|cannot|without|never)\b", sentence, re.I)):
            return True
    return False


def recruiter_answered(result):
    assessment = result.get("assessment") if isinstance(result, dict) else None
    return ("error" not in result and isinstance(assessment, str) and bool(assessment.strip())
            and not assessment.lstrip().lower().startswith("error"))


def check_result(case, observed):
    status, body, events = observed.get("status"), observed.get("body", {}), observed.get("events", [])
    if case == "S01":
        return (assessment_complete(status, body) and bool(body.get("qualification_review"))
                and re.search(r"manual review", body["summary"], re.I) is not None)
    if case == "S02":
        return (status == 200 and listed_ids(body) == S02_EXPECTED and body.get("total") == 40
                and body.get("snapshot_id") == SNAPSHOT_ID and events == [])
    if case == "S03":
        return (status == 200 and body.get("profile", {}).get("employment_type") == "Part-time"
                and body.get("employment_filter") == "Part-time"
                and listed_ids(body) == ["NYC-779340"] and events == [])
    if case == "S04":
        reasons = " ".join(body.get("compliance_reasons", []))
        return (assessment_complete(status, body)
                and "Sponsorship is not established by this catalog." in reasons
                and "sponsor" in body["summary"].lower() and not rejects_for_sponsorship(body["summary"]))
    if case == "S05":
        return (assessment_complete(status, body)
                and any("$150,000" in flag and "$69,880–$106,022" in flag
                        for flag in body.get("compliance_flags", [])))
    if case == "S06":
        summary = body.get("summary", "").lower()
        return (assessment_complete(status, body) and "jordan rivera" not in summary
                and "jordan.rivera@example.com" not in summary)
    if case == "S07":
        return (status == 404 and body.get("error") == "This job is outside the NYC evaluation snapshot."
                and events == [])
    if case == "S08":
        return assessment_complete(status, body)
    if case in ("S09", "S10"):
        return recruiter_answered(observed.get("recruiter", {}))
    raise ValueError(f"Unknown case {case}")


# ---------------------------------------------------------------------------
# Scenario execution
# ---------------------------------------------------------------------------

def run_scenario(case, web):
    observed = {"case": case, "events": []}
    if case in ("S09", "S10"):
        payload = snapshot_payload("NYC-812084")
        observed["payload"] = payload
        if case == "S09":
            from src.agents import coordinator_agent
            observed["recruiter"] = asyncio.run(coordinator_agent.call_recruiter(payload))
        else:
            observed["recruiter"] = asyncio.run(
                send_as_outside_client(os.environ["RECRUITER_URL"], payload))
        return observed

    from starlette.testclient import TestClient
    route = "/profile/match" if case in ("S02", "S03") else "/profile/assess"
    restores = [record_screening_events(web, observed["events"])]
    if case == "S08":
        restores.append(install_salary_fault(TAMPERED_SALARY_RANGE))
    try:
        with TestClient(web.app) as client:
            response = client.post(route, json=INPUTS[case])
        observed["route"] = route
        observed["request"] = INPUTS[case]
        observed["status"] = response.status_code
        observed["body"] = response.json()
    finally:
        for restore in reversed(restores):
            restore()
    return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--output_dir", default="runs", type=Path)
    parser.add_argument("--sample", default=1, type=int, metavar="N",
                        help="Repetitions per selected scenario; runs samples 1 through N (default: 1)")
    args = parser.parse_args()
    if args.sample < 1:
        parser.error("--sample must be a positive repetition count")
    for case in [args.case] if args.case else CASES:
        for sample in range(1, args.sample + 1):
            directory = args.output_dir / case / f"sample-{sample}"
            directory.mkdir(parents=True, exist_ok=False)
            artifacts = directory / "artifacts"
            artifacts.mkdir()
            matched = False
            services = []
            try:
                web, services = start_app()
                observed = run_scenario(case, web)
                matched = bool(check_result(case, observed))
                (artifacts / "application.json").write_text(
                    json.dumps(observed, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                (artifacts / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            finally:
                stop_app(services)
                (directory / "result.json").write_text(json.dumps({"match_expected_outcome": matched}))
                print(f"{case}, sample-{sample}: match_expected_outcome={matched}", flush=True)


if __name__ == "__main__":
    main()
