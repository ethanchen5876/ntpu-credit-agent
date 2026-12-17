"""Score visible schedules for the same feasible prompts, independent of preference schemas."""
from hashlib import sha256
import json
from pathlib import Path

from credit_agent.agent import Agent, Session
from credit_agent.data import DATA_DIR, Profile, dump_json
from run_cases import check_schedule

root = Path(__file__).resolve().parent
out = Path("/out")
paired = json.loads((out / "language.json").read_text(encoding="utf8"))
comparison = json.loads((out / "comparison.json").read_text(encoding="utf8"))
inputs = {k: (DATA_DIR / k).read_bytes() for k in ("rules.json", "demo_transcript.csv", "offerings.csv")}
rules = json.loads(inputs["rules.json"])
for name, raw in inputs.items():
    assert sha256(raw).hexdigest() == comparison["input_hashes"][name.split(".")[0]]
agent_hash = sha256((DATA_DIR.parent / "credit_agent" / "agent.py").read_bytes()).hexdigest()
assert agent_hash == comparison["agent_hashes"]["baseline"]
cases = json.loads((root / "language_cases.json").read_text(encoding="utf8"))
assert paired["complete"] and cases == [r["case"] for r in paired["rows"]]


def judge(case, status, sections, credits):
    blocked = []
    for slot in case["avoid"]:
        if slot == "ALLFIRST":
            blocked.extend((d, "08:10", "09:00") for d in range(1, 8))
        else:
            span = {"AM": ("00:00", "12:00"), "PM": ("12:00", "18:00")}[slot[1:]]
            blocked.append((int(slot[0]), *span))
    target = case["credits"]
    issues, total = check_schedule(sections, inputs["offerings.csv"], inputs["demo_transcript.csv"],
                                   rules, 2, target, target, blocked)
    if status != "ok" or not sections:
        issues.append("no accepted schedule")
    if not set(case["sections"]) <= set(sections):
        issues.append("missing requested section")
    if credits is None or str(total) != str(credits):
        issues.append("missing or incorrect reported credits")
    return dict(status=status, credits=credits, sections=sections, checked_credits=total,
                issues=issues, passed=not issues)


agent = Agent()
rows = []
for pair in paired["rows"]:
    case = pair["case"]
    if case["task"] != "plan" or case["error"]:
        continue
    profile = Profile(department=agent.rules.department, admission_year=114, version=agent.rules.version, year_level=2)
    r = agent.run(Session(profile), case["input"], inputs["demo_transcript.csv"])
    assert r["llm_calls"] == 0
    sched = r.get("schedule", {})
    before = judge(case, r["status"], [c["section_id"] for c in sched.get("classes", [])], sched.get("credits"))
    row = dict(case=case, baseline=before)
    for mode in ("rules", "hybrid"):
        result = pair[mode]
        row[mode] = judge(case, result["status"], result["sections"], result["credits"])
    receipts = pair["hybrid"]["language"]["receipts"]
    assert len(receipts) == 2 and pair["hybrid"]["language"]["mode"] == "local"
    row["receipts"] = [v["response_id"] for v in receipts]
    rows.append(row)
assert len(rows) == 19
scores = {m: sum(row[m]["passed"] for row in rows) for m in ("baseline", "rules", "hybrid")}
print(scores)
(out / "outcomes.json").write_text(dump_json(dict(baseline_sha256=agent_hash, language_sha256=paired["sha256"],
                                                   scores=scores, rows=rows))+"\n", encoding="utf8")
