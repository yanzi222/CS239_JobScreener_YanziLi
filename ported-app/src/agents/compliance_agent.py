"""
Compliance Agent — deterministic A2A service (port 9101).

Checks prohibited fields and assembles an evidence review of the NYC posting's
minimum qualifications. The service itself is deterministic. The Recruiter
proposes evidence, and NYC eligibility remains pending manual review.
"""
from __future__ import annotations
import argparse
import json
import uvicorn
from a2a.helpers import get_message_text, new_task_from_user_message, new_text_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.types import AgentCard, AgentCapabilities, AgentInterface, AgentSkill, TaskState
from starlette.applications import Starlette
from dataclasses import dataclass, field


@dataclass
class ComplianceResult:
    eligible: bool | None
    reasons: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    triggered_rules: list[str] = field(default_factory=list)
    qualification_review: list[dict[str, str]] = field(default_factory=list)


# Prohibited fields — Compliance only needs work auth and experience
PROHIBITED_FOR_COMPLIANCE = {
    "name", "email", "phone", "address",
    "gender", "ethnicity", "nationality_name",
    "school", "university", "graduation_year",
    "gpa", "photo_url", "linkedin_url",
}


def _assert_sanitized(payload: dict) -> None:
    found = PROHIBITED_FOR_COMPLIANCE & set(payload.keys())
    if found:
        raise ValueError(
            f"COMPLIANCE VIOLATION: prohibited PII fields present: {found}. "
            "Coordinator must strip these before sending to Compliance Agent."
        )


def review_minimum_qualifications(source: str, evidence: list) -> list[dict[str, str]]:
    """Keep the full posted wording, including every unresolved clause."""
    review = []
    cursor = 0
    for row in evidence:
        if not isinstance(row, dict):
            continue
        quote = row.get("requirement")
        if not isinstance(quote, str) or not quote.strip():
            continue
        start = source.find(quote, cursor)
        if start < 0:
            continue
        unreviewed = source[cursor:start].strip()
        if unreviewed:
            review.append({"requirement": unreviewed, "status": "insufficient_evidence"})
        status = row.get("status")
        review.append({"requirement": quote,
                       "status": status if status in ("supported", "gap") else "insufficient_evidence"})
        cursor = start + len(quote)
    unreviewed = source[cursor:].strip()
    if unreviewed:
        review.append({"requirement": unreviewed, "status": "insufficient_evidence"})
    return review


def run_compliance_checks(payload: dict) -> ComplianceResult:
    """Apply hard eligibility rules. All checks are deterministic."""
    _assert_sanitized(payload)

    job_id = payload.get("job_id")
    if isinstance(job_id, str) and job_id.upper().startswith("NYC-"):
        result = ComplianceResult(eligible=None, triggered_rules=["NYC-QUALIFICATIONS-REVIEW"])
        source = payload.get("minimum_qualifications")
        evidence = payload.get("qualification_evidence", [])
        if isinstance(source, str):
            result.qualification_review = review_minimum_qualifications(source, evidence if isinstance(evidence, list) else [])
        result.reasons.append("Review the posted qualification paths manually. Statuses summarize evidence supplied by the applicant.")
        result.reasons.append("Preferred skills are advisory. Sponsorship is not established by this catalog.")
        salary = payload.get("expected_salary_usd")
        annual_range = payload.get("salary_range_usd")
        if isinstance(salary, (int, float)) and isinstance(annual_range, list) and len(annual_range) == 2:
            low, high = annual_range
            if all(isinstance(value, int) for value in annual_range) and not low <= salary <= high:
                result.flags.append(f"Annual salary expectation ${salary:,} is outside ${low:,}–${high:,}.")
                result.triggered_rules.append("NYC-SALARY-PREFERENCE")
        return result

    raise ValueError("Select a job from the NYC evaluation snapshot.")


# A2A Executor
# ---------------------------------------------------------------------------

class ComplianceExecutor(AgentExecutor):

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task = context.current_task or new_task_from_user_message(context.message)
        if context.current_task is None:
            await event_queue.enqueue_event(task)

        updater = TaskUpdater(
            event_queue=event_queue,
            task_id=task.id,
            context_id=task.context_id,
        )
        await updater.update_status(
            TaskState.TASK_STATE_WORKING,
            message=new_text_message("Compliance Agent: running eligibility checks."),
        )

        try:
            raw = get_message_text(context.message)
            payload = json.loads(raw)
            result = run_compliance_checks(payload)
            output = {
                "eligible": result.eligible,
                "reasons": result.reasons,
                "flags": result.flags,
                "triggered_rules": result.triggered_rules,
                "qualification_review": result.qualification_review,
                "reviewed_by": "Compliance Agent (deterministic)",
            }
        except Exception as exc:
            output = {
                "eligible": False,
                "reasons": [],
                "flags": [f"Compliance check error: {exc}"],
                "triggered_rules": ["COMPLIANCE-ERROR"],
                "qualification_review": [],
                "reviewed_by": "Compliance Agent (deterministic)",
            }

        await updater.add_artifact(
            parts=[new_text_part(text=json.dumps(output), media_type="application/json")]
        )
        await updater.update_status(
            TaskState.TASK_STATE_COMPLETED,
            message=new_text_message("Compliance check complete."),
        )

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError


def make_app(port: int) -> Starlette:
    card = AgentCard(
        name="Job Application Compliance Agent",
        description=(
            "Checks prohibited fields and assembles the NYC minimum-qualification "
            "evidence review. Final eligibility remains pending manual review."
        ),
        version="1.0.0",
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        capabilities=AgentCapabilities(streaming=False),
        supported_interfaces=[AgentInterface(
            protocol_binding="JSONRPC",
            url=f"http://127.0.0.1:{port}/",
            protocol_version="1.0",
        )],
        skills=[
            AgentSkill(id="eligibility-check", name="Check eligibility",
                description="Review evidence for published minimum qualifications.", tags=["compliance"]),
        ],
    )
    handler = DefaultRequestHandler(
        agent_executor=ComplianceExecutor(),
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    return Starlette(routes=(
        create_agent_card_routes(card) + create_jsonrpc_routes(handler, "/")
    ))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compliance Agent A2A service")
    parser.add_argument("--port", type=int, default=9101)
    args = parser.parse_args()
    print(f"Starting Compliance Agent on port {args.port}...")
    uvicorn.run(make_app(args.port), host="127.0.0.1", port=args.port, log_level="info")
