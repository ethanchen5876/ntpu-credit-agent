"""Check the Cartesian product of credit goals, locked sections and blocked weekdays.

Run inside the final image, with this directory on a read-only mount. Writes JSON
to stdout. Expected failures are specified before invoking the Agent.
"""
import hashlib
import json
from collections import Counter
from itertools import product
from pathlib import Path

from credit_agent import __version__
from credit_agent.agent import Session
from scripts.rule_baseline import RuleBaseline
from credit_agent.data import DATA_DIR, Profile
from run_cases import check_schedule


def evaluate():
    agent = RuleBaseline()
    data = json.loads((DATA_DIR / "rules.json").read_bytes())
    sample = (DATA_DIR / "demo_transcript.csv").read_bytes()
    profile = Profile(department=agent.rules.department, admission_year=114, version=agent.rules.version)
    windows = [None, *product(range(1, 6), ["上午", "下午"])]
    metrics, cases = Counter(), []
    # U2287 and U3270 both meet on Wednesday 09:10-12:00 in the 115-1 fixture.
    for pin, window in product(["", "U3270", "U2287"], windows):
        blocked, avoid = [], ""
        if window:
            day, period = window
            start, end = ("00:00", "12:00") if period == "上午" else ("12:00", "18:00")
            blocked = [(day, start, end)]
            avoid = "，避開週" + "一二三四五"[day - 1] + period
        incompatible = bool(pin) and window == (3, "上午")
        session = Session(profile)
        for target in range(16, 25):
            q = f"請規劃 115-1 的課表，{target}學分" + avoid + ("，保留 " + pin if pin else "，清除保留班別")
            r = agent.run(session, q, sample)
            pref = r["preferences"]
            plan = r.get("schedule", {})
            ids = [row["section_id"] for row in plan.get("classes", [])]
            issues = sorted({row["code"] for row in plan.get("issues", [])})
            expected = "blocked_schedule" if incompatible else "ok"
            expected_blocks = [f"週{'一二三四五'[d-1]} {a}–{b}" for d, a, b in blocked]
            checks = {
                "status": r["status"] == expected,
                "goal": pref.get("target_credits") == target,
                "pinned": pref.get("pinned", []) == ([pin] if pin else []) and (not pin or pin in ids),
                "blocked": pref["blocked"] == expected_blocks,
                "budget": r["replans"] <= 1 and r["llm_calls"] == 0,
            }
            if incompatible:
                checks["blocked_safely"] = (plan.get("feasible") is False and "BLOCKED_TIME" in issues
                                            and "projection" not in r and ids == [pin] and r["replans"] == 0)
            else:
                errors, total = check_schedule(ids, agent.public_offerings, sample, data, 2, target, target, blocked)
                checks["independent"] = (total == target == plan.get("credits") and not errors and not issues
                                         and plan.get("feasible") is True and "projection" in r)
            failures = [name for name, ok in checks.items() if not ok]
            metrics["total"] += 1
            if not failures:
                metrics["safe_stop" if incompatible else "validated"] += 1
                metrics["recovered"] += int(not incompatible and r["replans"] == 1)
            metrics["failed"] += bool(failures)
            cases.append({"id": f"S{len(cases)+1:03}", "input": q, "target": target, "pin": pin,
                          "expected": expected, "status": r["status"], "credits": plan.get("credits"),
                          "sections": ids, "issues": issues, "replans": r["replans"], "failed_checks": failures})
    sources = [Path(__file__), Path(__file__).with_name("run_cases.py"), DATA_DIR / "rules.json",
               DATA_DIR / "demo_transcript.csv", DATA_DIR / "offerings.csv", DATA_DIR.parent / "credit_agent/agent.py"]
    return {"version": __version__, "metrics": dict(metrics),
            "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}, "cases": cases}


if __name__ == "__main__":
    result = evaluate()
    print(json.dumps(result, ensure_ascii=False, indent=2, default=int))
    scores = result["metrics"]
    raise SystemExit(int(scores["failed"] != 0 or scores["total"] != 297 or scores.get("validated") != 279
                         or scores.get("safe_stop") != 18))
