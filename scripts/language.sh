#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
out="${OUT:-replay}"
mkdir -p "$out"
out="$(realpath "$out")"
podman run --rm --network container:ntpu-qwen-local \
  -e AGENT_STATE_DB= -e PYTHONPATH=/app -v "$PWD/experiments:/cases:ro" \
  -v "$out:/out" localhost/ntpu-credit-agent:1.2-llm \
  python /cases/language.py --out /out/language.json "$@"
