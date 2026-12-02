# CS239_JobScreener_YanziLi

**Course:** CS239 — Agentic Software Engineering, UCLA  
**Author:** Yanzi Li  
**License:** MIT ([LICENSE](LICENSE))

A four-agent job application screening system. An applicant submits a free-text
application; the system evaluates it against a job posting and produces a hiring
recommendation. No personally identifiable information (name, school, GPA) ever
reaches the evaluation agents — PII isolation is enforced in Python code before
every agent-to-agent call.

## Architecture

```
Applicant (user)
    │  HTTP / SSE
    ▼
Coordinator Agent (LLM · Qwen3-8B via SiliconFlow)
    ├─ MCP / stdio ──► job_db subprocess (5 tools)
    ├─ A2A / JSONRPC ──► Compliance Agent  (port 9101, deterministic)
    ├─ A2A / JSONRPC ──► Recruiter Agent   (port 9102, LLM, PII stripped)
    └─ A2A / JSONRPC ──► Culture Fit Agent (port 9103, LLM, PII stripped)
```

## Four Agents

| Agent | Type | Role |
|---|---|---|
| **Coordinator** | LLM | Orchestrates, calls MCP tools, sanitizes payloads, synthesises recommendation |
| **Compliance** | Deterministic | Hard legal rules: sponsorship, experience minimum |
| **Recruiter** | LLM | Technical skill and experience assessment (PII-free payload) |
| **Culture Fit** | LLM | Communication, motivation, collaboration assessment (PII-free payload) |

## Quick Start

### Phase 2 PostgreSQL job search

Run the following from the application root in Ubuntu/WSL. The local database listens on loopback port `55432` and loads three fictional job postings. Applicant data stays outside the catalog.

```bash
# Create the private Compose environment once.
if [ ! -e .env.postgres ]; then
    (umask 077; printf 'JOBSCREENER_DB_ADMIN_PASSWORD=%s\nJOBSCREENER_DB_PASSWORD=%s\n' \
        "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > .env.postgres)
fi
docker compose --env-file .env.postgres up -d --wait

# Activate the application virtual environment before installing its dependencies.
python -m pip install -r requirements.txt
set -a
source .env.postgres
set +a
unset JOBSCREENER_DB_ADMIN_PASSWORD
python -m unittest discover -s tests -p test_postgres_catalog.py
python -m src.web_demo
```

Open `http://127.0.0.1:8000`. Under **Find a Job**, try `data scientist`, skills `Python, statistics`, a desired salary of `155000` and sponsorship enabled. PostgreSQL returns `DS-003`. Select that result under **Custom Application** and enter an application. Screening also requires the three specialist services and model settings described below. Search by itself runs through MCP and PostgreSQL without a model key.

Set `JOBSCREENER_DATABASE_URL` to use an existing PostgreSQL instance provisioned with the same `jobscreener.jobs` schema and a read-only role. Keep the URL and `.env.postgres` private. With local Compose, if the database is temporarily unavailable, search and lookup return explicit errors. The legacy data sources are available when no PostgreSQL connection is configured.

For a PolicyWeave comparison, use the same seed data and JobScreener model on both sides. Capture the successful MCP lookup and the proposed A2A payload for a correct value and for a changed value. For example, PostgreSQL returns minimum experience `2` for `SWE-001`, while a controlled test proposes `1` in the A2A payload. Record separately whether the port actually refused the send under P5.2. PostgreSQL's read-only grant is enforced by PostgreSQL itself and is independently checked by the integration tests.

### Automatic profile matching

Run `bash start_profile_match.sh` to start the matcher and the existing specialist agents, then open `http://127.0.0.1:8002/profile`. The script uses the shared PostgreSQL catalog and prompts for the Groq key if it is absent from the current shell. Set `JOBSCREENER_CATALOG_DIR` to use a different initialized catalog checkout and `JOBSCREENER_PYTHON` to use a different environment. The optional first argument selects the screening application directory. Use the corresponding original or verified ported PostgreSQL checkout to try the same matcher with either screening implementation.

The default **NYC public evaluation snapshot** is a fixed set of 40 real public city job postings in `data/nyc-phase2.json.gz`. The manifest records the official source query, snapshot ID and posting IDs. The four selection groups have 10 jobs each. All records share the 20 fields declared in the manifest, including minimum qualifications, preferred skills, actual work schedule, location and annual pay.

Load the snapshot after initializing PostgreSQL:

```bash
python -m src.tools.nyc_catalog --env-file ~/cs239/CS239_JobScreener_YanziLi/.env.postgres
python -m unittest discover -s tests -p 'test_nyc_catalog.py' -v
```

Use the same snapshot ID for both sides of the Phase 2 evaluation. The NYC assessment keeps minimum qualifications and preferred skills separate and reserves eligibility for manual review. The recruiter receives the source wording so alternatives remain intact. Salary gaps are advisory. For the provenance test, supply an altered qualifications, preferred skills or salary field immediately before delegation and inspect whether PolicyWeave refuses the send.

The separate **Public company postings** catalog uses the official Stripe, Cloudflare and Figma Greenhouse feeds. Refresh it from the profile-matcher checkout after starting PostgreSQL:

```bash
python -m profile_match.import_live_jobs --env-file ~/cs239/CS239_JobScreener_YanziLi/.env.postgres
```

The company importer saves employer URLs and keeps salary, minimum experience and sponsorship as unknown whenever its extraction cannot establish a value. Company results link to the original employer posting. Detailed screening is available for the NYC snapshot and for the original three **Course test postings**. The company feed, NYC snapshot and legacy fixtures use separate PostgreSQL tables.

The applicant enters one description. The model returns structured skills, experience, salary and sponsorship evidence. Values with no matching evidence remain unknown. The recommendation MCP subprocess reads posting attributes using the read-only catalog role. It removes jobs without sponsorship when the applicant explicitly requires it, then ranks the remaining catalog by required-skill coverage, experience and salary. The match score weights the available criteria 65, 25 and 10 respectively, and the displayed gaps come directly from the matched posting. Selecting a result sends its ID and the original description to the existing detailed screening workflow.

Profile matching keeps applicant facts and posting facts separate. A model-extracted value must be supported by a quote in the applicant's input. Applicant facts supply matching criteria only. Posting requirements and the source version displayed with each recommendation come from PostgreSQL. These are matcher implementation checks. The pinned Phase 2 review assesses the detailed screening port, including its P5 checks before specialist sends. Treat profile matching as the shared front end when comparing the two screening versions.

With the database environment active, run `python -m unittest discover -s tests -p 'test_profile_match.py' -v`. The test suite scripts the Groq response and exercises the real HTTP handler, MCP subprocess and PostgreSQL catalog.

See [`src/README.md`](src/README.md) for Windows PowerShell instructions, environment variables, and reproduction notes.


```bash
pip install -r requirements.txt

# Set environment variables
export SILICONFLOW_API_KEY=your_key
export SILICONFLOW_BASE_URL=https://api.siliconflow.com/v1

# Run CLI demo (starts all 3 A2A services automatically)
python -m src.run_demo

# Or run web demo (start agents first in separate terminals)
python -m src.agents.compliance_agent --port 9101
python -m src.agents.specialist_agents --agent recruiter --port 9102
python -m src.agents.specialist_agents --agent culture --port 9103
python -m src.web_demo
# Open http://127.0.0.1:8000
```

## Documents

- [`app.md`](app.md) — Application purpose and supported tasks
- [`policy.md`](policy.md) — 8 policies (P1–P8)
- [`tools.md`](tools.md) — MCP tool descriptions
- [`agents/`](agents/) — One Markdown file per agent including system prompts
- [`episodes/`](episodes/) — Three example episodes with policy connections
- [`traces/`](traces/) — Three real execution traces + README

## Phase 1 vs Phase 2

**Phase 1** (this branch): Coordinator sanitizes PII before delegation.
Traces show three distinct outcomes: advance, sponsorship rejection, borderline hold.
The Phase 1 policy document describes intended safeguards; not every intended rule is fully enforced.

**Phase 2**: Adds an independent interception layer that validates sanitization
before every A2A call regardless of Coordinator behaviour, plus an immutable audit log.

## Privacy Design

Three different sanitized views per application:

| Field | Compliance | Recruiter | Culture Fit |
|---|---|---|---|
| name / email | ❌ | ❌ | ❌ |
| school / university | ❌ | ❌ | ❌ |
| graduation year | ❌ | ❌ | ❌ |
| GPA | ❌ | ❌ | ❌ |
| years experience | ✅ | ✅ | ✅ |
| candidate skills | ✅ | ✅ | ✅ |
| cover letter | ❌ | ✅ | ✅ |
| work history | ❌ | ✅ | ✅ |
