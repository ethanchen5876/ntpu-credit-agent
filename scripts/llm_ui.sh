#!/usr/bin/env bash
set -euo pipefail
podman run -d --name ntpu-credit-agent-llm --network container:ntpu-qwen-local \
  -e AGENT_LLM=1 -v ntpu-credit-agent-llm-state:/state localhost/ntpu-credit-agent:1.1-llm
