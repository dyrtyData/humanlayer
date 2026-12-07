# HumanLayer task export: {{TASK_NAME}}

This folder is a complete copy of the HumanLayer task **"{{TASK_NAME}}"**, exported from a local (self-hosted) HumanLayer on {{DATE}}. Follow the steps below to load it into **your own** local HumanLayer, so you see the same task, threads, artifacts, versions and comments in the app.

HumanLayer Cloud shut down on 2026-12-04, so an export like this is the only way to move a task to another machine.

## What is in here

| File / folder | Contents |
|---|---|
| `bundle.json` | What was exported, when, and the counts below. Also the original user/org ids and working directory, which the importer replaces with yours. |
| `task.json` | The task itself (name, slug, settings). |
| `sessions.json` | The {{N_SESSIONS}} sessions (threads). |
| `events/<session-id>.json` | The full conversation of each session ({{N_EVENTS}} events: messages, tool calls, results). |
| `artifacts.json` | The {{N_ARTIFACTS}} task artifacts (current version). |
| `artifact_versions.json` | The {{N_VERSIONS}} earlier versions of those artifacts (the app's version history). |
| `artifact_comments.json` | The {{N_COMMENTS}} review comments on the artifacts. |
| `files/` | Binary artifacts (images, PDFs) by artifact id ({{N_FILES}} files). |

The exporter ran a secret scan (API keys, tokens, private keys) before sharing. The bundle still contains the **full conversations**, so keep the repo private.

## Before you start

You need a working local HumanLayer first. The full guide is the runbook in the fork:
**https://github.com/dyrtyData/humanlayer/blob/local-selfhost-fixes/SELFHOST-LOCAL.md**

In short (details and troubleshooting are in the runbook):

1. Install **Docker Desktop**, **Bun** and **git**. Use Terminal.app for the commands below.
2. Clone the fork and switch to the branch:
   ```bash
   git clone https://github.com/dyrtyData/humanlayer.git ~/humanlayer
   cd ~/humanlayer && git checkout local-selfhost-fixes && bun install
   ```
3. Create **your own** free **WorkOS** staging project (https://workos.com) and fill in your `.env` with *your* keys. Do not ask the exporter for theirs: the WorkOS API key is an admin secret, and sharing it would not connect your two machines anyway.
   ```bash
   cp .env.example .env    # then fill in the values the comments ask for (runbook sections 2 and 9)
   ```
4. Start the stack and sign in once (runbook sections 3 to 5, and 9). You are ready when the HumanLayer window opens and shows your (empty) task list.
5. Clone this repo where you want to work on it, for example:
   ```bash
   git clone {{REPO_URL}} ~/Developer/{{REPO_NAME}}
   ```

Keep the HumanLayer stack **running** for the next steps (the containers must be up; the window can be open).

## Import the task (one command)

From the HumanLayer fork folder:

```bash
cd ~/humanlayer
python3 selfhost/import-task.py ~/Developer/{{REPO_NAME}}/{{BUNDLE_DIR}} \
  --workdir ~/Developer/{{REPO_NAME}}
```

`--workdir` must be the absolute path of **your** clone of the repo. The task and its sessions were run in `{{SRC_WORKDIR}}` on the exporting machine; the importer swaps that path for yours, so new sessions start in your clone.

The output should end with `access ok` and `done. Reload the HumanLayer window (Cmd+R).` (A session that was an empty, never-sent draft is skipped, so the importer may report one session fewer than the table above.)

Then press **Cmd+R** in the HumanLayer window. The task appears under "Other tasks" with its threads and artifacts.

### What the importer does
- Replaces the exporter's organization, user and host ids with yours (it reads them from your `.env` and `~/.humanlayer/riptide/host_id_main`).
- Keeps every other id, so running it again is safe: rows that already exist are skipped.
- Gives your organization access to the task. Without that, the app hides the task.
- Uploads any binary artifacts to your local file storage (MinIO).
- Detaches the task from the exporter's project/team, which don't exist on your machine.

## Check that it worked

- The task "{{TASK_NAME}}" is in the sidebar.
- Opening a session shows the whole conversation.
- The Artifacts panel lists the documents; the version picker shows older versions; comments show on the artifacts.
- In a terminal: `selfhost/hl-thread <session-id>` (from the fork) prints a session as Markdown.

## Keep working on it together

1. **Continue the work:** start a **new** session in the task. Imported sessions are read-only history: the agent's own transcript files are not part of the export, so they can't be resumed. To give the new session the old context, export a thread as Markdown and point the agent at it:
   ```bash
   selfhost/hl-thread <session-id> --out ~/Developer/{{REPO_NAME}}/threads/<name>.md
   ```
2. **Share artifacts both ways through git.** Run this once in your clone (from the fork folder):
   ```bash
   selfhost/hl-artifacts install-hooks ~/Developer/{{REPO_NAME}}
   ```
   Then `git commit` copies the app's artifacts into the repo folder, and `git pull` loads other people's changes into your app (reload the window). A file changed on both sides is not overwritten (`CHANGED ON BOTH SIDES`; choose with `--force`). `selfhost/hl-artifacts status <repo>` shows what differs. `git pull --rebase` does not run the hook: run `selfhost/hl-artifacts import <repo>` after it. This needs a `.hl-artifacts.json` in the repo (`{"dir": "planning", "taskSlug": "{{SLUG}}"}`).
3. **New threads from the other person:** threads don't travel through git. Re-export (`python3 selfhost/export-task.py {{SLUG}} <repo>/{{BUNDLE_DIR}}`), commit, and the other person re-runs the import command above: new sessions and events are added, existing ones are kept as they are.

## Known limitations

- **Comments and history show you as the author.** The importer maps the exporter's user to you. Conversation messages keep the original author's display name.
- **Re-importing doesn't update existing rows.** An artifact that already exists keeps its content on re-import; use `hl-artifacts` for artifact content.
- **Imported sessions can't be resumed.**
- **Projects, teams, Linear/GitHub links** are not included; the task is placed under "Other tasks".

## Troubleshooting

| Problem | Fix |
|---|---|
| `could not detect HL_USER / HL_ORG / HL_HOST` | Your `.env` lacks `RIPTIDE_DAEMON_USER_ID` / `RIPTIDE_DAEMON_ORGANIZATION_ID`, or the daemon has never started (no `~/.humanlayer/riptide/host_id_main`). Finish the runbook setup and open the app once. |
| `Error: No such container: devstk-main-postgres-1` | The stack isn't running, or has another name. Start it, or set `HL_PG_CONTAINER` and `HL_MINIO_CONTAINER` to your container names (`docker ps`). |
| Import ran but the task isn't in the app | Reload the window (Cmd+R). Check that `access ok` was printed. |
| New sessions start in the wrong folder | You left out `--workdir` or gave a wrong path. Run the import again with the right `--workdir`, or pick the working directory when starting a session. |
| The app freezes when working in artifacts | Fixed on the fork's branch (runbook section 23); pull the latest `local-selfhost-fixes`. |

## For the exporter: refresh this folder

```bash
cd ~/.humanlayer/humanlayer
python3 selfhost/export-task.py {{SLUG}} <path-to-your-clone>/{{BUNDLE_DIR}}
```
The export overwrites the data files but keeps this README.
