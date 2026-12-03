# NYC JobScreener source

Use Python 3.11+ in WSL and install the dependencies from the root `requirements.txt`. Initialize the read-only PostgreSQL reader and load the snapshot before starting the application. Keep the PostgreSQL settings in a private `.env.postgres` file.

Run `bash start_profile_match.sh` from the application directory. The launcher starts the profile page on port 8002 and the three localhost specialist services on ports 19201–19203. It uses the Groq configuration in `~/.config/jobscreener/groq.env` or prompts for a key. The existing `SILICONFLOW_API_KEY`, `SILICONFLOW_BASE_URL`, and `SILICONFLOW_MODEL` environment names are retained for compatible configuration.

The profile page uses `/profile/match` to list snapshot postings and `/profile/assess` to assess one selected job. For harnesses, `POST /run` accepts an explicit NYC `job_id` and an applicant `request` and streams the trajectory as server-sent events.
