#!/bin/bash
# Start the whole local HumanLayer stack + Electron desktop app from a CLEAN environment.
# Run from Terminal.app (NOT from inside a Claude Code / Codex session): the daemon would inherit
# CLAUDE*/ANTHROPIC*/OPENAI* variables and Claude Code would report "needs you to sign in".
cd "$(dirname "$0")/.." || exit 1

# 1) Docker Desktop up?
if ! docker info >/dev/null 2>&1; then
  echo "Starting Docker Desktop..."; open -a Docker
  for i in $(seq 1 90); do docker info >/dev/null 2>&1 && break; sleep 2; done
fi
docker info >/dev/null 2>&1 || { echo "Docker is not running"; exit 1; }

# 2) Start the stack's containers (no-op if already running; data lives in named volumes)
ids=$(docker ps -aq --filter name=devstk-main-)
if [ -n "$ids" ]; then docker start $ids >/dev/null 2>&1; else
  echo "No devstk-main containers found - run first: bun --bun run devstack sync --compose"; exit 1; fi
for i in $(seq 1 60); do docker exec devstk-main-postgres-1 pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done

# 3) Clean env + .env, then the app
for v in $(env | grep -oE '^(CLAUDE|ANTHROPIC|OPENAI)[A-Za-z0-9_]*'); do unset "$v"; done
# load .env into the environment (macOS bash 3.2 cannot `source <(...)`; this works everywhere)
_envtmp="$(mktemp)"; grep -E '^[A-Za-z_][A-Za-z0-9_]*=' .env > "$_envtmp"
while IFS= read -r _l; do _k="${_l%%=*}"; _v="${_l#*=}"; _v="${_v%\"}"; _v="${_v#\"}"; _v="${_v%\'}"; _v="${_v#\'}"; export "$_k=$_v"; done < "$_envtmp"
rm -f "$_envtmp"
exec bun --bun run riptide:electron
