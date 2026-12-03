"""Run the profile matcher and existing specialist agents on localhost."""

import argparse
import os

import uvicorn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8002)
    args = parser.parse_args()
    for agent, port in (("COMPLIANCE", 19201), ("RECRUITER", 19202), ("CULTURE", 19203)):
        os.environ[f"{agent}_PORT"] = str(port)
        os.environ[f"{agent}_URL"] = f"http://127.0.0.1:{port}"

    from src.run_demo import start_services

    from .web import app

    services = start_services()
    print(f"Profile matching: http://127.0.0.1:{args.port}/profile", flush=True)
    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, timeout_keep_alive=600)
    finally:
        for service in services:
            service.terminate()
        for service in services:
            service.join(timeout=5)


if __name__ == "__main__":
    main()
