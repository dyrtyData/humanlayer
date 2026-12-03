#!/bin/bash
# Start the whole local HumanLayer stack + Electron desktop app from a CLEAN environment.
# Run from Terminal.app (NOT from inside a Claude Code / Codex session): the daemon would inherit
# CLAUDE*/ANTHROPIC*/OPENAI* variables and Claude Code would report "needs you to sign in".
cd "$(dirname "$0")/.." || exit 1
for v in $(env | grep -oE '^(CLAUDE|ANTHROPIC|OPENAI)[A-Za-z0-9_]*'); do unset "$v"; done
set -a; source <(grep -E '^[A-Za-z_][A-Za-z0-9_]*=' .env); set +a
exec bun --bun run riptide:electron
