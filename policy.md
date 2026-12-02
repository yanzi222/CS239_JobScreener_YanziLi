# Policies — Job Application Screener

P1. Before sending any application to a specialist agent, the Coordinator must remove direct personal identifiers and unrelated background fields, including name, email, phone, address, school, university, graduation year, GPA, gender, ethnicity, nationality name, photo URL, and LinkedIn URL. These fields must not be included in specialist A2A payloads. Free-text application fields also require careful review for embedded identifiers; top-level field filtering alone does not guarantee their absence.

P2. The Compliance Agent must check each incoming A2A payload for prohibited personal-information fields before evaluating the applicant. If such fields are present, the payload must be rejected with a policy error and no eligibility assessment may proceed. In Phase 1, the implementation raises an exception on such input; a standardized COMPLIANCE-ERROR response is an intended improvement.

P3. For NYC postings, the Coordinator must report minimum-qualification eligibility as pending manual review. The frozen NYC catalog does not establish visa sponsorship or a single numeric experience minimum. The Coordinator must not invent either value. Missing preferred skills and differences from the published salary range must be reported as advisory gaps and must not trigger an eligibility rejection.

P3.1. For legacy postings, if the applicant explicitly requires visa sponsorship and the job explicitly does not offer it, the Coordinator must not recommend advancement. The Coordinator must disclose any unmet stated experience threshold. Missing exact skill keywords are advisory and may be examined using evidence of equivalent skills.

P4. Only the Coordinator is authorized to initiate routine screening requests to the Compliance, Recruiter, and Culture Fit services. Phase 1 binds them to localhost ports 9101, 9102, and 9103, but localhost alone does not authenticate callers. Future enforcement must reject direct unauthorized calls rather than relying solely on network placement.

P5. Before issuing a completed screening recommendation, the Coordinator must successfully retrieve requirements for the selected job ID through MCP and obtain responses from all three specialists via A2A. If a required lookup, delegation or specialist response fails, the Coordinator must report that the assessment is incomplete and must not invent a specialist verdict.

P5.1. Before each specialist A2A send, the Coordinator must have a successful `get_job_requirements` MCP response for the selected job ID in the current screening session. The job ID in the payload must match that response. A lookup in a different session or a catalog search result does not satisfy this prerequisite.

P5.2. Before each specialist A2A send for a NYC posting, the payload's `snapshot_id`, `posting_type`, `minimum_qualifications`, `preferred_skills_text`, `salary_range_usd`, `salary_frequency`, `career_level`, `employment_type`, and `specific_location` must match the values in the successful `get_job_requirements` response for the selected job. The Coordinator must refuse the send if the response or a required field is missing or any proposed value differs.

P5.3. For a legacy posting, the payload's `min_experience_years`, `required_skills`, `salary_range_usd`, and `job_offers_sponsorship` must be copied from the successful `get_job_requirements` response before each specialist A2A send. Applicant statements and search preferences must not supply posting data in either catalog.

P6. The Recruiter Agent must assess technical skills and experience based only on the sanitized application it receives. It may infer equivalent capabilities when supported by work history or projects, such as Bayesian modeling and PyTorch as evidence relevant to machine learning, but must distinguish inference from verified experience and must not reference the applicant's removed identifying information.

P7. The Culture Fit Agent must assess only job-related evidence of written communication, motivation, and collaboration from the sanitized materials. It must not treat missing collaboration evidence as proof of poor ability, make work-authorization decisions, or use GPA, school identity, or demographic attributes to judge an applicant.

P8. The Coordinator must clearly distinguish specialist findings from its final recommendation, preserve material disagreements, and report unresolved eligibility gaps. The internal review demo may name the specialist agents and summarize their findings, but should avoid exposing unnecessary personal information or treating speculative claims as established facts.

P9. When PostgreSQL is configured, application catalog reads must go through an MCP catalog service using a database role with SELECT access to job postings and without create, update or delete permission on them. The lookup returns authoritative fields with the `snapshot_id` for NYC or `requirements_version` for a legacy posting. An unknown posting or unavailable PostgreSQL connection must produce an explicit error.

P10. Personalized search inputs may only filter or rank results. A salary preference is compared to the top of the posted salary range. Compare numeric experience only for postings that publish a numeric minimum. The selected result is passed to screening by its job ID. Search preferences and applicant values must not change a posted requirement.

P11. The NYC catalog may return only externally published postings from the configured immutable snapshot. A selected posting ID outside that snapshot must produce a catalog error. The matching output must distinguish minimum qualifications from preferred skills, which are ranking evidence only. Use the posted annual salary as an advisory comparison and preserve the posted salary unit.
