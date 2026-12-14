#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p replay
podman run --rm --network container:ntpu-qwen-local \
  -e AGENT_STATE_DB= -e PYTHONPATH=/app -v "$PWD/experiments:/cases:ro" \
  -v "$PWD/replay:/out" localhost/ntpu-credit-agent:1.1-llm \
  python /cases/language.py --out /out/language.json "$@"
