#!/usr/bin/env bash
# Gemini and ChatGPT in the console, with Google's and OpenAI's own programs as install/pins.lock pins them
# (docs/ADR/K017). They talk to stand-in servers (standin_models.py), so it needs no account and uses nobody's
# allowance. Run it when a pin of theirs moves, or when kit/agent-bridge.py changes. Needs docker; about five
# minutes for each agent, the first time also two downloads (kept in ~/.cache/opsbox-agents).
#   tools/check-agents.sh [gemini|chatgpt] [parts...]      parts: relay, or see tools/test_agent_bridge.py
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
case "${1:-}" in gemini|chatgpt) which=$1; shift ;; "") which="gemini chatgpt" ;; *) sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;; esac
. "$repo/install/pins.sh"; . "$repo/kit/agents.sh"
D() { if docker info >/dev/null 2>&1; then docker "$@"; else sudo docker "$@"; fi; }
cache=${XDG_CACHE_HOME:-$HOME/.cache}/opsbox-agents; mkdir -p "$cache"
name=opsbox-agents-check-$$
trap 'D rm -f "$name" >/dev/null 2>&1 || true' EXIT
for a in $which; do
  agent_facts "$a"
  v=$(pin "$AI_PIN" version); dir=$cache/$AI_CMD-$v
  if [ ! -d "$dir" ]; then
    echo "==> $AI_PROG $v, from $AI_MAKER"
    rm -rf "${dir:?}.new"; mkdir "$dir.new"
    fetch_pinned "$AI_PIN" "$dir.new/a.tar.gz"; tar -xzf "$dir.new/a.tar.gz" -C "$dir.new" --no-same-owner; rm -f "$dir.new/a.tar.gz"
    mv "$dir.new" "$dir"
  fi
  case "$a" in gemini) prog=antigravity ;; chatgpt) prog=bin/codex ;; esac
  echo "==> $AI_LABEL: chats, steps, stopping, coming back, errors, helpers, the log and the guard"
  D rm -f "$name" >/dev/null 2>&1 || true
  # (docker's own rules forbid Codex's sandbox its namespaces)
  D run -d --init --name "$name" -e STANDIN_LOG=/tmp/standin.log --memory 3g --cpus 3 --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
    -v "$dir:/opt/agent:ro" -v "$repo/kit:/k:ro" -v "$repo/tools:/t:ro" "$(pin image-python image)" \
    sh -c "ln -s /opt/agent/$prog /usr/local/bin/$AI_CMD; [ -e /usr/bin/python3 ] || ln -s \$(command -v python3) /usr/bin/python3; exec python3 /t/standin_models.py 8099" >/dev/null
  D exec "$name" sh -c 'apt-get update -qq && apt-get install -y -qq tmux git procps bubblewrap zstd >/dev/null 2>&1'
  [ "$*" = relay ] || D exec "$name" timeout 900 python3 /t/test_agent_bridge.py /k "$a" "$@"
  [ "$#" = 0 ] || [ "$*" = relay ] || continue
  echo "==> $AI_LABEL: the relay that holds its sign-in"
  D exec "$name" timeout 600 python3 /t/test_agent_relay.py /k "$a"
done
