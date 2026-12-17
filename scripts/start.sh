#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
image=localhost/ntpu-credit-agent:1.2-llm
podman build --layers -t "$image" .
bash scripts/llm_server.sh
bash scripts/llm_ui.sh
podman exec -e AGENT_STATE_DB= ntpu-credit-agent-llm python -m credit_agent --demo
