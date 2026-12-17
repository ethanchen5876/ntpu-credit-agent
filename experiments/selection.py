"""Twelve fixed semantic contrasts for the second tool decision (real model only)."""
import json
from pathlib import Path
from credit_agent.agent import Agent, Session
from credit_agent.data import DATA_DIR, Profile, dump_json

CASES = [
    ("規劃 20 學分，我想知道一週要來學校幾天", "plan", "weekly_load"),
    ("規劃 20 學分，幫我看這樣能補幾門缺少的必修", "plan", "required_progress"),
    ("規劃 20 學分，若全過離畢業總學分還差多少", "plan", "credit_gap"),
    ("請檢核畢業進度，我關心距離畢業總學分還差多少", "audit", "credit_gap"),
    ("請檢核畢業進度，我關心哪些必修還沒修", "audit", "required_progress"),
    ("查詢開課 U2287，想知道上課時間", "courses", "course_times"),
    ("查詢開課 U2287，想知道這門課幾學分", "courses", "course_credits"),
    ("請摘要說明通識課規的重點", "rules", "rule_summary"),
    ("查通識課規，原始條文在哪裡可以讀到", "rules", "rule_location"),
    ("驗證 U2287、U3270，告訴我為何無法一起選", "validate", "conflict_reason"),
    ("驗證 U2287、U3270，請告訴我要怎麼調整", "validate", "next_fix"),
    ("規劃十六學分，想知道這樣一週要去學校幾天", "plan", "weekly_load"),
]


def main():
    agent = Agent()
    transcript = (DATA_DIR / "demo_transcript.csv").read_bytes()
    rows = []
    for i, (q, task, tool) in enumerate(CASES, 1):
        session = Session(Profile(department=agent.rules.department, admission_year=114, version=agent.rules.version))
        r = agent.run(session, q, transcript)
        lang = r.get("language", {})
        if lang.get("mode") != "local" or not lang["receipts"]:
            raise SystemExit(f"Local inference failed at {i}.")
        advice = r.get("advice", {})
        actual = advice.get("tool")
        if actual:
            assert lang["receipts"][1]["output"]["tool"] == actual
            assert any(t["event"] == "tool_call" and t["message"] == actual for t in r["trace"])
        correct = (task == r.get("task") and tool == actual)
        if task == "plan":
            correct &= r.get("schedule", {}).get("credits") == (16 if i == 12 else 20)
        if task == "validate":
            correct &= r["status"] == "blocked_schedule" and "projection" not in r
        rows.append(dict(id=f"D{i:02d}", question=q, expected_task=task, expected_tool=tool,
                         actual_task=r.get("task"), actual_tool=actual, answer=advice.get("answer"),
                         passed=correct, result=r))
        print(rows[-1]["id"], actual, correct, flush=True)
    dest = Path("/out/selection.json")
    dest.write_text(dump_json(dict(passed=sum(row["passed"] for row in rows), rows=rows))+"\n", encoding="utf8")
    print(json.loads(dest.read_text(encoding="utf8"))["passed"], "/", len(CASES))


if __name__ == "__main__":
    main()
