# NYC JobScreener tools

- `get_job_requirements(job_id)` is the Coordinator's only MCP tool. It retrieves one exact posting from the configured NYC snapshot or returns a lookup error.
- `list_nyc_jobs` and `catalog_overview` serve the profile page through a separate MCP service. They read the same snapshot with the PostgreSQL reader role.
- `delegate_to_specialists` is the Coordinator's local model tool. It dispatches the assessment over A2A to the Recruiter, Compliance, and Culture Fit services.
