"""Verify the production CLI with and without the loopback model. No mocks."""
import json
from pathlib import Path
import subprocess
import sys


def query(path, question, expected):
    cmd = [sys.executable, "-m", "credit_agent", "--demo", "--json"]
    if question:
        cmd.extend(["-q", question])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=85, check=False)
    if not proc.stdout:
        raise RuntimeError(proc.stderr)
    result = json.loads(proc.stdout)
    Path("/out", path + ".json").write_text(proc.stdout, encoding="utf8")
    print(path, proc.returncode, result["message"], result.get("advice"))
    assert proc.returncode == expected
    if path == "offline":
        assert result["error"]["code"] == "LLM_UNAVAILABLE"
        assert result["language"]["mode"] == "error" and not result["language"]["receipts"]
        assert not {"schedule", "projection", "advice", "audit"}.intersection(result)
        assert result["revision"] == 0
        return
    a, b = result["language"]["receipts"]
    assert result["llm_calls"] == 2 and result["language"]["mode"] == "local"
    assert a["phase"] == "route" and b["phase"] == "review"
    assert a["response_id"] != b["response_id"]
    assert b["output"]["tool"] == result["advice"]["tool"]
    assert any(t["event"] == "tool_call" and t["message"] == result["advice"]["tool"]
               for t in result["trace"])
    return result


if __name__ == "__main__":
    if sys.argv[1:] == ["offline"]:
        query("offline", None, 2)
    else:
        demo = query("demo", None, 0)
        assert int(demo["schedule"]["credits"]) == 18
        r = query("replan", "規劃 24 學分，避開週一上午，保留 U2287", 0)
        assert r["replanning"]["status"] == "recovered" and int(r["schedule"]["credits"]) == 24
        assert "U2287" in [c["section_id"] for c in r["schedule"]["classes"]]
        r = query("conflict", "驗證 U2287、U3270 是否衝堂", 2)
        assert r["status"] == "blocked_schedule" and "projection" not in r
        assert "TIME_CONFLICT" in {i["code"] for i in r["schedule"]["issues"]}
        assert r["advice"]["tool"] in ("conflict_reason", "next_fix")
