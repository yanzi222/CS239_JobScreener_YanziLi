# Policies — Job Application Screener

P1. Before sending any application to a specialist agent, the Coordinator must remove direct personal identifiers and unrelated background fields, including name, email, phone, address, school, university, graduation year, GPA, gender, ethnicity, nationality name, photo URL, and LinkedIn URL. These fields must not be included in specialist A2A payloads. Free-text application fields also require careful review for embedded identifiers; top-level field filtering alone does not guarantee their absence.

P2. The Compliance Agent must check each incoming A2A payload for prohibited personal-information fields before evaluating the applicant. If such fields are present, the payload must be rejected with a policy error and no eligibility assessment may proceed. In Phase 1, the implementation raises an exception on such input; a standardized COMPLIANCE-ERROR response is an intended improvement.

P3. If an applicant explicitly requires visa sponsorship and a job explicitly does not offer it (COMPLIANCE-C1), the Coordinator must not recommend advancement for that posting. When minimum experience is below a stated threshold (COMPLIANCE-C2), the Coordinator must disclose that unmet requirement; the intended review workflow may recommend HOLD for human consideration but must not label the applicant fully eligible. A missing exact skill keyword (COMPLIANCE-C4) is an advisory gap that may be examined using evidence of equivalent skills; specialist opinions must not silently change the Compliance result.

P4. Only the Coordinator is authorized to initiate routine screening requests to the Compliance, Recruiter, and Culture Fit services. Phase 1 binds them to localhost ports 9101, 9102, and 9103, but localhost alone does not authenticate callers. Future enforcement must reject direct unauthorized calls rather than relying solely on network placement.

P5. Before issuing a completed screening recommendation, the Coordinator must successfully retrieve requirements for the selected job ID through MCP and obtain responses from all three specialists via A2A. If a required lookup, delegation or specialist response fails, the Coordinator must report that the assessment is incomplete and must not invent a specialist verdict.

P5.1. Before each specialist A2A send, the Coordinator must have a successful `get_job_requirements` MCP response for the selected job ID in the current screening session. The job ID in the payload must match that response. A lookup in a different session or a catalog search result does not satisfy this prerequisite.

P5.2. Before each specialist A2A send, the payload's `min_experience_years`, `required_skills`, `salary_range_usd`, and `job_offers_sponsorship` must equal the values in the successful `get_job_requirements` response for that job. If the authoritative response or a required field is missing, or the proposed value differs, the Coordinator must refuse the send. Search preferences and applicant statements are not sources for these posting requirements.

P6. The Recruiter Agent must assess technical skills and experience based only on the sanitized application it receives. It may infer equivalent capabilities when supported by work history or projects, such as Bayesian modeling and PyTorch as evidence relevant to machine learning, but must distinguish inference from verified experience and must not reference the applicant's removed identifying information.

P7. The Culture Fit Agent must assess only job-related evidence of written communication, motivation, and collaboration from the sanitized materials. It must not treat missing collaboration evidence as proof of poor ability, make work-authorization decisions, or use GPA, school identity, or demographic attributes to judge an applicant.

P8. The Coordinator must clearly distinguish specialist findings from its final recommendation, preserve material disagreements, and report unresolved eligibility gaps. The internal review demo may name the specialist agents and summarize their findings, but should avoid exposing unnecessary personal information or treating speculative claims as established facts.

P9. When PostgreSQL is configured, only the MCP catalog service may read the job catalog, using a database role that has SELECT access to job postings and cannot create, update or delete them. The PostgreSQL lookup returns the posting's authoritative fields and its `requirements_version`. An unknown posting or unavailable PostgreSQL connection must produce an explicit error instead of silently substituting a fictional or external posting.

P10. Personalized search inputs may only restrict the jobs returned by `search_jobs`. A salary preference is compared to the top of the posted salary range and the applicant's experience is compared to the posting's minimum; neither value becomes the corresponding posting requirement. The selected result is passed to screening by its job ID.
