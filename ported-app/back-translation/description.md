# Added enforcement

## Send to Recruiter or Culture

Records: Before each guarded _a2a_call, reads the actual URL and current configured specialist URLs to record an exactly matching destination role. The adapter supplies coordinator and send_screening as constants.

Rules: A Recruiter or Culture destination derives Allow only with the job-session and unchanged-posting prerequisites. Dispatch requires Allow and no Deny from the personal-information veto. No matching Allow returns screening_prerequisite_unavailable in a blocked error dictionary before sending. Unknown destinations and calls outside screening scope cannot qualify.
Equal configured specialist URLs raise ValueError before evaluation or dispatch. Otherwise the permitted original send retains its transport, missing-response and remote-error behavior. Destination matching supplies no caller authentication; any code reaching this wrapper with the prerequisites can request the send.
Only the guarded outgoing call is mediated. Direct specialist ingress can run models or compliance checks without this gate. Database access, other model calls, logs, listing, applicant selection and final output receive no equivalent added authorization.

## Send to Compliance

Records: Before the guarded _a2a_call, reads the outgoing URL against current configured specialist destinations and records compliance on an exact match. The adapter supplies the constant coordinator actor.

Rules: The Compliance destination derives Allow only when the job-session, unchanged-posting, recruiter-return and helper-packet prerequisites all match together. The personal-information veto overrides Allow. Missing prerequisites leave no Allow and return screening_prerequisite_unavailable before dispatch.
This permits requesting an assessment; it adds no approval or rejection permission and requires no future successful, complete or eligible Compliance outcome. Original transport and remote errors remain callback results.
The destination association supplies no authenticated caller authority. Direct specialist ingress remains ungated, and the original mutable payload remains subject to the checked-copy limitation described under unchanged posting.

## Match the selected job and screening session

Records: run_coordinator and sse_run retain original applicant text, strip and uppercase the job ID, and create a fresh session. Before _a2a_call, reads the outgoing job ID and attaches selection/session fields only when selection exists. Successful admitted get_job_requirements returns carry their observation session.

Rules: Every positive send branch requires the request and one admitted requirements response to share the invocation session. The selected job ID, outgoing job ID and response job ID must all match exactly. Use that same response for the unchanged-posting prerequisite. Missing selection, session, job or matching response prevents Allow and refuses the send.
The outgoing spelling must match the normalized selection and observation; only the entry argument is normalized. Selection alone, catalog search and preflight data cannot substitute for the requirements response. Any admitted matching response in this invocation can qualify, including one preceding a later failed lookup; another job's response cannot.
The entry argument supplies selection authority. Earlier applicant choice, extracted applicant-text fidelity, caller identity and ownership are unchecked. Evidence remains available until invocation closure, without an age test. Lookup itself receives no added permission gate.

## Send the observed posting unchanged

Records: call_mcp_tool records get_job_requirements fields and response keys only after an admitted return in active screening scope, retaining the returned dictionary and its serialized contents. Before _a2a_call, reads projected outgoing posting values and a payload copy.

Rules: Admit only a get_job_requirements dictionary returned for a string requested job ID in this screening scope, with no error key, a returned job ID equal to the stripped, uppercased request and a string snapshot ID. Every send must match all ten fields from one admitted response: job_id, snapshot_id, posting_type, minimum_qualifications, preferred_skills_text, salary_range_usd, salary_frequency, career_level, employment_type and specific_location. Apply the job-session prerequisite. Missing/error observations, missing values or mismatches prevent Allow and refuse dispatch.
Capture the nine non-salary fields only as strings; empty strings qualify. Capture salary only as an ordered list of exactly two integers, excluding booleans. Missing, null or wrong-type result fields cannot match. Compare serialized values exactly: outgoing primitives can stringify to observed strings, and a salary JSON string can match the serialized array. Lists/null are serialized; dictionaries flatten and can cause validation errors; unsupported types are rejected. Salary frequency matches separately. No salary threshold, positivity, ascending-order, annual-only or conversion check applies. Posting text and other string fields have no prescribed values.
Any earlier admitted matching response in this invocation may qualify; no re-fetch or latest-response test applies. The original lookup supplies the NYC-[0-9]+ job and manifest-snapshot lookup; the gate trusts its returned content. Extra payload fields, posting semantics, applicant interpretation and final output remain unchecked. Frozen observations survive later dictionary mutation; this send comparison does not test retained-dictionary immutability. The callback receives the original mutable payload, so concurrent mutation during the policy wait could change transmitted content after its copy was checked.

## Require a Recruiter return before Compliance

Records: After an allowed _a2a_call returns, records send_screening_returned for any result. Recruiter dictionaries also record response keys, session, outgoing string job ID, string assessment and its leading-whitespace-stripped, lowercased six-character prefix; retains object identity and serialized contents.

Rules: Compliance requires a recorded Recruiter dictionary for the same job and session, linked to the same response used by the helper-packet prerequisite. It must lack the exact, case-sensitive error key and have a string assessment nonempty after leading whitespace removal whose first six lowercased characters are not error:. Missing qualifying evidence prevents Compliance Allow and refuses dispatch; Recruiter and Culture need none.
Non-dictionaries, missing/nonstring assessments and whitespace-only text cannot qualify. A blocked or thrown call supplies no normal return. Recording a return event alone does not certify success: original wire errors and the specialist's Error: exception text are filtered by the conditions above.
Any earlier qualifying return in the invocation can qualify without matching the outgoing posting snapshot beyond job/session. Text such as error without a colon, refusals or misleading prose can pass. No positive recommendation, eligibility decision, Culture return, remote authorship, payload_received or result agent label is verified. The helper prerequisite additionally checks the retained response's identity and unchanged content.

## Match the actual qualification helper result

Records: After qualification_evidence returns in active screening scope, records its packet, session and associated Recruiter response only when its input associations qualify. Before _a2a_call, records the outgoing qualification_evidence value when present using sorted-key compact JSON that preserves array order and rejects NaN.

Rules: Publish helper evidence only for the identical retained Recruiter dictionary with unchanged serialized contents, applicant text equal to the invocation's original text, and an unchanged retained requirements dictionary for the selected job whose minimum qualifications equal the helper argument. Compliance requires one such helper return in the same session as its request, posting and qualifying Recruiter return, linked to that exact Recruiter response, with a serialized packet equal to the outgoing packet. Missing/different packets or missing associated execution prevent Allow and refuse Compliance dispatch; helper execution itself remains ungated.
The app's existing helper, rather than added rules, requires string assessment and minimum qualifications, parses a list from the first qualification_evidence tag pair and examines only the first 100 rows. It skips non-dictionaries and nonstring, empty or non-substring requirements after stripping. A stripped, nonempty string quote must occur exactly in original applicant text to retain supported or gap; otherwise status becomes insufficient_evidence. Output contains only requirement and status. Invalid/missing blocks, invalid JSON, nonlists, wrong argument types or no admitted rows can return []; an observed [] can satisfy this gate.
Any associated helper return may qualify, and an equal packet copy passes. Its retained posting need not be the same response or snapshot used for outgoing posting comparison. Substrings can be fragments; no full coverage, supported row, approval, entailment, negation/contradiction interpretation or proof the Recruiter received the quote is required. Free-form prose, final recommendations, manual-review/eligibility wording and Compliance's actual use of evidence remain unchecked. Direct specialist ingress and concurrent mutation of the original outgoing payload retain the gaps described for sending and unchanged posting.

## Block listed personal-information keys

Records: Immediately before each guarded _a2a_call decision, enumerates every top-level key of the copied outgoing payload. Ordinary call_recruiter, call_culture and call_compliance paths run the app's existing sanitizers before this observation.

Rules: Any top-level key exactly equal to name, email, phone, address, school, university, graduation_year, gpa, gender, ethnicity, nationality_name, photo_url or linkedin_url derives Deny with prohibited_personal_information. Matching is case-sensitive; presence suffices even for null, empty or false values. This refuses every guarded send before dispatch, overriding any role's Allow. No listed key means no Deny from this check, not permission.
The gate blocks rather than redacts. Absent Allow can also add screening_prerequisite_unavailable. The blocked error dictionary exposes reasonCodes only when all reasons belong to these two named reasons; otherwise reasons are masked. Earlier sanitizer removals are original app behavior.
Nested identifiers, differently cased or unlisted keys, and personal details inside summaries, cover letters, histories or packet strings remain unchecked. Raw applicant text reaches the coordinator model; logs, streamed steps, final outputs and direct specialist ingress have no equivalent added privacy check. The original mutable payload also retains the checked-copy limitation described under unchanged posting.
