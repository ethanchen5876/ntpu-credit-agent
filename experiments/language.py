"""Paired, single-turn evaluation. Reuse atomic checkpoints only for identical code and cases."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median
import sys

from credit_agent.agent import Agent, Session
from credit_agent.data import DATA_DIR, Profile, dump_json
from scripts.rule_baseline import RuleBaseline

CASES = Path(__file__).with_name("language_cases.json")
DEMO = (DATA_DIR/"demo_transcript.csv").read_bytes()
DAY = "一二三四五六日"
PART = {"AM": "00:00–12:00", "PM": "12:00–18:00", "EV": "18:00–24:00"}
FIRST = [f"週{d} 08:10–09:00" for d in DAY]


def evaluate(case, r):
    task = case["task"]
    err = r.get("error", {}).get("code")
    got = "clarify" if err in ("CREDIT_AMBIGUOUS", "NEED_INTENT", "LLM_CLARIFY") else r.get("task")
    intent = got == task
    prefs = r["preferences"]
    s = r.get("schedule", {})
    issues = sorted(set(i["code"] for i in s.get("issues", [])))
    sections = [c["section_id"] for c in s.get("classes", r.get("courses", []))]
    requested = case["sections"]
    expected = [label for code in case["avoid"] for label in (
        FIRST if code == "ALLFIRST" else [f"週{DAY[int(code[0])-1]} {PART[code[1:]]}"])]
    constraints = None
    if task == "plan" and case["error"] != "TERM_UNAVAILABLE":
        constraints = bool(intent and prefs.get("target_credits") == case["credits"]
                           and sorted(prefs["blocked"]) == sorted(expected)
                           and sorted(prefs.get("pinned", [])) == sorted(requested))
    if task == "clarify":
        ok = r["status"] == "needs_action" and not s and r["revision"] == 0
    elif case["error"]:
        ok = ((err == case["error"] or (case["error"] in issues
               and r["status"] == "blocked_schedule" and set(sections) == set(requested)))
               and "projection" not in r)
    elif task == "plan":
        ok = (s.get("feasible") and s["credits"] == case["credits"]
              and set(requested) <= set(sections) and "projection" in r)
    elif task == "courses":
        ok = sections == requested
    elif task == "audit":
        ok = r.get("audit", {}).get("total") == 40
    else:
        ok = any(i["rule_id"] == "GEN-DIM" for i in r.get("rules", []))
    return dict(task=got, status=r["status"], error=err, issues=issues, sections=sections,
                preferences=prefs, credits=s.get("credits"), intent_ok=intent, constraints_ok=constraints,
                passed=bool(intent and constraints is not False and ok), ms=r["elapsed_ms"],
                calls=r["llm_calls"], language=r.get("language"), advice=r.get("advice"),
                trace=r["trace"] if "language" in r else [])


def summarize(rows, mode):
    values = [row[mode] for row in rows]
    durations = sorted(v["ms"] for v in values)
    return dict(n=len(rows), intent=sum(v["intent_ok"] for v in values),
                constraints=sum(v["constraints_ok"] is True for v in values),
                constraint_n=sum(v["constraints_ok"] is not None for v in values),
                passed=sum(v["passed"] for v in values), calls=sum(v["calls"] for v in values),
                local=sum((v.get("language") or {}).get("mode") == "local" for v in values),
                median_ms=round(median(durations), 2), p95_ms=durations[math.ceil(.95*len(rows))-1],
                failed=[row["case"]["id"] for row in rows if not row[mode]["passed"]])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    args.out.parent.mkdir(exist_ok=True, parents=True)
    import credit_agent
    src = Path(credit_agent.__file__).parent
    stamp = sha256(b"".join(p.read_bytes() for p in [
        CASES, Path(__file__), *sorted(src.glob("*.py")), *sorted(p for p in DATA_DIR.iterdir() if p.is_file())
    ])).hexdigest()
    rows = []
    if args.resume and args.out.exists():
        last = json.loads(args.out.read_text(encoding="utf8"))
        if last["sha256"] != stamp:
            sys.exit("Inputs have changed. Choose a fresh output or remove --resume.")
        rows = last["rows"]
    cases = json.loads(CASES.read_text(encoding="utf8"))
    agents = {"rules": RuleBaseline(), "hybrid": Agent()}
    for case in cases[len(rows):]:
        row = {"case": case}
        for mode, agent in agents.items():
            session = Session(Profile(department=agent.rules.department, admission_year=114, version=agent.rules.version))
            result = agent.run(session, case["input"], DEMO)
            row[mode] = evaluate(case, result)
        actual = row["hybrid"]
        n = 1 if actual["status"] == "needs_action" else 2
        receipts = actual["language"]["receipts"]
        if (actual["language"]["mode"] != "local" or len(receipts) != n or
                actual["calls"] != n or any(not p.get("completion_tokens") for p in receipts) or
                (n == 2 and actual["advice"]["tool"] != receipts[1]["output"]["tool"])):
            sys.exit(f"{case['id']} model unavailable, no score recorded. Restart service and use --resume.")
        rows.append(row)
        temp = args.out.with_suffix(".tmp")
        summary = {mode: summarize(rows, mode) for mode in agents}
        temp.write_text(dump_json(dict(sha256=stamp, complete=len(rows)==len(cases),
                                       summary=summary, rows=rows))+"\n", encoding="utf8")
        temp.replace(args.out)
        print(case["id"], row["rules"]["passed"], row["hybrid"]["passed"], row["hybrid"]["ms"], flush=True)
    print({m: summarize(rows, m) for m in agents})


if __name__ == "__main__":
    main()
