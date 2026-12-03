#!/bin/bash
# "Open like an app": start Docker + containers + services + daemon, open the Electron window,
# and when the window is closed stop everything again. Used by "HumanLayer Local.app" (see make-app.sh).
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$HOME/.bun/bin:/usr/bin:/bin:/usr/sbin:/sbin"
REPO="$(cd "$(dirname "$0")/.." && pwd)"; cd "$REPO" || exit 1
mkdir -p "$HOME/.humanlayer/logs"; LOG="$HOME/.humanlayer/logs/app-launcher.log"; PIDFILE="$HOME/.humanlayer/app.pid"
notify(){ osascript -e "display notification \"$1\" with title \"HumanLayer (local)\"" >/dev/null 2>&1; }

if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then   # already running: just bring the window forward
  osascript -e 'tell application "System Events" to set frontmost of (every process whose name is "Electron") to true' >/dev/null 2>&1
  exit 0
fi
echo $$ > "$PIDFILE"
[ -f "$LOG" ] && mv "$LOG" "$LOG.prev"   # fresh log per run (readiness checks grep it)
exec >>"$LOG" 2>&1; echo "=== $(date) starting ==="
cleanup(){ echo "=== $(date) stopping ==="; "$REPO/selfhost/stop-stack.sh"; rm -f "$PIDFILE"; }
trap cleanup EXIT

notify "Starting… this takes about a minute."
if ! docker info >/dev/null 2>&1; then open -a Docker; for i in $(seq 1 90); do docker info >/dev/null 2>&1 && break; sleep 2; done; fi
docker info >/dev/null 2>&1 || { notify "Docker did not start."; exit 1; }
ids=$(docker ps -aq --filter name=devstk-main-); [ -n "$ids" ] && docker start $ids >/dev/null 2>&1
for i in $(seq 1 60); do docker exec devstk-main-postgres-1 pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done

for v in $(env | grep -oE '^(CLAUDE|ANTHROPIC|OPENAI)[A-Za-z0-9_]*'); do unset "$v"; done   # keep the daemon's Claude on the claude.ai login
unset ELECTRON_RUN_AS_NODE
# load .env into the environment (macOS bash 3.2 cannot `source <(...)`; this works everywhere)
_envtmp="$(mktemp)"; grep -E '^[A-Za-z_][A-Za-z0-9_]*=' .env > "$_envtmp"
while IFS= read -r _l; do _k="${_l%%=*}"; _v="${_l#*=}"; _v="${_v%\"}"; _v="${_v#\"}"; _v="${_v%\'}"; _v="${_v#\'}"; export "$_k=$_v"; done < "$_envtmp"
rm -f "$_envtmp"

bun scripts/ensure-devstack-caddy.ts &
bun --bun turbo run dev --filter @humanlayer/riptide-ui --filter @humanlayer/riptide-cloud --filter @humanlayer/riptide-api \
  --filter @humanlayer/riptide-electric-proxy --filter @humanlayer/riptide-daemon --env-mode=loose &

for i in $(seq 1 120); do   # wait for the UI to answer and the daemon to be ready
  c=$(curl -sk -o /dev/null -w '%{http_code}' https://app.main.localhost/ 2>/dev/null)
  [ "$c" = "200" ] && grep -q '"type":"daemon_ready"' "$LOG" && break; sleep 2
done
( cd apps/riptide-electron && bun run build:main >/dev/null 2>&1 )
echo "launcher env: renderer=[${RIPTIDE_ELECTRON_RENDERER_URL:-unset}] riptide_vars=$(env | grep -c '^RIPTIDE_')"
# pass the renderer URL explicitly: the Electron dev entry otherwise falls back to http://localhost:3000
cd apps/riptide-electron && env RIPTIDE_ELECTRON_RENDERER_URL="${RIPTIDE_ELECTRON_RENDERER_URL:-https://app.main.localhost}" ./node_modules/.bin/electron --remote-debugging-port=9222 .   # blocks until the window is closed
