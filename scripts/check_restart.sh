#!/usr/bin/env bash
# Disposable Streamlit instance. Only the container and volume created here are cleaned up.
set -euo pipefail
image="${1:-localhost/ntpu-credit-agent:1.2-llm}"
volume="$(podman volume create)"
id=""
cleanup() {
  if [[ -n "$id" ]]; then
    podman stop -t 5 "$id" >/dev/null
    podman rm "$id" >/dev/null
  fi
  podman volume rm "$volume" >/dev/null
}
trap cleanup EXIT
id="$(podman run -d --network container:ntpu-qwen-local -v "$volume:/state" "$image" python -m streamlit run app.py --server.address=127.0.0.1 --server.port=8519)"

ready() {
  podman exec "$id" python -c '
import time, urllib.request
for _ in range(40):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8519/_stcore/health", timeout=1) as res:
            if res.read().strip() == b"ok":
                print("Streamlit health = ok")
                break
    except OSError:
        pass
    time.sleep(.25)
else:
    raise RuntimeError("Streamlit was not ready")'
}

ready
podman exec "$id" python -m credit_agent --demo >/dev/null
summary() {
  podman exec "$id" python -c '
import sqlite3, json, os
conn = sqlite3.connect(os.environ["AGENT_STATE_DB"])
rows = conn.execute("select run_id,summary from agent_runs").fetchall()
assert len(rows) == 1
key, raw = rows[0]
s = json.loads(raw)
assert key == s["run_id"] and s["status"] == "ok" and s["llm_calls"] == 2
assert set(s) == set("run_id created_at rule_version term input_sha256 status elapsed_ms llm_calls task revision error_code agent_version".split())
print(key)'
}
before="$(summary)"
podman restart -t 5 "$id" >/dev/null
ready
after="$(summary)"
test "$before" = "$after"
echo "PASS single SQLite summary survived restart with the same run_id and 12 allowed keys"
podman exec "$id" python -c '
from credit_agent.agent import Agent,Session
from credit_agent.data import DATA_DIR,Profile,import_offerings
a = Agent()
s = Session(Profile(department=a.rules.department,admission_year=114,version=a.rules.version))
assert not s.recent and s.revision == 0
assert len(import_offerings(a.public_offerings,a.rules,a.snapshot.term)) == 48
r = a.run(s, "規劃 20 學分", (DATA_DIR / "demo_transcript.csv").read_bytes())
assert r["llm_calls"] == len(r["language"]["receipts"]) == 2
assert (r["audit"]["total"],r["schedule"]["credits"],r["projection"]["total"]) == (40,20,60)
print("PASS clean session, 48 sections, 40 current, 20 scheduled, 60 projected")'
