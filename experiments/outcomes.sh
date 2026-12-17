#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
out="${OUT:-replay}"
test -f "$out/language.json" && test -f "$out/comparison.json" || {
  echo 'Run scripts/language.sh and scripts/replay_experiment.sh first.' >&2
  exit 1
}
podman run --rm --network none -e AGENT_STATE_DB= -e PYTHONPATH=/app \
  -v "$PWD/experiments:/cases:ro" -v "$(realpath "$out"):/out" \
  localhost/ntpu-credit-agent:a2-baseline python /cases/schedule_outcomes.py
