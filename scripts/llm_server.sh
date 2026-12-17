#!/usr/bin/env bash
# Ubuntu x86_64 / WSL2. The model only listens on the shared loopback.
set -euo pipefail
cd "$(dirname "$0")/.."
dir="$(realpath "${MODEL_DIR:-../llm-local}")"
mkdir -p "$dir"
cd "$dir"
download() {
  local dest="$1" sha="$2" url="$3"
  if [[ ! -f "$dest" ]]; then
    curl -fL --retry 4 -C - -o "$dest.part" "$url"
    echo "$sha  $dest.part" | sha256sum -c -
    mv "$dest.part" "$dest"
  else
    echo "$sha  $dest" | sha256sum -c -
  fi
}
model=Qwen3-4B-Q4_K_M.gguf
download "$model" 7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5 \
  "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/bc640142c66e1fdd12af0bd68f40445458f3869b/$model"
download llama.tar.gz b4cf70ee8598335b5b22c8a6b31f83470a2504095180a5bd9793ed9aa655443d \
  https://github.com/ggml-org/llama.cpp/releases/download/b13263/llama-b13263-bin-ubuntu-x64.tar.gz
if podman container exists ntpu-qwen-local; then
  test "$(podman inspect --format '{{.State.Running}}' ntpu-qwen-local)" = true || podman start ntpu-qwen-local
else
mkdir -p runtime
tar -xzf llama.tar.gz -C runtime --strip-components=1
gomp="$(realpath /usr/lib/x86_64-linux-gnu/libgomp.so.1)"
podman run -d --name ntpu-qwen-local -p 127.0.0.1:8504:8501 \
  -v "$dir/runtime:/rt:ro" -v "$dir/$model:/model.gguf:ro" \
  -v "$gomp:/rt/libgomp.so.1:ro" -e LD_LIBRARY_PATH=/rt \
  docker.io/library/python:3.12-slim /rt/llama-server -m /model.gguf \
  --alias qwen3-4b-local --host 127.0.0.1 --port 11435 -c 4096 -t 8 -np 1 \
  -ngl 0 --reasoning off --jinja --log-disable
fi
for n in {1..180}; do
  if podman exec ntpu-qwen-local python -c 'import urllib.request as u; u.urlopen("http://127.0.0.1:11435/health",timeout=1)' 2>/dev/null; then
    podman exec ntpu-qwen-local python -c '
import urllib.request as u, json, hashlib
models = json.load(u.urlopen("http://127.0.0.1:11435/v1/models", timeout=5))["data"]
assert models[0]["id"] == "qwen3-4b-local"
with open("/model.gguf", "rb") as f:
    digest = hashlib.file_digest(f, "sha256").hexdigest()
assert digest == "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"
print("Qwen3-4B ready", models[0]["id"], digest)'
    exit 0
  fi
  sleep 1
done
echo 'Model startup failed. Check podman logs ntpu-qwen-local.' >&2
exit 1
