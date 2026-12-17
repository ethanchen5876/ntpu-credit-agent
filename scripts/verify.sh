#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
image=localhost/ntpu-credit-agent:1.2-llm
out="${1:-replay}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
run=(podman run --rm --network none --env AGENT_STATE_DB=)
{
  podman --version
  uname -m
  grep '^PRETTY_NAME=' /etc/os-release
  podman image inspect --format '{{.Id}}' "$image"
  "${run[@]}" "$image" python -V
  "${run[@]}" "$image" python -m pip check
  "${run[@]}" "$image" python -m pip freeze
} > "$out/environment.txt"
"${run[@]}" "$image" python -m unittest discover -s tests -v 2>&1 | tee "$out/unittest.txt"
"${run[@]}" -v "$out:/evidence" "$image" python -m scripts.run_cases --out /evidence/legacy
"${run[@]}" -v "$out:/evidence" "$image" python -m scripts.final_cases --out /evidence
"${run[@]}" -v "$PWD/experiments:/cases:ro" -v "$out:/evidence" -e PYTHONPATH=/app "$image" \
  python /cases/run_cases.py --variant enhanced --out /evidence
"${run[@]}" -v "$PWD/experiments:/cases:ro" -e PYTHONPATH=/app "$image" \
  python /cases/sweep.py > "$out/sweep.json"
"${run[@]}" -v "$out:/out" "$image" python -m scripts.live_check offline
live=(podman run --rm --network container:ntpu-qwen-local -e AGENT_STATE_DB= -v "$out:/out" "$image")
"${live[@]}" python -m scripts.live_check
"${live[@]}" python -m scripts.llm_smoke > "$out/ui.jsonl"
test "$(wc -l < "$out/ui.jsonl")" -eq 9
bash scripts/check_restart.sh "$image" | tee "$out/restart.txt"
echo "PASS all checks. Evidence saved to $out"
