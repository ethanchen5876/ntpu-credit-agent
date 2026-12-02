#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
output_dir="${1:-$project_dir/replay}"
mkdir -p -- "$output_dir"
output_dir="$(cd -- "$output_dir" && pwd)"

baseline_image="localhost/ntpu-credit-agent:a2-baseline"
enhanced_image="localhost/ntpu-credit-agent:0.3"
container_args=(--rm --network none --env AGENT_LLM=0 --env AGENT_STATE_DB= --env PYTHONPATH=/app
    --volume "$project_dir/experiments:/experiments:ro" --volume "$output_dir:/evidence")

podman run "${container_args[@]}" "$baseline_image" \
    python /experiments/run_cases.py --variant baseline --out /evidence
podman run "${container_args[@]}" "$enhanced_image" \
    python /experiments/run_cases.py --variant enhanced --out /evidence
podman run "${container_args[@]}" "$enhanced_image" \
    python /experiments/compare.py --results /evidence
