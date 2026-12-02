"""Refresh public employer postings in the local PostgreSQL catalog."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.error import URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit

import psycopg


BOARDS = {"stripe": "Stripe", "cloudflare": "Cloudflare", "figma": "Figma"}
URL_HOSTS = {"boards.greenhouse.io", "job-boards.greenhouse.io", "stripe.com", "www.stripe.com",
             "cloudflare.com", "www.cloudflare.com", "figma.com", "www.figma.com"}
MIN_YEARS = re.compile(r"\b(?:minimum(?: of)?|at least)\s+(\d{1,2})\s*(?:\+\s*)?years?\s+of\s+(?:[\w-]+\s+){0,5}experience\b|(?m:^\s*(\d{1,2})\+\s*years?\s+of\s+(?:[\w-]+\s+){0,5}experience\b)", re.I)
SPONSORS = re.compile(r"\b(?:we (?:offer|provide)|this (?:role|position) (?:offers|provides|is eligible for))\s+(?:employment |work |immigration )?visa sponsorship\b", re.I)
NO_SPONSOR = re.compile(r"\b(?:we (?:do not|cannot|are unable to)|this (?:role|position) (?:does not|cannot))\s+(?:provide|offer|sponsor)\s+(?:(?:employment|work|immigration) )?(?:visas?|visa sponsorship)\b|\b(?:visa sponsorship|sponsorship for employment visas?) (?:is|will) not (?:be )?(?:available|provided|offered)\b", re.I)


class PostingText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"p", "li", "br", "h2", "h3", "h4", "div"}:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def published_salary(posting):
    valid = set()
    for item in posting.get("pay_input_ranges") or []:
        low, high = item.get("min_cents"), item.get("max_cents")
        if (item.get("currency_type") == "USD" and "annual" in (item.get("title") or "").lower()
                and type(low) is int and type(high) is int and 0 <= low <= high < 10**9
                and low % 100 == high % 100 == 0):
            valid.add((low // 100, high // 100))
    return next(iter(valid)) if len(valid) == 1 else (None, None)


def posting_row(board, job):
    identifier = job["id"]
    title = job["title"].strip()
    source = urlsplit(job["absolute_url"])
    if type(identifier) is not int or not title or source.scheme != "https" or source.hostname not in URL_HOSTS:
        raise ValueError(f"Unexpected public posting metadata on {board}.")
    parser = PostingText()
    parser.feed(unescape(job.get("content") or ""))
    parser.close()
    description = "".join(parser.parts)
    years = {int(first or second) for first, second in MIN_YEARS.findall(description)}
    minimum_years = next(iter(years)) if len(years) == 1 else None
    gives_sponsorship, denies_sponsorship = bool(SPONSORS.search(description)), bool(NO_SPONSOR.search(description))
    sponsorship = gives_sponsorship if gives_sponsorship != denies_sponsorship else None
    low, high = published_salary(job)
    posted = job.get("first_published")
    return (f"GH-{board.upper()}-{identifier}", board, title, BOARDS[board],
            (job.get("location") or {}).get("name") or "", description, source.geturl(),
            datetime.fromisoformat(posted) if posted else None, low, high, minimum_years, sponsorship)


def fetch_board(board):
    endpoint = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true&pay_transparency=true"
    request = Request(endpoint, headers={"User-Agent": "Mozilla/5.0 (JobScreener catalog refresh)",
                                        "Accept": "application/json"})
    with urlopen(request, timeout=25) as response:
        body = response.read(35_000_001)
    if len(body) > 35_000_000:
        raise ValueError("Job feed exceeded the import size limit.")
    jobs = json.loads(body)["jobs"]
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("Empty or incomplete feed; existing rows will be preserved.")
    # Some boards include locale variants of the same job. Keep the first copy.
    unique = {}
    for job in jobs:
        row = posting_row(board, job)
        unique.setdefault(row[0], row)
    return list(unique.values())


UPSERT = """
    INSERT INTO jobscreener.live_jobs (
        job_id, board, title, company, location, posting_text, source_url, published_at,
        salary_min_usd, salary_max_usd, min_experience_years, job_offers_sponsorship
    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (job_id) DO UPDATE SET title=EXCLUDED.title, company=EXCLUDED.company,
        location=EXCLUDED.location, posting_text=EXCLUDED.posting_text, source_url=EXCLUDED.source_url,
        published_at=EXCLUDED.published_at, salary_min_usd=EXCLUDED.salary_min_usd,
        salary_max_usd=EXCLUDED.salary_max_usd, min_experience_years=EXCLUDED.min_experience_years,
        job_offers_sponsorship=EXCLUDED.job_offers_sponsorship, active=true, fetched_at=CURRENT_TIMESTAMP
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    args = parser.parse_args()
    env = dict(line.split("=", 1) for line in args.env_file.read_text().splitlines()
               if line and not line.startswith("#") and "=" in line)

    def connect_admin():
        return psycopg.connect(host="127.0.0.1", port=env.get("JOBSCREENER_DB_PORT", "55432"),
                               dbname="jobscreener", user="postgres", connect_timeout=4,
                               password=env["JOBSCREENER_DB_ADMIN_PASSWORD"])

    migration = Path(__file__).resolve().parent.parent / "db/live_catalog.sql"
    with connect_admin() as conn:
        conn.execute(migration.read_text())
    failed = []
    with ThreadPoolExecutor(max_workers=len(BOARDS)) as pool:
        pending = {board: pool.submit(fetch_board, board) for board in BOARDS}
        for board, result in pending.items():
            try:
                rows = result.result()
            except (ValueError, URLError, TimeoutError, KeyError, TypeError) as error:
                print(f"{BOARDS[board]} feed failed ({type(error).__name__}); previous rows retained.", flush=True)
                failed.append(board)
                continue
            with connect_admin() as conn, conn.cursor() as cursor:
                cursor.executemany(UPSERT, rows)
                cursor.execute("UPDATE jobscreener.live_jobs SET active=false WHERE board=%s AND active "
                               "AND NOT (job_id = ANY(%s))", (board, [row[0] for row in rows]))
            print(f"{BOARDS[board]}: {len(rows)} postings imported.", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
