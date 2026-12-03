#!/bin/bash
# Stop the local HumanLayer stack (app processes + containers). Data volumes are kept.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$HOME/.bun/bin:/usr/bin:/bin:/usr/sbin:/sbin"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
pkill -TERM -f 'turbo run dev' 2>/dev/null; sleep 4
# kill anything still running from inside the repo (bun/node/electron), found by command path or working directory
for pid in $(pgrep -f 'bun|node|electron|vite|tsup' 2>/dev/null); do
  [ "$pid" = "$$" ] && continue
  cwd=$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')
  cmd=$(ps -o command= -p "$pid" 2>/dev/null)
  case "$cwd$cmd" in *"$REPO"*) kill "$pid" 2>/dev/null;; esac
done
sleep 2
for pid in $(pgrep -f 'bun|node|electron|vite' 2>/dev/null); do
  cwd=$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p'); cmd=$(ps -o command= -p "$pid" 2>/dev/null)
  case "$cwd$cmd" in *"$REPO"*) kill -9 "$pid" 2>/dev/null;; esac
done
[ "$1" = "--keep-containers" ] || docker stop $(docker ps -q --filter name=devstk-main-) >/dev/null 2>&1
exit 0
