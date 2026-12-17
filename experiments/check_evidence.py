"""Offline consistency check for saved local inference runs. Standard library only."""
import json
from hashlib import sha256
from pathlib import Path
import sys

root = Path(__file__).resolve().parent
out = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "results"


def read(name):
    return json.loads((out / name).read_text(encoding="utf8"))


seen = set()


def evidence(result, count):
    meta = result["language"]
    assert meta["model"] == "qwen3-4b-local" and meta["mode"] == "local"
    receipts = meta["receipts"]
    assert [v["phase"] for v in receipts] == ["route", "review"][:count]
    for v in receipts:
        assert v["response_id"] and v["response_id"] not in seen
        seen.add(v["response_id"])
        assert v["completion_tokens"] > 0 and v["prompt_tokens"] > 0
    if count == 2:
        tool = receipts[-1]["output"]["tool"]
        assert tool == result["advice"]["tool"]
        if "trace" in result:
            trace = result["trace"]
            choice = next(t for t in trace if t["event"] == "llm_call" and t["phase"] == "review")
            assert tool in choice["tools"]
            assert any(t["event"] == "tool_call" and t["message"] == tool and t["step"] > choice["step"]
                       for t in trace)


lang = read("language.json")
assert lang["complete"] and [v["case"] for v in lang["rows"]] == json.loads(
    (root / "language_cases.json").read_text(encoding="utf8"))
source = root.parent / "credit_agent"
data = root.parent / "data"
if source.exists() and data.exists():
    paths = [root / "language_cases.json", root / "language.py", *sorted(source.glob("*.py"), key=lambda p: p.name),
             *sorted((p for p in data.iterdir() if p.is_file()), key=lambda p: p.name)]
    assert sha256(b"".join(p.read_bytes() for p in paths)).hexdigest() == lang["sha256"]
for item in lang["rows"]:
    live = item["hybrid"]
    assert item["rules"]["calls"] == 0 and live["calls"] == (1 if live["status"] == "needs_action" else 2)
    evidence(live, live["calls"])
assert len(seen) == lang["summary"]["hybrid"]["calls"]
for v in ("rules", "hybrid"):
    print(v, sum(row[v]["passed"] for row in lang["rows"]), "/", len(lang["rows"]))
    assert sum(row[v]["passed"] for row in lang["rows"]) == lang["summary"][v]["passed"]
d = read("selection.json")
assert len(d["rows"]) == 12 and d["passed"] == sum(row["passed"] for row in d["rows"])
for row in d["rows"]:
    evidence(row["result"], 2)
print("selection", d["passed"], "/ 12", "mismatches", [v["id"] for v in d["rows"] if not v["passed"]])
for name in ("demo", "replan", "conflict"):
    evidence(read(name+".json"), 2)
offline = read("offline.json")
assert offline["error"]["code"] == "LLM_UNAVAILABLE" and "schedule" not in offline
ui = [json.loads(line) for line in (out / "ui.jsonl").read_text(encoding="utf8").splitlines()]
assert [int(r["schedule"]["credits"]) for r in ui] == [18, 20, 16, 20, 20, 16, 20, 20, 20]
for row in ui:
    evidence(row, 2)
print("PASS evidence consistency", len(seen), "distinct inference receipts")
