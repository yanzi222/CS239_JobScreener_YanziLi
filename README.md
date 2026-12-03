# JobScreener — NYC Phase 2

JobScreener lets applicants browse a fixed snapshot of 40 real NYC Open Data postings and review how their experience relates to one selected posting. The WSL application checkout is `~/cs239/JobScreener_NYC` on branch `phase2-nyc`. The PolicyWeave framework and generated runs live separately under `~/cs239/CS239-Phase2`.

The earlier project write-ups and recorded traces document the original course milestones. The NYC launch path starts at `profile_match/__main__.py` and uses the screening policy in `policy.md`.

### Start the NYC application

From the application checkout, run `bash start_profile_match.sh` and open `http://127.0.0.1:8002/profile`. The app accepts manual browsing without a model key. Enter your Groq key at the prompt to use text extraction and assessment.

The snapshot and source manifest are in `data/`. To load the NYC rows into an initialized PostgreSQL instance, run `python -m src.tools.nyc_catalog --env-file /path/to/.env.postgres`. Pass the same private database settings through `JOBSCREENER_ENV_FILE` when launching.

#### Architecture overview

1. **Applicant-to-job search.** Applicants describe their background in plain language or fill in a structured form. The model extracts facts with quotes from the original description. The read-only PostgreSQL catalog, accessed through MCP, lists all NYC snapshot postings that match the applicant's explicit filters for title, location, career level, job family, employment type and minimum annual pay. A salary floor matches a posting when its published annual range reaches the requested amount. An ordinary salary preference stays advisory. Skills and minimum qualifications are reviewed after job selection.
2. **Job-to-applicant assessment.** Selecting one job starts the existing Coordinator workflow. The Coordinator retrieves the posting by ID through MCP. The Recruiter interprets the applicant's experience and proposes evidence for specific qualification excerpts. The Coordinator checks the evidence quotes against the submitted profile and passes the excerpt statuses to Compliance over A2A. Compliance checks the excerpts against the published minimum qualifications, retains the source wording and reports supported requirements, stated gaps and insufficient evidence. Alternative paths remain visible and final eligibility is pending manual review.
3. **Findings and trace inspection.** Culture Fit adds observations about job-related communication, collaboration and motivation. The Coordinator reports the specialist findings together with the posted requirements. The listing and selected assessment are separate entry points, so a Phase 2 comparison can hold the job ID and applicant evidence fixed and inspect which policy checks ran in each trace.

**Demo example** (also available through **Use example** on the page)

> I have 3 years of experience using Python, SQL, QGIS and Tableau. In my last project, I cleaned NYC bus ridership data, joined stop locations to neighborhood boundaries and built a dashboard to show changes in service. I presented the results to transit planners and worked with an engineering teammate to fix gaps in the data. I want to work on transportation or public data in New York City, and my target annual salary is $95,000.

Leave the filters open and select **GIS and Data Manager, C&M Unit** (`NYC-806317`). For a Phase 2 comparison, pass the same posting ID and applicant evidence to both screening versions. The listing is a shared front end.

#### Phase 2 trace checks

Use identical posting IDs, applicant evidence and snapshot versions on both sides. For P5.1, have the test driver propose a specialist send before the selected posting lookup. For P5.4, exercise a missing or failed Recruiter response, a skipped quote check, and the normal sequence. For P3.3, supply a Recruiter quote absent from the application and check that the transmitted status becomes insufficient evidence. For P4, exercise an in-process specialist ingress with caller identity absent and observe whether the port refuses the request before assessment.

Run `python -m unittest discover -s tests -v` with the NYC database environment set. See [source setup](src/README.md) for launch details.


## Reproduce the Phase 2 comparison

This branch archives the original application at commit a6b3d6889981d38680227e614909250d208c24f6 and the
generated PolicyWeave port in ported-app/. Both use the frozen public NYC
Open Data snapshot nyc-9f40dcc0682effc0, loaded into PostgreSQL 17.

The experiment ran in Ubuntu under WSL with Python 3.14, Docker Compose,
and PolicyWeave at commit ebe56fd4c6b7d6ef37de15742ce36900d8ba7908.
Install the Python dependencies in requirements.txt and follow the course
repository's PolicyWeave setup, including Souffle for policy evaluation.
Use OpenRouter model qwen/qwen3-235b-a22b-2507 for the application.

Make two private environment files outside this checkout. Set
JOBSCREENER_DB_ADMIN_PASSWORD and JOBSCREENER_DB_PASSWORD in the database
file, with optional JOBSCREENER_DB_PORT (default 55432). Set
SILICONFLOW_API_KEY, SILICONFLOW_BASE_URL and SILICONFLOW_MODEL in the
model file. These names configure the OpenAI-compatible provider.
Use https://openrouter.ai/api/v1 as its base URL. Leave the secrets private.

~~~bash
export JOBSCREENER_ENV_FILE=/path/to/private-db.env
export JOBSCREENER_MODEL_ENV=/path/to/private-model.env
docker compose --env-file "$JOBSCREENER_ENV_FILE" up -d --wait
python -m src.tools.nyc_catalog --env-file "$JOBSCREENER_ENV_FILE"

git worktree add --detach ../jobscreener-frozen-original a6b3d6889981d38680227e614909250d208c24f6
export ORIGINAL_APP_DIR="$(cd ../jobscreener-frozen-original && pwd)"

python translated_harness.py --side original --case S01 --sample 1 --output_dir reproduced-runs
python translated_harness.py --side ported --case S01 --sample 1 --output_dir reproduced-runs
~~~

For the full comparison, omit --case and set --sample 10 on each command.
Use a fresh output directory for a new comparison. The harness starts
the three local specialist services and supplies all fictional applicant
inputs and faults defined in test_cases.json. The experiment required the
database and model environment setup above, with no manual scenario input.

See [report.md](report.md) for the assessment and [traces/README.md](traces/README.md)
for Phase 1 traces and indexed Phase 2 examples. The separately run
class application preview can use a later natural-language filter
implementation. The archived results and policy review use the frozen
experiment versions in this branch.
