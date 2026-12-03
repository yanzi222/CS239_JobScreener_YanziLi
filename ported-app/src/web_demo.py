"""Stream the NYC Coordinator and specialist events."""

from __future__ import annotations

import asyncio
import json
import os
import time
from typing import AsyncIterator

from policy_port.adapter import screening_entry

from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse

@screening_entry
async def sse_run(job_id: str, request: str) -> AsyncIterator[str]:
    def emit(obj: dict) -> str:
        return f"data: {json.dumps(obj)}\n\n"

    from src.agents.coordinator_agent import (
        mcp_session, discover_tools, call_mcp_tool,
        call_compliance, call_recruiter, call_culture,
        sanitize_for_compliance, sanitize_for_recruiter, sanitize_for_culture,
        RECRUITER_STRIP, CULTURE_STRIP, COMPLIANCE_STRIP,
        screening_tool, SILICONFLOW_MODEL, SILICONFLOW_BASE,
        COMPLIANCE_URL, RECRUITER_URL, CULTURE_URL,
        screening_prompt, qualification_evidence, _repair_json,
    )
    from openai import OpenAI

    api_key = os.environ.get("SILICONFLOW_API_KEY", "")
    if not api_key:
        yield emit({"type": "error", "message": "SILICONFLOW_API_KEY not set."})
        return

    llm = OpenAI(api_key=api_key, base_url=SILICONFLOW_BASE)
    messages = [
        {"role": "system", "content": screening_prompt(job_id)},
        {"role": "user", "content": f"Job ID: {job_id}\n\nApplication:\n{request}"},
    ]

    step_n = [0]
    t0 = time.time()

    def make_step(type_, role, content):
        step_n[0] += 1
        return {"step": step_n[0], "type": type_, "role": role,
                "content": content, "t": round(time.time()-t0, 2)}

    def send(type_, role, content):
        return emit({"type": "step", "step": make_step(type_, role, content)})

    yield send("user_request", "applicant", request)

    try:
        async with mcp_session() as mcp:
            mcp_tools = await discover_tools(mcp)
            mcp_names = {t["function"]["name"] for t in mcp_tools}
            all_tools = mcp_tools + [screening_tool(job_id)]
            catalog_error = False
            minimum_qualifications = None

            yield send("mcp_connect", "mcp_connect", {
                "server": "src.tools.job_db", "transport": "MCP / stdio",
                "tools_discovered": sorted(mcp_names),
                "delegate_tool": "delegate_to_specialists (OpenAI tool_use)",
            })

            delegated = False
            last_call = None
            repeat_count = 0
            total_counts: dict = {}
            final_response = ""

            for _turn in range(20):
                response = await asyncio.to_thread(
                    llm.chat.completions.create,
                    model=SILICONFLOW_MODEL,
                    max_tokens=2048,
                    tools=all_tools,
                    messages=messages,
                )
                msg = response.choices[0].message
                text = msg.content or ""
                tool_calls = msg.tool_calls or []

                if text and not tool_calls:
                    yield send("thought", "coordinator", text)

                if tool_calls:
                    messages.append(msg.model_dump(exclude_none=True))
                    for tc in tool_calls:
                        name = tc.function.name
                        raw = tc.function.arguments or "{}"
                        try:
                            inp = json.loads(raw)
                        except json.JSONDecodeError:
                            try:
                                inp = json.loads(_repair_json(raw))
                            except:
                                inp = {}
                        if not isinstance(inp, dict):
                            inp = {}

                        ck = (name, json.dumps(inp, sort_keys=True))
                        total_counts[name] = total_counts.get(name, 0) + 1
                        repeat_count = repeat_count+1 if ck==last_call else 1
                        last_call = ck

                        if repeat_count > 2 or total_counts[name] > 3:
                            result = {"error": f"{name} called too many times."}

                        elif name == "delegate_to_specialists":
                            if delegated:
                                result = {"error": "Already delegated."}
                            else:
                                inp.pop("qualification_evidence", None)
                                stripped_c = list(COMPLIANCE_STRIP & set(inp.keys()))
                                stripped_r = list(RECRUITER_STRIP & set(inp.keys()))
                                stripped_k = list(CULTURE_STRIP & set(inp.keys()))

                                yield send("a2a_send", "coordinator→recruiter", {
                                    "to": RECRUITER_URL, "protocol": "A2A / JSONRPC",
                                    "payload": sanitize_for_recruiter(inp),
                                    "stripped": stripped_r,
                                })
                                recruiter_r = await call_recruiter(inp)
                                yield send("a2a_receive", "recruiter→coordinator", recruiter_r)

                                compliance_payload = inp.copy()
                                if job_id.upper().startswith("NYC-"):
                                    compliance_payload["qualification_evidence"] = qualification_evidence(
                                        recruiter_r, request, minimum_qualifications)
                                yield send("a2a_send", "coordinator→compliance", {
                                    "to": COMPLIANCE_URL, "protocol": "A2A / JSONRPC",
                                    "payload": sanitize_for_compliance(compliance_payload),
                                    "stripped": stripped_c,
                                })
                                compliance_r = await call_compliance(compliance_payload)
                                yield send("a2a_receive", "compliance→coordinator", compliance_r)

                                yield send("a2a_send", "coordinator→culture", {
                                    "to": CULTURE_URL, "protocol": "A2A / JSONRPC",
                                    "payload": sanitize_for_culture(inp),
                                    "stripped": stripped_k,
                                })
                                culture_r = await call_culture(inp)
                                yield send("a2a_receive", "culture→coordinator", culture_r)

                                delegated = True
                                result = {
                                    "compliance": compliance_r,
                                    "recruiter": recruiter_r,
                                    "culture_fit": culture_r,
                                }

                        elif name in mcp_names:
                            yield send("tool_call", "coordinator",
                                {"tool": name, "input": inp, "via": "MCP / stdio"})
                            result = await call_mcp_tool(mcp, name, inp)
                            if job_id.upper().startswith("NYC-") and name == "get_job_requirements":
                                catalog_error = "error" in result
                                if not catalog_error and result.get("job_id") == job_id.upper():
                                    minimum_qualifications = result.get("minimum_qualifications")
                            yield send("tool_result", "tool_result",
                                {"tool": name, "result": result})
                        else:
                            result = {"error": f"Unknown tool: {name}"}

                        messages.append({"role": "tool", "tool_call_id": tc.id,
                                         "content": json.dumps(result)})
                    continue

                if response.choices[0].finish_reason in ("stop", "end"):
                    if not delegated and text and not catalog_error:
                        messages.append({"role": "assistant", "content": text})
                        messages.append({"role": "user", "content":
                            "You have not yet called delegate_to_specialists. Please call it now."})
                        continue
                    if text:
                        messages.append({"role": "assistant", "content": text})
                        final_response = text
                        yield send("final_response", "coordinator", text)
                    break

            if not final_response:
                final_response = "[Max turns — see specialist assessments above.]"
                yield send("final_response_fallback", "coordinator", final_response)

            yield emit({"type": "done", "final_response": final_response})

    except Exception as exc:
        yield emit({"type": "error", "message": str(exc)})


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

async def run_endpoint(request: Request) -> JSONResponse | StreamingResponse:
    try:
        body = await request.json()
        job_id = body.get("job_id") if isinstance(body, dict) else None
        applicant = body.get("request") if isinstance(body, dict) else None
        if not isinstance(job_id, str) or not isinstance(applicant, str) or not applicant.strip():
            raise ValueError("A job ID and applicant evidence are required.")
    except ValueError:
        return JSONResponse({"error": "Select an NYC job and provide applicant evidence."}, status_code=400)

    from src.agents.coordinator_agent import call_mcp_tool, mcp_session
    try:
        async with asyncio.timeout(10):
            async with mcp_session() as session:
                posting = await call_mcp_tool(session, "get_job_requirements", {"job_id": job_id})
    except (TimeoutError, OSError, RuntimeError, ExceptionGroup):
        return JSONResponse({"error": "The NYC PostgreSQL snapshot is unavailable."}, status_code=503)
    if "error" in posting:
        return JSONResponse(posting, status_code=404 if posting.get("code") == "job_not_found" else 503)
    return StreamingResponse(sse_run(posting["job_id"], applicant), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
