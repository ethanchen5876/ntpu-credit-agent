"""Run identical paired cases against the installed baseline or enhanced Agent."""

import argparse
import csv
import hashlib
import io
import json
import math
import os
import platform
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from statistics import median

from credit_agent.__main__ import DEMO_QUESTION
from credit_agent.agent import Agent, Session
from credit_agent.data import DATA_DIR, Profile, dump_json


CASE_FILE = Path(__file__).with_name("cases.json")
OFFERING_FIELDS = ("section_id", "course_id", "term", "class_name", "meetings",
                   "prerequisites", "permitted_years", "review")
BAD_HEADER = b"course_id,term,status\nTU99U30004,114-1,passed\n"
SYNTHETIC_TRANSCRIPT = b"course_id,term,credits,status\nTU99U30004,114-1,3,failed\n"
WEEKS = set(range(1, 19))


def sha256(blob):
    return hashlib.sha256(blob).hexdigest()


def decode_csv(blob):
    return csv.DictReader(io.StringIO(blob.decode("utf-8-sig")))


def synthetic_offerings(rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(OFFERING_FIELDS)
    for section, course, meetings, *restrictions in rows:
        prerequisites, years = (restrictions + ["", ""])[:2]
        writer.writerow((section, course, "115-1", "合成試驗班", meetings, prerequisites, years, ""))
    return output.getvalue().encode("utf-8")


def week_set(value):
    if value == "?":
        return set()
    if value == "all":
        return WEEKS
    if value in {"odd", "even"}:
        return {week for week in WEEKS if week % 2 == (value == "odd")}
    weeks = set()
    for interval in value.split("+"):
        endpoints = interval.split("-")
        weeks.update(range(int(endpoints[0]), int(endpoints[-1]) + 1))
    return weeks


def overlaps(left, right):
    day, start, end, weeks = left
    other_day, other_start, other_end, other_weeks = right
    return day == other_day and max(start, other_start) < min(end, other_end) and bool(weeks & other_weeks)


def check_schedule(section_ids, raw_offerings, transcript, data, year, minimum, maximum, blocked):
    """Check experiment schedules from fixture rows rather than the Agent validator."""
    offerings = {row["section_id"]: row for row in decode_csv(raw_offerings)}
    catalog = data["catalog"]
    aliases = {alias: key for key, course in catalog.items() for alias in course.get("aliases", [])}
    completed = {}
    for row in decode_csv(transcript):
        course_id = aliases.get(row["course_id"], row["course_id"])
        status, approval = row["status"], row.get("approval_ref")
        if ((status == "passed" and (approval or not catalog[course_id].get("approval_required")))
                or (status == "transfer_approved" and approval)):
            score = Decimal(row["score"]) if status == "passed" and row.get("score") else None
            scores = [value for value in (score, completed.get(course_id)) if value is not None]
            completed[course_id] = max(scores) if scores else None
    invalid = []
    schedules = []
    selected_courses = set()
    total = Decimal(0)
    for section in section_ids:
        row = offerings.get(section)
        if not row:
            invalid.append(f"{section}: unexpected section")
            continue
        course_id = row["course_id"]
        course = catalog[course_id]
        total += Decimal(str(course["credits"]))
        if course_id in completed or course_id in selected_courses:
            invalid.append(f"{section}: completed or duplicate course")
        selected_courses.add(course_id)
        if row["term"] != "115-1" or row["review"] or not data["categories"][course["category"]].get("counts", True):
            invalid.append(f"{section}: unavailable or uncounted offering")
        if row["permitted_years"] and str(year) not in row["permitted_years"].split(";"):
            invalid.append(f"{section}: restricted year")
        for condition in filter(None, row["prerequisites"].split(";")):
            prerequisite, _, score = condition.partition(">=")
            actual = completed.get(prerequisite)
            if prerequisite not in completed or (score and (actual is None or actual < Decimal(score))):
                invalid.append(f"{section}: prerequisite {condition}")
        slots = []
        for time_slot in filter(None, row["meetings"].split(";")):
            weekday, window, weeks = time_slot.split("@")
            start, end = window.split("-")
            slots.append((int(weekday), start, end, week_set(weeks)))
        if not slots or any(not slot[3] for slot in slots):
            invalid.append(f"{section}: unconfirmed time")
        if any(overlaps(slot, (*window, WEEKS)) for slot in slots for window in blocked):
            invalid.append(f"{section}: blocked time")
        schedules.append((section, slots))
    for (left, left_slots), (right, right_slots) in combinations(schedules, 2):
        if any(overlaps(a, b) for a in left_slots for b in right_slots):
            invalid.append(f"{left} / {right}: conflict")
    if not max(9 if year == 4 else 16, minimum) <= total <= maximum:
        invalid.append(f"{total}: credit limit")
    return invalid, total


def evaluate(case, result, validate):
    expected = case["expected"]
    schedule = result.get("schedule", {})
    audit = result.get("audit", {})
    issues = {item["code"] for item in schedule.get("issues", [])}
    sections = [item["section_id"] for item in schedule.get("classes", [])]
    checks = {"status": result["status"] == expected["status"], "offline": result["llm_calls"] == 0,
              "replan_limit": result["replans"] <= expected.get("max_replans", 2)}
    valid_schedule = None
    if expected.get("witness"):
        invalid_witness, total = validate(expected["witness"], expected["credits"], expected["credits"])
        if invalid_witness or total != expected["credits"]:
            raise ValueError(f"{case['id']} has an invalid feasible witness: {invalid_witness}")
        checks["feasible_schedule"] = schedule.get("feasible") is True
        checks["target_credits"] = schedule.get("credits") == expected["credits"]
        if schedule.get("feasible"):
            problems, independent_credits = validate(sections, expected["credits"], expected["credits"])
            valid_schedule = not problems and independent_credits == schedule["credits"] and not issues
            checks["independent_validation"] = valid_schedule
    elif schedule.get("feasible"):
        valid_schedule = False
        checks["unexpected_feasible_schedule"] = False
    if expected["status"] != "ok":
        checks["no_projection"] = "projection" not in result
    if "blocked" in expected:
        windows = [f"週{'一二三四五六日'[day - 1]} {start}–{end}" for day, start, end in expected["blocked"]]
        checks["unchanged_blocked_periods"] = result.get("preferences", {}).get("blocked") == windows
    for field, observed in (
        ("projection", result.get("projection", {}).get("total")),
        ("revision", result.get("revision")),
        ("selected", sections),
        ("audit_total", audit.get("total")),
        ("audit_remaining", audit.get("missing_total")),
        ("error", result.get("error", {}).get("code")),
    ):
        if field in expected:
            checks[field] = observed == expected[field]
    if "issues" in expected:
        checks["issue_codes"] = set(expected["issues"]) <= issues
    if "prerequisite" in expected:
        checks["prerequisite"] = any(row.get("prerequisite") == expected["prerequisite"]
                                     for row in schedule.get("issues", []))
    if "excluded" in expected:
        checks["excluded_codes"] = set(expected["excluded"]) <= {item["code"] for item in result.get("excluded", [])}
    if "rule" in expected:
        checks["rule"] = any(row["rule_id"] == expected["rule"] and row.get("url") and row.get("locator")
                             for row in result.get("rules", []))
    confirmations = [step.get("output", {}) for step in result["trace"]
                     if step["event"] == "observation" and step["message"] == "validate_schedule"]
    if result["replans"]:
        checks["replan_after_validation"] = bool(confirmations and not confirmations[0].get("feasible")
                                                  and set(confirmations[0].get("issues", [])) == {"CREDIT_MIN"})
        if schedule.get("feasible"):
            checks["replan_revalidated"] = len(confirmations) >= 2 and bool(confirmations[-1].get("feasible"))
    return checks, valid_schedule, sections, issues, confirmations


def run_one(case, fixtures, agent, inputs):
    data, public_offerings, demo_transcript = inputs
    fixture = case.get("fixture")
    year = 4 if fixture else 2
    raw = synthetic_offerings(fixtures[fixture]) if fixture else None
    transcript = SYNTHETIC_TRANSCRIPT if fixture else demo_transcript
    if case.get("transcript") == "bad_header":
        transcript = BAD_HEADER
    profile = Profile(department=agent.rules.department, admission_year=114, version=agent.rules.version, year_level=year)
    session = Session(profile)
    setup = agent.run(session, DEMO_QUESTION, transcript) if case.get("setup") == "demo" else None
    if setup and setup["status"] != "ok":
        raise RuntimeError(f"{case['id']} demo setup failed")
    result = agent.run(session, case["question"], transcript, offerings=raw)
    expected = case["expected"]

    def validate(sections, minimum, maximum):
        return check_schedule(sections, raw or public_offerings, transcript, data, year,
                              minimum, maximum, expected.get("blocked", []))

    checks, valid, sections, issues, confirmations = evaluate(case, result, validate)
    return {
        "id": case["id"], "title": case["title"], "purpose": case["purpose"],
        "question": case["question"], "fixture": fixture or "official_115_1", "year_level": year,
        "input_sha256": result["input_sha256"], "offerings_sha256": sha256(raw or public_offerings),
        "transcript_sha256": sha256(transcript), "expected": expected, "passed": all(checks.values()),
        "checks": checks, "status": result["status"], "credits": result.get("schedule", {}).get("credits"),
        "sections": sections, "issues": sorted(issues), "error": result.get("error", {}).get("code"),
        "known_feasible_case": bool(expected.get("witness")), "hard_valid": valid,
        "reported_feasible": result.get("schedule", {}).get("feasible") is True,
        "elapsed_ms": result["elapsed_ms"], "llm_calls": result["llm_calls"], "replans": result["replans"],
        "replanning": result.get("replanning"),
        "initial_validation": confirmations[0] if confirmations else None,
        "setup_trace": setup["trace"] if setup else None, "trace": result["trace"],
    }


def metrics(records):
    timings = sorted(case["elapsed_ms"] for case in records)
    feasible_inputs = [case for case in records if case["known_feasible_case"]]
    output = [case for case in records if case["reported_feasible"]]
    return {
        "cases": len(records), "passed": sum(case["passed"] for case in records),
        "known_feasible": len(feasible_inputs),
        "feasible_success": sum(case["passed"] for case in feasible_inputs),
        "reported_feasible": len(output), "hard_valid": sum(case["hard_valid"] for case in output),
        "unsafe_feasible": sum(not case["hard_valid"] for case in output),
        "median_elapsed_ms": median(timings), "p95_elapsed_ms": timings[math.ceil(0.95 * len(timings)) - 1],
        "llm_calls": sum(case["llm_calls"] for case in records),
        "replans": sum(case["replans"] for case in records),
        "max_replans": max(case["replans"] for case in records),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=("baseline", "enhanced"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    case_bytes = CASE_FILE.read_bytes()
    dataset = json.loads(case_bytes)
    rules_bytes = (DATA_DIR / "rules.json").read_bytes()
    snapshot_bytes = (DATA_DIR / "snapshot.json").read_bytes()
    offerings_bytes = (DATA_DIR / "offerings.csv").read_bytes()
    transcript_bytes = (DATA_DIR / "demo_transcript.csv").read_bytes()
    # The original baseline supports an optional network mode. Keep all paired runs local.
    if args.variant == "enhanced":
        from scripts.rule_baseline import RuleBaseline
        agent = RuleBaseline()
    else:
        agent = Agent()
    inputs = (json.loads(rules_bytes), offerings_bytes, transcript_bytes)
    records = [run_one(case, dataset["fixtures"], agent, inputs) for case in dataset["cases"]]
    if len(records) != 20 or len({record["id"] for record in records}) != 20:
        raise ValueError("Expected 20 unique paired cases")
    result = {
        "variant": args.variant, "dataset": dataset["version"], "python_version": platform.python_version(),
        "input_hashes": {"cases": sha256(case_bytes), "rules": sha256(rules_bytes),
                         "snapshot": sha256(snapshot_bytes), "offerings": sha256(offerings_bytes),
                         "demo_transcript": sha256(transcript_bytes), "harness": sha256(Path(__file__).read_bytes())},
        "agent_sha256": sha256((DATA_DIR.parent / "credit_agent" / "agent.py").read_bytes()),
        "metrics": metrics(records), "cases": records,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{args.variant}.json").write_text(dump_json(result) + "\n", encoding="utf-8")
    for row in records:
        failed = ",".join(name for name, passed in row["checks"].items() if not passed)
        print(row["id"], "PASS" if row["passed"] else f"FAIL ({failed})",
              f"status={row['status']} credits={row['credits']} replans={row['replans']}")
    print(dump_json(result["metrics"]))
    return int(args.variant == "enhanced" and not all(row["passed"] for row in records))


if __name__ == "__main__":
    raise SystemExit(main())
