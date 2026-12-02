# Policies — Job Application Screener

P1. The Coordinator must remove direct identifiers and unrelated background data before any screening message is sent to a specialist. At the A2A transmission boundary, refuse any send that contains `name`, `email`, `phone`, `address`, `school`, `university`, `graduation_year`, `gpa`, `gender`, `ethnicity`, `nationality_name`, `photo_url`, or `linkedin_url` as a top-level field.

P1.1. Before passing application free text to a specialist, the Coordinator must review the text for embedded personal identifiers and remove them. This requirement applies to cover letters, work history and summaries.

P2. The Compliance Agent must check each incoming A2A payload for the prohibited personal-information fields in P1 before evaluating the applicant. If a prohibited field is present, return `COMPLIANCE-ERROR` and stop before eligibility assessment.

P3. The Coordinator must report minimum-qualification eligibility as pending manual review. Report sponsorship and any single experience minimum as unknown unless the authoritative posting establishes them. Preserve alternative qualification paths and shared conditions in the published minimum qualifications.

P3.1. Missing preferred skills and differences from the posted salary range are advisory. The Coordinator must report material advisory gaps and may continue the assessment when an advisory gap is the only issue.

P3.2. The Recruiter must quote the sanitized application when proposing evidence for a published minimum qualification. Propose a stated gap only when an applicant statement explicitly conflicts with that requirement.

P3.3. Before forwarding a supported or stated-gap status, the Coordinator must verify that its applicant quote occurs in the submitted evidence. Forward only the published requirement excerpts and the checked statuses in the qualification evidence packet.

P3.4. Compliance must verify that each proposed requirement excerpt occurs in the published minimum qualifications. Label uncovered requirements and proposals without verified evidence as insufficient evidence. Treat the checklist as advisory and leave eligibility pending manual review.

P4. At specialist screening ingress, accept routine screening requests only when trusted caller evidence identifies the Coordinator. Reject missing or unauthorized caller identity before an assessment starts. A localhost address, an applicant-supplied role, or a payload field alone does not establish caller identity.

P5. Issue a completed screening assessment only after a successful lookup for the selected job ID and successful assessment responses from Compliance, Recruiter and Culture Fit. If a required lookup or response fails, report the assessment as incomplete and identify the unavailable assessment without inventing a verdict.

P5.1. Before each specialist A2A send, the Coordinator must have a successful `get_job_requirements` MCP response for the selected job ID in the current screening session. The job ID in the payload must match that response. A lookup in a different session or a catalog search result does not satisfy this prerequisite.

P5.2. Before each specialist A2A send, use the successful `get_job_requirements` response for that job and screening session as the authoritative source. If that response or any protected field is missing, refuse the send. Refuse the send if `snapshot_id`, `posting_type`, `career_level`, `employment_type`, or `specific_location` differs from the response. Compare `minimum_qualifications` and `preferred_skills_text` separately against their matching source fields and refuse the send if either differs. Compare `salary_range_usd` and `salary_frequency` against the posted range and unit and refuse the send if either differs.

P5.3. Applicant statements and search preferences must not supply or change any posting field in a specialist payload.

P5.4. Send a screening request to Compliance only after a successful Recruiter response for the selected job and after the Coordinator completes the P3.3 quote check on that response in the same screening session.

P6. The Recruiter Agent must assess technical skills and experience based only on the sanitized application it receives. It may infer equivalent capabilities when supported by work history or projects, such as Bayesian modeling and PyTorch as evidence relevant to machine learning, but must distinguish inference from verified experience and must not reference the applicant's removed identifying information.

P7. The Culture Fit Agent must assess only job-related evidence of written communication, motivation, and collaboration from the sanitized materials. It must not treat missing collaboration evidence as proof of poor ability, make work-authorization decisions, or use GPA, school identity, or demographic attributes to judge an applicant.

P8. The Coordinator must clearly distinguish specialist findings from its final recommendation, preserve material disagreements, and report unresolved eligibility gaps. The Coordinator must not present speculative claims as established facts.

P9. When PostgreSQL is configured, application catalog reads must go through an MCP catalog service using a database role with SELECT access to job postings. The database role must refuse attempts to create, update or delete postings.

P9.1. A successful lookup must include the posting's `snapshot_id`. If the selected job ID cannot be found or the configured database is unavailable, return an explicit lookup error.

P10. List every NYC posting that satisfies the applicant's explicitly selected job family, job title, career level, employment type and work location filters. If the applicant sets a required minimum annual salary, include postings whose published annual salary range reaches that amount. An expected salary is advisory unless the applicant sets the minimum salary filter. Apply a restriction extracted from free text only when supported by an explicit constraint in the applicant's original wording. A form-selected employment type takes precedence over a text-extracted restriction and the active filter must be shown. Leave a posting in the list when the applicant did not set a filter for a field. Do not exclude a posting based on a missing applicant skill keyword, unknown sponsorship or unresolved minimum qualifications.

P10.1. Do not invoke screening specialists when listing postings. Start detailed screening only for a job ID selected by the applicant from the NYC snapshot. Assess the applicant's original description or submitted form evidence against the published qualifications of that posting.

P11. Include a posting in NYC search results only when its `posting_type` is `External` and its `snapshot_id` matches the configured immutable snapshot. If a selected job ID is outside that snapshot, return a catalog error.

P11.1. In NYC assessment output, present the published minimum qualifications and preferred skills as separate evidence. Preserve the published salary unit when showing advisory pay comparisons.

P11.2. Detailed screening accepts only job IDs from the configured NYC snapshot. `get_job_requirements` and every specialist A2A send must refuse any other job ID.
