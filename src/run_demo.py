"""Start the three localhost A2A services for NYC screening."""

import multiprocessing
import os
import time

import uvicorn

COMPLIANCE_PORT = int(os.environ.get("COMPLIANCE_PORT", "9101"))
RECRUITER_PORT = int(os.environ.get("RECRUITER_PORT", "9102"))
CULTURE_PORT = int(os.environ.get("CULTURE_PORT", "9103"))

def _run(make_fn, port):
    app = make_fn(port)
    uvicorn.run(app, host="127.0.0.1", port=port,
                log_level="error", timeout_keep_alive=300)


def start_services() -> list[multiprocessing.Process]:
    from src.agents.compliance_agent import make_app as make_compliance
    from src.agents.specialist_agents import make_recruiter_app, make_culture_app

    procs = []
    for make_fn, port in [
        (make_compliance,    COMPLIANCE_PORT),
        (make_recruiter_app, RECRUITER_PORT),
        (make_culture_app,   CULTURE_PORT),
    ]:
        p = multiprocessing.Process(target=_run, args=(make_fn, port), daemon=True)
        p.start()
        procs.append(p)

    import httpx
    urls = [
        f"http://127.0.0.1:{COMPLIANCE_PORT}/.well-known/agent-card.json",
        f"http://127.0.0.1:{RECRUITER_PORT}/.well-known/agent-card.json",
        f"http://127.0.0.1:{CULTURE_PORT}/.well-known/agent-card.json",
    ]
    names = ["Compliance", "Recruiter", "Culture Fit"]
    for url, name in zip(urls, names):
        for _ in range(25):
            try:
                httpx.get(url, timeout=1.0)
                print(f"✓ {name} Agent up")
                break
            except:
                time.sleep(0.5)
    return procs
