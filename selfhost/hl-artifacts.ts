#!/usr/bin/env bun
/**
 * hl-artifacts: keep a HumanLayer task's artifacts and a plain-file copy inside a git repo in sync.
 *
 *   hl-artifacts status  <repo>            what differs between the app (database) and the repo copy
 *   hl-artifacts export  <repo> [--force]  app -> repo copy   (run before `git commit`)
 *   hl-artifacts import  <repo> [--force]  repo copy -> app   (run after `git pull`)
 *   hl-artifacts install-hooks <repo>      pre-commit runs export, post-merge/post-checkout run import
 *
 * Why: <repo>/.humanlayer/tasks/<slug> is a symlink into ~/.humanlayer/riptide/artifacts/<task-id>, which git
 * cannot share, and the app only shows artifacts that are in its database (it does not watch files).
 *
 * Config (committed, shared): <repo>/.hl-artifacts.json  {"dir": "planning", "taskSlug": "<task slug>"}
 * Task resolution: --task <id|slug>  >  the single symlink in <repo>/.humanlayer/tasks/  >  taskSlug in config.
 * Conflicts: per-machine state (~/.humanlayer/artifact-sync-state.json) remembers the last synced hash of every
 * file. A file changed on BOTH sides since the last sync is reported and skipped unless --force.
 * Deletions are never propagated; they are only reported.
 * Text files (.md .mdx .txt .json .jsonl) are stored in Postgres like the daemon does (ohash content hash,
 * gray-matter frontmatter, previous content kept in artifact_versions); other files go to MinIO (storage_type s3).
 */
import { SQL, S3Client } from 'bun'
import { createHash } from 'node:crypto'
import { existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, readlinkSync, statSync, writeFileSync, chmodSync } from 'node:fs'
import { homedir } from 'node:os'
import { basename, dirname, join, relative, resolve } from 'node:path'

const ROOT = resolve(import.meta.dir, '..')
// reuse the daemon's own libraries so hashes and frontmatter match what the app writes
const DAEMON_DIR = join(ROOT, 'apps/riptide-daemon')
const matter = (await import(Bun.resolveSync('gray-matter', DAEMON_DIR))).default
const { hash: ohash } = await import(Bun.resolveSync('ohash', DAEMON_DIR))

const TEXT = /\.(md|mdx|txt|json|jsonl)$/i
const MIME: Record<string, string> = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', webp: 'image/webp', svg: 'image/svg+xml', pdf: 'application/pdf', html: 'text/html', htm: 'text/html', css: 'text/css', js: 'text/javascript', csv: 'text/csv' }
const SKIP = (rel: string) => rel.split('/').some((p) => p === '.DS_Store' || p === '.trash' || p.startsWith('.git'))

function env(): Record<string, string> {
	const out: Record<string, string> = {}
	for (const line of readFileSync(join(ROOT, '.env'), 'utf8').split('\n')) {
		const m = line.match(/^([A-Za-z_][A-Za-z0-9_]*)=(.*)$/)
		if (m) out[m[1]] = m[2].replace(/^["']|["']$/g, '')
	}
	return out
}
const E = env()
const ORG = process.env.HL_ORG || E.RIPTIDE_DAEMON_ORGANIZATION_ID
const USER = process.env.HL_USER || E.RIPTIDE_DAEMON_USER_ID
if (!ORG || !USER) die('RIPTIDE_DAEMON_ORGANIZATION_ID / RIPTIDE_DAEMON_USER_ID missing in .env')

function die(msg: string): never {
	console.error('hl-artifacts: ' + msg)
	process.exit(1)
}
const sha = (b: Uint8Array | string) => createHash('sha256').update(b).digest('hex')

// ---------- args ----------
const [cmd, repoArg, ...rest] = process.argv.slice(2)
const FORCE = rest.includes('--force')
const taskArg = rest.includes('--task') ? rest[rest.indexOf('--task') + 1] : undefined
if (!cmd || !repoArg || !['status', 'export', 'import', 'install-hooks'].includes(cmd)) {
	console.log(readFileSync(import.meta.path, 'utf8').split('*/')[0].replace('/**', '').replace(/^ \* ?/gm, ''))
	process.exit(cmd ? 1 : 0)
}
const REPO = resolve(repoArg)
if (!existsSync(join(REPO, '.git'))) die(`${REPO} is not a git repository root`)
const cfgPath = join(REPO, '.hl-artifacts.json')
const cfg: { dir?: string; taskSlug?: string } = existsSync(cfgPath) ? JSON.parse(readFileSync(cfgPath, 'utf8')) : {}
const COPY_DIR = join(REPO, cfg.dir || 'humanlayer-artifacts')

if (cmd === 'install-hooks') {
	const self = join(ROOT, 'selfhost/hl-artifacts')
	const hooks = join(REPO, '.git/hooks')
	const body = (sub: string, extra = '') => `#!/bin/sh
# installed by hl-artifacts: keep HumanLayer task artifacts and the repo copy in sync (never blocks git)
command -v docker >/dev/null 2>&1 && docker ps >/dev/null 2>&1 || { echo "hl-artifacts: stack not running, skipped ${sub}"; exit 0; }
"${self}" ${sub} "${REPO}" || echo "hl-artifacts: ${sub} reported problems (see above); git continues"
${extra}exit 0
`
	writeFileSync(join(hooks, 'pre-commit'), body('export', `git -C "${REPO}" add -- "${relative(REPO, COPY_DIR)}" 2>/dev/null\n`))
	writeFileSync(join(hooks, 'post-merge'), body('import'))
	writeFileSync(join(hooks, 'post-checkout'), body('import'))
	for (const h of ['pre-commit', 'post-merge', 'post-checkout']) chmodSync(join(hooks, h), 0o755)
	if (!existsSync(cfgPath)) writeFileSync(cfgPath, JSON.stringify({ dir: relative(REPO, COPY_DIR), taskSlug: cfg.taskSlug }, null, 2) + '\n')
	console.log(`hooks installed in ${hooks} (pre-commit: export + git add; post-merge, post-checkout: import)`)
	console.log(`copy folder: ${relative(REPO, COPY_DIR)}/   config: .hl-artifacts.json (commit it)`)
	const hp = Bun.spawnSync(['git', '-C', REPO, 'config', '--get', 'core.hooksPath']).stdout.toString().trim()
	if (hp)
		console.log(`WARNING: core.hooksPath is set (${hp}), so git ignores .git/hooks unless the hooks there hand off to them.\n` +
			`  Each of pre-commit and post-merge in ${hp} needs: repo_hook="$(git rev-parse --git-dir)/hooks/<name>"; [ -x "$repo_hook" ] && exec "$repo_hook" "$@"`)
	console.log('Note: `git pull --rebase` does not run post-merge; run `hl-artifacts import <repo>` yourself after a rebase pull.')
	process.exit(0)
}

// ---------- database / storage ----------
const db = new SQL(E.DATABASE_URL)
// talk to MinIO directly over http: the https endpoint in .env goes through Caddy's local CA, which bun does not trust
const S3_ENDPOINT = process.env.HL_S3_ENDPOINT || (E.DEVSTACK_MINIO_API_PORT ? `http://127.0.0.1:${E.DEVSTACK_MINIO_API_PORT}` : E.S3_ARTIFACTS_ENDPOINT)
const s3 = new S3Client({ endpoint: S3_ENDPOINT, bucket: E.S3_ARTIFACTS_BUCKET, accessKeyId: E.S3_ACCESS_KEY_ID, secretAccessKey: E.S3_SECRET_ACCESS_KEY })

async function resolveTask(): Promise<{ id: string; slug: string; owner: string }> {
	const find = async (key: string) => {
		const rows = await db`select id, slug, resource_owner_user_id from tasks where organization_id = ${ORG} and (id::text = ${key} or slug = ${key}) limit 2`
		if (rows.length === 1) return { id: rows[0].id, slug: rows[0].slug, owner: rows[0].resource_owner_user_id ?? USER }
		return undefined
	}
	if (taskArg) return (await find(taskArg)) ?? die(`task "${taskArg}" not found in this org`)
	const linkDir = join(REPO, '.humanlayer/tasks')
	if (existsSync(linkDir)) {
		const ids = readdirSync(linkDir)
			.map((n) => join(linkDir, n))
			.filter((p) => lstatSync(p).isSymbolicLink())
			.map((p) => basename(readlinkSync(p)))
		const found = (await Promise.all([...new Set(ids)].map(find))).filter(Boolean) as { id: string; slug: string; owner: string }[]
		if (cfg.taskSlug) {
			const match = found.find((t) => t.slug === cfg.taskSlug)
			if (match) return match
		}
		if (found.length === 1) return found[0]
		if (found.length > 1) die(`several tasks are linked in .humanlayer/tasks; pass --task <id|slug> (${found.map((t) => t.slug).join(', ')})`)
	}
	if (cfg.taskSlug) return (await find(cfg.taskSlug)) ?? die(`taskSlug "${cfg.taskSlug}" from .hl-artifacts.json not found; import the task or pass --task`)
	die('no task found: run a session for the task in this repo, add taskSlug to .hl-artifacts.json, or pass --task')
}

type Art = { id: string; file_name: string; storage_type: string; content: string; content_hash: string; s3_key: string | null }
async function dbArtifacts(taskId: string): Promise<Map<string, Art>> {
	const rows = await db`select id, file_name, storage_type, content, content_hash, s3_key from artifacts where task_id = ${taskId} and not is_deleted`
	return new Map(rows.filter((r: Art) => !SKIP(r.file_name)).map((r: Art) => [r.file_name, r]))
}
async function dbBytes(a: Art): Promise<Uint8Array> {
	if (a.storage_type !== 's3') return new TextEncoder().encode(a.content)
	return new Uint8Array(await s3.file(a.s3_key!).arrayBuffer())
}
function repoFiles(): Map<string, string> {
	const out = new Map<string, string>()
	const walk = (d: string) => {
		if (!existsSync(d)) return
		for (const n of readdirSync(d)) {
			const p = join(d, n)
			const rel = relative(COPY_DIR, p)
			if (SKIP(rel)) continue
			if (statSync(p).isDirectory()) walk(p)
			else out.set(rel, p)
		}
	}
	walk(COPY_DIR)
	return out
}

// ---------- per-machine sync state ----------
const STATE_PATH = join(homedir(), '.humanlayer/artifact-sync-state.json')
const state: Record<string, string> = existsSync(STATE_PATH) ? JSON.parse(readFileSync(STATE_PATH, 'utf8')) : {}
const key = (taskId: string, f: string) => `${REPO}::${taskId}::${f}`
const saveState = () => writeFileSync(STATE_PATH, JSON.stringify(state, null, 1))

// ---------- main ----------
const task = await resolveTask()
const arts = await dbArtifacts(task.id)
const files = repoFiles()
const names = [...new Set([...arts.keys(), ...files.keys()])].sort()
const storeDir = join(homedir(), '.humanlayer/riptide/artifacts', task.id)
console.log(`task: ${task.slug} (${task.id})\nrepo copy: ${relative(REPO, COPY_DIR) || '.'}/`)

let changed = 0
let conflicts = 0
for (const f of names) {
	const a = arts.get(f)
	const p = files.get(f)
	const dbHash = a ? sha(await dbBytes(a)) : undefined
	const fileBytes = p ? new Uint8Array(readFileSync(p)) : undefined
	const fileHash = fileBytes ? sha(fileBytes) : undefined
	const last = state[key(task.id, f)]
	if (dbHash && dbHash === fileHash) {
		state[key(task.id, f)] = dbHash
		continue
	}
	const appChanged = dbHash !== undefined && dbHash !== last
	const repoChanged = fileHash !== undefined && fileHash !== last
	const conflict = dbHash && fileHash && appChanged && repoChanged

	if (cmd === 'status') {
		const what = !fileHash ? 'only in app' : !dbHash ? 'only in repo copy' : conflict ? 'CHANGED ON BOTH SIDES' : appChanged ? 'newer in app' : 'newer in repo copy'
		console.log(`  ${what.padEnd(22)} ${f}`)
		changed++
		continue
	}
	if (cmd === 'export') {
		if (!dbHash) { console.log(`  not in app (kept)       ${f}`); continue }
		if (conflict && !FORCE) { console.log(`  CONFLICT, skipped       ${f}   (repo copy changed too: run import first, or --force)`); conflicts++; continue }
		mkdirSync(dirname(join(COPY_DIR, f)), { recursive: true })
		const bytes = await dbBytes(a!)
		writeFileSync(join(COPY_DIR, f), bytes)
		state[key(task.id, f)] = dbHash
		console.log(`  exported                ${f}`)
		changed++
	}
	if (cmd === 'import') {
		if (!fileHash) { console.log(`  not in repo copy (kept) ${f}`); continue }
		if (conflict && !FORCE) { console.log(`  CONFLICT, skipped       ${f}   (changed in the app too: export first, or --force)`); conflicts++; continue }
		if (TEXT.test(f)) {
			const content = new TextDecoder().decode(fileBytes!).replaceAll('\u0000', '')
			let fm: Record<string, unknown> = {}
			try { fm = matter(content).data } catch {}
			const h = ohash(content)
			await db.begin(async (tx) => {
				if (a) {
					const [{ max }] = await tx`select coalesce(max(version_number), 0) as max from artifact_versions where artifact_id = ${a.id}`
					await tx`insert into artifact_versions (artifact_id, task_id, task_slug, resource_owner_user_id, organization_id, content, content_hash, created_by, version_number)
						values (${a.id}, ${task.id}, ${task.slug}, ${task.owner}, ${ORG}, ${a.content ?? ''}, ${a.content_hash ?? ''}, ${USER}, ${Number(max) + 1})`
					await tx`update artifacts set content = ${content}, content_hash = ${h}, frontmatter = ${fm}, task_slug = ${task.slug},
						last_updated_at = ${Date.now()}, is_deleted = false, storage_type = 'postgres', s3_key = null, content_type = null, file_size_bytes = null
						where id = ${a.id}`
				} else {
					await tx`insert into artifacts (task_id, task_slug, file_name, content, content_hash, frontmatter, resource_owner_user_id, organization_id, created_by)
						values (${task.id}, ${task.slug}, ${f}, ${content}, ${h}, ${fm}, ${task.owner}, ${ORG}, ${USER})`
				}
			})
		} else {
			const s3Key = `${ORG}/${task.id}/${f}`
			const ext = f.split('.').pop()!.toLowerCase()
			await s3.write(s3Key, fileBytes!, { type: MIME[ext] ?? 'application/octet-stream' })
			if (a) {
				await db`update artifacts set storage_type = 's3', s3_key = ${s3Key}, content = '', content_hash = ${fileHash}, content_type = ${MIME[ext] ?? 'application/octet-stream'},
					file_size_bytes = ${fileBytes!.byteLength}, last_updated_at = ${Date.now()}, is_deleted = false where id = ${a.id}`
			} else {
				await db`insert into artifacts (task_id, task_slug, file_name, content, content_hash, frontmatter, resource_owner_user_id, organization_id, created_by, storage_type, s3_key, content_type, file_size_bytes)
					values (${task.id}, ${task.slug}, ${f}, '', ${fileHash}, ${{}}, ${task.owner}, ${ORG}, ${USER}, 's3', ${s3Key}, ${MIME[ext] ?? 'application/octet-stream'}, ${fileBytes!.byteLength})`
			}
		}
		// keep the daemon's task folder in step (it is what the repo symlink points at)
		mkdirSync(dirname(join(storeDir, f)), { recursive: true })
		writeFileSync(join(storeDir, f), fileBytes!)
		state[key(task.id, f)] = fileHash
		console.log(`  imported                ${f}`)
		changed++
	}
}
saveState()
await db.close()
console.log(cmd === 'status' ? (changed ? `${changed} file(s) differ` : 'in sync') : `${changed} file(s) ${cmd}ed${conflicts ? `, ${conflicts} conflict(s) skipped` : ''}`)
if (cmd !== 'status' && changed) console.log(cmd === 'import' ? 'Reload the app window (Cmd+R) if it does not update by itself.' : `(the pre-commit hook stages these; run by hand: git add ${relative(REPO, COPY_DIR)} && git commit)`)
process.exit(conflicts ? 2 : 0)
