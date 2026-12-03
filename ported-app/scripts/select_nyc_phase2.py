"""Freeze a balanced, complete-field cohort from the official Jobs NYC export."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import gzip
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlencode


GROUPS = (
    ("Technology and data", r"technology|\bdata\b|innovation"),
    ("Engineering and planning", r"engineering|architecture|planning"),
    ("Public services", r"health|public safety|inspections|community programs|constituent"),
    ("Finance and administration", r"administration|human resources|finance|accounting|procurement"),
)

COMMON = (
    "job_id", "title", "agency", "division", "category", "career_level", "employment_type",
    "posting_type", "positions", "work_location", "specific_location", "work_schedule",
    "residency_requirement", "minimum_qualifications", "preferred_skills_text", "job_description",
    "salary_range_usd", "salary_frequency", "published_at", "updated_at",
)


def normalize(row):
    text = {key: value.strip() for key, value in row.items() if isinstance(value, str)}
    if text.get("posting_type") != "External" or text.get("salary_frequency") != "Annual":
        return None
    if text.get("full_time_part_time_indicator") not in {"F", "P"}:
        return None
    try:
        minimum = Decimal(text["salary_range_from"])
        maximum = Decimal(text["salary_range_to"])
        positions = int(text["number_of_positions"])
    except (InvalidOperation, ValueError, KeyError):
        return None
    if not minimum.is_finite() or not maximum.is_finite():
        return None
    if not (0 < minimum <= maximum < 10_000_000 and minimum == int(minimum)
            and maximum == int(maximum) and positions > 0 and text.get("job_id", "").isdigit()):
        return None
    data = {"job_id": "NYC-" + text["job_id"], "source_job_id": text["job_id"],
            "employment_type": {"F": "Full-time", "P": "Part-time"}[text["full_time_part_time_indicator"]],
            "positions": positions, "salary_range_usd": [int(minimum), int(maximum)], "salary_frequency": "Annual"}
    fields = {
        "title": "business_title", "agency": "agency", "division": "division_work_unit",
        "category": "job_category", "career_level": "career_level", "posting_type": "posting_type",
        "work_location": "work_location", "specific_location": "work_location_1", "work_schedule": "hours_shift",
        "residency_requirement": "residency_requirement", "minimum_qualifications": "minimum_qual_requirements",
        "preferred_skills_text": "preferred_skills", "job_description": "job_description",
        "published_at": "posting_date", "updated_at": "posting_updated",
    }
    data.update({key: text.get(source, "") for key, source in fields.items()})
    missing = {"", "n/a", "n.a.", "na", "none", "not applicable", "-"}
    if any(isinstance(data[key], str) and data[key].casefold() in missing for key in COMMON):
        return None
    data["source_url"] = "https://data.cityofnewyork.us/resource/kpav-sd4t.json?" + urlencode(
        {"job_id": data["source_job_id"], "posting_type": "External"})
    return data


def choose(rows, per_group):
    unique = {}
    for row in rows:
        role = normalize(row)
        if role:
            key = role["job_id"]
            if key not in unique or role["updated_at"] > unique[key]["updated_at"]:
                unique[key] = role
    selected = []
    seen = set()
    for group, pattern in GROUPS:
        candidates = [row for row in unique.values() if re.search(pattern, row["category"], re.I)]
        agencies = Counter()
        careers = Counter()
        for _ in range(per_group):
            eligible = [row for row in candidates if row["job_id"] not in seen]
            if not eligible:
                raise ValueError(f"Too few positions with complete data for {group}.")
            row = min(eligible, key=lambda item: (careers[item["career_level"]], agencies[item["agency"]], item["job_id"]))
            selected.append({**row, "selection_group": group})
            seen.add(row["job_id"])
            agencies[row["agency"]] += 1
            careers[row["career_level"]] += 1
    return selected, len(unique)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--per-group", type=int, default=10)
    args = parser.parse_args()
    raw = json.loads(args.source.read_text(encoding="utf-8"))
    jobs, complete = choose(raw["rows"], args.per_group)
    serialized = json.dumps(jobs, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    version = "nyc-" + hashlib.sha256(serialized).hexdigest()[:16]
    metadata = {"snapshot_id": version, "dataset": "NYC Open Data Jobs NYC Postings (kpav-sd4t)",
                "source_endpoint": raw["endpoint"], "source_query": raw["query"],
                "source_captured_at": datetime.fromtimestamp(args.source.stat().st_mtime, timezone.utc).isoformat(),
                "external_records_scanned": len(raw["rows"]), "complete_annual_candidates": complete,
                "shared_fields": list(COMMON)}
    args.output.mkdir(parents=True, exist_ok=True)
    with (args.output / "nyc-phase2.json.gz").open("xb") as stream:
        stream.write(gzip.compress(json.dumps({**metadata, "postings": jobs}, ensure_ascii=False).encode(), mtime=0))
    manifest_fields = ("job_id", "title", "agency", "selection_group", "career_level", "employment_type", "source_url")
    with (args.output / "nyc-phase2-manifest.json").open("x", encoding="utf-8") as file:
        json.dump({**metadata, "posting_count": len(jobs), "postings": [{k: v[k] for k in manifest_fields} for v in jobs]},
                  file, indent=2, ensure_ascii=False)
        file.write("\n")
    print(version, len(jobs), "postings", len(COMMON), "shared fields", complete, "eligible candidates")
    print("Groups", dict(Counter(row["selection_group"] for row in jobs)))
    print("Career levels", dict(Counter(row["career_level"] for row in jobs)))
    print("Employment", dict(Counter(row["employment_type"] for row in jobs)))


if __name__ == "__main__":
    main()
