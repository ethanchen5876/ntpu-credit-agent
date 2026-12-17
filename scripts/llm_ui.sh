#!/usr/bin/env bash
set -euo pipefail
name=ntpu-credit-agent-llm
image=localhost/ntpu-credit-agent:1.2-llm
if podman container exists "$name"; then
  if [[ "$(podman inspect -f '{{.Image}}' "$name")" != "$(podman image inspect -f '{{.Id}}' "$image")" ]]; then
    echo "Different UI image. See README upgrade instructions." >&2
    exit 2
  fi
  test "$(podman inspect -f '{{.State.Running}}' "$name")" = true || podman start "$name"
else
  podman run -d --name "$name" --network container:ntpu-qwen-local \
    -v ntpu-credit-agent-llm-state:/state "$image"
fi
for t in {1..60}; do
  if curl --max-time 2 -fs http://127.0.0.1:8504/_stcore/health | grep -q ok; then
    echo "http://localhost:8504"
    exit 0
  fi
  sleep 1
done
exit 1
