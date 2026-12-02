"""Load and read the fixed NYC posting snapshot from PostgreSQL."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from src.tools.postgres_jobs import connect_catalog


ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "data/nyc-phase2.json.gz"
MANIFEST = ROOT / "data/nyc-phase2-manifest.json"
NYC_POLICY_FIELDS = (
    "job_id", "snapshot_id", "posting_type", "minimum_qualifications", "preferred_skills_text",
    "salary_range_usd", "salary_frequency", "career_level", "employment_type", "specific_location",
)


def snapshot_id() -> str:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["snapshot_id"]


def lookup_nyc_posting(job_id: str) -> dict | None:
    version = snapshot_id()
    with connect_catalog() as conn:
        result = conn.execute("SELECT posting FROM jobscreener.nyc_snapshot_jobs "
                              "WHERE snapshot_id = %s AND job_id = %s", (version, job_id.strip().upper())).fetchone()
    return {**result["posting"], "snapshot_id": version, "source": "NYC Open Data"} if result else None


def nyc_postings() -> list[dict]:
    version = snapshot_id()
    with connect_catalog() as conn:
        rows = conn.execute("SELECT posting FROM jobscreener.nyc_snapshot_jobs WHERE snapshot_id = %s "
                            "ORDER BY job_id", (version,)).fetchall()
    return [{**row["posting"], "snapshot_id": version} for row in rows]


def load_snapshot(env_file: Path) -> tuple[str, int]:
    with gzip.open(ARCHIVE, "rt", encoding="utf-8") as stream:
        data = json.load(stream)
    jobs = data["postings"]
    serialized = json.dumps(jobs, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    version = "nyc-" + hashlib.sha256(serialized).hexdigest()[:16]
    if version != data["snapshot_id"] or version != snapshot_id():
        raise ValueError("The NYC snapshot hash and manifest do not match.")
    expected = {row["job_id"]: row for row in jobs}
    if len(expected) != len(jobs) or any(row["posting_type"] != "External" for row in jobs):
        raise ValueError("The NYC snapshot must contain unique, public job IDs.")
    env = dict(line.split("=", 1) for line in env_file.read_text(encoding="utf-8").splitlines()
               if line and not line.startswith("#") and "=" in line)
    with psycopg.connect(host="127.0.0.1", port=env.get("JOBSCREENER_DB_PORT", "55432"), dbname="jobscreener",
                         user="postgres", password=env["JOBSCREENER_DB_ADMIN_PASSWORD"], connect_timeout=4) as conn:
        conn.execute((ROOT / "db/nyc_catalog.sql").read_text(encoding="utf-8"))
        with conn.cursor() as cursor:
            cursor.executemany("INSERT INTO jobscreener.nyc_snapshot_jobs VALUES (%s,%s,%s) "
                               "ON CONFLICT (snapshot_id, job_id) DO NOTHING",
                               [(version, key, Jsonb(row)) for key, row in expected.items()])
            cursor.execute("SELECT job_id,posting FROM jobscreener.nyc_snapshot_jobs WHERE snapshot_id=%s", (version,))
            if dict(cursor.fetchall()) != expected:
                raise ValueError("A stored posting differs from this immutable snapshot.")
    return version, len(jobs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True, type=Path)
    args = parser.parse_args()
    revision, count = load_snapshot(args.env_file)
    print(f"Loaded {count} NYC postings with snapshot ID {revision}.")
