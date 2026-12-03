#!/bin/bash
# Pull, then commit+push ONLY <repo>/.humanlayer/tasks for each repo listed in
# ~/.humanlayer/artifact-repos.txt (one path per line, '#' comments allowed).
# Dry run by default; pass --apply to really commit/push. Private repos only!
APPLY=0; [ "$1" = "--apply" ] && APPLY=1
LIST="${HL_ARTIFACT_REPOS:-$HOME/.humanlayer/artifact-repos.txt}"
[ -f "$LIST" ] || { echo "no $LIST"; exit 1; }
while IFS= read -r repo; do
  case "$repo" in ''|\#*) continue;; esac
  repo="${repo/#\~/$HOME}"
  [ -d "$repo/.git" ] || { echo "skip (not a repo): $repo"; continue; }
  cd "$repo" || continue
  vis=$(gh repo view --json visibility -q .visibility 2>/dev/null)
  [ "$vis" = "PRIVATE" ] || { echo "skip (not confirmed PRIVATE: '${vis:-unknown}'): $repo"; continue; }
  echo "== $repo"
  if [ $APPLY = 1 ]; then
    git pull --rebase --autostash -q 2>&1 | tail -2
    git add .humanlayer/tasks 2>/dev/null
    git reset -q -- '.humanlayer/tasks/**/.DS_Store' 2>/dev/null
    if git diff --cached --quiet -- .humanlayer/tasks; then echo "  nothing to commit"
    else git commit -q -m "Sync HumanLayer task artifacts" -- .humanlayer/tasks && git push -q 2>&1 | tail -2 && echo "  pushed"; fi
  else
    git fetch -q 2>&1 | tail -1
    echo "  behind: $(git rev-list --count HEAD..@{u} 2>/dev/null)  local artifact changes: $(git status --short .humanlayer/tasks | wc -l | tr -d ' ')"
  fi
done < "$LIST"
